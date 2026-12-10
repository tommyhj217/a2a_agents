"""[01] 발견(Discovery): 원격 에이전트가 '무엇을 할 수 있는지' 알아내기.

A2A 에서 모든 것은 Agent Card 에서 시작한다.
  GET {base_url}/.well-known/agent-card.json

먼저: python -m a2a_lab.launcher  (다른 터미널)
실행: python examples/01_discover_agent_card.py [base_url]
"""

import asyncio
import json
import sys

import _common  # noqa: F401
import httpx
from a2a.client import A2ACardResolver

URL = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:9105"


async def main():
    async with httpx.AsyncClient() as http:
        _common.title("1) SDK 없이: 그냥 HTTP GET 으로 카드 JSON 읽기")
        raw = (await http.get(f"{URL}/.well-known/agent-card.json")).json()
        print(json.dumps(raw, ensure_ascii=False, indent=2))

        _common.title("2) SDK: A2ACardResolver → protobuf AgentCard 객체")
        card = await A2ACardResolver(http, URL).get_agent_card()
        print(f"name        : {card.name}")
        print(f"description : {card.description}")
        print(f"streaming   : {card.capabilities.streaming}")
        print("interfaces  :")
        for i in card.supported_interfaces:
            print(f"   - {i.protocol_binding:<10} v{i.protocol_version}  {i.url}")
        print("skills      :")
        for s in card.skills:
            print(f"   - [{s.id}] {s.name}: {s.description}")
            print(f"       tags={list(s.tags)} examples={list(s.examples)}")
        print(
            "\n💡 오케스트레이터는 이 skills 의 description/tags/examples 를 보고 "
            "'이 일을 누구에게 시킬지' 결정한다 (LLM 플래너의 입력이 바로 이것)."
        )


asyncio.run(main())
