"""Общий набор примеров cases/cases.json: его же прогоняют реализации на других языках (C++, 1С)."""
import json
from pathlib import Path

import pytest

from markcode import parse

DATA = json.loads((Path(__file__).parent.parent / "cases" / "cases.json").read_text(encoding="utf-8"))


def test_ids_unique():
    ids = [c["id"] for c in DATA["cases"]]
    assert len(ids) == len(set(ids))


@pytest.mark.parametrize("case", DATA["cases"], ids=lambda c: c["id"])
def test_case(case):
    p = parse(case["input"], serial_len=case.get("serial_len"), source=case.get("source", ""))
    got = {k: p[k] for k in case["expect"]}
    assert got == case["expect"]
