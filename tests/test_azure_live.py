"""실제 Azure OpenAI (gpt-6 luna) 연동 테스트.

  .env 에 AZURE_OPENAI_ENDPOINT / AZURE_OPENAI_API_KEY / AZURE_OPENAI_DEPLOYMENT 설정 후
  TEST_LLM_PROVIDER=azure python -m pytest -m azure -s
"""

import pytest

from a2a_lab.config import get_settings
from a2a_lab.llm import get_llm

pytestmark = [
    pytest.mark.azure,
    pytest.mark.skipif(not get_settings().azure.configured, reason="Azure OpenAI 미설정"),
]


async def test_llm_roundtrip():
    llm = get_llm(refresh=True)
    assert not llm.is_mock
    r = await llm.complete("한 단어로만 답하세요.", "하늘의 색은?")
    print(r)
    assert r.text.strip()


async def test_llm_planner_creates_valid_plan(orch):
    plan = await orch.planner.plan("A2A 소개 글을 쓰고 리뷰 받은 뒤 영어로 번역해줘", orch.registry)
    print(plan.to_dict())
    plan.validate(orch.registry)
    assert "LLM" not in plan.rationale or "폴백" not in plan.rationale


async def test_full_run_with_azure(orch):
    res = await orch.run("멀티 에이전트 시스템에서 A2A 가 필요한 이유를 짧은 글로", mode="sequential")
    assert res["status"] == "completed"
    print(res["final_text"])
