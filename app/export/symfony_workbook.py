"""Regenerate the workbook contracts consumed by the Symfony portal."""

import json
from dataclasses import asdict
from pathlib import Path

from app.data_io.seed import SeedOptions
from app.data_io.spec import SHEETS, STUDENT_ROSTER


def main() -> None:
    directory = Path(__file__).resolve().parents[2] / "front" / "config"
    contracts = {
        "workbook": {sheet.name: asdict(sheet) for sheet in SHEETS},
        "workbook_seed": SeedOptions.model_json_schema()["properties"],
        "workbook_roster": {STUDENT_ROSTER.name: asdict(STUDENT_ROSTER)},
    }
    for name, contract in contracts.items():
        (directory / f"{name}.json").write_text(
            json.dumps(contract, indent=2) + "\n", encoding="utf-8"
        )


if __name__ == "__main__":
    main()
