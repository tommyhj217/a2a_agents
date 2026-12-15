"""오케스트레이터 서비스 (FastAPI).

  GET  /                       학습용 대시보드 (에이전트 목록/직접호출/워크플로 실행/실시간 트레이스/판별)
  GET  /api/agents             발견된 에이전트 + 카드 + 상태
  POST /api/agents/refresh     재발견
  POST /api/agents/attach      {url} → 판별(probe) 후 사용 가능하면 실행 중인 오케스트레이터에 '내 에이전트' 추가
  POST /api/probe              {url} → 사용 가능 여부 판별 리포트
  POST /api/call               {agent, text, data, task_id?, context_id?} → 단일 에이전트 직접 호출
  POST /api/plan               {goal, mode} → 실행 계획만 미리보기
  POST /api/runs               {goal, mode} → run_id (백그라운드 실행)
  GET  /api/runs/{id}          실행 결과/상태
  GET  /api/runs/{id}/events   SSE 실시간 이벤트 스트림
  /a2a/...                     ★ 오케스트레이터 자신도 A2A 에이전트로 노출 (계층형 구성)
"""

from __future__ import annotations

import asyncio
import json
import logging
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from a2a.types import AgentSkill
from fastapi import FastAPI, HTTPException
from fastapi.responses import HTMLResponse, StreamingResponse
from pydantic import BaseModel

from a2a_lab.common.executor import AgentInput, AgentOutput, Progress, SkillAgentExecutor
from a2a_lab.common.server import build_agent_app, build_agent_card
from a2a_lab.config import ORCHESTRATOR_PORT, get_settings
from a2a_lab.llm import get_llm
from a2a_lab.orchestrator.probe import probe
from a2a_lab.orchestrator.service import MODES, Orchestrator

log = logging.getLogger(__name__)
WEB = Path(__file__).resolve().parent.parent / "web"


class CallReq(BaseModel):
    agent: str
    text: str = ""
    data: dict[str, Any] | None = None
    task_id: str | None = None
    context_id: str | None = None

class RunReq(BaseModel):
    goal: str
    mode: str = "auto"

class ProbeReq(BaseModel):
    url: str
    sample_input: str | None = None

class AttachReq(BaseModel):
    url: str
    sample_input: str | None = None
    force: bool = False  # True 면 판별이 NOT_USABLE 이어도 등록 시도


class RunState:
    def __init__(self, run_id: str, goal: str, mode: str):
        self.run_id, self.goal, self.mode = run_id, goal, mode
        self.events: list[dict] = []
        self.result: dict | None = None
        self.status = "running"
        self.cond = asyncio.Condition()

    async def push(self, ev: dict):
        async with self.cond:
            self.events.append(ev)
            self.cond.notify_all()


class OrchestratorAgentExecutor(SkillAgentExecutor):
    """오케스트레이터를 A2A 에이전트로 감싼다 → 다른 오케스트레이터가 이것을 하위 에이전트로 쓸 수 있음."""

    agent_name = "orchestrator"

    def __init__(self, orch: Orchestrator):
        self.orch = orch

    async def handle(self, inp: AgentInput, progress: Progress) -> AgentOutput:
        mode = str(inp.data.get("mode", "auto"))

        async def fwd(ev: dict):
            if ev.get("type") in ("step_started", "step_finished", "plan_created"):
                label = ev.get("step") or "plan"
                await progress(f"[{ev['type']}] {label} {ev.get('status', '')}".strip())

        res = await self.orch.run(inp.text or inp.data.get("goal", ""), mode, on_event=fwd)
        return AgentOutput(text=res.get("final_text", ""), data={"status": res.get("status"), "steps": list(res.get("steps", {}) or [])}, artifact_name="orchestration")


def create_app(urls: list[str] | None = None, *, http=None, port: int = ORCHESTRATOR_PORT) -> FastAPI:
    s = get_settings()
    orch = Orchestrator(urls, http=http)
    runs: dict[str, RunState] = {}

    @asynccontextmanager
    async def lifespan(_app):
        await orch.start()
        yield
        await orch.close()

    app = FastAPI(title="A2A Lab Orchestrator", lifespan=lifespan)

    # ---- 오케스트레이터 자체를 A2A 에이전트로 마운트 -----------------------------------
    card = build_agent_card(
        name="Orchestrator Agent",
        description="여러 A2A 에이전트를 계획/실행/종합하는 상위 에이전트",
        # 주의: Starlette mount 는 '/a2a' 로 POST 하면 307 리다이렉트 → 반드시 끝에 '/' 를 붙여 광고
        url=f"{s.public_url(port)}/a2a/",
        skills=[
            AgentSkill(
                id="orchestrate",
                name="멀티 에이전트 오케스트레이션",
                description="목표(text)를 받아 하위 에이전트들로 계획을 세워 실행하고 최종 결과를 반환. data.mode=auto|sequential|parallel|review_loop|route",
                tags=["orchestrate", "workflow", "plan"],
                examples=["A2A 프로토콜 소개 글을 작성하고 영어로 번역해줘"],
            )
        ],
    )
    app.mount("/a2a", build_agent_app(card, OrchestratorAgentExecutor(orch), api_key=s.api_key or None))

    # ---- REST API ---------------------------------------------------------------------
    @app.get("/", response_class=HTMLResponse)
    async def index():
        return (WEB / "index.html").read_text(encoding="utf-8")

    @app.get("/healthz")
    async def healthz():
        return {"status": "ok", "agents": len(orch.registry.agents), "llm": get_llm().name}

    @app.get("/api/agents")
    async def agents():
        return {
            "llm": get_llm().name,
            "modes": MODES,
            "discovery": [st.__dict__ for st in orch.registry.status],
            "agents": [
                {"key": a.key, "url": a.base_url, "name": a.name, "streaming": a.streaming, "skills": a.skills(), "card": a.card_dict()}
                for a in orch.registry.agents.values()
            ],
        }

    @app.post("/api/agents/refresh")
    async def refresh():
        st = await orch.refresh()
        return {"discovery": [x.__dict__ for x in st]}

    @app.post("/api/agents/attach")
    async def attach(req: AttachReq):
        rep = await probe(req.url, sample_input=req.sample_input, api_key=s.api_key or None, http=http)
        if rep.verdict == "NOT_USABLE" and not req.force:
            return {"attached": False, "probe": rep.to_dict(), "error": "판별 결과 NOT_USABLE → 등록하지 않음 (force=true 로 강제 가능)"}
        st = await orch.attach(req.url)
        key = next((a.key for a in orch.registry.agents.values() if a.base_url == req.url.strip().rstrip("/")), None)
        return {"attached": st.ok, "key": key, "error": st.error, "probe": rep.to_dict()}

    @app.post("/api/probe")
    async def do_probe(req: ProbeReq):
        rep = await probe(req.url, sample_input=req.sample_input, api_key=s.api_key or None)
        return rep.to_dict()

    @app.post("/api/call")
    async def call(req: CallReq):
        try:
            agent = orch.registry.get(req.agent)
        except KeyError as e:
            raise HTTPException(404, str(e))
        res = await agent.send(req.text, req.data, task_id=req.task_id, context_id=req.context_id)
        return res.to_dict()

    @app.post("/api/plan")
    async def plan(req: RunReq):
        p = await orch.plan(req.goal, req.mode)
        return p.to_dict()

    @app.post("/api/runs")
    async def start_run(req: RunReq):
        if req.mode not in MODES:
            raise HTTPException(400, f"mode must be one of {MODES}")
        rid = uuid.uuid4().hex[:12]
        st = RunState(rid, req.goal, req.mode)
        runs[rid] = st

        async def go():
            try:
                st.result = await orch.run(req.goal, req.mode, on_event=st.push, run_id=rid)
                st.status = st.result.get("status", "completed")
            except Exception as e:
                log.exception("run failed")
                st.status = "error"
                await st.push({"type": "run_finished", "status": "error", "error": f"{type(e).__name__}: {e}"})
            await st.push({"type": "__end__"})

        asyncio.create_task(go())
        return {"run_id": rid}

    @app.get("/api/runs/{rid}")
    async def get_run(rid: str):
        st = runs.get(rid) or _404()
        return {"run_id": rid, "status": st.status, "goal": st.goal, "mode": st.mode, "result": st.result, "events": len(st.events)}

    @app.get("/api/runs/{rid}/events")
    async def run_events(rid: str):
        st = runs.get(rid) or _404()

        async def gen():
            i = 0
            while True:
                async with st.cond:
                    await st.cond.wait_for(lambda: len(st.events) > i)
                    batch = st.events[i:]
                i += len(batch)
                for ev in batch:
                    if ev.get("type") == "__end__":
                        yield "event: end\ndata: {}\n\n"
                        return
                    yield f"data: {json.dumps(ev, ensure_ascii=False, default=str)}\n\n"

        return StreamingResponse(gen(), media_type="text/event-stream")

    def _404():
        raise HTTPException(404, "run not found")

    return app


def main():
    import os

    import uvicorn

    logging.basicConfig(level=os.environ.get("LOG_LEVEL", "INFO"), format="%(asctime)s %(name)s %(levelname)s %(message)s")
    s = get_settings()
    port = int(os.environ.get("PORT", ORCHESTRATOR_PORT))
    uvicorn.run(create_app(port=port), host=s.host, port=port, log_level="warning")


if __name__ == "__main__":
    main()
