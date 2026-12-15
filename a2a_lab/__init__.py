"""a2a_lab: A2A(Agent2Agent) 멀티 에이전트 오케스트레이션 학습/PoC 패키지."""

__version__ = "0.1.0"


def safe_console() -> None:
    """Windows 콘솔(cp949 등)에서 ✔ ↳ 같은 문자를 출력하다 UnicodeEncodeError 로 죽지 않게 한다."""
    import sys

    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors="replace")
        except (AttributeError, ValueError):  # pragma: no cover
            pass
