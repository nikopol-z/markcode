"""DataMatrix ECC 200 по сетке клеток: для снимков, на которых zxing не находит код (размытие, порванный угол, грязь).

1. locate — где на снимке код: участок, где перепады яркости густые по обеим осям (у текста и штрихкода — нет).
2. fit — углы сетки: подбираются так, чтобы опорные линии символа (сплошная «L» и пунктир) совпали со снимком;
   unbend — то же для изогнутых строк.
3. sample — клетка тёмная или светлая: линейная модель по клетке и соседям, подогнанная на опорных линиях этого же кода.
4. correct — Рид–Соломон (GF(256), полином 301) со стираниями для самых неуверенных клеток. Принимается только
   решение с запасом: случайный набор клеток его не даёт.
Кодовые слова в текст переводит zxing: ему отдаётся чистый перерисованный символ. Нужен numpy."""
from __future__ import annotations

import time
from functools import lru_cache

import numpy as np
from PIL import Image, ImageFilter

# сторона символа: (слов данных, слов коррекции, блоков); меньшие размеры полный код маркировки не вмещают
SIZES = {20: (22, 18, 1), 22: (30, 20, 1), 24: (36, 24, 1), 26: (44, 28, 1), 32: (62, 36, 1), 36: (86, 42, 1),
         40: (114, 48, 1), 44: (144, 56, 1), 48: (174, 68, 1), 52: (204, 84, 2)}
MIN_MARGIN = 9      # (слов коррекции − стираний) / 2 не меньше этого: случайный набор слов «сойдётся» ≈ 1 раз на 9!
EXP, LOG = [1] * 512, [0] * 256
_x = 1
for _i in range(255):
    EXP[_i], LOG[_x] = _x, _i
    _x <<= 1
    if _x & 256:
        _x ^= 301
for _i in range(255, 512):
    EXP[_i] = EXP[_i - 255]


def _mul(a, b):
    return EXP[LOG[a] + LOG[b]] if a and b else 0


def _pmul(p, q):
    out = [0] * (len(p) + len(q) - 1)
    for i, a in enumerate(p):
        for j, b in enumerate(q):
            out[i + j] ^= _mul(a, b)
    return out


def _eval(p, x):
    y = 0
    for a in reversed(p):
        y = _mul(y, x) ^ a
    return y


def rs_correct(words, erased, ne):
    """(исправленные слова, ошибок вне стираний) или None. words — данные и коррекция подряд, erased — позиции."""
    n = len(words)
    synd = [_eval(words[::-1], EXP[i]) for i in range(1, ne + 1)]
    if not any(synd):
        return list(words), 0
    lam = [1]
    for p in erased:
        lam = _pmul(lam, [1, EXP[(n - 1 - p) % 255]])
    prev, size, k = lam[:], len(erased), len(erased)
    for r in range(k + 1, ne + 1):
        d = 0
        for i, a in enumerate(lam[:r]):
            d ^= _mul(a, synd[r - 1 - i])
        prev = [0] + prev
        if d:
            m = max(len(lam), len(prev))
            new = [(lam[i] if i < len(lam) else 0) ^ _mul(d, prev[i] if i < len(prev) else 0) for i in range(m)]
            if 2 * size <= r - 1 + k:
                size, prev = r + k - size, [_mul(EXP[255 - LOG[d]], a) for a in lam]
            lam = new
    while lam and not lam[-1]:
        lam.pop()
    if len(lam) - 1 != size or 2 * (size - k) + k > ne:
        return None
    roots = [p for p in range(n) if not _eval(lam, EXP[(255 - (n - 1 - p)) % 255])]
    if len(roots) != size:
        return None
    omega, der, out = _pmul(synd, lam)[:ne], [a if i % 2 == 0 else 0 for i, a in enumerate(lam[1:])], list(words)
    for p in roots:
        xi = EXP[(255 - (n - 1 - p)) % 255]
        d = _eval(der, xi)
        if not d:
            return None
        out[p] ^= _mul(_eval(omega, xi), EXP[255 - LOG[d]])
    if any(_eval(out[::-1], EXP[i]) for i in range(1, ne + 1)):
        return None
    return out, size - k


def _placement(n):
    """Раскладка ECC 200 (ISO/IEC 16022, приложение F) для квадратной области n × n: (строка, столбец) → (слово, бит)."""
    pos = {}

    def put(r, c, w, b):
        if r < 0:
            r, c = r + n, c + 4 - (n + 4) % 8
        if c < 0:
            r, c = r + 4 - (n + 4) % 8, c + n
        pos[r, c] = (w, b)

    e = n - 1
    corners = (((e, 0), (e, 1), (e, 2), (0, e - 1), (0, e), (1, e), (2, e), (3, e)),
               ((e - 2, 0), (e - 1, 0), (e, 0), (0, e - 3), (0, e - 2), (0, e - 1), (0, e), (1, e)),
               ((e - 2, 0), (e - 1, 0), (e, 0), (0, e - 1), (0, e), (1, e), (2, e), (3, e)),
               ((e, 0), (e, e), (0, e - 2), (0, e - 1), (0, e), (1, e - 2), (1, e - 1), (1, e)))
    utah = ((-2, -2), (-2, -1), (-1, -2), (-1, -1), (-1, 0), (0, -2), (0, -1), (0, 0))
    w, r, c = 0, 4, 0
    while r < n or c < n:
        for k, on in enumerate((r == n and c == 0, r == n - 2 and c == 0 and n % 4, r == n - 2 and c == 0 and n % 8 == 4,
                                r == n + 4 and c == 2 and n % 8 == 0)):
            if on:
                for b, rc in enumerate(corners[k]):
                    put(*rc, w, b)
                w += 1
        for step in (-2, 2):
            while True:
                if 0 <= r < n and 0 <= c < n and (r, c) not in pos:
                    for b, (dr, dc) in enumerate(utah):
                        put(r + dr, c + dc, w, b)
                    w += 1
                r, c = r + step, c - step
                if not (0 <= r < n and 0 <= c < n) and (r < 0 or c >= n if step < 0 else r >= n or c < 0):
                    break
            r, c = (r + 1, c + 3) if step < 0 else (r + 3, c + 1)
    return pos, w


@lru_cache(None)
def layout(n):
    """(эталон опорных линий: 1 / 0 / −1 «данные», индексы клеток [слово, бит])."""
    regions = 2 if n >= 32 else 1
    m = n // regions
    ref = -np.ones((n, n), int)
    for a in range(regions):
        for b in range(regions):
            r, c, k = a * m, b * m, np.arange(m)
            ref[r, c + k] = 1 - k % 2
            ref[r + k, c + m - 1] = k % 2
            ref[r + k, c] = 1
            ref[r + m - 1, c + k] = 1
    pos, words = _placement(n - 2 * regions)
    data, ecc, _ = SIZES[n]
    cells = np.zeros((data + ecc, 8, 2), int)
    for (r, c), (w, b) in pos.items():
        if w < data + ecc:
            cells[w, b] = r + 1 + 2 * (r // (m - 2)), c + 1 + 2 * (c // (m - 2))
    return ref, cells


# ---------- углы сетки ----------
def _homography(quads):
    """[k, 4, 2] углов (лево-верх, право-верх, лево-низ, право-низ) → [k, 3, 3]: единичный квадрат → снимок."""
    a, b, c, d = (quads[:, i] for i in range(4))
    e, f, g = b - d, c - d, a - b - c + d
    det = e[:, 0] * f[:, 1] - f[:, 0] * e[:, 1]
    det = np.where(np.abs(det) < 1e-9, 1e-9, det)
    p = (g[:, 0] * f[:, 1] - f[:, 0] * g[:, 1]) / det
    q = (e[:, 0] * g[:, 1] - g[:, 0] * e[:, 1]) / det
    h = np.zeros((len(quads), 3, 3))
    h[:, :2, 0] = b - a + p[:, None] * b
    h[:, :2, 1] = c - a + q[:, None] * c
    h[:, :2, 2] = a
    h[:, 2] = np.stack([p, q, np.ones_like(p)], 1)
    return h


def _sample(img, quads, uv):
    """Яркость (билинейно) в точках uv [2, m] единичного квадрата для каждого набора углов → [k, m]."""
    return _pick(img, _homography(quads) @ np.vstack([uv, np.ones(uv.shape[1])]))


def _pick(img, q):
    """Яркость (билинейно) в однородных точках q [k, 3, m] → [k, m]."""
    x = np.clip(q[:, 0] / q[:, 2] - .5, 0, img.shape[1] - 1.001)
    y = np.clip(q[:, 1] / q[:, 2] - .5, 0, img.shape[0] - 1.001)
    x0, y0 = x.astype(np.int32), y.astype(np.int32)
    fx, fy = x - x0, y - y0
    i, w, flat = y0 * img.shape[1] + x0, img.shape[1], img.ravel()
    return (flat[i] * (1 - fx) + flat[i + 1] * fx) * (1 - fy) + (flat[i + w] * (1 - fx) + flat[i + w + 1] * fx) * fy


@lru_cache(None)
def _ref_points(n):
    ref, _ = layout(n)
    r, c = np.nonzero(ref >= 0)
    s = np.where(ref[r, c] == 1, -1., 1.)
    s -= s.mean()
    return np.stack([(c + .5) / n, (r + .5) / n]), s / np.linalg.norm(s)


def _scores(img, quads, n):
    uv, s = _ref_points(n)
    v = _sample(img, quads, uv)
    v = v - v.mean(1, keepdims=True)
    return v @ s / (np.linalg.norm(v, axis=1) + 1e-9)


def fit(img, quad, n, rng, steps, count=120):
    """Подбор углов: случайные сдвиги, лучший остаётся; steps — размахи сдвига в клетках. (углы, совпадение −1…1)."""
    best = np.asarray(quad, float)
    cell = np.linalg.norm(best[1] - best[2]) / n / 1.414
    score = _scores(img, best[None], n)[0]
    for sd in steps:
        d = rng.normal(0, sd * cell, (count, 4, 2)) * (rng.random((count, 4, 1)) < .6)
        d[: count // 4] = rng.normal(0, sd * cell, (count // 4, 1, 2))     # сдвиг целиком
        cand = best + d
        s = _scores(img, cand, n)
        k = int(s.argmax())
        if s[k] > score:
            best, score = cand[k], s[k]
    return best, float(score)


# ---------- изгиб: этикетка легла на неровное или принтер протянул ленту рывком, строки кода не прямые ----------
BENDABLE = 32        # у меньших символов нет опорных линий внутри: по одним краям изгиб не определить


def _bend_basis(uv):
    """Плавные сдвиги точек единичного квадрата, нулевые в его углах: углы подбирает fit → [7, m]."""
    u, v = uv
    a, b = 4 * u * (1 - u), 4 * v * (1 - v)
    return np.stack([a, b, a * (2 * v - 1), b * (2 * u - 1), a * (2 * u - 1), b * (2 * v - 1), a * b])


def _bent(img, quads, bends, uv):
    """То же, что _sample, но сетка каждого набора углов ещё и изогнута; bends — [k, 2, 7], в долях стороны."""
    p = uv + bends @ _bend_basis(np.clip(uv, 0, 1))
    return _pick(img, _homography(quads) @ np.concatenate([p, np.ones((len(p), 1, p.shape[2]))], 1))


def unbend(img, quad, n, rng, end=float("inf"), scale=8, margin=3):
    """Подобрать изгиб по опорным линиям и распрямить символ: (ровный снимок, углы на нём, совпадение линий)."""
    uv, target = _ref_points(n)
    best, bend = np.asarray(quad, float), np.zeros((2, 7))
    cell = np.linalg.norm(best[1] - best[2]) / n / 1.414
    score = float((_unit(_bent(img, best[None], bend[None], uv)) @ target)[0])
    for sd in (.6, .5, .4, .4, .3, .3, .2, .2, .15, .15, .1, .1, .07, .05):
        if time.monotonic() > end:
            break
        quads = best + rng.normal(0, .6 * sd * cell, (200, 4, 2)) * (rng.random((200, 4, 1)) < .4)
        bends = bend + rng.normal(0, sd / n, (200, 2, 7)) * (rng.random((200, 2, 7)) < .35)
        s = _unit(_bent(img, quads, bends, uv)) @ target
        k = int(s.argmax())
        if s[k] > score:
            best, bend, score = quads[k], bends[k], float(s[k])
    e = ((np.arange((n + 2 * margin) * scale) + .5) / scale - margin) / n
    j, i = np.meshgrid(e, e)
    flat = _bent(img, best[None], bend[None], np.stack([j.ravel(), i.ravel()]))[0].reshape(j.shape)
    lo, hi = margin * scale, (margin + n) * scale
    return flat, np.array([(lo, lo), (hi, lo), (lo, hi), (hi, hi)], float), score


# ---------- поиск кода на снимке ----------
def _box(a, r):
    """Среднее по окну (2r+1)² через накопленные суммы."""
    p = np.pad(a, r + 1, mode="edge").cumsum(0).cumsum(1)
    k = 2 * r + 1
    return (p[k:, k:] - p[:-k, k:] - p[k:, :-k] + p[:-k, :-k])[: a.shape[0], : a.shape[1]] / k / k


def _components(mask):
    """Связные области булевой карты (4 соседа): списки клеток [m, 2], крупные первыми."""
    seen, out = ~mask, []
    for r0, c0 in zip(*np.nonzero(mask)):
        if seen[r0, c0]:
            continue
        seen[r0, c0], stack, cells = True, [(r0, c0)], []
        while stack:
            r, c = stack.pop()
            cells.append((r, c))
            for a, b in ((r + 1, c), (r - 1, c), (r, c + 1), (r, c - 1)):
                if 0 <= a < mask.shape[0] and 0 <= b < mask.shape[1] and not seen[a, b]:
                    seen[a, b] = True
                    stack.append((a, b))
        out.append(np.array(cells))
    return sorted(out, key=len, reverse=True)


def _blob(mask):
    """Связная область, ближайшая к центру карты: (все клетки, только край) как [m, 2] (строка, столбец)."""
    cells = np.argwhere(mask)
    if not len(cells):
        return cells, cells
    r, c = cells[np.abs(cells - np.array(mask.shape) / 2).sum(1).argmin()]
    room = np.pad(mask, 1)
    grown = np.zeros_like(room)
    grown[r + 1, c + 1] = True
    size = 0
    while True:
        for _ in range(12):
            grown[1:] |= grown[:-1]
            grown[:-1] |= grown[1:]
            grown[:, 1:] |= grown[:, :-1]
            grown[:, :-1] |= grown[:, 1:]
            grown &= room
        n = int(grown.sum())
        if n == size:
            break
        size = n
    core = grown[1:-1, 1:-1]
    inner = grown[:-2, 1:-1] & grown[2:, 1:-1] & grown[1:-1, :-2] & grown[1:-1, 2:]
    return np.argwhere(core), np.argwhere(core & ~inner)


def _quads(points):
    """Углы четырёхугольника по точкам [m, 2] (x, y): наименьший прямоугольник и крайние точки по его диагоналям."""
    best = None
    for deg in range(0, 90, 2):
        t = np.radians(deg)
        rot = np.array([[np.cos(t), np.sin(t)], [-np.sin(t), np.cos(t)]])
        p = points @ rot.T
        lo, hi = np.percentile(p, .3, axis=0), np.percentile(p, 99.7, axis=0)
        area = np.prod(hi - lo)
        if best is None or area < best[0]:
            best = area, rot, lo, hi, p
    _, rot, lo, hi, p = best
    rect = np.array([(lo[0], lo[1]), (hi[0], lo[1]), (lo[0], hi[1]), (hi[0], hi[1])]) @ rot
    ext = np.array([points[np.argmax(p @ np.array(s))] for s in ((-1, -1), (1, -1), (-1, 1), (1, 1))], float)
    w, h = hi - lo
    return [rect, ext], min(w, h) / max(w, h, 1e-9), min(w, h)


def locate(gray, limit=5):
    """Кандидаты: [(варианты углов, сторона)], самые похожие на код первыми."""
    a = np.asarray(gray, float)
    k = max(1, round(max(a.shape) / 640))
    small = np.asarray(gray.reduce(k), float) if k > 1 else a
    gx, gy = np.zeros_like(small), np.zeros_like(small)
    gx[:, 1:] = np.abs(np.diff(small, axis=1))
    gy[1:] = np.abs(np.diff(small, axis=0))
    out, tried = [], set()
    for r in (6, 11):
        e = np.minimum(_box(gx, r), _box(gy, r))
        top = np.percentile(e, 99.5) + 1e-9
        for part in (.35, .55, .75):
            mask = (e > part * top)[::4, ::4]
            for comp in _components(mask)[:4]:
                if len(comp) < 20:
                    break
                y0, x0 = np.maximum((comp.min(0) * 4 - r) * k, 0)
                y1, x1 = (comp.max(0) * 4 + r + 4) * k
                crop = a[y0:y1, x0:x1]
                spot = tuple(round(z / 8 / k) for z in (y0, x0, y1, x1))      # тот же участок при другом пороге
                if min(crop.shape) < 30 or spot in tried:
                    continue
                tried.add(spot)
                lo, hi = np.percentile(crop, (5, 95))
                # тёмное, замкнутое на ширину пары клеток: символ сливается в сплошной квадрат, текст отстаёт
                side = min(crop.shape)
                s2 = max(1, round(side / 110))
                dark = Image.fromarray(((crop < (lo + hi) / 2) * 255).astype(np.uint8)).reduce(s2)
                for size in (3, 5, 9):
                    closed = np.asarray(dark.filter(ImageFilter.MaxFilter(size)).filter(ImageFilter.MinFilter(size))) > 127
                    blob, rim = _blob(closed)
                    if len(blob) < 150:
                        continue
                    q, ratio, w = _quads(rim[:, ::-1] + .5)
                    if ratio < .6:
                        continue
                    fill = len(blob) / (w * w / ratio)
                    if fill < .6 or w * s2 > .97 * max(a.shape):
                        continue
                    # густота перепадов внутри: у кода она выше, чем у фона с текстурой
                    cy, cx = ((q[0].mean(0) * s2 + (x0, y0)) / k).astype(int)[::-1]
                    h = max(1, int(w * s2 / k / 4))
                    dense = e[max(cy - h, 0):cy + h, max(cx - h, 0):cx + h].mean() / top
                    out.append((ratio * min(fill, 1) * dense * (w * s2) ** .25, [v * s2 + (x0, y0) for v in q], w * s2))
    out.sort(key=lambda t: -t[0])
    uniq = []
    for s, q, w in out:
        if all(np.abs(q[0].mean(0) - u[0][0].mean(0)).max() > .1 * w or abs(w - u[1]) > .08 * w for u in uniq):
            uniq.append((q, float(w)))
    return uniq[:limit]


# ---------- клетки → кодовые слова ----------
MODELS = ((3, True), (30, True), (3, False), (300, True), (30, False))     # (сила привязки к «клетка = своя яркость», диагональные соседи)


def solve(img, quad, n):
    """Исправленные кодовые слова или None. Пробуется несколько линейных моделей клетки: принимается первое решение
    с запасом MIN_MARGIN."""
    ref, cells = layout(n)
    j, i = np.meshgrid((np.arange(n) + .5) / n, (np.arange(n) + .5) / n)
    v = _sample(img, quad[None], np.stack([j.ravel(), i.ravel()]))[0].reshape(n, n)
    v = np.pad((v - v.mean()) / (v.std() + 1e-9), 1, mode="edge")
    known = ref >= 0
    y = np.where(ref[known] == 1, 1., -1.)
    data, ecc, blocks = SIZES[n]
    ne = ecc // blocks
    for lam, diagonal in MODELS:
        near = [(a, b) for a in (-1, 0, 1) for b in (-1, 0, 1) if diagonal or not a * b]
        x = np.stack([v[1 + a:1 + a + n, 1 + b:1 + b + n] for a, b in near] + [(i - .5) * .7, (j - .5) * .7, np.ones((n, n))], -1)
        prior = np.zeros(x.shape[-1])
        prior[near.index((0, 0))] = -1
        a = x[known]
        w = np.linalg.solve(a.T @ a + lam * np.eye(len(prior)), a.T @ y + lam * prior)
        soft = (x @ w)[cells[..., 0], cells[..., 1]]
        words, doubt = ((soft > 0) << np.arange(7, -1, -1)).sum(1), np.abs(soft).min(1)
        out = np.zeros(data + ecc, int)
        for b in range(blocks):
            idx = np.arange(b, data + ecc, blocks)
            order, got = np.argsort(doubt[idx]), None
            for k in range(0, ne - 2 * MIN_MARGIN + 1, 4):
                got = rs_correct([int(z) for z in words[idx]], [int(z) for z in order[:k]], ne)
                if got:
                    break
            if not got:
                break
            out[idx] = got[0]
        else:
            return out
    return None


def draw(words, n, scale=6):
    ref, cells = layout(n)
    g = ref == 1
    g[cells[..., 0], cells[..., 1]] = (np.asarray(words)[:, None] >> np.arange(7, -1, -1)) & 1
    return Image.fromarray(np.where(np.kron(np.pad(g, 3), np.ones((scale, scale), bool)), 0, 255).astype(np.uint8))


TURNS = ((0, 1, 2, 3), (2, 0, 3, 1), (3, 2, 1, 0), (1, 3, 0, 2))       # какой угол снимка — левый верхний у символа


def _picked(gray, end, rng):
    """По каждому найденному участку: (обрезанный снимок, [(совпадение линий, размер, углы)] — лучшие первыми).
    Чем меньше символ, тем легче ему случайно «подойти», поэтому берутся не все подряд, а лучшие двое каждого размера
    после уточнения на сглаженном снимке: верный размер отрывается от остальных. Время вышло — перебор прекращается."""
    for quads, side in locate(gray):
        lo = np.maximum(quads[0].min(0) - side * .2, 0).astype(int)
        hi = (quads[0].max(0) + side * .2).astype(int)
        crop = gray.crop((int(lo[0]), int(lo[1]), min(int(hi[0]), gray.width), min(int(hi[1]), gray.height)))
        picked = []
        for n in SIZES:
            if side / n < 1.6:
                continue
            if time.monotonic() > end:
                return
            soft = np.asarray(crop.filter(ImageFilter.GaussianBlur(float(side / n * .35))), float)
            starts = [fit(soft, (q - lo)[list(t)], n, rng, (.8, .8, .5, .3), 60) for q in quads for t in TURNS]
            starts.sort(key=lambda z: -z[1])
            soft = np.asarray(crop.filter(ImageFilter.GaussianBlur(float(side / n * .2))), float)
            for c, _ in starts[:2]:
                c, s = fit(soft, c, n, rng, (.8, .8, .8, .6, .6, .5, .5, .4, .4, .3, .3, .2), 200)
                picked.append((s, n, c))
        picked.sort(key=lambda z: -z[0])
        yield np.asarray(crop, float), picked


def read(gray, budget=45.0, debug=None, check=None):
    """Чистое изображение найденного символа (для zxing) или None. Сначала быстрое решение по каждому участку, затем
    уточнение сетки по самому коду. check(изображение, строго) → верить ли результату: строго — после уточнения сетки. budget — секунд на снимок;
    проверяется между шагами, шаг занимает до секунды."""
    return read_many([gray], "", budget, debug, check)[0]


# ---------- несколько снимков одного кода и подсказка GTIN ----------
FINE = (.6, .4, .4, .3, .3, .2, .2, .15, .1, .1, .07, .05, .05)
SAME = .75           # совпадение клеток двух снимков: один и тот же код даёт 0,8 и выше, коды одного товара — до 0,65


def _pad(position):
    """Заполнитель после слова 129 (случайная последовательность 253 состояний); position — номер слова с единицы."""
    v = 129 + (149 * position) % 253 + 1
    return v if v <= 254 else v - 254


def _start(gtin=""):
    """Известное начало кода {место слова: слово}: FNC1 01, а если есть GTIN — ещё GTIN и 21."""
    known = {0: 232, 1: 131}
    if gtin:
        known.update({2 + i: int(gtin[2 * i:2 * i + 2]) + 130 for i in range(7)})
        known[9] = 151
    return known


def _tail(soft, n, known):
    """known и самый правдоподобный заполнитель: слова после конца кода известны, если угадать, где он кончается."""
    data = SIZES[n][0]
    best = (0., known)
    for start in range(data - 3, 25, -1):
        pads = {start: 129, **{q: _pad(q + 1) for q in range(start + 1, data)}}
        w = np.array(list(pads.values()))
        sign = np.where((w[:, None] >> np.arange(7, -1, -1)) & 1, 1, -1)
        best = max(best, (float((np.tanh(1.5 * soft[list(pads)]) * sign).sum()), {**known, **pads}), key=lambda z: z[0])
    return best[1]


def _centers(n):
    j, i = np.meshgrid((np.arange(n) + .5) / n, (np.arange(n) + .5) / n)
    return np.stack([j.ravel(), i.ravel()])


def _unit(v):
    v = v - v.mean(-1, keepdims=True)
    return v / (np.linalg.norm(v, axis=-1, keepdims=True) + 1e-9)


def _align(img, quad, n, target, rng, steps=None):
    """Уточнить углы по другому снимку того же кода: сравниваются все клетки, а не только линии. (углы, совпадение)."""
    uv, best = _centers(n), quad
    cell = np.linalg.norm(quad[1] - quad[2]) / n / 1.414
    score = float((_unit(_sample(img, best[None], uv)) @ target)[0])
    for sd in steps or FINE:
        cand = best + rng.normal(0, sd * cell, (150, 4, 2)) * (rng.random((150, 4, 1)) < .6)
        s = _unit(_sample(img, cand, uv)) @ target
        k = int(s.argmax())
        if s[k] > score:
            best, score = cand[k], float(s[k])
    return best, score


def _features(img, quad, n, radius):
    """Признаки клетки: она сама, соседи и точки внутри неё → [n·n, …]."""
    e = (np.arange(-radius, n + radius) + .5) / n
    j, i = np.meshgrid(e, e)

    def at(dx, dy):
        return _sample(img, quad[None], np.stack([(j + dx / n).ravel(), (i + dy / n).ravel()]))[0].reshape(j.shape)
    v, r = at(0, 0), radius
    inner = v[r:-r, r:-r]
    m, s = inner.mean(), inner.std() + 1e-9
    f = [v[r + a:r + a + n, r + b:r + b + n] for a in range(-r, r + 1) for b in range(-r, r + 1)]
    f += [at(*d)[r:-r, r:-r] for d in ((.3, 0), (-.3, 0), (0, .3), (0, -.3))]
    return np.stack([((x - m) / s).ravel() for x in f] + [np.ones(n * n)], -1)


def _predict(sets, n, known, lam=3):
    """Мягкие решения по всем клеткам [n, n] (больше нуля — тёмная): у каждого снимка своя линейная модель, обученная
    на линиях и известных словах; ответы складываются. И карта известных клеток (−1 — неизвестна)."""
    ref, cells = layout(n)
    truth = ref.copy()
    for q, w in known.items():
        truth[cells[q, :, 0], cells[q, :, 1]] = (w >> np.arange(7, -1, -1)) & 1
    k = truth.ravel() >= 0
    y = np.where(truth.ravel()[k] == 1, 1., -1.)
    p = 0
    for x in sets:
        a = x[k]
        p = p + x @ np.linalg.solve(a.T @ a + lam * np.eye(a.shape[1]), a.T @ y)
    return p.reshape(n, n), truth


def _decode(soft, n, known):
    """Мягкие решения → слова или None. Известные слова подставляются и должны уцелеть после коррекции."""
    _, cells = layout(n)
    bits = soft[cells[..., 0], cells[..., 1]]
    words, doubt = ((bits > 0) << np.arange(7, -1, -1)).sum(1), np.abs(bits).min(1)
    for q, w in known.items():
        words[q], doubt[q] = w, np.inf
    data, ecc, blocks = SIZES[n]
    ne, out = ecc // blocks, np.zeros(data + ecc, int)
    for b in range(blocks):
        idx = np.arange(b, data + ecc, blocks)
        order = np.argsort(doubt[idx])
        for e in range(0, ne - 2 * MIN_MARGIN + 1, 4):
            got = rs_correct([int(z) for z in words[idx]], [int(z) for z in order[:e]], ne)
            if got:
                break
        else:
            return None
        out[idx] = got[0]
    return out if all(out[q] == w for q, w in known.items()) else None


def _sharpen(group, n, known, rng):
    """Уточнить углы по самому коду: по текущим решениям о клетках рисуется ожидаемая картинка (клетка и её соседи),
    и сетка каждого снимка подгоняется под неё. Линий по краям мало, а клеток — все. (группа, совпадение)."""
    p, truth = _predict([_features(img, c, n, 1) for img, c in group], n, known)
    t = np.pad(np.where(truth >= 0, np.where(truth == 1, 1., -1.), np.sign(p)), 1)
    m = np.stack([t[1 + a:1 + a + n, 1 + b:1 + b + n].ravel() for a in (-1, 0, 1) for b in (-1, 0, 1)] + [np.ones(n * n)], -1)
    uv, out, total = _centers(n), [], 0
    for img, c in group:
        v = _sample(img, c[None], uv)[0]
        target = _unit(m @ np.linalg.solve(m.T @ m + np.eye(m.shape[1]), m.T @ v))
        c, s = _align(img, c, n, target, rng, (.3, .2, .15, .1, .07, .05))
        out.append((img, c))
        total += s
    return out, total / len(group)


def _rounds(group, n, known, rng, end, check, rounds):
    """Уточнение и попытка прочитать, по кругу. → (слова или None, группа, совпадение)."""
    _, cells = layout(n)
    fit_score = 0.
    for _ in range(rounds):
        if time.monotonic() > end:
            break
        group, fit_score = _sharpen(group, n, known, rng)
        for radius, lam in ((1, 3), (2, 3), (1, 20)):
            if time.monotonic() > end:
                break
            sets = [_features(img, c, n, radius) for img, c in group]
            p, _ = _predict(sets, n, known, lam)
            more = _tail(p[cells[..., 0], cells[..., 1]], n, known)
            for soft, words in ((p, known), (_predict(sets, n, more, lam)[0], more)):
                got = _decode(soft, n, words)
                if got is not None and (check is None or check(draw(got, n), True)):
                    return got, group, fit_score
    return None, group, fit_score


def read_many(grays, gtin="", budget=90.0, debug=None, check=None):
    """Один или несколько снимков одного кода, можно с GTIN с этикетки → (чистое изображение символа или None, сколько
    снимков совпало). Снимки другого кода отбрасываются: их клетки не совпадают."""
    start, rng, known = time.monotonic(), np.random.default_rng(7), _start(gtin)
    end = start + budget
    shots, tries = [], []
    for i, gray in enumerate(grays):
        found, clear = [], []                             # [(совпадение линий, размер, снимок, углы)]; явные коды — в clear
        for img, picked in _picked(gray, start + budget * .6 * (i + 1) / len(grays), rng):
            for s, n, c in picked[:3]:
                if time.monotonic() > end:
                    return None, 0
                c, s = fit(img, c, n, rng, FINE, 150)
                words = solve(img, c, n) if s >= .5 else None
                if words is not None and (check is None or check(draw(words, n), False)):
                    return draw(words, n), 1
                if n >= BENDABLE and s >= .7:             # линии сошлись, а код нет: возможно, строки изогнуты
                    flat, q, bent = unbend(img, c, n, rng, end)
                    words = solve(flat, q, n) if bent > s + .02 else None
                    if words is not None and (check is None or check(draw(words, n), True)):
                        return draw(words, n), 1
            best = {}
            for s, n, c in picked:
                best.setdefault(n, []).append((s, n, img, c))
            # лучший каждого размера на этом участке — кандидат на уточнение; размеры пробуются по совпадению линий
            for z in best.values():
                found += z
            here = sorted((z[0] for z in best.values()), key=lambda z: -z[0])
            if here:
                s, n, _, c = here[0]
                if s > .6 and (len(here) == 1 or s - here[1][0] > .04):
                    clear.append((s, n, img, c))
        # уточнение — после быстрой попытки на всех участках: код часто не первый из них (наклейка, рамка, текст рядом)
        latest = start + budget * .85 * (i + 1) / len(grays)
        turn = end if len(grays) == 1 else latest         # несколько снимков: оставить время остальным и их сложению
        for s, n, img, c in sorted(clear, key=lambda z: -z[0]):
            if time.monotonic() > latest:
                break
            c, s = fit(img, c, n, rng, FINE, 150)
            if n >= BENDABLE:
                flat, q, bent = unbend(img, c, n, rng, turn)
                if bent > s + .04:
                    img, c = flat, q
            words, _, f = _rounds([(img, c)], n, known, rng, turn, check, 6)
            if debug is not None:
                debug.append((n, round(s, 3), round(f, 3)))
            if words is not None:
                return draw(words, n), 1
        shots.append(found)
    for n in SIZES if len(shots) > 1 else ():             # пары снимков, на которых клетки совпадают
        if time.monotonic() > end:
            break
        uv, best = _centers(n), None
        cells = [[(_unit(_sample(img, c[None], uv))[0], img, c) for _, m, img, c in f if m == n] for f in shots]
        for a in range(len(cells)):
            for b in range(a + 1, len(cells)):
                for va, ia, ca in cells[a]:
                    for vb, _, _ in cells[b]:
                        s = float(va @ vb)
                        if best is None or s > best[0]:
                            best = (s, a, ia, ca)
        if best and best[0] > SAME - .35:
            _, a, img, c = best
            c, _ = fit(img, c, n, rng, FINE, 150)
            target, group, total = _unit(_sample(img, c[None], uv))[0], [(img, c)], 0
            for b in range(len(cells)):
                near = max(cells[b], key=lambda z: float(z[0] @ target), default=None) if b != a else None
                if near and time.monotonic() < end:
                    q, s = _align(near[1], near[2], n, target, rng)
                    if s >= SAME:
                        group.append((near[1], q))
                        total += s
            if len(group) > 1:
                tries.append((1 + total, n, group))
    pairs = sorted(tries, key=lambda z: -z[0])
    for _, n, group in pairs:
        words, _, f = _rounds(group, n, known, rng, end, check, 8)
        if debug is not None:
            debug.append((n, len(group), round(f, 3)))
        if words is not None:
            return draw(words, n), len(group)
    # снимки по одному: по два круга на кандидата, затем больше кругов тем, у кого картинка сошлась лучше
    rest, ranked = [], []
    for found in shots:
        seen = set()
        for s, n, img, c in sorted(found, key=lambda z: -z[0]):
            if (n, id(img)) not in seen:
                seen.add((n, id(img)))
                rest.append((s, n, img, c))
    for s, n, img, c in sorted(rest, key=lambda z: -z[0]):
        if time.monotonic() > start + budget * .85:
            break
        c, s = fit(img, c, n, rng, FINE, 150)
        words, group, f = _rounds([(img, c)], n, known, rng, end, check, 2)
        if words is not None:
            return draw(words, n), 1
        ranked.append((f, n, group))
    for f, n, group in sorted(ranked, key=lambda z: -z[0])[:3]:
        words, _, f = _rounds(group, n, known, rng, end, check, 8)
        if debug is not None:
            debug.append((n, round(f, 3)))
        if words is not None:
            return draw(words, n), 1
    return None, max((len(g) for _, _, g in pairs), default=1 if rest else 0)
