"""Картинки: чтение GS1 DataMatrix с фото и из PDF, построение DataMatrix полного кода.

Нужны дополнительные библиотеки: pip install "markcode[image]" (zxing-cpp, pillow, pypdfium2).
Без них импорт модуля работает, а функции бросают CodeError с понятным текстом.
"""
import io

from .batch import to_hri
from .core import CodeError


def _libs():
    try:
        import zxingcpp
        from PIL import Image
    except ImportError as e:
        raise CodeError("Не установлены библиотеки чтения кодов: pip install \"markcode[image]\"") from e
    return zxingcpp, Image


def _scan(zxingcpp, img) -> list[str]:
    res = zxingcpp.read_barcodes(img, formats=zxingcpp.BarcodeFormat.DataMatrix)
    return [r.bytes.decode("latin-1") if r.bytes else r.text for r in res if r.valid or r.bytes]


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
        for variant in (img.convert("RGB"), gray, gray.resize((gray.width * 2, gray.height * 2)),
                        gray.resize((max(gray.width // 2, 1), max(gray.height // 2, 1)))):
            out = _scan(zxingcpp, variant)
            if out:
                break
    return list(dict.fromkeys(out))


def datamatrix_png(code: str, scale: int = 8) -> bytes:
    """PNG с GS1 DataMatrix полного кода (FNC1 в начале и GS-разделители, как в боевой маркировке, квадратный символ).
    Результат проверяется обратным чтением: байты должны совпасть с исходным кодом."""
    zxingcpp, Image = _libs()
    try:
        bc = zxingcpp.create_barcode(to_hri(code), zxingcpp.BarcodeFormat.DataMatrix, gs1=True, force_square=True)
    except ValueError as e:
        raise CodeError(f"Не удалось построить DataMatrix: {e}") from e
    img = bc.to_image(scale=scale)
    h, w = img.shape
    pil = Image.frombytes("L", (w, h), bytes(img))
    if _scan(zxingcpp, pil) != [code]:
        raise CodeError("DataMatrix построен, но при обратном чтении код не совпал (возможно, спецсимволы в серийном номере)")
    buf = io.BytesIO()
    pil.save(buf, "PNG")
    return buf.getvalue()
