"""Construct the isolated, offline studio catalog. Requires no provider credentials."""

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from jobinsight.insight.studio import build  # noqa: E402


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=ROOT / "data" / "showcase.db")
    result = build(parser.parse_args().database)
    print(json.dumps({k: v for k, v in result.items() if k not in ("log", "example")}, ensure_ascii=False))
