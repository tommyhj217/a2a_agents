"""Reviewer 에이전트: 글을 평가하고 {score, approved, feedback} 구조화 결과(DataPart)를 돌려준다. (LLM)

오케스트레이터는 text 가 아니라 data 를 읽어서 분기(승인/재작성)를 결정한다.
→ '에이전트 결과를 프로그램이 사용할 수 있게' 만드는 핵심 패턴.
"""

from a2a.types import AgentSkill

from a2a_lab.common.executor import AgentInput, AgentOutput, Progress, SkillAgentExecutor
from a2a_lab.common.server import build_agent_app, build_agent_card, serve
from a2a_lab.config import DEFAULT_AGENT_PORTS, get_settings
from a2a_lab.llm import extract_json, get_llm

NAME = "reviewer"

SYSTEM = (
    "당신은 엄격한 편집자입니다. 주어진 글을 정확성, 구조, 구체성 기준으로 평가하세요. "
    '반드시 JSON 한 개만 출력: {"score": 1~10 정수, "approved": score>=7 이면 true, "feedback": "개선 지시 1~3문장"}'
)


class ReviewerExecutor(SkillAgentExecutor):
    agent_name = NAME

    async def handle(self, inp: AgentInput, progress: Progress) -> AgentOutput:
        doc = inp.data.get("draft") or inp.text
        llm = get_llm()
        await progress(f"reviewer: LLM({llm.name}) 로 평가 중")
        res = await llm.complete(SYSTEM, doc, json_mode=True, hint="review")
        verdict = extract_json(res.text)
        score = int(float(verdict.get("score", 0)))
        verdict = {
            "score": score,
            "approved": bool(verdict.get("approved", score >= 7)),
            "feedback": str(verdict.get("feedback", "")),
            "model": res.model,
        }
        text = f"점수 {score}/10 · {'승인' if verdict['approved'] else '수정 필요'} · {verdict['feedback']}"
        return AgentOutput(text=text, data=verdict, artifact_name="review")


SKILLS = [
    AgentSkill(
        id="review",
        name="글 리뷰/평가",
        description="글(text 또는 data.draft)을 평가해 {score, approved, feedback} JSON 을 반환한다.",
        tags=["review", "리뷰", "검토", "평가", "품질"],
        examples=["이 초안을 평가해줘"],
        input_modes=["text/plain", "application/json"],
        output_modes=["application/json", "text/plain"],
    )
]


def create_app(port: int = DEFAULT_AGENT_PORTS[NAME]):
    s = get_settings()
    card = build_agent_card(
        name="Reviewer Agent",
        description="글을 평가하고 구조화된 피드백(JSON)을 주는 에이전트",
        url=s.public_url(port),
        skills=SKILLS,
        api_key_required=bool(s.api_key),
    )
    return build_agent_app(card, ReviewerExecutor(), api_key=s.api_key or None)


if __name__ == "__main__":
    serve(create_app, DEFAULT_AGENT_PORTS[NAME])
