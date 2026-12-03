"""설정 파일과 API 키 읽기."""
import os
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent


def load_settings(path: str | None = None) -> dict:
    p = Path(path) if path else ROOT / "config" / "settings.yaml"
    with open(p, encoding="utf-8") as f:
        s = yaml.safe_load(f)
    for k, v in s["paths"].items():
        s["paths"][k] = str(ROOT / v)
    return s


def get_api_key() -> str:
    """환경변수 DART_API_KEY를 먼저 보고, 없으면 .env에서 읽는다."""
    key = os.environ.get("DART_API_KEY")
    if not key:
        env = ROOT / ".env"
        if env.exists():
            for line in env.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if line.startswith("DART_API_KEY="):
                    key = line.split("=", 1)[1].strip().strip('"').strip("'")
    if not key:
        raise SystemExit("DART_API_KEY가 없습니다. 환경변수나 .env 파일에 넣어 주세요.")
    return key
