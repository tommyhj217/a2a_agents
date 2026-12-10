"""LLM 기반 에이전트 공통 헬퍼."""

from __future__ import annotations

from a2a_lab.common.executor import AgentInput, AgentOutput, Progress, SkillAgentExecutor
from a2a_lab.llm import get_llm


class LLMAgentExecutor(SkillAgentExecutor):
    system_prompt: str = ""
    hint: str = ""  # MockLLM 용 역할 힌트

    def build_user_prompt(self, inp: AgentInput) -> str:
        return inp.text

    async def handle(self, inp: AgentInput, progress: Progress) -> AgentOutput:
        llm = get_llm()
        await progress(f"{self.agent_name}: LLM({llm.name}) 호출 중")
        res = await llm.complete(self.system_prompt, self.build_user_prompt(inp), hint=self.hint)
        return AgentOutput(text=res.text, data={"model": res.model, "llm_latency_ms": res.latency_ms, "usage": res.usage})
