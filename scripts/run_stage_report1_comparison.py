from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "backend"))

from experiments.stage_report1_comparison import prepare_phase_one  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Prepare phase one of the traditional-vs-DeepSeek JD experiment."
    )
    parser.add_argument("--database", type=Path, required=True)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument(
        "--skill-config",
        type=Path,
        default=ROOT / "config" / "skill_normalization.json",
    )
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--seed", type=int, default=20261113)
    args = parser.parse_args()
    status = prepare_phase_one(
        database_path=args.database,
        cleaned_jds_path=args.input,
        skill_config_path=args.skill_config,
        output_directory=args.output,
        seed=args.seed,
    )
    print(json.dumps(status, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

