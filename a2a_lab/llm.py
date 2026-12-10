"""LLM 추상화 계층.

- AzureLLM : Azure OpenAI 배포(gpt-6 luna 등)를 호출
- MockLLM  : 키가 없을 때 사용하는 결정적(deterministic) 가짜 LLM → 오프라인 학습/CI 테스트용

에이전트 코드는 `get_llm()` 만 알면 되고, 어떤 모델이 뒤에 있는지는 모른다.
(서비스화 시 모델 교체/폴백/비용추적을 이 계층에서만 처리하면 됨)
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import time
from dataclasses import dataclass, field
from typing import Protocol

from a2a_lab.config import Settings, get_settings

log = logging.getLogger(__name__)


@dataclass
class LLMResult:
    text: str
    model: str
    latency_ms: int
    usage: dict = field(default_factory=dict)


class LLM(Protocol):
    name: str
    is_mock: bool

    async def complete(
        self, system: str, user: str, *, json_mode: bool = False, hint: str = "", temperature: float | None = None
    ) -> LLMResult: ...


# --------------------------------------------------------------------------------------
# Azure OpenAI
# --------------------------------------------------------------------------------------
class AzureLLM:
    is_mock = False

    def __init__(self, settings: Settings):
        from openai import AsyncAzureOpenAI  # 지연 import

        az = settings.azure
        self._az = az
        self.name = f"azure:{az.deployment}"
        self._client = AsyncAzureOpenAI(
            azure_endpoint=az.endpoint,
            api_key=az.api_key,
            api_version=az.api_version,
            max_retries=3,
            timeout=120,
        )

    async def complete(self, system, user, *, json_mode=False, hint="", temperature=None) -> LLMResult:
        t0 = time.perf_counter()
        if self._az.api_style == "responses":
            kwargs: dict = {"model": self._az.deployment, "instructions": system, "input": user}
            if json_mode:
                kwargs["text"] = {"format": {"type": "json_object"}}
            if temperature is not None:
                kwargs["temperature"] = temperature
            resp = await self._client.responses.create(**kwargs)
            text = resp.output_text or ""
            usage = resp.usage.model_dump() if getattr(resp, "usage", None) else {}
        else:
            kwargs = {
                "model": self._az.deployment,  # Azure 에서는 '배포 이름'
                "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            }
            if json_mode:
                kwargs["response_format"] = {"type": "json_object"}
            if temperature is not None:
                kwargs["temperature"] = temperature
            resp = await self._client.chat.completions.create(**kwargs)
            text = resp.choices[0].message.content or ""
            usage = resp.usage.model_dump() if getattr(resp, "usage", None) else {}
        return LLMResult(text=text, model=self.name, latency_ms=int((time.perf_counter() - t0) * 1000), usage=usage)


# --------------------------------------------------------------------------------------
# Mock (offline)
# --------------------------------------------------------------------------------------
def _topic(user: str) -> str:
    first = user.strip().splitlines()[0] if user.strip() else "주제"
    return first[:80]


class MockLLM:
    """키 없이도 전체 파이프라인을 돌려볼 수 있게 해주는 결정적 응답기.

    hint 로 어떤 역할의 응답을 흉내낼지 고른다. 응답 형식은 실제 LLM 프롬프트가 요구하는 형식과 같게 맞춘다.
    """

    is_mock = True
    name = "mock"

    def __init__(self, latency_ms: int | None = None):
        # 병렬 실행 효과를 눈으로 보기 위해 약간의 지연을 흉내낸다 (MOCK_LATENCY_MS)
        self.latency_ms = latency_ms if latency_ms is not None else int(os.environ.get("MOCK_LATENCY_MS", "300"))

    async def complete(self, system, user, *, json_mode=False, hint="", temperature=None) -> LLMResult:
        t0 = time.perf_counter()
        if self.latency_ms:
            await asyncio.sleep(self.latency_ms / 1000)
        text = self._respond(hint, user)
        return LLMResult(text=text, model=self.name, latency_ms=int((time.perf_counter() - t0) * 1000))

    def _respond(self, hint: str, user: str) -> str:
        topic = _topic(user)
        if hint == "research":
            return (
                f"[리서치 노트] {topic}\n"
                "- 핵심 개념: 주제의 정의와 범위를 정리했다.\n"
                "- 장점: 확장성, 재사용성, 독립 배포.\n"
                "- 단점/리스크: 네트워크 지연, 장애 전파, 인증 관리.\n"
                "- 참고: (mock 응답) 실제 LLM 연결 시 더 풍부한 내용이 생성됨."
            )
        if hint == "write":
            revision = "개선판" if "피드백" in user or "feedback" in user.lower() else "초안"
            return (
                f"# {topic}\n\n({revision}) 이 글은 주어진 자료를 바탕으로 작성되었습니다. "
                "핵심 개념, 장점, 리스크를 차례로 설명하고 실무 적용 방안을 제시합니다.\n\n"
                "## 요약\n분산된 전문 에이전트를 표준 프로토콜로 연결하면 재사용성과 확장성이 높아집니다."
            )
        if hint == "review":
            improved = "개선판" in user
            score = 8 if improved else 6
            return json.dumps(
                {
                    "score": score,
                    "approved": score >= 7,
                    "feedback": "구체적인 사례를 1개 추가하세요." if not improved else "좋습니다. 승인합니다.",
                },
                ensure_ascii=False,
            )
        if hint == "translate":
            m = re.search(r"target_lang\s*[:=]\s*(\w+)", user)
            lang = m.group(1) if m else "en"
            body = user.split("\n", 1)[-1] if "target_lang" in user else user
            return f"[{lang} 번역(mock)] {body.strip()[:400]}"
        if hint == "synthesize":
            return f"[최종 종합(mock)]\n{user.strip()[:1500]}"
        if hint == "route":
            return json.dumps({"agent": "", "reason": "mock router: 키워드 규칙 사용"}, ensure_ascii=False)
        return f"[mock:{hint or 'generic'}] {topic}"


_cached: LLM | None = None


def get_llm(settings: Settings | None = None, *, refresh: bool = False) -> LLM:
    """설정에 따라 AzureLLM 또는 MockLLM 을 반환."""
    global _cached
    if _cached is not None and not refresh:
        return _cached
    s = settings or get_settings()
    provider = s.llm_provider.lower()
    if provider == "mock" or (provider == "auto" and not s.azure.configured):
        if provider == "auto":
            log.warning("Azure OpenAI 설정이 없어 MockLLM 으로 동작합니다 (.env 참고)")
        _cached = MockLLM()
    else:
        if not s.azure.configured:
            raise RuntimeError("LLM_PROVIDER=azure 이지만 AZURE_OPENAI_ENDPOINT / AZURE_OPENAI_API_KEY 가 없습니다")
        _cached = AzureLLM(s)
    return _cached


def extract_json(text: str) -> dict:
    """LLM 출력에서 JSON 객체를 견고하게 추출 (```json 블록, 앞뒤 잡음 허용)."""
    text = text.strip()
    m = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.S)
    if m:
        text = m.group(1)
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        start, end = text.find("{"), text.rfind("}")
        if start >= 0 and end > start:
            return json.loads(text[start : end + 1])
        raise
