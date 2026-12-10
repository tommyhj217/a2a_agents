"""대표적인 멀티 에이전트 오케스트레이션 패턴 모음 (학습용).

1. sequential_plan   : 순차 파이프라인 (A → B → C)
2. parallel_plan     : 병렬 fan-out 후 fan-in (A1, A2, A3 동시에 → B 가 종합)
3. route             : 라우터 (요청을 가장 적합한 에이전트 하나에게)
4. review_loop       : 생성-평가 반복 (writer ↔ reviewer, 승인될 때까지) — DAG 로 표현 불가한 '동적' 흐름
5. ask_and_answer    : multi-turn (input-required 에 답해서 같은 task 재개)
"""

from __future__ import annotations

import json
import time
from typing import Any

from a2a_lab.llm import extract_json, get_llm
from a2a_lab.orchestrator.client import AgentResult
from a2a_lab.orchestrator.engine import EventSink, Plan, Step
from a2a_lab.orchestrator.registry import AgentRegistry


def sequential_plan(topic: str) -> Plan:
    return Plan(
        goal=topic,
        steps=[
            Step(id="research", agent="researcher", input="{{goal}}"),
            Step(id="write", agent="writer", input="{{goal}}", data={"notes": "{{steps.research.text}}"}, depends_on=["research"]),
            Step(id="review", agent="reviewer", data={"draft": "{{steps.write.text}}"}, depends_on=["write"]),
        ],
        final_step="write",
        rationale="sequential: research → write → review",
    )


def parallel_plan(topic: str, subtopics: list[str]) -> Plan:
    research = [Step(id=f"research_{i}", agent="researcher", input=f"{topic} - {sub}") for i, sub in enumerate(subtopics)]
    notes = "\n\n".join(f"## {sub}\n{{{{steps.research_{i}.text}}}}" for i, sub in enumerate(subtopics))
    return Plan(
        goal=topic,
        steps=[
            *research,
            Step(id="write", agent="writer", input="{{goal}}", data={"notes": notes}, depends_on=[s.id for s in research]),
        ],
        final_step="write",
        rationale=f"parallel fan-out x{len(subtopics)} → fan-in(writer)",
    )


async def route(registry: AgentRegistry, request: str) -> tuple[str, str]:
    """요청을 처리할 에이전트 하나를 고른다. (agent_key, 이유)"""
    llm = get_llm()
    if not llm.is_mock:
        catalog = json.dumps(registry.catalog(), ensure_ascii=False)
        res = await llm.complete(
            '에이전트 카탈로그를 보고 요청을 처리할 agent 하나를 고르세요. JSON: {"agent": "...", "reason": "..."}',
            f"[카탈로그]\n{catalog}\n\n[요청]\n{request}",
            json_mode=True,
            hint="route",
        )
        try:
            d = extract_json(res.text)
            if d.get("agent") in registry:
                return registry.get(d["agent"]).key, f"LLM 라우팅: {d.get('reason', '')}"
        except Exception:
            pass
    ranked = registry.find_by_skill(request)
    if not ranked:
        return "researcher", "매칭 없음 → 기본 에이전트"
    return ranked[0][0].key, "스킬 키워드 매칭: " + ", ".join(f"{a.key}={s:g}" for a, s in ranked[:3])


async def review_loop(
    registry: AgentRegistry, topic: str, *, max_rounds: int = 3, on_event: EventSink | None = None
) -> dict[str, Any]:
    """writer 가 쓰고 reviewer 가 data.approved 를 줄 때까지 반복.

    오케스트레이터가 '구조화된 결과(data)'를 읽어 흐름을 분기하는 예시.
    """
    t0 = time.perf_counter()
    researcher, writer, reviewer = registry.get("researcher"), registry.get("writer"), registry.get("reviewer")

    async def emit(event_type: str, /, **kw):
        if on_event:
            await on_event({"type": event_type, "t_ms": int((time.perf_counter() - t0) * 1000), **kw})

    await emit("step_started", step="research", agent="researcher", input=topic)
    notes = await researcher.send(topic)
    await emit("step_finished", step="research", agent="researcher", status=notes.state, text=notes.text[:1500])
    if not notes.ok:
        return {"status": "failed", "rounds": [], "error": notes.error}

    draft: AgentResult | None = None
    feedback = ""
    rounds = []
    context_id = None  # 같은 context_id 로 묶어 writer 쪽에서 대화 맥락을 유지할 수 있게
    for i in range(1, max_rounds + 1):
        data = {"notes": notes.text}
        if draft is not None:
            data.update({"draft": draft.text, "feedback": feedback})
        await emit("step_started", step=f"write_{i}", agent="writer", input=f"round {i}")
        draft = await writer.send(topic, data, context_id=context_id)
        context_id = draft.context_id or context_id
        await emit("step_finished", step=f"write_{i}", agent="writer", status=draft.state, text=draft.text[:1500])
        if not draft.ok:
            return {"status": "failed", "rounds": rounds, "error": draft.error}
        await emit("step_started", step=f"review_{i}", agent="reviewer", input=f"round {i}")
        review = await reviewer.send("", {"draft": draft.text})
        await emit("step_finished", step=f"review_{i}", agent="reviewer", status=review.state, text=review.text, data=review.data)
        rounds.append({"round": i, "score": int(review.data.get("score") or 0), "approved": review.data.get("approved"), "feedback": review.data.get("feedback")})
        if review.data.get("approved"):
            break
        feedback = str(review.data.get("feedback", ""))
    approved = bool(rounds and rounds[-1]["approved"])
    return {
        "status": "completed" if approved else "max_rounds_reached",
        "final_text": draft.text if draft else "",
        "rounds": rounds,
        "duration_ms": int((time.perf_counter() - t0) * 1000),
    }


async def ask_and_answer(registry: AgentRegistry, agent: str, text: str, answer: str) -> dict[str, Any]:
    """multi-turn 데모: 1차 호출이 input-required 면 같은 task 로 answer 를 보내 재개."""
    a = registry.get(agent)
    first = await a.send(text)
    out = {"first": first.to_dict()}
    if first.needs_input:
        second = await a.send(answer, task_id=first.task_id, context_id=first.context_id)
        out["second"] = second.to_dict()
    return out
