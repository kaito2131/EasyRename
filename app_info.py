"""Shared product information; release.json is also consumed by the build."""
import json
import sys
from pathlib import Path

RESOURCE_DIR = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
INFO = json.loads((RESOURCE_DIR / "release.json").read_text(encoding="utf-8"))
VERSION = INFO["version"]
CONTACT_URL = INFO["contact_url"]
USER_AGENT = f"EasyRename/{VERSION}" + (f" ({CONTACT_URL})" if CONTACT_URL else " (Windows desktop; contact pending)")
