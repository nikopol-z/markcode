"""Замер распознавания фото: сколько испорченных снимков читалось одной попыткой zxing и сколько читает markcode.image.read_photo.

    python tools/photo_bench.py [сколько снимков каждого вида, по умолчанию 20] [seed]

Коды выдуманные (GTIN 04600000000008 и подобные), снимки рисуются на лету: этикетка на пёстром фоне, наклон,
перспектива, размытие, бледная или расплывшаяся печать, шум, сжатие JPEG. Реальных кодов и фото здесь нет.
«Неверных» должно быть 0: лучше не прочитать код, чем прочитать другой."""
import io
import math
import random
import string
import sys
import time
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFilter

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
ALPHA = string.ascii_letters + string.digits + "!\"%&'*+,-./:;<=>?_"
# вид: (пикселей на клетку, размытие в клетках, контраст, расплывание печати, качество JPEG, шум, перспектива)
KINDS = {
    "хорошее": ((5, 8), (0, .15), (.8, 1), 0, (80, 95), 3, .03),
    "мелкое": ((1.9, 2.8), (0, .2), (.7, 1), 0, (75, 92), 4, .03),
    "слегка размытое": ((4, 8), (.3, .45), (.7, 1), 0, (75, 92), 3, .03),
    "размытое": ((4, 8), (.45, .6), (.7, 1), 0, (75, 92), 3, .03),
    "бледное": ((3, 6), (.1, .35), (.1, .25), 0, (75, 92), 4, .03),
    "расплывшаяся печать": ((4, 8), (.1, .35), (.7, 1), 1, (75, 92), 3, .03),
    "под углом": ((3.5, 6), (.1, .3), (.6, 1), 0, (75, 92), 4, .22),
    "сильно сжатое": ((2.8, 4.5), (.1, .3), (.6, 1), 0, (18, 35), 4, .05),
}


def fake_code(rnd: random.Random) -> str:
    def s(n):
        return "".join(rnd.choice(ALPHA) for _ in range(n))
    body = "0460000000" + f"{rnd.randrange(1000):03d}"
    check = -sum(int(d) * (3 if i % 2 == 0 else 1) for i, d in enumerate(reversed(body))) % 10
    head = f"01{body}{check}21"
    return head + rnd.choice((s(13) + "\x1d91" + s(4) + "\x1d92" + s(43) + "=", s(13) + "\x1d93" + s(4),
                              s(20) + "\x1d91" + s(4) + "\x1d92" + s(43) + "="))


def symbol(code: str) -> Image.Image:
    """DataMatrix, 1 пиксель на клетку, без полей."""
    import zxingcpp
    hri = code.replace("\x1d", "")
    parts = code.split("\x1d")
    hri = f"(01){parts[0][2:16]}(21){parts[0][18:]}" + "".join(f"({p[:2]}){p[2:]}" for p in parts[1:])
    bc = zxingcpp.create_barcode(hri, zxingcpp.BarcodeFormat.DataMatrix, gs1=True, force_square=True)
    img = bc.to_image(scale=1)
    h, w = img.shape[:2]
    im = Image.frombytes("L", (w, h), bytes(memoryview(img)))
    return im.crop(ImageChops.invert(im).getbbox())


def _coeffs(dst, src):
    """Коэффициенты Image.transform(PERSPECTIVE): точки dst снимка ← точки src этикетки (решение 8×8)."""
    m = []
    for (x, y), (u, v) in zip(dst, src):
        m.append([x, y, 1, 0, 0, 0, -u * x, -u * y, u])
        m.append([0, 0, 0, x, y, 1, -v * x, -v * y, v])
    for i in range(8):
        p = max(range(i, 8), key=lambda r: abs(m[r][i]))
        m[i], m[p] = m[p], m[i]
        m[i] = [a / m[i][i] for a in m[i]]
        for r in range(8):
            if r != i:
                m[r] = [a - m[r][i] * b for a, b in zip(m[r], m[i])]
    return [r[8] for r in m]


def shot(code: str, kind: str, rnd: random.Random) -> bytes:
    px, blur, contrast, bleed, quality, noise, persp = KINDS[kind]
    px, q = rnd.uniform(*px), rnd.randint(*quality)
    sym = symbol(code)
    k = 12
    big = sym.resize((sym.width * k, sym.height * k), Image.NEAREST)
    if bleed:
        big = big.filter(ImageFilter.MinFilter(2 * rnd.randint(1, 2) + 1))
    pad = 5 * k
    label = Image.new("L", (big.width + 2 * pad, big.height + 4 * pad), 255)
    label.paste(big, (pad, 2 * pad))
    d = ImageDraw.Draw(label)
    d.text((pad, big.height + int(2.6 * pad)), code[2:16], fill=0, font_size=int(pad * .9))
    c = rnd.uniform(*contrast)
    white = rnd.randint(190, 245)
    dark = white * (1 - c)
    label = label.point(lambda v: int(dark + (white - dark) * v / 255))
    W, H = 960, 1280
    photo = Image.effect_noise((W // 8, H // 8), 60).resize((W, H), Image.BICUBIC).point(lambda v: v // 2 + 20)
    d = ImageDraw.Draw(photo)
    for _ in range(12):
        x, y = rnd.randrange(W), rnd.randrange(H)
        d.line((x, y, x + rnd.randint(-400, 400), y + rnd.randint(-400, 400)), fill=rnd.randrange(255), width=rnd.randint(2, 25))
    s = px / k
    w, h = label.width * s, label.height * s
    a = math.radians(rnd.uniform(-20, 20) + rnd.choice((0, 0, 0, 90, 180)))
    r = math.hypot(w, h) / 2 + 5
    cx, cy = rnd.uniform(min(r, W / 2), max(W - r, W / 2)), rnd.uniform(min(r, H / 2), max(H - r, H / 2))
    dst = []
    for sx, sy in ((-1, -1), (1, -1), (1, 1), (-1, 1)):
        x, y = sx * w / 2 * (1 + rnd.uniform(-persp, persp)), sy * h / 2 * (1 + rnd.uniform(-persp, persp))
        dst.append((cx + x * math.cos(a) - y * math.sin(a), cy + x * math.sin(a) + y * math.cos(a)))
    ss = 3                                             # сглаживание: рисуем втрое крупнее и уменьшаем
    co = _coeffs([(x * ss, y * ss) for x, y in dst], [(0, 0), (label.width, 0), (label.width, label.height), (0, label.height)])
    size = (W * ss, H * ss)
    mask = Image.new("L", label.size, 255).transform(size, Image.PERSPECTIVE, co, Image.BILINEAR).reduce(ss)
    photo.paste(label.transform(size, Image.PERSPECTIVE, co, Image.BILINEAR).reduce(ss), (0, 0), mask)
    photo = photo.filter(ImageFilter.GaussianBlur(px * rnd.uniform(*blur)))
    photo = ImageChops.add(photo, Image.effect_noise((W, H), noise * 2), 1, -128)
    buf = io.BytesIO()
    photo.save(buf, "JPEG", quality=q)
    return buf.getvalue()


def main(n: int = 20, seed: int = 1) -> None:
    import zxingcpp

    from markcode.image import read_photo
    sys.stdout.reconfigure(encoding="utf-8")
    print(f"{'вид':22}{'снимков':>8}{'zxing':>7}{'быстро':>8}{'глубоко':>9}{'неверных':>10}{'быстро, с':>11}{'глубоко, с':>12}")
    total = [0] * 5
    for kind in KINDS:
        rnd, row, quick_t, deep_t = random.Random(f"{seed}{kind}"), [n, 0, 0, 0, 0], [], []
        for _ in range(n):
            code = fake_code(rnd)
            data = shot(code, kind, rnd)
            plain = zxingcpp.read_barcodes(Image.open(io.BytesIO(data)).convert("L"), formats=zxingcpp.BarcodeFormat.DataMatrix)
            row[1] += [r.bytes.decode("latin-1") for r in plain] == [code]
            t = time.perf_counter()
            got = read_photo(data)
            quick_t.append(time.perf_counter() - t)
            row[2] += got.codes == [code]
            if not got.codes:
                t = time.perf_counter()
                got = read_photo(data, deep=True)
                deep_t.append(time.perf_counter() - t)
            row[3] += got.codes == [code]
            row[4] += bool(got.codes) and got.codes != [code]
        total = [a + b for a, b in zip(total, row)]
        print(f"{kind:22}{row[0]:>8}{row[1]:>7}{row[2]:>8}{row[3]:>9}{row[4]:>10}{sum(quick_t) / n:>11.2f}"
              f"{sum(deep_t) / max(len(deep_t), 1):>12.1f}", flush=True)
    print(f"{'всего':22}{total[0]:>8}{total[1]:>7}{total[2]:>8}{total[3]:>9}{total[4]:>10}")


if __name__ == "__main__":
    main(*(int(a) for a in sys.argv[1:3]))
