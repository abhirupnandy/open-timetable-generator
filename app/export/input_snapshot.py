"""Exact scheduling input a run was solved against, for reproducing or explaining it later.

``TimetableInput`` is a plain (frozen) dataclass tree of dataclasses, dicts,
tuples and ``StrEnum`` members, all of which ``json.dumps`` already knows how
to render (``StrEnum`` values serialize as plain strings), so no custom
encoder is needed.
"""

from __future__ import annotations

import json
from dataclasses import asdict
from pathlib import Path

from app.domain.timetable import TimetableInput


def write_input_snapshot(timetable_input: TimetableInput, output_path: str | Path) -> Path:
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(asdict(timetable_input), indent=2), encoding="utf-8")
    return output_path
