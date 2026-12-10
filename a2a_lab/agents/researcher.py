"""Researcher 에이전트: 주제에 대한 리서치 노트를 만든다. (LLM)"""

from a2a.types import AgentSkill

from a2a_lab.agents._llm_agent import LLMAgentExecutor
from a2a_lab.common.server import build_agent_app, build_agent_card, serve
from a2a_lab.config import DEFAULT_AGENT_PORTS, get_settings

NAME = "researcher"


class ResearcherExecutor(LLMAgentExecutor):
    agent_name = NAME
    hint = "research"
    system_prompt = (
        "당신은 리서치 전문가입니다. 주어진 주제에 대해 핵심 개념, 장점, 단점/리스크, 실무 적용 포인트를 "
        "불릿 형태의 한국어 리서치 노트로 간결하게(15줄 이내) 정리하세요. 추측은 추측이라고 표시하세요."
    )


SKILLS = [
    AgentSkill(
        id="research",
        name="주제 리서치",
        description="주제를 받아 핵심 개념/장단점/리스크를 불릿 리서치 노트로 정리한다.",
        tags=["research", "리서치", "조사", "분석"],
        examples=["A2A 프로토콜의 장단점을 조사해줘"],
        input_modes=["text/plain"],
        output_modes=["text/plain"],
    )
]


def create_app(port: int = DEFAULT_AGENT_PORTS[NAME]):
    s = get_settings()
    card = build_agent_card(
        name="Researcher Agent",
        description="주제에 대한 리서치 노트를 작성하는 에이전트",
        url=s.public_url(port),
        skills=SKILLS,
        api_key_required=bool(s.api_key),
    )
    return build_agent_app(card, ResearcherExecutor(), api_key=s.api_key or None)


if __name__ == "__main__":
    serve(create_app, DEFAULT_AGENT_PORTS[NAME])
