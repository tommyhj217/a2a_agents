"""환경 변수 기반 설정. (.env 파일을 자동으로 읽음)

서비스화할 때도 동일한 변수를 컨테이너 환경 변수/Key Vault 참조로 주입하면 된다.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

try:  # python-dotenv 는 선택 의존성
    from dotenv import load_dotenv

    load_dotenv(Path(__file__).resolve().parent.parent / ".env", override=False)
except ImportError:  # pragma: no cover
    pass


def _env(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


# 로컬 기본 포트 배치 (launcher / docker-compose 와 일치)
DEFAULT_AGENT_PORTS: dict[str, int] = {
    "researcher": 9101,
    "writer": 9102,
    "reviewer": 9103,
    "translator": 9104,
    "calculator": 9105,
}
ORCHESTRATOR_PORT = 9100


@dataclass(frozen=True)
class AzureSettings:
    endpoint: str = field(default_factory=lambda: _env("AZURE_OPENAI_ENDPOINT"))
    api_key: str = field(default_factory=lambda: _env("AZURE_OPENAI_API_KEY"))
    deployment: str = field(default_factory=lambda: _env("AZURE_OPENAI_DEPLOYMENT", "gpt-6-luna"))
    api_version: str = field(default_factory=lambda: _env("AZURE_OPENAI_API_VERSION", "2025-04-01-preview"))
    api_style: str = field(default_factory=lambda: _env("AZURE_OPENAI_API_STYLE", "chat"))

    @property
    def configured(self) -> bool:
        return bool(self.endpoint and "<" not in self.endpoint and self.api_key)


@dataclass(frozen=True)
class Settings:
    azure: AzureSettings = field(default_factory=AzureSettings)
    llm_provider: str = field(default_factory=lambda: _env("LLM_PROVIDER", "auto"))
    host: str = field(default_factory=lambda: _env("A2A_HOST", "127.0.0.1"))
    public_base: str = field(default_factory=lambda: _env("A2A_PUBLIC_BASE"))
    api_key: str = field(default_factory=lambda: _env("A2A_API_KEY"))
    agent_urls_raw: str = field(default_factory=lambda: _env("A2A_AGENT_URLS"))
    # 기본 목록은 그대로 두고 '내 에이전트'만 덧붙일 때 (콤마 구분)
    extra_agent_urls_raw: str = field(default_factory=lambda: _env("A2A_EXTRA_AGENT_URLS"))

    @property
    def agent_urls(self) -> list[str]:
        if self.agent_urls_raw:
            urls = _split_urls(self.agent_urls_raw)
        else:
            urls = [f"http://127.0.0.1:{p}" for p in DEFAULT_AGENT_PORTS.values()]
        return urls + [u for u in _split_urls(self.extra_agent_urls_raw) if u not in urls]

    def public_url(self, port: int) -> str:
        """에이전트 카드에 광고할 URL. 클라이언트는 이 URL로 호출하므로 '밖에서 보이는' 주소여야 한다."""
        if self.public_base:
            return self.public_base.rstrip("/")
        host = "127.0.0.1" if self.host in ("0.0.0.0", "") else self.host
        return f"http://{host}:{port}"


def _split_urls(raw: str) -> list[str]:
    return [u.strip().rstrip("/") for u in raw.split(",") if u.strip()]


def get_settings() -> Settings:
    return Settings()
