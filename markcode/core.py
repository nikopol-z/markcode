"""Разбор кода маркировки без обращения к ЧЗ: что отсканировали, как это нормализовать и что с этим не так.

Что принимаем на вход (одна строка — один код):
- код маркировки (КИ) с GS (\\x1d) или FNC1, как его отдаёт камера или правильно настроенный сканер;
- тот же код без GS — сканер в режиме клавиатуры его теряет;
- запись 1С со скобками: (01)04601234567890(21)abc…(91)EE12(92)…;
- GS, записанный текстом: <GS>, {GS}, [GS], \\x1d, \\u001d, ␝ (U+241D);
- код, набранный сканером при русской раскладке (й→q, э→', ж→;, .→/ …);
- КИТУ (02 + GTIN + 21 + серийный), SSCC (00 + 18 цифр), EAN-13/EAN-8/UPC-A/GTIN-14,
- этикетка упаковки GS1-128: (00) SSCC с (02)(37)(10)(17)(400)… — идентификатор SSCC; КИТУ, который участник
  задал строкой GS1-128 (например, 01 + 17 + 10 + 37 + 21 без криптохвоста), — в ЧЗ хранится вся строка без GS,
  она возвращается в full и в candidates;
  пачка сигарет (29 символов без идентификаторов применения).

Структура КИ в ЧЗ:
  01 GTIN(14) 21 серийный(N) <GS> 91 ключ(4) <GS> 92 подпись(44 или 88)   — большинство групп
  01 GTIN(14) 21 серийный(N) <GS> 93 код проверки(4) [<GS> 3103 вес(6)]    — молоко, вода и др.
  01 GTIN(14) 21 серийный(7) <GS> 8005 МРЦ(6) <GS> 93 код(4)               — блок сигарет
N зависит от товарной группы (6, 7, 13, 20 …). Без GS граница серийного номера определяется по хвосту справа;
если хвоста нет — весь остаток считается серийным. Когда вариантов несколько, они возвращаются в candidates:
вызывающая сторона может проверить их в ЧЗ (cises/info) и запомнить верную длину для GTIN (serial_len).
"""
import base64
import re

GS = "\x1d"


class CodeError(ValueError):
    """Код не удалось разобрать или преобразовать."""

# Идентификаторы применения GS1, которые встречаются в кодах ЧЗ: AI → фиксированная длина значения (None — переменная)
AI = {"00": 18, "01": 14, "02": 14, "10": None, "11": 6, "15": 6, "17": 6, "21": None, "240": None, "37": None,
      "400": None, "410": 13, "420": None, "91": None, "92": None, "93": None, "3103": 6, "7003": 10, "8005": 6}
AI_NAMES = {"00": "SSCC", "01": "GTIN", "02": "GTIN вложенного товара", "10": "Партия", "11": "Дата производства",
            "15": "Годен до (лучше употребить)", "400": "Номер заказа", "410": "GLN получателя",
            "420": "Почтовый индекс получателя", "17": "Годен до", "21": "Серийный номер", "240": "Доп. идентификатор", "37": "Количество",
            "91": "Ключ проверки", "92": "Код проверки (подпись)", "93": "Код проверки", "3103": "Вес нетто, кг",
            "7003": "Срок годности (дата и время)", "8005": "Максимальная розничная цена"}
_AI_ORDER = sorted(AI, key=len, reverse=True)
# AI с числовым значением (цифры ASCII)
_NUMERIC = {"00", "01", "02", "11", "15", "17", "410", "3103", "7003", "8005", "37"}
MAX_SERIAL = 20   # AI 21: до 20 символов (GS1 General Specifications)


def _digits(s: str) -> bool:
    """Только цифры 0–9: str.isdigit() пропускает «²» и цифры других письменностей."""
    return s.isascii() and s.isdigit()

# GS, записанный текстом
_GS_TEXT = re.compile(r"<GS>|\{GS\}|\[GS\]|\\x1[dD]|\\u001[dD]|␝|\\F|<FNC1>|\{FNC1\}|\[FNC1\]", re.I)
# Символьный идентификатор, который добавляют некоторые сканеры: ]d2 — DataMatrix GS1, ]C1 — Code128 GS1, ]Q3 — QR
_SYMBOLOGY = re.compile(r"^(\]d2|\]C1|\]Q3|\]e0|\]E0)")

# Раскладка: что напечатает сканер в режиме клавиатуры при русской раскладке вместо латиницы
_RU = "йцукенгшщзхъфывапролджэячсмитьбюё" + "ЙЦУКЕНГШЩЗХЪФЫВАПРОЛДЖЭЯЧСМИТЬБЮЁ" + '."№;:?,/'
_EN = "qwertyuiop[]asdfghjkl;'zxcvbnm,.`" + 'QWERTYUIOP{}ASDFGHJKL:"ZXCVBNM<>~' + '/@#$^&?|'
_RU2EN = str.maketrans(_RU, _EN)
_CYR = re.compile("[А-Яа-яЁё]")
# Префикс символики, напечатанный в русской раскладке: ]d2 → «ъв2», ]C1 → «ъС1»…
_SYMBOLOGY_RU = re.compile("^(" + "|".join(re.escape(p.translate(str.maketrans(_EN, _RU)))
                                         for p in ("]d2", "]C1", "]Q3", "]e0", "]E0")) + ")")

# Хвост справа, если GS потерян. Порядок важен: от самого длинного.
_TAILS = [
    ("91+92/88", re.compile(r"91(.{4})92(.{88})$", re.S)),
    ("91+92/44", re.compile(r"91(.{4})92(.{44})$", re.S)),
    ("8005+93", re.compile(r"8005(\d{6})93(.{4})$", re.S | re.ASCII)),
    ("93+3103", re.compile(r"93(.{4})3103(\d{6})$", re.S | re.ASCII)),
    ("93", re.compile(r"93(.{4})$", re.S)),
]
# Длины серийного номера, которые встречаются в ЧЗ (по товарным группам); 13 — самая частая
SERIAL_LENGTHS = (13, 6, 7, 20, 8, 11, 12)


def gs1_check_ok(digits: str) -> bool:
    """Контрольная цифра GS1 (EAN-8, UPC-A, EAN-13, GTIN-14, SSCC)."""
    if not _digits(digits) or len(digits) < 2:
        return False
    body, check = digits[:-1], int(digits[-1])
    total = sum(int(d) * (3 if i % 2 == 0 else 1) for i, d in enumerate(reversed(body)))
    return (10 - total % 10) % 10 == check


def clean(raw: str) -> tuple[str, list[str]]:
    """Убирает обёртку и приводит GS к \\x1d. Возвращает (строка, что исправлено)."""
    fixes: list[str] = []
    s = raw.replace("\r", "").replace("\n", "")
    if s != s.strip():
        s = s.strip()
    if len(s) >= 2 and s[0] == s[-1] and s[0] in "\"'«»`":
        s, _ = s[1:-1], fixes.append("сняты кавычки")
    elif s.startswith("«") and s.endswith("»"):
        s, _ = s[1:-1], fixes.append("сняты кавычки")
    m = _SYMBOLOGY.match(s) or _SYMBOLOGY_RU.match(s)
    if m:
        s, _ = s[m.end():], fixes.append(f"убран префикс сканера {m.group(1).translate(_RU2EN)}")
    if _GS_TEXT.search(s):
        s, _ = _GS_TEXT.sub(GS, s), fixes.append("GS, записанный текстом, заменён на настоящий")
    if s.startswith(GS):   # FNC1 в начале DataMatrix — служебный, в код не входит
        s = s.lstrip(GS)
    if _CYR.search(s):
        s, _ = s.translate(_RU2EN), fixes.append("исправлена русская раскладка сканера")
    if " " in s and not s.startswith("("):
        # пробелы внутри серийного номера допустимы только в записи со скобками; иначе это мусор при вставке
        s2 = s.replace(" ", "")
        if re.match(r"^(01|02)\d{14}21", s2):
            s, _ = s2, fixes.append("убраны пробелы")
    return s, fixes


def _elements(segment: str) -> list[tuple[str, str]]:
    """Элементы одного сегмента между GS: AI фиксированной длины идут подряд, переменный — до конца сегмента."""
    out = []
    while segment:
        ai = next((a for a in _AI_ORDER if segment.startswith(a)), None)
        if ai is None:
            out.append(("?", segment))
            break
        n = AI[ai]
        if n is None:
            out.append((ai, segment[len(ai):]))
            break
        out.append((ai, segment[len(ai):len(ai) + n]))
        segment = segment[len(ai) + n:]
    return out


def _from_brackets(s: str) -> list[tuple[str, str]] | None:
    """(01)…(21)…(91)…: делим только по известным AI в скобках (скобка внутри серийного номера не ломает разбор)."""
    keys = "|".join(re.escape(a) for a in _AI_ORDER)
    parts = re.split(rf"\(({keys})\)", s)
    if parts[0].strip():
        return None
    return [(a, v.replace(GS, "")) for a, v in zip(parts[1::2], parts[2::2])]


def _split_nogs(rest: str, serial_len: int | None) -> list[tuple[str, dict]]:
    """Варианты (серийный, хвост) для строки после 01GTIN21 без GS. Первый — наиболее вероятный."""
    out: list[tuple[str, dict]] = []
    if serial_len and len(rest) >= serial_len:
        serial, tail = rest[:serial_len], rest[serial_len:]
        if not tail:
            return [(serial, {})]
        for _, rx in _TAILS:
            m = rx.fullmatch(tail)
            if m:
                return [(serial, _tail_dict(rx, m))]
    for _, rx in _TAILS:
        m = rx.search(rest)
        if m and m.start() > 0:
            out.append((rest[:m.start()], _tail_dict(rx, m)))
    # без хвоста: весь остаток — серийный (код идентификации)
    out.append((rest, {}))
    # наиболее вероятный: серийный известной длины; при равенстве — с хвостом
    out.sort(key=lambda v: (len(v[0]) not in SERIAL_LENGTHS, not v[1]))
    seen, uniq = set(), []
    for serial, tail in out:
        if serial not in seen:
            seen.add(serial)
            uniq.append((serial, tail))
    return uniq


def _restore_lost_gs(elements: list[tuple[str, str]], fixes: list[str]) -> list[tuple[str, str]]:
    """GS потерян внутри хвоста: 91 и 93 в ЧЗ всегда по 4 символа, поэтому «91ABCD92…» — это 91 + 92,
    а «93ABCD3103…» — 93 + 3103."""
    out = []
    for a, v in elements:
        if a == "91" and len(v) > 6 and v[4:6] == "92":
            out += [("91", v[:4]), ("92", v[6:])]
            fixes.append("восстановлен GS между 91 и 92")
        elif a == "93" and len(v) == 14 and v[4:8] == "3103":
            out += [("93", v[:4]), ("3103", v[8:])]
            fixes.append("восстановлен GS между 93 и 3103")
        else:
            out.append((a, v))
    return out


# Конец хвоста → что в нём всегда стоит перед ним, сразу после серийного номера
_BEFORE = {"93": ("8005", re.compile(r"(.+)8005(\d{6})", re.S | re.ASCII)),
           "3103": ("93", re.compile(r"(.+)93(.{4})", re.S))}


def _split_serial(elements: list[tuple[str, str]], serial_len: int | None, fixes: list[str]) -> list[str]:
    """GS потерян только после серийного номера: «21…8005<МРЦ>» GS 93 и «21…93<код>» GS 3103. Исправляет elements
    на месте. Возвращает оба варианта серийного номера, если его длина не подтверждена serial_len."""
    for i, (a, v) in enumerate(elements[:-1]):
        after, tail = elements[i + 1]
        if a != "21" or after not in _BEFORE or len(tail) != (AI[after] or 4):
            continue
        ai, rx = _BEFORE[after]
        m = rx.fullmatch(v)
        if not m or len(v) == serial_len or any(x == ai for x, _ in elements):
            continue
        serial = m.group(1)
        # 93 бывает и без 8005, поэтому серийный номер обычной длины перед ним не трогаем; 3103 без 93 не бывает
        if len(serial) != serial_len and (len(serial) not in SERIAL_LENGTHS
                                          or (ai == "8005" and len(v) in SERIAL_LENGTHS)):
            continue
        elements[i:i + 1] = [("21", serial), (ai, m.group(2))]
        fixes.append(f"восстановлен GS между 21 и {ai}")
        return [] if len(serial) == serial_len else [serial, v]
    return []


def _tail_dict(rx: re.Pattern, m: re.Match) -> dict:
    keys = re.findall(r"(91|92|93|8005|3103)\(", rx.pattern)
    return dict(zip(keys, m.groups()))


def lead_fnc1(raw: str) -> str:
    """Как пришёл ведущий FNC1 DataMatrix: «GS» (камера и часть сканеров), «]d2» (префикс символики) или «» —
    признака нет. Сам FNC1 — не символ, в тексте его можно увидеть только так."""
    t = raw.strip(" \t\r\n").lstrip("\"'«`")   # не strip(): для Python GS (\x1d) — тоже пробельный символ
    if t.startswith("]d2") or t.startswith("ъв2"):   # «ъв2» — ]d2 в русской раскладке
        return "]d2"
    return "GS" if _GS_TEXT.sub(GS, t[:8]).startswith(GS) else ""


def parse(raw: str, serial_len: int | None = None, source: str = "") -> dict:
    """Разбор одного скана. serial_len — известная длина серийного номера для этого GTIN (например, из своей базы);
    source — откуда строка: «camera» (камера телефона) или пусто (сканер, вставка)."""
    s, fixes = clean(raw)
    r: dict = {"raw": raw, "kind": "unknown", "input": "", "fixes": fixes, "gtin": "", "serial": "", "cis": "",
               "tail": {}, "elements": [], "gs": GS in s, "crypto": False, "certain": True, "candidates": [], "full": "",
               "fnc1": None, "source": source, "problems": [], "notes": [], "hints": [], "ok": False}
    if not s:
        r["problems"].append("Пустая строка")
        return r

    # штрихкод товара или SSCC — только цифры
    if _digits(s):
        r["input"] = "цифры"
        if len(s) == 18 or (len(s) == 20 and s.startswith("00")):
            sscc = s[-18:]
            r.update(kind="sscc", cis=("00" + sscc) if len(s) == 20 else sscc, ok=gs1_check_ok(sscc))
            r["elements"] = [("00", sscc)]
            if not r["ok"]:
                r["problems"].append("Неверная контрольная цифра SSCC")
            return r
        if len(s) in (8, 12, 13, 14):
            r.update(kind="ean", gtin=s.zfill(14), ok=gs1_check_ok(s))
            r["elements"] = [("01", s.zfill(14))]
            if not r["ok"]:
                r["problems"].append("Неверная контрольная цифра штрихкода — скорее всего, считан с ошибкой")
            return r

    elements: list[tuple[str, str]] | None = None
    if s.startswith("("):
        elements = _from_brackets(s)
        r["input"] = "запись со скобками (1С)"
        if elements is None:
            r["problems"].append("Не удалось разобрать запись со скобками")
            return r
    elif GS in s:
        r["input"] = "с разделителями GS"
        elements = []
        for seg in s.split(GS):
            elements.extend(_elements(seg))
        serials = _split_serial(elements, serial_len, fixes)
        if serials:
            d = dict(elements)
            head = "01" + d["01"] if "01" in d else "02" + d.get("02", "")
            r["certain"] = False
            r["candidates"] = [f"{head}21{x}" for x in serials]
    else:
        m = re.match(r"(01|02)(\d{14})21", s, re.ASCII)
        if m:
            r["input"] = "без разделителей GS"
            rest = s[m.end():]
            variants = _split_nogs(rest, serial_len)
            serial, tail = variants[0]
            elements = [(m.group(1), m.group(2)), ("21", serial)] + list(tail.items())
            if serial_len and len(serial) != serial_len:
                r["certain"] = False
                r["candidates"] = [f"{m.group(1)}{m.group(2)}21{v[0]}" for v in variants]
                r["notes"].append(f"Известная длина серийного номера для этого GTIN — {serial_len}, а в коде её не "
                                  f"получается выделить: проверьте код")
            elif len(variants) > 1 and not serial_len:
                r["certain"] = False
                r["candidates"] = [f"{m.group(1)}{m.group(2)}21{v[0]}" for v in variants]
        elif re.fullmatch(r"\d{14}.{15}", s, re.ASCII) and gs1_check_ok(s[:14]):
            # пачка сигарет: GTIN(14) + серийный(7) + МРЦ(4) + код проверки(4), без AI
            r.update(kind="tobacco_pack", input="пачка сигарет (без AI)", gtin=s[:14], serial=s[14:21], cis=s[:25],
                     tail={"МРЦ": s[21:25], "код": s[25:]}, crypto=True, ok=True)
            r["elements"] = [("01", s[:14]), ("21", s[14:21]), ("МРЦ", s[21:25]), ("код", s[25:])]
            return r
        elif re.match(r"(0[12]\d{14}|00\d{18})\d\d", s, re.ASCII):
            # КИТУ в формате GS1-128 без GS (как его показывает ЧЗ): идентификатор — вся строка целиком
            head = s[:2]
            r.update(kind="kitu", input="код упаковки GS1-128 без разделителей GS", cis=s, full=s, certain=False)
            if any(rx.search(s) for name, rx in _TAILS if name != "93") or re.search(r"21.+93.{4}$", s, re.S):
                r["problems"].append("Похоже на код с криптохвостом без разделителей GS: границы не определить — "
                                     "нужен код с GS (камера или настроенный сканер)")
            if head == "00":
                r["elements"] = [("00", s[2:20]), ("?", s[20:])]
                good = gs1_check_ok(s[2:20])
            else:
                r["gtin"] = s[2:16]
                r["elements"] = [(head, s[2:16]), ("?", s[16:])]
                good = gs1_check_ok(s[2:16])
            if not good:
                r["problems"].append("Неверная контрольная цифра " + ("SSCC" if head == "00" else "GTIN"))
            r["notes"].append("Код упаковки (КИТУ) в формате GS1-128: в ЧЗ проверяется вся строка целиком")
            r["ok"] = not r["problems"]
            return r
        else:
            r["problems"].append("Это не похоже на код маркировки: нет 01 + GTIN + 21 в начале")
            return r

    elements = _restore_lost_gs(elements, r["fixes"])
    r["elements"] = elements
    d = {}
    for a, v in elements:
        if a in d and a != "?":
            r["problems"].append(f"AI ({a}) встречается в коде дважды")
        d.setdefault(a, v)
    for a, v in elements:
        n = AI.get(a)
        if n and len(v) != n:
            r["problems"].append(f"AI ({a}) должен быть длиной {n}, а в коде {len(v)}")
        elif a in _NUMERIC and v and not _digits(v):
            r["problems"].append(f"AI ({a}) должен состоять из цифр")
    if "01" in d and "02" in d:
        r["problems"].append("В коде одновременно (01) и (02): по правилам GS1 так нельзя")
    if "00" in d and len(d["00"]) == 18 and not gs1_check_ok(d["00"]):
        r["problems"].append("Неверная контрольная цифра SSCC")
    if "?" in d:
        r["problems"].append(f"Непонятный фрагмент: «{d['?'][:20]}»")
    head = "02" if "02" in d and "01" not in d else "01"
    gtin, serial = d.get(head, ""), d.get("21", "")
    crypto = any(a in d for a in ("91", "92", "93"))
    # вся строка без GS: так ЧЗ хранит КИТУ, заданный участником в формате GS1-128
    whole = "".join(a + v for a, v in elements if a != "?") if not crypto and "?" not in d else ""
    if "00" in d and "01" not in d:
        r["kind"] = "sscc"
    elif head == "02":
        r["kind"] = "kitu"
    else:
        r["kind"] = "ki"
    if r["kind"] == "sscc":
        # этикетка логистической единицы GS1-128: SSCC + (02)(37)(10)(17)(400)… — идентификатор SSCC
        signed = [a for a in ("91", "92", "93") if a in d]
        if signed:
            r["problems"].append("У SSCC не бывает криптохвоста: " + ", ".join(f"({a})" for a in signed))
        r["tail"] = {a: v for a, v in d.items() if a not in ("00", "?")}
        r.update(cis=d["00"], ok=not r["problems"])
        if whole and whole != "00" + d["00"]:
            r["full"] = whole
            r["candidates"] = ["00" + d["00"], whole]
            r["notes"].append("Этикетка транспортной упаковки GS1-128: в ЧЗ проверяется SSCC, затем вся строка")
        return r
    r["gtin"], r["serial"] = gtin, serial
    r["tail"] = {a: v for a, v in d.items() if a not in (head, "21", "?")}
    r["crypto"] = ("91" in d and "92" in d) or "93" in d
    if len(gtin) != 14 or not _digits(gtin):
        r["problems"].append("GTIN должен состоять из 14 цифр")
    elif not gs1_check_ok(gtin):
        r["problems"].append("Неверная контрольная цифра GTIN")
    if not serial:
        r["problems"].append("Нет серийного номера (21)")
    r["cis"] = f"{head}{gtin}21{serial}" if gtin and serial else ""
    if whole and r["cis"] and whole != r["cis"]:
        r["full"] = whole
        cands = r["candidates"] or [r["cis"]]
        # (37) — количество вложений: признак упаковки, а не единицы товара
        r["candidates"] = [whole] + cands if "37" in d else cands + [whole]
        r["notes"].append("Если это код упаковки (КИТУ) в формате GS1-128, в ЧЗ он хранится всей строкой: "
                          "проверяются оба варианта")

    # структура хвоста
    if "92" in d and len(d["92"]) not in (44, 88):
        r["problems"].append(f"Код проверки 92 длиной {len(d['92'])} символов, ожидается 44 или 88")
    if "91" in d and len(d["91"]) != 4:
        r["problems"].append(f"Ключ проверки 91 длиной {len(d['91'])} символов, ожидается 4")
    if "93" in d and len(d["93"]) != 4:
        r["problems"].append(f"Код проверки 93 длиной {len(d['93'])} символов, ожидается 4")
    if ("91" in d) != ("92" in d):
        r["problems"].append("Хвост неполный: 91 и 92 должны быть вместе")
    if len(serial) > MAX_SERIAL:
        r["problems"].append(f"Серийный номер длиной {len(serial)} символов, допускается не больше {MAX_SERIAL}")
    elif serial and len(serial) not in SERIAL_LENGTHS:
        r["notes"].append(f"Необычная длина серийного номера: {len(serial)}")

    # диагностика сканера
    if r["input"] == "без разделителей GS" and r["tail"]:
        r["problems"].append("В коде есть криптохвост, но нет разделителей GS: сканер их не передаёт. "
                             "Касса такой код не примет — настройте сканер (замена GS) или используйте камеру")
    if r["input"] != "запись со скобками (1С)":
        # ведущий FNC1: признак GS1 DataMatrix. Камера отдаёт его всегда, если он есть в штрихкоде;
        # сканер — смотря как настроен, поэтому без него со сканера дефект не утверждаем
        r["fnc1"] = lead_fnc1(raw)
        if not r["fnc1"]:
            if source == "camera":
                r["problems"].append("Нет ведущего FNC1: штрихкод напечатан как обычный DataMatrix, а не GS1 "
                                     "DataMatrix. Касса и ЧЗ могут такой код не принять — проверьте печать этикеток")
            else:
                r["hints"].append("Ведущий FNC1 не передан: сканер его не отправляет, поэтому проверить, есть ли он "
                                  "в штрихкоде, нельзя. Для проверки отсканируйте камерой или включите в сканере "
                                  "передачу FNC1 / префикса ]d2")
    if any("раскладка" in f for f in fixes):
        r["notes"].append("Сканер печатает в русской раскладке: переключите раскладку или включите в сканере "
                          "эмуляцию Alt+код")
    if r["kind"] == "ki" and not r["crypto"]:
        r["notes"].append("Это код идентификации (КИ) без криптохвоста: для запроса в ЧЗ достаточно, "
                          "для продажи на кассе нужен полный код")
    if not r["certain"]:
        r["notes"].append("Граница серийного номера определена не точно: вариант проверяется в ЧЗ")
    r["ok"] = not r["problems"]
    return r


def formats(p: dict) -> dict[str, str]:
    """Представления разобранного кода для копирования: КИ, полный с GS, полный в скобках (HRI — для
    GS1-кодировщика), для 1С (скобки, без хвоста), экранированный и base64."""
    if not p.get("cis"):
        return {}
    if p["kind"] in ("sscc", "tobacco_pack") or p["cis"] == p.get("full"):
        return {"ki": p["cis"]}
    head = "02" if p["kind"] == "kitu" else "01"
    tail_order = [a for a in ("8005", "91", "92", "93", "3103", "17", "10", "11", "7003", "240", "37", "15", "400", "410", "420", "00")
                  if a in p["tail"]]
    full = p["cis"] + "".join(GS + a + p["tail"][a] for a in tail_order)
    brackets = f"({head}){p['gtin']}(21){p['serial']}"   # 1С хранит и показывает код без криптохвоста
    hri = f"({head}){p['gtin']}(21){p['serial']}" + "".join(f"({a}){p['tail'][a]}" for a in tail_order)
    return {
        "ki": p["cis"],
        "hri": hri,
        "full": full,
        "brackets": brackets,
        "escaped": full.replace(GS, "\\u001d"),
        "base64": base64.b64encode(full.encode("utf-8")).decode("ascii"),
    }
