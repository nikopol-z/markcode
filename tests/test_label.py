"""Ошибки печати этикетки: общий набор cases/labels.json и чтение признака FNC1 с картинки. Коды выдуманные."""
import io
import json
from pathlib import Path

import pytest

from markcode import DEFECTS, check_label

CASES = json.loads((Path(__file__).parent.parent / "cases" / "labels.json").read_text(encoding="utf-8"))["cases"]


@pytest.mark.parametrize("case", CASES, ids=lambda c: c["id"])
def test_case(case):
    got = check_label(case["input"], case["gs1"], serial_len=case.get("serial_len"))
    assert {k: got[k] for k in case["expect"]} == case["expect"]
    assert all(d in DEFECTS for v in got["variants"] for d in v["defects"])


def test_fixed_code_is_clean():
    """Исправленный код при повторной проверке ошибок не даёт."""
    fixed = [v["fixed"] for c in CASES for v in c["expect"]["variants"] if v["fixed"]]
    assert len(fixed) > 10
    for code in fixed:
        assert check_label(code, True) == {"kind": "ki", "defects": [], "variants": [{"cis": code.split("\x1d")[0], "defects": [], "fixed": code}]}


def test_every_fixed_code_can_be_printed():
    pytest.importorskip("zxingcpp")
    from markcode.image import datamatrix_png
    for c in CASES:
        for v in c["expect"]["variants"]:
            assert not v["fixed"] or datamatrix_png(v["fixed"])


def test_two_symbols_with_same_content():
    """Рядом верная этикетка и такая же без FNC1: дефект второй не скрывается."""
    Image = pytest.importorskip("PIL.Image")
    from markcode.image import read_photo
    a, b = (Image.open(io.BytesIO(_png(*x))) for x in (("(01)04600000000008(21)abcdefg(93)ABCD", True), ("010460000000000821abcdefg\x1d93ABCD", False)))
    page = Image.new("L", (a.width + b.width, max(a.height, b.height)), 255)
    page.paste(a, (0, 0)), page.paste(b, (a.width, 0))
    buf = io.BytesIO()
    page.save(buf, "PNG")
    got = read_photo(buf.getvalue())
    assert len(got.codes) == 1 and got.gs1 == {got.codes[0]: False}


def _png(content, gs1):
    zxingcpp, Image = pytest.importorskip("zxingcpp"), pytest.importorskip("PIL.Image")
    im = zxingcpp.create_barcode(content, zxingcpp.BarcodeFormat.DataMatrix, gs1=gs1).to_image(scale=6)
    page = Image.new("L", (im.shape[1] + 80, im.shape[0] + 80), 255)
    page.paste(Image.frombytes("L", (im.shape[1], im.shape[0]), bytes(memoryview(im))), (40, 40))
    buf = io.BytesIO()
    page.save(buf, "PNG")
    return buf.getvalue()


@pytest.mark.parametrize("content, gs1, defects", [
    ("(01)04600000000008(21)abcdefg(93)ABCD", True, []),
    ("010460000000000821abcdefg\x1d93ABCD", False, ["no_fnc1"]),
    ("(01)04600000000008(21)abcdefg(93)ABCD", False, ["no_fnc1", "brackets"])])
def test_photo_to_fixed_label(content, gs1, defects):
    from markcode.image import datamatrix_png, read_photo
    got = read_photo(_png(content, gs1))
    assert len(got.codes) == 1 and got.gs1 == {got.codes[0]: gs1}
    res = check_label(got.codes[0], got.gs1[got.codes[0]])
    assert res["defects"] == defects
    again = read_photo(datamatrix_png(res["variants"][0]["fixed"]))
    assert again.codes == ["010460000000000821abcdefg\x1d93ABCD"] and again.gs1 == {again.codes[0]: True}
