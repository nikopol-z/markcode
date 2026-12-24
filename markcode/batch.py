"""Несколько кодов сразу: вставленный текст, склеенные сканы, штрихкоды товаров, короткий КИ из полного кода."""
import re

from .core import GS, CodeError, clean, formats, gs1_check_ok, parse

_HEAD = re.compile(r"(01|02)\d{14}21")
# Полный криптохвост в конце куска (GS может быть потерян): по нему видно, что код закончился
_FULL_TAIL = re.compile(r"\x1d?91.{4}\x1d?92(.{88}|.{44})", re.S)
_SYMBOLOGY = re.compile(r"^(\]d2|\]C1|\]E0|\]E4|\]A0|\]Q3|\]e0)")


def _ends_with_full_tail(line: str, start: int, end: int) -> bool:
    """Кусок line[start:end] заканчивается полным хвостом 91…92…. Хвост фиксированной длины, поэтому проверяются
    только несколько позиций у конца: поиск по всему куску на длинной строке был бы квадратичным."""
    for sig in (88, 44):
        for gs in (0, 1, 2):
            a = end - (2 + 4 + 2 + sig + gs)
            if a >= start and _FULL_TAIL.fullmatch(line, a, end):
                return True
    return False


def split_glued(line: str) -> list[str]:
    """Делит строку, в которую сканер склеил несколько кодов без перевода строки.
    Граница ставится перед следующим 01<GTIN>21, если предыдущая часть заканчивается полным хвостом 91…92…."""
    cuts = [0]
    for m in _HEAD.finditer(line):
        if m.start() > cuts[-1] and _ends_with_full_tail(line, cuts[-1], m.start()):
            cuts.append(m.start())
    cuts.append(len(line))
    return [line[a:b] for a, b in zip(cuts, cuts[1:])]


def _pick_known(raw: str, p: dict, known: "set[str]", source: str) -> dict:
    """Граница серийного номера неоднозначна, а один из вариантов уже известен — берём его."""
    if p["certain"]:
        return p
    for c in p["candidates"]:
        if c in known:
            return parse(raw, serial_len=len(c) - 18, source=source)
    return p


def parse_many(text: str, serial_len: int | None = None, known: "set[str] | None" = None,
               source: str = "") -> tuple[list[dict], list[str]]:
    """Делит вставленный текст по строкам (и склеенные сканы — по кодам) и разбирает каждый.
    Возвращает (разобранные коды маркировки, нераспознанные строки). Код считается распознанным, если из него
    получен КИ; его проблемы (например, потерянные GS) — в поле problems результата.
    known — уже известные КИ: помогают выбрать границу серийного номера, когда GS потерян."""
    ok: list[dict] = []
    bad: list[str] = []
    for line in re.split(r"[\r\n]+", text):   # не splitlines(): он режет и по GS (\x1d)
        if not line.strip():
            continue
        for part in split_glued(line):
            p = parse(part, serial_len=serial_len, source=source)
            if known:
                p = _pick_known(part, p, known, source)
            if p["cis"] and p["kind"] in ("ki", "kitu"):
                ok.append(p)
            else:
                bad.append(part.strip())
    return ok, bad


def cis_of(code: str, serial_len: int | None = None) -> str:
    """Короткий КИ (01…21…) из полного кода. CodeError, если это не код маркировки или граница серийного номера
    не определена однозначно."""
    p = parse(code, serial_len=serial_len)
    if not p["cis"] or p["kind"] not in ("ki", "kitu"):
        raise CodeError("Это не код маркировки")
    if not gs1_check_ok(p["gtin"]):
        raise CodeError("Неверный GTIN: не 14 цифр или не сходится контрольная цифра")
    if not p["certain"]:
        raise CodeError("Не удалось однозначно определить код идентификации: GS потерян, длина серийного номера неизвестна")
    return p["cis"]


def to_hri(code: str) -> str:
    """Полный код → запись со скобками «(01)…(21)…(91)…(92)…» (для GS1-кодировщика и печати под штрихкодом)."""
    p = parse(code)
    if p["kind"] not in ("ki", "kitu") or not p["cis"]:
        raise CodeError("Код не похож на GS1 (ожидается 01<GTIN>21<серийный номер>)")
    if not p["certain"]:
        raise CodeError("Граница серийного номера не определена: нужен код с разделителями GS")
    return formats(p)["hri"]


def parse_gtin(raw: str) -> str | None:
    """Штрихкод товара (EAN-13, EAN-8, UPC-A, GTIN-14) или код маркировки → GTIN из 14 цифр.
    Неверная контрольная цифра — None: такой скан, скорее всего, считан с ошибкой.
    Из кода маркировки берётся только GTIN в начале; остальное не проверяется — для этого есть parse()."""
    s = _SYMBOLOGY.sub("", raw.strip())
    if re.fullmatch(r"\d{8}|\d{12,14}", s, re.ASCII):
        return s.zfill(14) if gs1_check_ok(s) else None
    s, _ = clean(s)   # снимает и префикс, набранный в русской раскладке («ъУ0» — это ]E0)
    if re.fullmatch(r"\d{8}|\d{12,14}", s, re.ASCII):
        return s.zfill(14) if gs1_check_ok(s) else None
    m = re.match(r"\(?0[12]\)?(\d{14})", s.lstrip(GS), re.ASCII)   # отсканировали код маркировки: берём из него GTIN
    return m.group(1) if m and gs1_check_ok(m.group(1)) else None


def parse_gtins(text: str) -> tuple[list[str], list[str]]:
    """Делит вставленный текст по строкам. Возвращает (GTIN по каждому скану, с повторами; нераспознанные строки)."""
    ok: list[str] = []
    bad: list[str] = []
    for line in re.split(r"[\r\n]+", text):
        if line.strip():
            g = parse_gtin(line)
            (ok if g else bad).append(g or line.strip())
    return ok, bad
