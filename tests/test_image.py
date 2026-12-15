"""DataMatrix: построение и обратное чтение с картинки и из PDF. Нужен markcode[image]."""
import io

import pytest

from markcode import GS, CodeError

zxingcpp = pytest.importorskip("zxingcpp")
Image = pytest.importorskip("PIL.Image")
pytest.importorskip("pypdfium2")

from markcode.image import datamatrix_png, decode_file  # noqa: E402

FULL = "0104601234567893" + "21" + "5E-Jab'cd;SQ\"" + GS + "91EE12" + GS + "92" + "C1zyBOaNmZ0zQlCy7reXXXXXXJWATR/CXWVk0xQtdsw="


def _blank_png() -> bytes:
    buf = io.BytesIO()
    Image.new("L", (200, 200), 255).save(buf, "PNG")
    return buf.getvalue()


def test_png_roundtrip_keeps_gs():
    png = datamatrix_png(FULL)
    assert png[:8] == b"\x89PNG\r\n\x1a\n"
    assert decode_file(png, "a.png") == [FULL]


def test_pdf_roundtrip():
    buf = io.BytesIO()
    Image.open(io.BytesIO(datamatrix_png(FULL))).convert("RGB").resize((600, 600)).save(buf, "PDF")
    assert decode_file(buf.getvalue(), "a.pdf") == [FULL]


def test_nothing_found_and_not_an_image():
    assert decode_file(_blank_png(), "b.png") == []
    with pytest.raises(CodeError):
        decode_file(b"not an image", "x.jpg")


def test_datamatrix_rejects_non_gs1():
    with pytest.raises(CodeError):
        datamatrix_png("hello")
