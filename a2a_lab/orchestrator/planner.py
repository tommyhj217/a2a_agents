"""플래너: 사용자의 목표(goal) + 에이전트 카탈로그(카드) → 실행 계획(Plan JSON).

- LLMPlanner  : Azure gpt-6 luna 가 카드의 skills 설명을 읽고 계획을 세움 (동적 오케스트레이션)
                잘못된 계획이 나오면 검증 오류를 돌려주고 한 번 자가수정(self-repair) 시킨다.
- RulePlanner : LLM 없이 키워드 규칙으로 계획 (Mock 모드/폴백/테스트 용)

중요: LLM 이 만든 계획은 '신뢰하지 않는 입력'이다. 반드시 Plan.validate() 로 검증 후 실행한다.
"""

from __future__ import annotations

import json
import logging
import re

from a2a_lab.llm import LLM, extract_json, get_llm
from a2a_lab.orchestrator.engine import Plan, Step
from a2a_lab.orchestrator.registry import AgentRegistry

log = logging.getLogger(__name__)

PLANNER_SYSTEM = """당신은 멀티 에이전트 오케스트레이터의 플래너입니다.
사용 가능한 에이전트 카탈로그(각 에이전트의 skills)를 보고, 사용자 목표를 달성하는 최소한의 실행 계획을 JSON 으로 만드세요.

규칙:
- 카탈로그에 있는 agent 값만 사용.
- 각 step: {"id": 영문 snake_case, "agent": 에이전트키, "input": 지시문(문자열), "data": {구조화 입력}, "depends_on": [선행 step id]}
- 앞 단계 결과는 템플릿으로 참조: {{goal}}, {{steps.<id>.text}}, {{steps.<id>.data.<field>}}
  템플릿으로 참조하는 step 은 반드시 depends_on 에 포함.
- 서로 독립적인 작업은 depends_on 을 비워 병렬 실행되게 하세요.
- writer 에게 리서치 결과를 줄 때는 data.notes 에 넣으세요. reviewer 에게는 data.draft 로 글을 주세요.
- translator 에게는 data.text 와 data.target_lang(en/ja/zh...) 를 주세요. calculator 에게는 data.expression 을 주세요.
- 최종 결과로 사용자에게 보여줄 step id 를 final_step 으로 지정.
출력 형식(JSON 한 개): {"rationale": "한두 문장", "steps": [...], "final_step": "..."}"""


class RulePlanner:
    """키워드 기반 결정적 플래너."""

    CALC = re.compile(r"[\d\.\s\(\)]+[\+\-\*/×÷\^][\d\.\s\(\)\+\-\*/×÷\^]+")

    async def plan(self, goal: str, registry: AgentRegistry) -> Plan:
        steps: list[Step] = []
        low = goal.lower()
        m = self.CALC.search(goal)
        if m and "calculator" in registry:
            steps.append(Step(id="calc", agent="calculator", input="", data={"expression": m.group(0).strip()}))
        wants_translate = any(k in low for k in ("번역", "translate", "영어로", "일본어로", "중국어로"))
        lang = "ja" if "일본어" in low else "zh" if "중국어" in low else "en"
        wants_content = any(k in low for k in ("글", "작성", "조사", "리서치", "보고서", "설명", "소개", "write", "article"))
        if wants_content or (not steps and not wants_translate):
            steps += [
                Step(id="research", agent="researcher", input="{{goal}}"),
                Step(id="write", agent="writer", input="{{goal}}", data={"notes": "{{steps.research.text}}"}, depends_on=["research"]),
                Step(id="review", agent="reviewer", input="", data={"draft": "{{steps.write.text}}"}, depends_on=["write"]),
            ]
            if wants_translate:
                steps.append(
                    Step(id="translate", agent="translator", input="", data={"text": "{{steps.write.text}}", "target_lang": lang}, depends_on=["write"])
                )
            final = "translate" if wants_translate else "write"
        elif wants_translate:
            body = re.sub(r"(을|를)?\s*(영어|일본어|중국어)로\s*번역(해\s*줘|해줘|하라|해)?\.?", "", goal).strip(" :")
            steps.append(Step(id="translate", agent="translator", input="", data={"text": body or goal, "target_lang": lang}))
            final = "translate"
        else:
            final = steps[-1].id
        steps = [s for s in steps if s.agent in registry]
        return Plan(goal=goal, steps=steps, final_step=final if any(s.id == final for s in steps) else None, rationale="rule-based")


class LLMPlanner:
    def __init__(self, llm: LLM | None = None, fallback: RulePlanner | None = None):
        self.llm = llm or get_llm()
        self.fallback = fallback or RulePlanner()

    async def plan(self, goal: str, registry: AgentRegistry) -> Plan:
        if self.llm.is_mock:
            return await self.fallback.plan(goal, registry)
        catalog = json.dumps(registry.catalog(), ensure_ascii=False, indent=1)
        user = f"[에이전트 카탈로그]\n{catalog}\n\n[사용자 목표]\n{goal}"
        last_err = ""
        for attempt in range(2):
            prompt = user if not last_err else f"{user}\n\n[이전 계획의 검증 오류 — 수정하세요]\n{last_err}"
            res = await self.llm.complete(PLANNER_SYSTEM, prompt, json_mode=True, hint="plan")
            try:
                d = extract_json(res.text)
                d["goal"] = goal
                plan = Plan.from_dict(d)
                plan.validate(registry)
                if plan.final_step and plan.final_step not in {s.id for s in plan.steps}:
                    plan.final_step = None
                plan.rationale = f"[{res.model}] {plan.rationale}"
                return plan
            except Exception as e:  # JSON 깨짐/스키마 위반/없는 에이전트 등
                last_err = f"{type(e).__name__}: {e}"
                log.warning("planner attempt %d invalid: %s", attempt + 1, last_err)
        log.warning("LLM 계획 실패 → 규칙 플래너로 폴백")
        p = await self.fallback.plan(goal, registry)
        p.rationale = f"LLM 계획 실패({last_err}) → rule-based 폴백"
        return p
