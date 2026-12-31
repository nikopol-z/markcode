"""Картинки: чтение GS1 DataMatrix с фото и из PDF, построение DataMatrix полного кода.

Нужны дополнительные библиотеки: pip install "markcode[image]" (zxing-cpp, pillow, pypdfium2),
для восстановления с плохих фото (read_photo(deep=True), read_photos) — "markcode[photo]" (то же и numpy).
Без них импорт модуля работает, а функции бросают CodeError с понятным текстом.
"""
import io
import re
from dataclasses import dataclass, field

from .batch import to_hri
from .core import CodeError, gs1_check_ok, parse

WORK_PIXELS = 3_000_000   # снимок крупнее уменьшается перед повторными попытками: иначе они занимают секунды
DEEP_BUDGET = 45.0        # секунд на разбор по сетке


def _libs():
    try:
        import zxingcpp
        from PIL import Image
    except ImportError as e:
        raise CodeError("Не установлены библиотеки чтения кодов: pip install \"markcode[image]\"") from e
    return zxingcpp, Image


def _scan(zxingcpp, img, binarizer=None) -> list[str]:
    res = zxingcpp.read_barcodes(img, formats=zxingcpp.BarcodeFormat.DataMatrix,
                                 binarizer=binarizer or zxingcpp.Binarizer.LocalAverage)
    return [r.bytes.decode("latin-1") if r.bytes else r.text for r in res if r.valid or r.bytes]


def _shrink(gray):
    from PIL import Image
    k = (WORK_PIXELS / (gray.width * gray.height)) ** .5
    return gray if k >= 1 else gray.resize((max(1, round(gray.width * k)), max(1, round(gray.height * k))), Image.LANCZOS)


def _retry(zxingcpp, gray, scan):
    """Повторы для снимка, который не прочитался сразу: мелкий, бледный, слегка размытый, с расплывшейся печатью."""
    from PIL import Image, ImageFilter, ImageOps
    source, gray = gray, _shrink(gray)
    local, common, fixed = (zxingcpp.Binarizer.LocalAverage, zxingcpp.Binarizer.GlobalHistogram,
                            zxingcpp.Binarizer.FixedThreshold)
    big = gray.resize((gray.width * 2, gray.height * 2), Image.BICUBIC)
    for make, binarizer in ((lambda: gray, common), (lambda: ImageOps.autocontrast(gray, 1), fixed), (lambda: big, local),
                            (lambda: gray.resize((max(gray.width // 2, 1), max(gray.height // 2, 1))), local),
                            (lambda: gray.filter(ImageFilter.GaussianBlur(1)), local),
                            (lambda: big.filter(ImageFilter.UnsharpMask(6, 300, 0)), local),
                            (lambda: gray.filter(ImageFilter.UnsharpMask(6, 400, 0)), common),
                            (lambda: big.filter(ImageFilter.MaxFilter(5)), local)):
        found = scan(make(), binarizer)
        if found:
            return found
    if source is not gray and source.width * source.height <= 4 * WORK_PIXELS:    # мелкий код на большом снимке
        return scan(source.resize((source.width * 2, source.height * 2), Image.BICUBIC), local)
    return []


@dataclass
class Photo:
    """Итог read_photo. codes — полные коды DataMatrix (с GS); sscc — «00» + 18 цифр с линейного GS1-128;
    restored — код восстановлен по сетке клеток с исправлением ошибок: показать пользователю, чтобы сверил;
    suspect — ничего не прочитано, но участок, похожий на DataMatrix, есть: имеет смысл deep=True;
    gs1 — код → был ли в символе ведущий FNC1 (для check_label; таких символов несколько — у всех ли). У восстановленного кода его нет: там начало угадано."""
    codes: list = field(default_factory=list)
    sscc: list = field(default_factory=list)
    restored: bool = False
    suspect: bool = False
    gs1: dict = field(default_factory=dict)


def _plausible(code: str) -> bool:
    """Восстановленному коду верим, только если в нём верный GTIN: (01) + 14 цифр или 14 цифр в начале (табак)."""
    def ok(gtin):
        return len(gtin) == 14 and gtin.isascii() and gtin.isdigit() and gs1_check_ok(gtin)
    return (code.startswith("01") and code[16:18] == "21" and len(code) > 18 and ok(code[2:16])) \
        or (len(code) in (21, 25, 29) and ok(code[:14]))


def read_photo(data: bytes, deep: bool = False, budget: float = DEEP_BUDGET) -> Photo:
    """Фото с телефона. deep=False — секунды: zxing и повторы с обработкой. deep=True — если и это не помогло,
    разбор по сетке клеток (модуль grid, до budget секунд; нужен markcode[photo])."""
    zxingcpp, Image = _libs()
    try:
        img = Image.open(io.BytesIO(data))
        img.load()
    except Exception as e:  # noqa: BLE001 — любой сбой открытия значит «не картинка»
        raise CodeError("Файл не удалось открыть как изображение") from e
    gray = img.convert("L")
    formats = [zxingcpp.BarcodeFormat.DataMatrix, zxingcpp.BarcodeFormat.Code128]

    res = Photo()

    def scan(im, binarizer=zxingcpp.Binarizer.LocalAverage):
        out = []
        for r in zxingcpp.read_barcodes(im, formats=formats, binarizer=binarizer):
            if r.format == zxingcpp.BarcodeFormat.DataMatrix:
                if r.bytes:
                    code = r.bytes.decode("latin-1")
                    out.append(("codes", code))
                    res.gs1[code] = res.gs1.get(code, True) and r.content_type == zxingcpp.ContentType.GS1
            else:
                m = re.fullmatch(r"(?:\(00\)|00)([0-9]{18})", r.text)      # ровно SSCC: лишние знаки — другой код
                if m and gs1_check_ok(m[1]):
                    out.append(("sscc", "00" + m[1]))
        return out

    for kind, code in dict.fromkeys(scan(gray) or _retry(zxingcpp, gray, scan)):
        getattr(res, kind).append(code)
    if res.sscc and not res.codes:                        # нашёлся только штрихкод упаковки: DataMatrix ищем отдельно
        res.codes = list(dict.fromkeys(_retry(zxingcpp, gray, lambda im, b: [c for k, c in scan(im, b) if k == "codes"])))
    if res.codes or res.sscc:
        return res
    try:
        from . import grid
    except ImportError as e:
        if deep:
            raise CodeError("Не установлена библиотека numpy: pip install \"markcode[photo]\"") from e
        return res
    gray = _shrink(gray)
    if not deep:
        res.suspect = bool(grid.locate(gray))
        return res
    symbol = grid.read(gray, budget, check=lambda s, strict: _full(_scan(zxingcpp, s), strict=strict))
    if symbol is not None:
        res.codes = [c for c in _scan(zxingcpp, symbol) if _plausible(c)][:1]
        res.restored = bool(res.codes)
    return res


def _full(codes: list, gtin: str = "", strict: bool = True) -> bool:
    """Прочитан один код с верным GTIN (и тем, что на этикетке, если он известен). strict — ещё и полный, с криптохвостом
    по правилам parse(): так проверяется каждая попытка уточнения сетки, случайный набор слов этого не проходит."""
    if len(codes) != 1 or not _plausible(codes[0]):
        return False
    p = parse(codes[0])
    if gtin and p["gtin"] != gtin:
        return False
    return not strict or bool(p["ok"] and p["crypto"] and codes[0].startswith("01") and "\x1d" in codes[0])


def read_photos(photos: list, gtin: str = "", budget: float = 2 * DEEP_BUDGET) -> Photo:
    """Несколько фото одного кода и/или GTIN с этикетки (8–14 цифр) — когда по одному фото код не взялся.
    Снимки складываются, если клетки на них совпадают; снимок другого кода не мешает."""
    gtin = re.sub(r"\D", "", gtin or "")
    if gtin:
        gtin = gtin.zfill(14)
        if len(gtin) != 14 or not gs1_check_ok(gtin):
            raise CodeError("GTIN с этикетки введён с ошибкой: контрольная цифра не сходится")
    zxingcpp, Image = _libs()
    try:
        from . import grid
    except ImportError as e:
        raise CodeError("Не установлена библиотека numpy: pip install \"markcode[photo]\"") from e
    grays = []
    for data in photos:
        try:
            grays.append(_shrink(Image.open(io.BytesIO(data)).convert("L")))
        except Exception as e:  # noqa: BLE001 — любой сбой открытия значит «не картинка»
            raise CodeError("Файл не удалось открыть как изображение") from e
    symbol, _ = grid.read_many(grays, gtin, budget, check=lambda s, strict: _full(_scan(zxingcpp, s), gtin, strict))
    codes = _scan(zxingcpp, symbol) if symbol is not None else []
    return Photo(codes=codes[:1], restored=bool(codes))


def decode_file(data: bytes, filename: str = "") -> list[str]:
    """Полные коды из DataMatrix на изображении (jpeg, png, bmp, webp, tiff…) или в PDF, с GS-разделителями.
    Пустой список — ничего не найдено. Повторы убираются, порядок сохраняется."""
    zxingcpp, Image = _libs()
    out: list[str] = []
    if data[:5] == b"%PDF-" or filename.lower().endswith(".pdf"):
        try:
            import pypdfium2 as pdfium
        except ImportError as e:
            raise CodeError("Не установлена библиотека чтения PDF: pip install \"markcode[image]\"") from e
        doc = pdfium.PdfDocument(data)
        for page in doc:
            for dpi in (300, 600):
                found = _scan(zxingcpp, page.render(scale=dpi / 72).to_pil().convert("L"))
                if found:
                    out += found
                    break
    else:
        try:
            img = Image.open(io.BytesIO(data))
            img.load()
        except Exception as e:  # noqa: BLE001 — любой сбой открытия значит «не картинка»
            raise CodeError("Файл не удалось открыть как изображение или PDF") from e
        gray = img.convert("L")
        out = _scan(zxingcpp, gray) or _retry(zxingcpp, gray, lambda im, b: _scan(zxingcpp, im, b))
    return list(dict.fromkeys(out))


def datamatrix_png(code: str, scale: int = 8) -> bytes:
    """PNG с GS1 DataMatrix полного кода (FNC1 в начале и GS-разделители, как в боевой маркировке, квадратный символ).
    Результат проверяется обратным чтением: все поля должны совпасть с исходным кодом."""
    zxingcpp, Image = _libs()
    to_hri(code)                                           # тот ли это код и ясна ли граница серийного номера
    parts = parse(code)["elements"]
    hri = "".join(f"[{a}]{v}" for a, v in parts)   # порядок полей — как в коде; «(» бывает в номере
    try:
        bc = zxingcpp.create_barcode(hri, zxingcpp.BarcodeFormat.DataMatrix, gs1=True, force_square=True)
    except ValueError as e:
        raise CodeError(f"Не удалось построить DataMatrix: {e}") from e
    img = bc.to_image(scale=scale)
    h, w = img.shape
    pil = Image.frombytes("L", (w, h), bytes(img))
    if [parse(x)["elements"] for x in _scan(zxingcpp, pil)] != [parts]:      # после даты кодировщик GS не ставит: он там не нужен
        raise CodeError("DataMatrix построен, но при обратном чтении код не совпал (возможно, спецсимволы в серийном номере)")
    buf = io.BytesIO()
    pil.save(buf, "PNG")
    return buf.getvalue()
