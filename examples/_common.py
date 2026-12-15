import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("OTEL_INSTRUMENTATION_A2A_SDK_ENABLED", "false")

from a2a_lab import safe_console  # noqa: E402

safe_console()


def title(t: str) -> None:
    print("\n" + "=" * 78 + f"\n{t}\n" + "=" * 78)
