"""Orchestrator 파사드: registry + planner + engine + patterns 를 하나로 묶는다.

CLI / REST API / A2A(오케스트레이터 자체를 에이전트로 노출) 가 모두 이 클래스만 사용한다.
"""

from __future__ import annotations

import httpx

from a2a_lab.config import get_settings
from a2a_lab.orchestrator import patterns
from a2a_lab.orchestrator.engine import EventSink, Plan, RunResult, WorkflowEngine
from a2a_lab.orchestrator.planner import LLMPlanner
from a2a_lab.orchestrator.registry import AgentRegistry

MODES = ("auto", "sequential", "parallel", "review_loop", "route")


class Orchestrator:
    def __init__(self, urls: list[str] | None = None, *, http: httpx.AsyncClient | None = None, api_key: str | None = None):
        s = get_settings()
        self.urls = urls or s.agent_urls
        self.registry = AgentRegistry(http=http, api_key=api_key if api_key is not None else (s.api_key or None))
        self.engine = WorkflowEngine(self.registry)
        self.planner = LLMPlanner()

    async def start(self) -> "Orchestrator":
        await self.registry.discover(self.urls)
        return self

    async def attach(self, url: str):
        """실행 중에 새 에이전트(URL)를 붙인다. 재발견(refresh) 후에도 유지되도록 URL 목록에도 넣는다."""
        url = url.strip().rstrip("/")
        st = (await self.registry.discover_more([url]))[0]
        if st.ok and url not in self.urls:
            self.urls = [*self.urls, url]
        return st

    async def refresh(self):
        self.registry.agents.clear()
        return await self.registry.discover(self.urls)

    async def plan(self, goal: str, mode: str = "auto") -> Plan:
        if mode == "sequential":
            return patterns.sequential_plan(goal)
        if mode == "parallel":
            return patterns.parallel_plan(goal, ["개념과 동작 원리", "장점과 활용 사례", "리스크와 운영 고려사항"])
        if mode == "route":
            agent, why = await patterns.route(self.registry, goal)
            from a2a_lab.orchestrator.engine import Step

            return Plan(goal=goal, steps=[Step(id="routed", agent=agent, input="{{goal}}")], rationale=why)
        return await self.planner.plan(goal, self.registry)

    async def run(self, goal: str, mode: str = "auto", *, on_event: EventSink | None = None, run_id: str | None = None) -> dict:
        if mode not in MODES:
            raise ValueError(f"mode 는 {MODES} 중 하나")
        if mode == "review_loop":
            out = await patterns.review_loop(self.registry, goal, on_event=on_event)
            out.update({"goal": goal, "mode": mode})
            if on_event:
                await on_event({"type": "run_finished", "status": out["status"], "final_text": out.get("final_text", "")[:2000]})
            return out
        plan = await self.plan(goal, mode)
        if on_event:
            await on_event({"type": "plan_created", "plan": plan.to_dict()})
        res: RunResult = await self.engine.run(plan, on_event=on_event, run_id=run_id)
        out = res.to_dict()
        out["mode"] = mode
        return out

    async def close(self):
        await self.registry.close()
