"""Мелкие правила разбора, которые пропускали остальные тесты: найдены мутационной проверкой core.py (2027-01-02).
Каждый тест закрепляет правило, поломку которого раньше никто бы не заметил. Все коды выдуманные."""
import pytest

from markcode import AI, GS, clean, formats, gs1_check_ok, lead_fnc1, parse

GTIN = "04601234567893"
HEAD = f"01{GTIN}21"
SSCC = "146012345678901236"
SIG44, SIG88 = "C" * 43 + "=", "D" * 87 + "="


# ----- идентификаторы применения -----

@pytest.mark.parametrize("ai,value", [("11", "250101"), ("15", "260101"), ("17", "270101"), ("410", "4601234567893"),
                                      ("3103", "000450")])
def test_fixed_length_ai_ends_without_separator(ai, value):
    # после значения фиксированной длины GS не нужен: следующий элемент начинается сразу
    p = parse(f"{HEAD}abc123{GS}{ai}{value}10L1")
    assert p["tail"] == {ai: value, "10": "L1"} and p["ok"]


@pytest.mark.parametrize("ai,value", [("7003", "2501011200"), ("8005", "012345")])
def test_lost_separator_after_7003_and_8005(ai, value):
    # по GS1 после них GS обязателен, но длина у них постоянная: потерянный GS разбору не мешает
    for sep in (GS, ""):
        assert parse(f"{HEAD}abc123{GS}{ai}{value}{sep}10L1")["tail"] == {ai: value, "10": "L1"}


@pytest.mark.parametrize("ai", ["10", "240", "37", "400", "420"])
def test_variable_length_ai_lasts_until_separator(ai):
    p = parse(f"{HEAD}abc123{GS}{ai}1712345{GS}17270101")
    assert p["tail"] == {ai: "1712345", "17": "270101"} and p["ok"]


@pytest.mark.parametrize("ai", ["11", "15", "17", "410", "3103", "7003", "8005", "37"])
def test_numeric_ai_rejects_letters(ai):
    p = parse(f"(01){GTIN}(21)abc123({ai})" + "1" * ((AI[ai] or 4) - 1) + "x")
    assert p["problems"] == [f"AI ({ai}) должен состоять из цифр"]


def test_numeric_ai_rejects_letters_in_sscc_and_gtin():
    assert "AI (00) должен состоять из цифр" in parse("(00)14601234567890123x")["problems"]
    assert "AI (01) должен состоять из цифр" in parse("(01)0460123456789x(21)abc123")["problems"]
    assert "AI (02) должен состоять из цифр" in parse("(02)0460123456789x(21)abc123")["problems"]


# ----- контрольная цифра -----

def test_check_digit_short_and_zero():
    assert not gs1_check_ok("") and not gs1_check_ok("0")
    assert gs1_check_ok("00") and gs1_check_ok("17")      # самая короткая строка: цифра и контрольная к ней
    assert gs1_check_ok("4600000000060")                  # сумма кратна 10 → контрольная цифра 0


# ----- обёртка: кавычки, префиксы, GS текстом, пробелы -----

@pytest.mark.parametrize("left,right", ['""', "''", "``", "««", "»»", "«»"])
def test_quotes(left, right):
    assert clean(f"{left}{HEAD}abc123{right}") == (f"{HEAD}abc123", ["сняты кавычки"])


@pytest.mark.parametrize("s", ["«", '"', f"«{HEAD}abc123", f"{HEAD}abc123»", f"{HEAD}abc12\""])
def test_single_quote_is_kept(s):
    assert clean(s) == (s, [])


def test_empty_quotes():
    assert clean('""') == ("", ["сняты кавычки"])


def test_line_breaks_inside_code_are_dropped():
    assert clean(f"{HEAD}ab\r\nc1\n23\r") == (f"{HEAD}abc123", [])


@pytest.mark.parametrize("prefix", ["]d2", "]C1", "]Q3", "]e0", "]E0"])
def test_symbology_prefix(prefix):
    assert clean(f"{prefix}{HEAD}abc123") == (f"{HEAD}abc123", [f"убран префикс сканера {prefix}"])
    # тот же префикс, набранный сканером в русской раскладке
    ru = prefix.translate(str.maketrans("]dCQeE", "ъвСЙуУ"))
    assert clean(f"{ru}{HEAD}abc123") == (f"{HEAD}abc123", [f"убран префикс сканера {prefix}"])


def test_leading_fnc1_is_not_part_of_the_code():
    assert clean(f"]d2{GS}{HEAD}abc123")[0] == f"{HEAD}abc123"


def test_symbology_prefix_only_at_start():
    assert clean(f"{HEAD}ab]C1c") == (f"{HEAD}ab]C1c", [])


@pytest.mark.parametrize("text", ["<GS>", "{GS}", "[GS]", "\\x1d", "\\x1D", "\\u001d", "␝", "\\F", "<FNC1>", "{FNC1}",
                                  "[FNC1]", "<gs>"])
def test_gs_written_as_text(text):
    assert clean(f"{HEAD}abc123{text}93Ab1x") == (f"{HEAD}abc123{GS}93Ab1x",
                                                  ["GS, записанный текстом, заменён на настоящий"])


def test_gs_text_fix_is_not_reported_when_there_was_none():
    assert clean(f"{HEAD}abc123{GS}93Ab1x") == (f"{HEAD}abc123{GS}93Ab1x", [])


def test_spaces_are_removed_only_from_marking_code():
    assert clean(f"01{GTIN} 21 abc 123") == (f"{HEAD}abc123", ["убраны пробелы"])
    assert clean(f"02{GTIN} 21 5") == (f"02{GTIN}215", ["убраны пробелы"])
    assert clean("просто текст".translate(str.maketrans("просткеа", "abcdefgh")))[0].count(" ") == 1
    assert clean(f"5 {HEAD}abc") == (f"5 {HEAD}abc", [])                       # код не с начала строки
    assert clean(f"(01){GTIN}(21)ab c")[0] == f"(01){GTIN}(21)ab c"            # в записи со скобками пробел — часть кода


# ----- строка без разделителей GS: хвосты -----

@pytest.mark.parametrize("tail", [{"91": "EE12", "92": SIG44}, {"91": "EE12", "92": SIG88},
                                  {"8005": "012345", "93": "Xy1z"}, {"93": "Xy1z", "3103": "000450"}, {"93": "Xy1z"}])
def test_tail_without_separators(tail):
    p = parse(HEAD + "Ab1cD2e" + "".join(a + v for a, v in tail.items()))
    assert p["serial"] == "Ab1cD2e" and p["tail"] == tail and not p["certain"]


def test_weight_and_price_without_separators_are_ascii_digits():
    for digit in "²٥":      # «٥» — арабская пятёрка: для \\d без re.ASCII это цифра
        assert "3103" not in parse(HEAD + f"Ab1cD2e93Xy1z310300045{digit}")["tail"]
        assert "8005" not in parse(HEAD + f"Ab1cD2e800501234{digit}93Xy1z")["tail"]


@pytest.mark.parametrize("tail", ["91EE1292" + SIG44, "91EE1292" + SIG88, "800501234593Xy1z", "93Xy1z3103000450", "93Xy1z"])
def test_tail_is_taken_only_at_the_very_end(tail):
    assert parse(HEAD + "Ab1cD2e" + tail + "Q")["tail"] == {}


def test_usual_length_wins_over_tail():
    # 11 символов — обычная длина серийного, а 5 + хвост «93» — нет
    p = parse(HEAD + "abcde93wxyz")
    assert p["serial"] == "abcde93wxyz" and p["candidates"] == [HEAD + "abcde93wxyz", HEAD + "abcde"]
    p = parse(HEAD + "abcde93wxyz", serial_len=5)        # но известная длина важнее обычной
    assert p["serial"] == "abcde" and p["tail"] == {"93": "wxyz"} and p["certain"]


@pytest.mark.parametrize("n", [6, 7, 8, 11, 12, 13, 20])
def test_usual_serial_length(n):
    assert not any("Необычная длина" in x for x in parse(HEAD + "A" * n)["notes"])


@pytest.mark.parametrize("n", [5, 9, 10, 14, 19])
def test_unusual_serial_length(n):
    assert f"Необычная длина серийного номера: {n}" in parse(HEAD + "A" * n)["notes"]


def test_tail_is_not_taken_from_the_very_beginning():
    # «93» в самом начале серийного номера: пустого серийного не бывает
    p = parse(HEAD + "93abcd")
    assert p["serial"] == "93abcd" and p["tail"] == {} and p["candidates"] == []


def test_one_character_serial_with_tail_is_a_candidate():
    assert f"{HEAD}A" in parse(HEAD + "A93abcd")["candidates"]


def test_candidates_are_unique_and_usual_length_goes_first():
    p = parse(HEAD + "Ab1cD2e800501234593Xy1z")
    assert p["candidates"] == [HEAD + "Ab1cD2e", HEAD + "Ab1cD2e8005012345", HEAD + "Ab1cD2e800501234593Xy1z"]


def test_known_serial_len():
    p = parse(HEAD + "abc", serial_len=6)                 # код короче известной длины
    assert p["serial"] == "abc" and not p["certain"]
    p = parse(HEAD + "abcdef93Ab1x", serial_len=6)
    assert p["serial"] == "abcdef" and p["certain"] and p["candidates"] == []


# ----- GS потерян внутри хвоста -----

def test_restored_separator_is_reported():
    p = parse(f"{HEAD}abc123{GS}91EE1292{SIG44}")
    assert p["fixes"] == ["восстановлен GS между 91 и 92"]
    p = parse(f"{HEAD}abc123{GS}93Ab1x3103000450")
    assert p["fixes"] == ["восстановлен GS между 93 и 3103"]


def test_separator_is_restored_only_where_it_belongs():
    assert parse(f"{HEAD}abc123{GS}91EE1292")["tail"] == {"91": "EE1292"}                # за 92 ничего нет
    assert parse(f"{HEAD}abc123{GS}91EE1292X")["tail"] == {"91": "EE12", "92": "X"}
    assert parse(f"{HEAD}abc123{GS}10EE1292X")["tail"] == {"10": "EE1292X"}              # партия, а не 91
    assert parse(f"{HEAD}abc123{GS}10Ab1x3103000450")["tail"] == {"10": "Ab1x3103000450"}
    assert parse(f"{HEAD}abc123{GS}91EE1293X")["tail"] == {"91": "EE1293X"}              # дальше не 92
    assert parse(f"{HEAD}abc123{GS}93Ab1x3103")["tail"] == {"93": "Ab1x3103"}            # веса нет
    assert parse(f"{HEAD}abc123{GS}93Ab1x0000000450")["tail"] == {"93": "Ab1x0000000450"}


# ----- ведущий FNC1 -----

@pytest.mark.parametrize("raw,want", [(GS + HEAD, "GS"), (" \t\r\n" + GS + HEAD, "GS"), ('"' + GS + HEAD, "GS"),
                                      ("«" + GS + HEAD, "GS"), ("<GS>" + HEAD, "GS"), ("\\u001d" + HEAD, "GS"),
                                      ("{FNC1}" + HEAD, "GS"), ("]d2" + HEAD, "]d2"), ("ъв2" + HEAD, "]d2"),
                                      (HEAD, ""), ("]C1" + HEAD, ""), (HEAD + GS, "")])
def test_lead_fnc1(raw, want):
    assert lead_fnc1(raw) == want


# ----- цифровые штрихкоды и упаковки -----

def test_result_keeps_raw_and_source():
    p = parse(f' {HEAD}abc123 ', source="camera")
    assert p["raw"] == f" {HEAD}abc123 " and p["source"] == "camera"


@pytest.mark.parametrize("raw", ["", "  ", '""', GS])
def test_empty(raw):
    p = parse(raw)
    assert p["problems"] == ["Пустая строка"] and not p["ok"] and p["input"] == "" and p["elements"] == []


@pytest.mark.parametrize("code", ["46001238", "000000000017", "4601234567893", GTIN])
def test_product_barcodes(code):
    p = parse(code)
    assert (p["kind"], p["input"], p["gtin"], p["ok"], p["problems"]) == ("ean", "цифры", code.zfill(14), True, [])
    assert p["elements"] == [("01", code.zfill(14))]


@pytest.mark.parametrize("n", [7, 9, 11, 15, 17, 19])
def test_digits_of_other_length_are_not_a_barcode(n):
    p = parse("0" * n)
    assert p["kind"] == "unknown" and not p["ok"]


def test_barcode_with_wrong_check_digit():
    p = parse("4601234567890")
    assert p["problems"] == ["Неверная контрольная цифра штрихкода — скорее всего, считан с ошибкой"]


@pytest.mark.parametrize("code", [SSCC, "00" + SSCC])
def test_sscc_digits(code):
    p = parse(code)
    assert (p["kind"], p["cis"], p["ok"], p["problems"]) == ("sscc", "00" + SSCC, True, [])
    assert p["elements"] == [("00", SSCC)]
    assert parse(code[:-1] + "7")["problems"] == ["Неверная контрольная цифра SSCC"]


def test_twenty_digits_without_00_is_not_sscc():
    assert parse("10" + SSCC)["kind"] != "sscc"


def test_brackets_not_from_the_start():
    p = parse(f"(99)1(01){GTIN}")
    assert p["problems"] == ["Не удалось разобрать запись со скобками"] and p["kind"] == "unknown"


def test_input_kind_is_named():
    assert parse(f"{HEAD}abc123{GS}93Ab1x")["input"] == "с разделителями GS"
    assert parse(f"{HEAD}abc123")["input"] == "без разделителей GS"


def test_cigarette_pack_elements():
    p = parse(f"{GTIN}Ab-cD1e0123AbCd")
    assert p["elements"] == [("01", GTIN), ("21", "Ab-cD1e"), ("МРЦ", "0123"), ("код", "AbCd")]
    assert parse("04601234567890Ab-cD1e0123AbCd")["kind"] == "unknown"      # контрольная цифра не сошлась
    assert parse(f"{GTIN}Ab-cD1e0123AbC")["kind"] == "unknown"              # короче пачки


@pytest.mark.parametrize("head,gtin", [("00" + SSCC, ""), ("01" + GTIN, GTIN), ("02" + GTIN, GTIN)])
def test_whole_string_package(head, gtin):
    p = parse(head + "3710")
    assert (p["kind"], p["gtin"], p["cis"], p["ok"], p["problems"]) == ("kitu", gtin, head + "3710", True, [])
    assert p["elements"] == [(head[:2], head[2:]), ("?", "3710")]


def test_whole_string_package_with_wrong_check_digit():
    assert parse("00146012345678901237" + "10L1")["problems"] == ["Неверная контрольная цифра SSCC"]
    assert parse("0104601234567890" + "10L1")["problems"] == ["Неверная контрольная цифра GTIN"]


def test_whole_string_package_ending_like_short_tail():
    # «93» + 4 символа без серийного номера — ещё не криптохвост, а «21…93….» и «91…92…» — уже он
    assert parse(f"01{GTIN}10L93ABCD")["ok"]
    assert not parse(f"01{GTIN}10L21X93ABCD")["ok"]
    assert not parse(f"01{GTIN}10L91EE1292{SIG44}")["ok"]
    assert parse(f"01{GTIN}10L21X93ABCDE")["ok"]


def test_letters_of_barcode_length_are_not_a_barcode():
    for n in (8, 12, 13, 14, 18):
        p = parse("A" * n)
        assert p["kind"] == "unknown" and p["input"] == "" and len(p["problems"]) == 1


def test_package_with_non_zero_first_digit():
    p = parse("0114601234567890" + "10L1")               # GTIN групповой упаковки
    assert p["gtin"] == "14601234567890" and p["ok"]
    assert p["notes"] == ["Код упаковки (КИТУ) в формате GS1-128: в ЧЗ проверяется вся строка целиком"]


# ----- правила для разобранных элементов -----

def test_elements_are_returned():
    assert parse(f"{HEAD}abc123{GS}93Ab1x")["elements"] == [("01", GTIN), ("21", "abc123"), ("93", "Ab1x")]


def test_gtin_and_nested_gtin_together():
    p = parse(f"(01){GTIN}(02)04600000000022(21)abc123")
    assert p["problems"] == ["В коде одновременно (01) и (02): по правилам GS1 так нельзя"]
    assert p["kind"] == "ki" and p["gtin"] == GTIN and p["cis"] == f"{HEAD}abc123"


def test_sscc_of_wrong_length_has_one_problem():
    assert parse("(00)124")["problems"] == ["AI (00) должен быть длиной 18, а в коде 3"]


def test_unknown_fragments():
    p = parse(f"{HEAD}abc123{GS}3740{GS}" + "Z" * 25 + f"{GS}YY")
    assert p["problems"] == ["Непонятный фрагмент: «" + "Z" * 20 + "»"]
    assert p["tail"] == {"37": "40"} and p["full"] == "" and p["candidates"] == []


def test_signature_alone():
    p = parse(f"{HEAD}abc123{GS}3740{GS}92{SIG44}")
    assert p["problems"] == ["Хвост неполный: 91 и 92 должны быть вместе"] and not p["crypto"] and p["full"] == ""
    assert not parse(f"{HEAD}abc123{GS}91EE12")["crypto"]


def test_sscc_alone_and_label():
    p = parse(f"(00){SSCC}")
    assert p["ok"] and p["full"] == "" and p["candidates"] == [] and p["notes"] == []
    p = parse(f"(00){SSCC}(10)L1")
    assert p["full"] == f"00{SSCC}10L1" and p["candidates"] == [f"00{SSCC}", p["full"]]
    assert p["notes"] == ["Этикетка транспортной упаковки GS1-128: в ЧЗ проверяется SSCC, затем вся строка"]


def test_sscc_has_no_crypto_tail():
    p = parse(f"(00){SSCC}(91)EE12(93)Ab1x")
    assert p["problems"] == ["У SSCC не бывает криптохвоста: (91), (93)"] and p["full"] == ""
    p = parse(f"00{SSCC}{GS}ZZ")
    assert p["tail"] == {} and p["full"] == "" and p["candidates"] == []


def test_bad_gtin():
    for gtin in ("046", "0460123456789x"):
        assert "GTIN должен состоять из 14 цифр" in parse(f"(01){gtin}(21)abc123")["problems"]
    assert parse("(01)04601234567890(21)abc123")["problems"] == ["Неверная контрольная цифра GTIN"]


def test_no_serial_or_no_gtin():
    p = parse(f"(01){GTIN}(10)L1")
    assert p["problems"] == ["Нет серийного номера (21)"] and p["cis"] == "" and p["full"] == ""
    assert not any("Необычная длина" in x for x in p["notes"])
    p = parse("(21)abc123")
    assert p["cis"] == "" and p["kind"] == "ki" and not p["ok"]


def test_whole_string_candidates_order():
    unit = parse(f"{HEAD}abc123{GS}10L1")                # партия: скорее единица товара
    assert unit["full"] == f"{HEAD}abc12310L1" and unit["candidates"] == [f"{HEAD}abc123", unit["full"]]
    box = parse(f"{HEAD}abc123{GS}3740")                 # количество вложений: скорее упаковка
    assert box["candidates"] == [f"{HEAD}abc1233740", f"{HEAD}abc123"]
    assert any("хранится всей строкой" in x for x in unit["notes"])
    plain = parse(f"{HEAD}abc123")
    assert plain["full"] == "" and plain["candidates"] == [] and not any("всей строкой" in x for x in plain["notes"])


@pytest.mark.parametrize("tail,problem", [
    (f"91EE1{GS}92{SIG44}", "Ключ проверки 91 длиной 3 символов, ожидается 4"),
    (f"91EE12{GS}92{SIG44}x", "Код проверки 92 длиной 45 символов, ожидается 44 или 88"),
    (f"91EE12{GS}92{SIG88}x", "Код проверки 92 длиной 89 символов, ожидается 44 или 88"),
    ("93Ab1", "Код проверки 93 длиной 3 символов, ожидается 4"),
    ("91EE12", "Хвост неполный: 91 и 92 должны быть вместе")])
def test_tail_structure(tail, problem):
    assert parse(f"{HEAD}abc123{GS}{tail}")["problems"] == [problem]


def test_serial_length_limit():
    assert parse(HEAD + "A" * 20)["ok"]
    p = parse(HEAD + "A" * 21)
    assert p["problems"] == ["Серийный номер длиной 21 символов, допускается не больше 20"]
    assert not any("Необычная длина" in x for x in p["notes"])


# ----- подсказки про сканер -----

def test_scanner_notes():
    def notes(raw): return " | ".join(parse(raw)["notes"])
    full = f"{HEAD}abc123{GS}93Ab1x"
    assert parse(full)["notes"] == []
    assert "без криптохвоста" in notes(f"{HEAD}abc123") and "без криптохвоста" not in notes(f"02{GTIN}21abc123")
    assert "русской раскладке" in notes(f"{HEAD}фис123") and "русской раскладке" not in notes(f"{HEAD}abc123")
    assert "Граница серийного номера" in notes(f"{HEAD}abcdefg93wxyz") and "Граница" not in notes(f"{HEAD}abc123")


def test_lost_separators_are_a_problem_only_with_tail():
    assert parse(f"{HEAD}abc123")["ok"]
    p = parse(f"{HEAD}abc12393Ab1x")
    assert len(p["problems"]) == 1 and "нет разделителей GS" in p["problems"][0]


def test_known_length_mismatch_lists_candidates():
    p = parse(HEAD + "abcdefg93wxyz", serial_len=3)
    assert p["candidates"] == [HEAD + "abcdefg", HEAD + "abcdefg93wxyz"] and not p["certain"]
    assert any("Известная длина серийного номера для этого GTIN — 3" in x for x in p["notes"])


# ----- представления для копирования -----

def test_formats_of_every_kind():
    assert formats(parse("мусор")) == {} and formats(parse(f"(01){GTIN}(10)L1")) == {}
    assert formats(parse(SSCC)) == {"ki": f"00{SSCC}"}
    assert formats(parse(f"{GTIN}Ab-cD1e0123AbCd")) == {"ki": f"{GTIN}Ab-cD1e0123"}
    kitu = formats(parse(f"02{GTIN}21abc123"))
    assert kitu["ki"] == kitu["full"] == f"02{GTIN}21abc123" and kitu["brackets"] == kitu["hri"] == f"(02){GTIN}(21)abc123"


def test_formats_of_full_code():
    f = formats(parse(f"{HEAD}Ab1cD2e{GS}8005012345{GS}93Ab1x"))
    assert f == {"ki": f"{HEAD}Ab1cD2e", "hri": f"(01){GTIN}(21)Ab1cD2e(8005)012345(93)Ab1x",
                 "full": f"{HEAD}Ab1cD2e{GS}8005012345{GS}93Ab1x", "brackets": f"(01){GTIN}(21)Ab1cD2e",
                 "escaped": f"{HEAD}Ab1cD2e\\u001d8005012345\\u001d93Ab1x",
                 "base64": "MDEwNDYwMTIzNDU2Nzg5MzIxQWIxY0QyZR04MDA1MDEyMzQ1HTkzQWIxeA=="}


@pytest.mark.parametrize("ai", [a for a in AI if a not in ("00", "01", "02", "21")])
def test_formats_keep_every_ai(ai):
    value = "1" * (AI[ai] or 5)
    f = formats(parse(f"(01){GTIN}(21)abc123({ai}){value}"))
    assert f["hri"] == f"(01){GTIN}(21)abc123({ai}){value}" and f["full"] == f"{HEAD}abc123{GS}{ai}{value}"
