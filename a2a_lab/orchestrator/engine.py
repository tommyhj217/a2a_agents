"""워크플로 엔진: Plan(스텝 DAG)을 받아 원격 에이전트들을 실행하고 결과를 엮는다.

핵심 개념
  - Step      : "어떤 에이전트에게(agent) 무엇을(input/data) 시킬지" + 의존성(depends_on)
  - 템플릿    : 앞 스텝 결과를 다음 스텝 입력으로 연결  {{goal}}, {{steps.research.text}}, {{steps.review.data.feedback}}
  - DAG 실행  : 의존성이 모두 끝난 스텝들은 asyncio.gather 로 '동시에' 실행 (병렬 fan-out)
  - 실패 정책 : 스텝별 retries, 실패 시 의존 스텝은 skipped, continue_on_error 로 전체 중단 여부 결정
  - 트레이스  : 모든 이벤트를 시간순 기록 → 디버깅/관측/감사(audit)
"""

from __future__ import annotations

import asyncio
import json
import re
import time
import uuid
from dataclasses import asdict, dataclass, field
from typing import Any, Awaitable, Callable

from a2a_lab.orchestrator.client import AgentResult
from a2a_lab.orchestrator.registry import AgentRegistry

_TPL = re.compile(r"\{\{\s*([\w.\-]+)\s*\}\}")


@dataclass
class Step:
    id: str
    agent: str
    input: str = ""
    data: dict[str, Any] = field(default_factory=dict)
    depends_on: list[str] = field(default_factory=list)
    retries: int = 1  # 실패/전송오류 시 재시도 횟수
    timeout: float = 300.0
    # input-required 가 오면 자동으로 보낼 답 (없으면 그 상태로 종료)
    auto_answer: str | None = None


@dataclass
class Plan:
    goal: str
    steps: list[Step]
    final_step: str | None = None  # 최종 결과로 쓸 스텝 (기본: 마지막 스텝)
    rationale: str = ""

    def validate(self, registry: AgentRegistry | None = None) -> None:
        if not self.steps:
            raise ValueError("계획에 실행할 step 이 없습니다 (사용 가능한 에이전트가 없거나 목표를 처리할 에이전트가 없음)")
        ids = [s.id for s in self.steps]
        if len(ids) != len(set(ids)):
            raise ValueError(f"중복된 step id: {ids}")
        for s in self.steps:
            for d in s.depends_on:
                if d not in ids:
                    raise ValueError(f"{s.id}: 존재하지 않는 의존성 {d}")
            for ref in _TPL.findall(s.input + json.dumps(s.data, ensure_ascii=False)):
                if ref.startswith("steps."):
                    dep = ref.split(".")[1]
                    if dep not in s.depends_on:
                        raise ValueError(f"{s.id}: {{{{{ref}}}}} 를 쓰려면 depends_on 에 {dep} 가 있어야 함")
            if registry is not None and s.agent not in registry:
                raise ValueError(f"{s.id}: 등록되지 않은 에이전트 {s.agent}")
        self.levels()  # 순환 검사

    def levels(self) -> list[list[Step]]:
        """위상 정렬해서 '동시에 실행 가능한 묶음' 리스트로 반환."""
        done: set[str] = set()
        remaining = list(self.steps)
        out: list[list[Step]] = []
        while remaining:
            ready = [s for s in remaining if all(d in done for d in s.depends_on)]
            if not ready:
                raise ValueError("순환 의존성: " + ", ".join(s.id for s in remaining))
            out.append(ready)
            done |= {s.id for s in ready}
            remaining = [s for s in remaining if s.id not in done]
        return out

    @classmethod
    def from_dict(cls, d: dict) -> "Plan":
        steps = [Step(**{k: v for k, v in s.items() if k in Step.__dataclass_fields__}) for s in d["steps"]]
        return cls(goal=d.get("goal", ""), steps=steps, final_step=d.get("final_step"), rationale=d.get("rationale", ""))

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class StepRun:
    step: Step
    status: str = "pending"  # pending|running|completed|failed|skipped|input-required
    result: AgentResult | None = None
    attempts: int = 0
    started: float = 0.0
    ended: float = 0.0


@dataclass
class RunResult:
    run_id: str
    goal: str
    status: str
    final_text: str
    final_data: dict
    steps: dict[str, dict]
    trace: list[dict]
    duration_ms: int
    plan: dict

    def to_dict(self) -> dict:
        return asdict(self)


EventSink = Callable[[dict], Awaitable[None]]


def render(value: Any, ctx: dict) -> Any:
    """템플릿 치환. 문자열 전체가 {{x}} 하나면 원래 타입(dict/list/num) 그대로 넣는다."""
    if isinstance(value, str):
        m = _TPL.fullmatch(value.strip())
        if m:
            return _lookup(ctx, m.group(1))
        return _TPL.sub(lambda mm: _to_text(_lookup(ctx, mm.group(1))), value)
    if isinstance(value, dict):
        return {k: render(v, ctx) for k, v in value.items()}
    if isinstance(value, list):
        return [render(v, ctx) for v in value]
    return value


def _lookup(ctx: dict, path: str) -> Any:
    cur: Any = ctx
    for p in path.split("."):
        if isinstance(cur, dict) and p in cur:
            cur = cur[p]
        else:
            return ""
    return cur


def _to_text(v: Any) -> str:
    if isinstance(v, (dict, list)):
        return json.dumps(v, ensure_ascii=False)
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v)


class WorkflowEngine:
    def __init__(self, registry: AgentRegistry, *, continue_on_error: bool = False):
        self.registry = registry
        self.continue_on_error = continue_on_error

    async def run(self, plan: Plan, *, on_event: EventSink | None = None, run_id: str | None = None) -> RunResult:
        plan.validate(self.registry)
        run_id = run_id or uuid.uuid4().hex[:12]
        t0 = time.perf_counter()
        trace: list[dict] = []
        runs = {s.id: StepRun(s) for s in plan.steps}
        ctx: dict[str, Any] = {"goal": plan.goal, "steps": {}}

        async def emit(event_type: str, /, **kw):
            ev = {"run_id": run_id, "t_ms": int((time.perf_counter() - t0) * 1000), "type": event_type, **kw}
            trace.append(ev)
            if on_event:
                await on_event(ev)

        await emit("run_started", goal=plan.goal, plan=plan.to_dict())
        aborted = False
        for level in plan.levels():
            if aborted:
                break
            batch = []
            for s in level:
                bad = [d for d in s.depends_on if runs[d].status != "completed"]
                if bad:
                    runs[s.id].status = "skipped"
                    await emit("step_skipped", step=s.id, reason=f"의존 스텝 실패: {bad}")
                else:
                    batch.append(s)
            if len(batch) > 1:
                await emit("parallel_batch", steps=[s.id for s in batch])
            await asyncio.gather(*(self._run_step(s, runs[s.id], ctx, emit) for s in batch))
            if any(runs[s.id].status != "completed" for s in batch) and not self.continue_on_error:
                aborted = True
                for s in plan.steps:
                    if runs[s.id].status == "pending":
                        runs[s.id].status = "skipped"
                        await emit("step_skipped", step=s.id, reason="이전 단계 실패로 중단")

        final_id = plan.final_step or plan.steps[-1].id
        final = runs[final_id]
        status = "completed" if all(r.status == "completed" for r in runs.values()) else (
            "partial" if final.status == "completed" else "failed"
        )
        res = RunResult(
            run_id=run_id,
            goal=plan.goal,
            status=status,
            final_text=final.result.text if final.result else "",
            final_data=final.result.data if final.result else {},
            steps={
                sid: {
                    "agent": r.step.agent,
                    "status": r.status,
                    "attempts": r.attempts,
                    "duration_ms": int((r.ended - r.started) * 1000) if r.ended else 0,
                    "result": r.result.to_dict() if r.result else None,
                }
                for sid, r in runs.items()
            },
            trace=trace,
            duration_ms=int((time.perf_counter() - t0) * 1000),
            plan=plan.to_dict(),
        )
        await emit("run_finished", status=status, duration_ms=res.duration_ms, final_text=res.final_text[:2000])
        return res

    async def _run_step(self, s: Step, run: StepRun, ctx: dict, emit) -> None:
        agent = self.registry.get(s.agent)
        text = render(s.input, ctx)
        data = render(s.data, ctx) if s.data else None
        run.status, run.started = "running", time.perf_counter()
        await emit("step_started", step=s.id, agent=agent.key, input=str(text)[:500], data=data)

        async def fwd(ev: dict):
            await emit("agent_event", step=s.id, **ev)

        result: AgentResult | None = None
        for attempt in range(1, s.retries + 2):
            run.attempts = attempt
            result = await agent.send(str(text), data, timeout=s.timeout, on_event=fwd)
            if result.needs_input and s.auto_answer:
                # multi-turn: 같은 task_id/context_id 로 답을 보내 작업 재개
                await emit("step_input_required", step=s.id, question=result.question, answer=s.auto_answer)
                result = await agent.send(
                    s.auto_answer, task_id=result.task_id, context_id=result.context_id, timeout=s.timeout, on_event=fwd
                )
            # 재시도는 '전송 오류/실패'일 때만. rejected(입력 오류)는 재시도해도 같은 결과이므로 하지 않음
            if result.ok or result.state in ("rejected", "input-required") or attempt > s.retries:
                break
            await emit("step_retry", step=s.id, attempt=attempt, error=result.error)
            await asyncio.sleep(min(2 ** (attempt - 1) * 0.5, 5))

        assert result is not None
        run.result, run.ended = result, time.perf_counter()
        run.status = "completed" if result.ok else ("input-required" if result.needs_input else "failed")
        ctx["steps"][s.id] = {"text": result.text, "data": result.data, "state": result.state}
        await emit(
            "step_finished",
            step=s.id,
            agent=agent.key,
            status=run.status,
            latency_ms=result.latency_ms,
            text=result.text[:1500],
            data=result.data,
            error=result.error,
            question=result.question,
        )
