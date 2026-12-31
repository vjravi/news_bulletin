from pathlib import Path

import yaml
from dotenv import load_dotenv

BASE_DIR = Path(__file__).parent.parent
REQUIRED_KEYS = ["llm", "timezone", "edition", "sources", "topics"]

# Local secrets. Variables that are already set win, so hosting can provide its own.
load_dotenv(BASE_DIR / ".env.local")


def load_config(path: str = None) -> dict:
    with open(path or BASE_DIR / "config.yaml") as f:
        config = yaml.safe_load(f)

    missing = [k for k in REQUIRED_KEYS if k not in config]
    if missing:
        raise ValueError(f"config.yaml is missing required keys: {missing}")
    return config
