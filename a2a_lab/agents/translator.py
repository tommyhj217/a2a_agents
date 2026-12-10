"""Translator 에이전트: 번역. (LLM)

★ multi-turn(input-required) 학습용:
  - data.target_lang 이 없고 텍스트에도 언어 지시가 없으면 → input-required 상태로 '어떤 언어로?' 라고 되묻는다.
  - 호출자는 같은 task_id 로 "en" 같은 답을 보내면 작업이 재개된다.
"""

import re

from a2a.types import AgentSkill

from a2a_lab.common.executor import AgentInput, AgentOutput, Progress, SkillAgentExecutor
from a2a_lab.common.server import build_agent_app, build_agent_card, serve
from a2a_lab.config import DEFAULT_AGENT_PORTS, get_settings
from a2a_lab.llm import get_llm

NAME = "translator"
LANG_ALIASES = {
    "영어": "en", "english": "en", "en": "en",
    "일본어": "ja", "japanese": "ja", "ja": "ja",
    "중국어": "zh", "chinese": "zh", "zh": "zh",
    "한국어": "ko", "korean": "ko", "ko": "ko",
    "스페인어": "es", "spanish": "es", "es": "es",
}


def detect_lang(text: str) -> str | None:
    """'target_lang: en' / '영어로' / 'en' 같은 지시에서 언어 코드를 추출."""
    low = text.lower().strip()
    m = re.search(r"target_lang\s*[:=]\s*(\w+)", low)
    if m:
        return LANG_ALIASES.get(m.group(1), m.group(1))
    if low in LANG_ALIASES:  # 답변이 'en', '영어' 처럼 언어만 온 경우
        return LANG_ALIASES[low]
    for k, v in LANG_ALIASES.items():
        if not (k.isascii() and len(k) == 2) and k in low:  # 'en' 같은 코드는 부분일치 금지(오탐 방지)
            return v
    return None


class TranslatorExecutor(SkillAgentExecutor):
    agent_name = NAME

    async def handle(self, inp: AgentInput, progress: Progress) -> AgentOutput:
        if inp.resumed and inp.history:
            # 재개: 원문은 이전 메시지, 이번 메시지는 언어 답변
            source = inp.history[0]
            lang = detect_lang(inp.text) or inp.text.strip()
        else:
            source = inp.data.get("text") or inp.text
            lang = inp.data.get("target_lang") or detect_lang(inp.text)
        if not source.strip():
            from a2a_lab.common.executor import InputError

            raise InputError("번역할 텍스트가 비어 있습니다")
        if not lang:
            return AgentOutput(needs_input="어떤 언어로 번역할까요? (예: en, ja, zh)")

        llm = get_llm()
        await progress(f"translator: '{lang}' 로 번역 중 ({llm.name})")
        res = await llm.complete(
            f"당신은 전문 번역가입니다. 사용자의 텍스트를 언어코드 '{lang}' 로 자연스럽게 번역하세요. 번역문만 출력하세요.",
            f"target_lang: {lang}\n{source}",
            hint="translate",
        )
        return AgentOutput(text=res.text, data={"target_lang": lang, "model": res.model}, artifact_name="translation")


SKILLS = [
    AgentSkill(
        id="translate",
        name="번역",
        description="텍스트를 target_lang(data.target_lang 또는 문장 내 지시)으로 번역한다. 언어가 없으면 되묻는다(input-required).",
        tags=["translate", "번역", "영어", "일본어", "language"],
        examples=["이 문장을 영어로 번역해줘", '{"text": "안녕하세요", "target_lang": "ja"}'],
        input_modes=["text/plain", "application/json"],
        output_modes=["text/plain"],
    )
]


def create_app(port: int = DEFAULT_AGENT_PORTS[NAME]):
    s = get_settings()
    card = build_agent_card(
        name="Translator Agent",
        description="다국어 번역 에이전트 (언어 미지정 시 되묻는 multi-turn 지원)",
        url=s.public_url(port),
        skills=SKILLS,
        api_key_required=bool(s.api_key),
    )
    return build_agent_app(card, TranslatorExecutor(), api_key=s.api_key or None)


if __name__ == "__main__":
    serve(create_app, DEFAULT_AGENT_PORTS[NAME])
