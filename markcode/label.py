"""Ошибки печати этикетки: что не так с самим DataMatrix и каким он должен быть.

Вход — содержимое DataMatrix, прочитанное с изображения (фото, файл этикетки), и был ли в нём ведущий FNC1. Для скана и
вставленного текста не подходит: GS и FNC1 по дороге теряют сканер и мессенджеры, а этикетка при этом исправна.
Чтения картинок здесь нет — оно в image.py, поэтому те же правила можно повторить на другом языке (cases/labels.json)."""
import re

from .core import (GS, MAX_SERIAL, SERIAL_LENGTHS, _elements, _from_brackets, _GS_TEXT, _restore_lost_gs, _split_nogs,
                   gs1_check_ok, parse)

DEFECTS = {
    "no_fnc1": "нет FNC1 в начале: напечатан обычный DataMatrix, а не GS1 DataMatrix",
    "brackets": "в код попали скобки вокруг (01), (21) и других идентификаторов: они нужны только в подписи под кодом",
    "no_gs": "нет разделителя GS там, где он обязателен",
    "gs_text": "разделитель GS напечатан текстом, а не служебным символом",
    "prefix": "в код попал префикс сканера ]d2",
    "no_crypto": "нет криптохвоста: напечатан только код идентификации, для продажи он не подходит",
    "bad_tail": "криптохвост неполный или с ошибкой: код нужно печатать заново из исходных данных",
}


def check_label(text: str, gs1: bool | None, serial_len: int | None = None) -> dict:
    """text — содержимое DataMatrix; gs1 — есть ли ведущий FNC1 (None — неизвестно, например код восстановлен по сетке).

    → {"kind": вид кода, "defects": [общие для всех вариантов], "variants": [{"cis", "defects", "fixed"}]}
    fixed — полный код с GS, из которого строится верный GS1 DataMatrix (datamatrix_png); пусто, если его не из чего
    собрать: нет криптохвоста, хвост неполный или GTIN с ошибкой. Вариантов несколько, когда из-за потерянного GS
    граница серийного номера неоднозначна: верный — тот, чей cis есть в ЧЗ. Проверяются только коды товаров: у пачек
    сигарет нет ни FNC1, ни GS, и это правильно, упаковки и посторонние коды возвращаются без вариантов."""
    s, common = text.strip("\r\n\t "), []
    if s.startswith("]d2"):
        s, _ = s[3:], common.append("prefix")
    if _GS_TEXT.search(s):
        s, _ = _GS_TEXT.sub(GS, s), common.append("gs_text")
    s = s.lstrip(GS)                                       # символ GS вместо FNC1: сам FNC1 в содержимое не входит
    kind = parse(s)["kind"]
    if kind != "ki":
        return {"kind": kind, "defects": [], "variants": []}
    if gs1 is False:
        common.insert(0, "no_fnc1")
    if s.startswith("("):
        common.append("brackets")
        elements = _from_brackets(s) or []
        found = [(dict(elements).get("21", ""), [x for x in elements if x[0] not in ("01", "21")], False)]
        gtin = dict(elements).get("01", "")
    else:
        gtin = s[2:16]
        found = _split(s[18:], serial_len) if s[16:18] == "21" else []
    variants = []
    for serial, tail, lost in found:
        names = [a for a, _ in tail]
        full = f"01{gtin}21{serial}" + "".join(GS + a + v for a, v in tail)
        signed = [a for a in names if a in ("91", "92", "93")] in (["91", "92"], ["93"])
        whole = signed and not [x for x in parse(full)["problems"] if "GTIN" not in x]      # длины и состав всех полей
        own = ["no_gs"] if lost else []
        if not {"91", "92", "93"} & set(names):
            own.append("no_crypto")
        elif not whole:
            own.append("bad_tail")
        variants.append({"cis": f"01{gtin}21{serial}", "defects": common + own, "fixed": full if whole and gs1_check_ok(gtin) else ""})
    shared = [d for d in DEFECTS if variants and all(d in v["defects"] for v in variants)]
    return {"kind": kind, "defects": shared, "variants": variants}


def _split(rest: str, serial_len: int | None) -> list[tuple[str, list, bool]]:
    """После 01GTIN21: [(серийный номер, хвост по порядку, потерян ли GS)], вероятные первыми."""
    serial, *segments = rest.split(GS)
    fixes: list[str] = []
    tail = _restore_lost_gs([x for seg in segments for x in _elements(seg)], fixes)
    keys = {a for a, _ in tail}
    if {"91", "92"} <= keys or "93" in keys:
        return [(serial, tail, bool(fixes))]
    if "92" in keys:                                       # потерян только GS после серийного номера: …91ABCD<GS>92…
        m = re.fullmatch(r"(.+)91(.{4})", serial, re.S)
        cut, kept = [(m[1], [("91", m[2]), *tail], True)] if m else [], [(serial, tail, False)]
        if serial_len:                                     # длина известна: «91» могло быть и концом серийного номера
            return next((x for x in (cut, kept) if x and len(x[0][0]) == serial_len), kept)
        return cut + (kept if not cut or len(serial) in SERIAL_LENGTHS else [])
    found = _split_nogs(serial, serial_len)
    found = [x for x in found if len(x[0]) <= MAX_SERIAL] or found       # длиннее не бывает: это серийный номер с хвостом
    return [(n, list(t.items()) + tail, bool(t)) for n, t in found]
