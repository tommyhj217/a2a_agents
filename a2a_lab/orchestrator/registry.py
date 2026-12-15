"""에이전트 레지스트리: 여러 URL 의 에이전트 카드를 모아 '무엇을 누구에게 시킬 수 있는지' 색인.

서비스 단계에서는 정적 URL 목록 대신 서비스 디스커버리(K8s Service, Azure API Center,
사내 Agent Catalog 등)에서 URL 을 받아오도록 `discover()` 의 입력만 바꾸면 된다.
"""

from __future__ import annotations

import asyncio
import logging
import re
import time
from dataclasses import dataclass

import httpx

from a2a_lab.orchestrator.client import RemoteAgent, default_http_client

log = logging.getLogger(__name__)


@dataclass
class DiscoveryStatus:
    url: str
    ok: bool
    name: str = ""
    error: str = ""
    latency_ms: int = 0


class AgentRegistry:
    def __init__(self, http: httpx.AsyncClient | None = None, api_key: str | None = None):
        self._http = http or default_http_client(api_key)
        self._owns_http = http is None
        self.agents: dict[str, RemoteAgent] = {}
        self.status: list[DiscoveryStatus] = []

    async def discover(self, urls: list[str]) -> list[DiscoveryStatus]:
        """모든 URL 의 카드를 병렬로 가져온다. 일부가 죽어 있어도 나머지는 사용 가능."""

        async def one(url: str) -> DiscoveryStatus:
            t0 = time.perf_counter()
            try:
                agent = await RemoteAgent.connect(url, http=self._http)
                self.agents[agent.key] = agent
                return DiscoveryStatus(url, True, agent.name, latency_ms=int((time.perf_counter() - t0) * 1000))
            except Exception as e:
                return DiscoveryStatus(url, False, error=f"{type(e).__name__}: {e}"[:300])

        self.status = list(await asyncio.gather(*(one(u) for u in urls)))
        for s in self.status:
            log.info("discover %s → %s", s.url, s.name if s.ok else f"FAIL {s.error}")
        return self.status

    async def discover_more(self, urls: list[str]) -> list[DiscoveryStatus]:
        """기존 목록은 유지한 채 URL 을 추가로 발견한다 (실행 중 '내 에이전트 붙이기')."""
        before = {s.url: s for s in self.status}
        new = await self.discover(urls)
        for st in new:
            before[st.url] = st
        self.status = list(before.values())
        return new

    def get(self, key: str) -> RemoteAgent:
        k = key.lower().strip()
        if k in self.agents:
            return self.agents[k]
        for a in self.agents.values():  # 카드 이름/스킬 id 로도 찾을 수 있게
            if a.name.lower() == k or any(s.id == k for s in a.card.skills):
                return a
        raise KeyError(f"등록되지 않은 에이전트: {key} (사용 가능: {', '.join(self.agents)})")

    def __contains__(self, key: str) -> bool:
        try:
            self.get(key)
            return True
        except KeyError:
            return False

    def find_by_skill(self, query: str) -> list[tuple[RemoteAgent, float]]:
        """간단한 키워드 매칭 라우팅 (LLM 없이도 동작). 점수 높은 순."""
        words = [w for w in re.split(r"[\s,.!?]+", query.lower()) if w]
        scored: list[tuple[RemoteAgent, float]] = []
        for a in self.agents.values():
            score = 0.0
            for s in a.card.skills:
                vocab = " ".join([s.id, s.name, s.description, *s.tags]).lower()
                for w in words:
                    if len(w) >= 2 and w in vocab:
                        score += 1
                for tag in s.tags:
                    if tag.lower() in query.lower():
                        score += 2
            if score:
                scored.append((a, score))
        return sorted(scored, key=lambda x: -x[1])

    def catalog(self) -> list[dict]:
        """LLM 플래너/라우터에게 줄 에이전트 카탈로그 (카드에서 필요한 부분만)."""
        return [
            {"agent": a.key, "name": a.name, "description": a.card.description, "skills": a.skills()}
            for a in self.agents.values()
        ]

    async def close(self) -> None:
        for a in self.agents.values():
            await a.close()
        if self._owns_http:
            await self._http.aclose()
