"""Generate the Symfony settings contract and optionally initialize shared settings."""

import argparse
import json
from pathlib import Path

from app.core.timetable_config import (
    DEFAULT_CONFIG_PATH,
    SOFT_CONSTRAINT_IDS,
    ConfigStore,
    TimetableConfig,
    load_timetable_config,
)

ROOT = DEFAULT_CONFIG_PATH.parents[1]
CONTRACT = ROOT / "front" / "config" / "timetable_settings.json"
SOAI_SETTINGS = (
    ROOT / "samples" / "bennett-sem2-2026-27" / "pdf-hybrid-trial" / "pdf-timetable-config.toml"
)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--initialize", action="store_true", help="Copy saved TOML settings once.")
    args = parser.parse_args()
    contract = {
        "schema": TimetableConfig.model_json_schema(),
        "defaults": load_timetable_config(DEFAULT_CONFIG_PATH).model_dump(mode="json"),
        "soai_sample": load_timetable_config(SOAI_SETTINGS).model_dump(mode="json"),
        "soft_constraint_ids": SOFT_CONSTRAINT_IDS,
    }
    CONTRACT.write_text(json.dumps(contract, indent=2) + "\n", encoding="utf-8")
    if args.initialize:
        output = Path(DEFAULT_CONFIG_PATH).with_suffix(".json")
        if not output.exists():
            ConfigStore(output).save(load_timetable_config(DEFAULT_CONFIG_PATH))


if __name__ == "__main__":
    main()
