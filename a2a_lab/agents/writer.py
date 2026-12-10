"""Writer 에이전트: 리서치 노트(+리뷰 피드백)를 받아 글을 쓴다. (LLM)

입력 예:
  text: "A2A 소개 글"                        ← 주제/지시
  data: {"notes": "...", "feedback": "..."}  ← 다른 에이전트의 결과를 구조화해서 전달
"""

from a2a.types import AgentSkill

from a2a_lab.agents._llm_agent import LLMAgentExecutor
from a2a_lab.common.executor import AgentInput
from a2a_lab.common.server import build_agent_app, build_agent_card, serve
from a2a_lab.config import DEFAULT_AGENT_PORTS, get_settings

NAME = "writer"


class WriterExecutor(LLMAgentExecutor):
    agent_name = NAME
    hint = "write"
    system_prompt = (
        "당신은 테크니컬 라이터입니다. 주어진 주제와 리서치 노트를 바탕으로 마크다운 한국어 글(제목, 본문 3~5문단, 요약)을 작성하세요. "
        "리뷰 피드백이 있으면 반드시 반영하고, 이전 초안이 있으면 개선판을 작성하세요."
    )

    def build_user_prompt(self, inp: AgentInput) -> str:
        parts = [inp.text]
        for key, label in (("notes", "리서치 노트"), ("draft", "이전 초안"), ("feedback", "리뷰 피드백")):
            if inp.data.get(key):
                parts.append(f"\n[{label}]\n{inp.data[key]}")
        return "\n".join(parts)


SKILLS = [
    AgentSkill(
        id="write_article",
        name="글 작성",
        description="주제와 리서치 노트(data.notes), 피드백(data.feedback)을 받아 마크다운 글을 작성/개선한다.",
        tags=["write", "글쓰기", "작성", "문서", "요약"],
        examples=["리서치 노트를 바탕으로 블로그 글을 써줘"],
        input_modes=["text/plain", "application/json"],
        output_modes=["text/markdown"],
    )
]


def create_app(port: int = DEFAULT_AGENT_PORTS[NAME]):
    s = get_settings()
    card = build_agent_card(
        name="Writer Agent",
        description="리서치 결과를 바탕으로 글을 작성/개선하는 에이전트",
        url=s.public_url(port),
        skills=SKILLS,
        api_key_required=bool(s.api_key),
    )
    return build_agent_app(card, WriterExecutor(), api_key=s.api_key or None)


if __name__ == "__main__":
    serve(create_app, DEFAULT_AGENT_PORTS[NAME])
