"""Плохие фото: повторы с обработкой и разбор по сетке клеток. Снимки рисует tools/photo_bench.py, коды выдуманные."""
import io
import random
import sys
from pathlib import Path

import pytest

pytest.importorskip("zxingcpp")
Image = pytest.importorskip("PIL.Image")
np = pytest.importorskip("numpy")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))

import photo_bench as bench  # noqa: E402
from PIL import ImageDraw, ImageFilter  # noqa: E402

from markcode import grid  # noqa: E402
from markcode import CodeError  # noqa: E402
from markcode.image import _full, _scan, decode_file, read_photo, read_photos  # noqa: E402


def _png(img) -> bytes:
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


def _encode(data, ne):
    """Слова коррекции (деление на порождающий многочлен) — независимо от декодера."""
    g = [1]
    for i in range(1, ne + 1):
        g = grid._pmul([1, grid.EXP[i]], g)
    rem = list(data) + [0] * ne
    for i in range(len(data)):
        f = rem[i]
        for j, a in enumerate(g):
            rem[i + j] ^= grid._mul(f, a)
    return list(data) + rem[len(data):]


@pytest.mark.parametrize("errors, erased", [(0, 0), (21, 0), (10, 22), (0, 42), (15, 12)])
def test_rs_corrects_up_to_limit(errors, erased):
    rnd = random.Random(errors * 100 + erased)
    good = _encode([rnd.randrange(256) for _ in range(86)], 42)
    for _ in range(5):
        spots, bad = rnd.sample(range(128), errors + erased), good[:]
        for p in spots:
            bad[p] ^= rnd.randrange(1, 256)
        got = grid.rs_correct(bad, spots[errors:], 42)
        assert got and got[0] == good and got[1] == errors


def test_rs_refuses_noise():
    rnd = random.Random(3)
    assert all(grid.rs_correct([rnd.randrange(256) for _ in range(128)], [], 42) is None for _ in range(30))


@pytest.mark.parametrize("n", list(grid.SIZES))
def test_layout_matches_zxing(n):
    """Символ каждого размера, нарисованный по нашей раскладке, читает zxing."""
    data, ecc, blocks = grid.SIZES[n]
    words = [232] + [ord("A") + 1 + i % 26 for i in range(data - 1)]
    full = np.zeros(data + ecc, int)
    for b in range(blocks):
        full[b::blocks] = _encode(words[b::blocks], ecc // blocks)
    import zxingcpp
    got = _scan(zxingcpp, grid.draw(full, n))
    assert got and got[0].endswith("".join(chr(w - 1) for w in words[1:]))


def _shot(blur, seed):
    bench.KINDS["тест"] = ((5, 6), (blur, blur), (.8, 1), 0, (88, 92), 3, .03)
    rnd = random.Random(seed)
    code = bench.fake_code(rnd)
    return code, bench.shot(code, "тест", rnd)


def test_blurred_photo_restored_by_grid(monkeypatch):
    code, data = _shot(.5, 5)
    monkeypatch.setattr("markcode.image._retry", lambda *a: [])   # повторы тут иногда справляются сами: проверяем сетку
    quick = read_photo(data)
    assert quick.codes == [] and quick.suspect                    # обычным чтением не берётся, но код виден
    deep = read_photo(data, deep=True, budget=120)
    assert deep.codes == [code] and deep.restored


def test_torn_corner_restored_by_grid():
    """Порванный угол у начала «L»: zxing не находит символ, сетка находит."""
    code = bench.fake_code(random.Random(11))
    sym = bench.symbol(code).resize((bench.symbol(code).width * 8,) * 2, Image.NEAREST)
    page = Image.new("L", (sym.width + 160, sym.height + 160), 215)
    page.paste(sym.point(lambda v: 40 + v * 170 // 255), (80, 80))
    ImageDraw.Draw(page).ellipse((55, 80 + sym.height - 45, 125, 80 + sym.height + 25), fill=215)
    symbol = grid.read(page.filter(ImageFilter.GaussianBlur(2)), 120)
    import zxingcpp
    assert symbol is not None and _scan(zxingcpp, symbol) == [code]


def test_good_photo_not_marked_restored():
    code, data = _shot(.1, 7)
    got = read_photo(data)
    assert got.codes == [code] and not got.restored and not got.suspect
    assert decode_file(data, "x.jpg") == [code]


def test_photo_without_code():
    blank = read_photo(_png(Image.new("L", (400, 300), 230)))
    assert blank.codes == [] and not blank.suspect
    noise = Image.effect_noise((500, 500), 90)
    assert read_photo(_png(noise), deep=True, budget=15).codes == []


def test_restored_code_needs_valid_gtin():
    from markcode.image import _plausible
    assert _plausible("010460000000000821abc") and not _plausible("010460000000000921abc")
    assert _plausible("01000000000009abcdefg1234abcd")                 # табак: GTIN сам начинается с 01
    assert not _plausible("0104600000000008") and not _plausible("") and not _plausible("просто текст")


def _code128(text):
    import zxingcpp
    im = zxingcpp.create_barcode(text, zxingcpp.BarcodeFormat.Code128).to_image(scale=3)
    page = Image.new("L", (im.shape[1] + 80, im.shape[0] + 80), 255)
    page.paste(Image.frombytes("L", (im.shape[1], im.shape[0]), bytes(memoryview(im))), (40, 40))
    return _png(page)


def test_sscc_only_exact():
    assert read_photo(_code128("00146806456217410674")).sscc == ["00146806456217410674"]
    assert read_photo(_code128("A00000000000000000000")).sscc == []    # буква: это не SSCC


@pytest.mark.parametrize("size", [(1, 4000), (4000, 1), (1, 1), (3, 9000), (5000, 40)])
def test_odd_sizes_do_not_crash(size):
    assert read_photo(_png(Image.new("L", size, 255)), deep=True, budget=5).codes == []


def test_small_code_on_wide_scan():
    """Широкий скан: уменьшение перед повторами не должно терять мелкий код."""
    code = bench.fake_code(random.Random(4))
    sym = bench.symbol(code).resize((bench.symbol(code).width * 3,) * 2, Image.NEAREST)
    page = Image.new("L", (9000, 300), 255)
    page.paste(sym.rotate(45, expand=True, fillcolor=255, resample=Image.BICUBIC), (4000, 40))
    assert decode_file(_png(page), "x.png") == [code]


def test_zero_budget_stops():
    import time
    _, data = _shot(.6, 9)
    t = time.monotonic()
    assert grid.read(Image.open(io.BytesIO(data)).convert("L"), 0) is None
    assert time.monotonic() - t < 15


def test_strong_blur_restored_by_sharpening(monkeypatch):
    """Размытие в 0,6 клетки: одной подгонки по линиям мало, помогает уточнение сетки по самому коду."""
    code, data = _shot(.6, 9)
    im = Image.open(io.BytesIO(data)).convert("L")
    monkeypatch.setattr(grid, "solve", lambda *a: None)
    symbol = grid.read(im, 120, check=lambda s, strict: _full(_scan(pytest.importorskip("zxingcpp"), s)))
    assert symbol is not None and _scan(pytest.importorskip("zxingcpp"), symbol) == [code]


def _bent_print(code):
    """Плохая печать: краска расплылась, лента шла рывками — строки кода изогнуты и сдвинуты до полутора клеток."""
    px, side = 6, bench.symbol(code).width
    a = np.asarray(bench.symbol(code).convert("L").resize((side * 24,) * 2, Image.NEAREST).filter(ImageFilter.MinFilter(9)), float)
    m = (side + 8) * px
    y, x = (np.mgrid[:m, :m] + .5) / px - 4                       # точка снимка в клетках символа
    u, v = np.clip(x / side, 0, 1), np.clip(y / side, 0, 1)
    y, x = y + 4 * 1.3 * u * (1 - u) * (1 - v), x + 4 * 1.2 * v * (1 - v) * u
    inside = (x > 0) & (y > 0) & (x < side) & (y < side)
    i, j = (np.clip(z * 24, 0, side * 24 - 1).astype(int) for z in (y, x))
    label = Image.fromarray(np.where(inside, 45 + a[i, j] * .7, 224).astype(np.uint8))
    page = Image.new("L", (m + 260, m + 200), 110)
    page.paste(label, (130, 100))
    return page.filter(ImageFilter.GaussianBlur(1.5))


def test_bent_rows_restored():
    """Изогнутые строки (этикетка на неровном, рывок ленты): ровная сетка на них не ложится."""
    code = "010460000000000821abcdefg123456\x1d91ABCD\x1d92" + "Qw7/" * 11
    zxingcpp = pytest.importorskip("zxingcpp")
    symbol = grid.read(_bent_print(code).convert("L"), 120, check=lambda s, strict: _full(_scan(zxingcpp, s), strict=strict))
    assert symbol is not None and _scan(zxingcpp, symbol) == [code]


def test_text_beside_code_does_not_widen_it():
    """Подпись вплотную к коду: среди кандидатов должны быть границы самого кода, при любом размере снимка."""
    code = bench.fake_code(random.Random(32))
    sym = bench.symbol(code).resize((bench.symbol(code).width * 4,) * 2, Image.NEAREST)
    w = sym.width
    page = Image.new("L", (1280, 1707), 120)
    draw = ImageDraw.Draw(page)
    draw.rectangle((400, 500, 400 + w + 70, 500 + w + 50), fill=235)
    page.paste(sym, (445, 525))
    for y in range(525, 525 + w - 14, 14):                        # строка цифр, повёрнутая вдоль кода
        draw.rectangle((424, y, 434, y + 3), fill=30)
        draw.rectangle((424, y + 3, 427, y + 9), fill=30)
    page = page.rotate(12, center=(445 + w / 2, 525 + w / 2), fillcolor=120, resample=Image.BICUBIC).filter(ImageFilter.GaussianBlur(1))
    for k in (1, .94, .82, .75, .66, .56):
        im = page.resize((round(1280 * k), round(1707 * k)), Image.LANCZOS)
        near = [side / k / w for q, side in grid.locate(im)
                if np.abs(q[0].mean(0) / k - (445 + w / 2, 525 + w / 2)).max() < .04 * w]
        assert any(abs(z - 1) < .06 for z in near), (k, near)


def test_two_photos_and_foreign_one():
    """Снимки одного кода складываются; снимок без этого кода не мешает."""
    bench.KINDS["тест"] = ((5, 6), (.6, .6), (.8, 1), 0, (88, 92), 3, .03)
    rnd = random.Random(21)
    code = bench.fake_code(rnd)
    shots = [bench.shot(code, "тест", rnd) for _ in range(2)]
    got = read_photos(shots + [_png(Image.new("L", (300, 300), 200))], code[2:16], budget=200)
    assert got.codes == [code] and got.restored


def test_label_gtin_is_checked():
    code, data = _shot(.5, 5)
    assert read_photos([data], "04600000000008" if code[2:16] != "04600000000008" else "04607001234567", 40).codes == []
    with pytest.raises(CodeError, match="контрольная цифра"):
        read_photos([data], "04600000000009")


def test_full_code_check():
    tail = "\x1d91ABCD\x1d92" + "A" * 44
    assert _full(["010460000000000821abcdefg" + tail]) and _full(["010460000000000821abcdefg" + tail], "04600000000008")
    for other in ("\x1d93ABCD\x1d3103001250", "\x1d8005012345\x1d93ABCD"):      # вес, МРЦ
        assert _full(["010460000000000821abcdefg" + other]), other
    for wrong in ("\x1d91ABCD", "\x1d93ABCDE"):
        assert not _full(["010460000000000821abcdefg" + wrong]), wrong
    pack = "04600000000008abcdefgAB12wxyz"                                     # пачка сигарет — только без уточнения
    assert _full([pack], strict=False) and not _full([pack])
    assert not _full(["010460000000000921abcdefg" + tail]) and not _full(["010460000000000821abcdefg"]) and not _full([])


def test_padding_matches_real_symbol():
    """Заполнитель, который угадывает уточнение, совпадает с тем, что пишет кодировщик."""
    code = "010460000000000821abcdefg\x1d93ABCD"
    sym = np.asarray(bench.symbol(code).convert("L")) < 128
    size = sym.shape[0]
    _, cells = grid.layout(size)
    words = (sym[cells[..., 0], cells[..., 1]] << np.arange(7, -1, -1)).sum(1)
    data = grid.SIZES[size][0]
    start = int(np.argmax(words[:data] == 129))
    assert start and [int(w) for w in words[start + 1:data]] == [grid._pad(q + 1) for q in range(start + 1, data)]


def test_similar_codes_are_not_merged():
    """Коды одного товара отличаются только серийным номером и хвостом: их клетки похожи, но складывать их нельзя."""
    a, b = (np.where(np.asarray(bench.symbol(c).convert("L")) < 128, -1., 1.).ravel() for c in
            ("010460000000000821abcdefg\x1d93ABCD", "010460000000000821abcdefh\x1d93WXYZ"))
    assert float(grid._unit(a[None])[0] @ grid._unit(b[None])[0]) < grid.SAME


def test_pair_search_respects_budget():
    import time
    _, data = _shot(.6, 9)
    im = Image.open(io.BytesIO(data)).convert("L")
    t = time.monotonic()
    grid.read_many([im] * 6, "", 3, check=lambda s, strict: False)
    assert time.monotonic() - t < 20
