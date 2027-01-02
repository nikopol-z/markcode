"""Разбор одного кода: форматы ввода, хвосты, диагностика сканера. Все коды выдуманные."""
from markcode import GS, clean, formats, gs1_check_ok, parse

GTIN = "04601234567893"           # корректная контрольная цифра
SER13 = "5E-Jab'cd;SQ\""          # 13 символов, с кавычками и ;
SIG44 = "C1zyBOaNmZ0zQlCy7reXXXXXXJWATR/CXWVk0xQtdsw="
assert len(SER13) == 13 and len(SIG44) == 44


def full_gs():
    return f"01{GTIN}21{SER13}{GS}91EE12{GS}92{SIG44}"


def test_gtin_check_digit():
    assert gs1_check_ok(GTIN)
    assert not gs1_check_ok("04601234567890")


def test_full_code_with_gs():
    p = parse(full_gs())
    assert p["kind"] == "ki" and p["ok"] and p["certain"]
    assert p["cis"] == f"01{GTIN}21{SER13}"
    assert p["tail"] == {"91": "EE12", "92": SIG44}
    assert p["crypto"] and p["gs"]


def test_full_code_without_gs_is_split_but_flagged():
    p = parse(f"01{GTIN}21{SER13}91EE1292{SIG44}")
    assert p["cis"] == f"01{GTIN}21{SER13}"
    assert p["tail"]["92"] == SIG44
    assert any("сканер их не передаёт" in x for x in p["problems"])


def test_fnc1_prefix_and_symbology():
    p = parse("]d2" + GS + full_gs())
    assert p["cis"] == f"01{GTIN}21{SER13}" and p["ok"]


def test_gs_as_text():
    for t in ("<GS>", "{GS}", "\\x1d", "\\u001d", "␝"):
        p = parse(f"01{GTIN}21{SER13}{t}91EE12{t}92{SIG44}")
        assert p["ok"] and p["tail"]["91"] == "EE12", t


def test_brackets_from_1c():
    p = parse(f"(01){GTIN}(21){SER13}(91)EE12(92){SIG44}")
    assert p["input"].startswith("запись со скобками")
    assert p["cis"] == f"01{GTIN}21{SER13}" and p["tail"]["92"] == SIG44


def test_brackets_with_paren_inside_serial():
    p = parse(f"(01){GTIN}(21)5(c7,Vab(cdefg")
    assert p["serial"] == "5(c7,Vab(cdefg"


def test_identification_code_only():
    p = parse(f"01{GTIN}21{SER13}")
    assert p["kind"] == "ki" and p["ok"] and not p["crypto"]
    assert any("без криптохвоста" in x for x in p["notes"])


def test_twenty_char_serial_radio():
    # радиоэлектроника: серийный 20 символов, без хвоста
    p = parse("010460000000001521eeRmx!U'wlI2IdKsLofY")
    assert p["gtin"] == "04600000000015" and len(p["serial"]) == 20 and p["certain"]


def test_milk_short_tail_without_gs():
    p = parse(f"01{GTIN}21abc12393Ab1x")
    assert p["serial"] == "abc123" and p["tail"] == {"93": "Ab1x"}


def test_milk_weight_with_gs():
    p = parse(f"01{GTIN}21abc123{GS}93Ab1x{GS}3103000450")
    assert p["tail"] == {"93": "Ab1x", "3103": "000450"}


def test_ambiguous_without_gs_gives_candidates_and_known_length_resolves():
    # 13 символов, которые можно прочесть и как серийный 7 + хвост 93(4)
    code = f"01{GTIN}21abcdefg93wxyz"
    p = parse(code)
    assert not p["certain"] and len(p["candidates"]) == 2
    assert parse(code, serial_len=13)["serial"] == "abcdefg93wxyz"
    assert parse(code, serial_len=7)["tail"] == {"93": "wxyz"}


def test_russian_layout_is_fixed():
    # «5E-Jab'cd;SQ"» при русской раскладке сканер печатает как «5У-Офиэвж ЫЙЭ» (без пробела)
    en = f"01{GTIN}21qwerty1"
    ru = en.translate(str.maketrans("qwerty", "йцукен"))
    p = parse(ru)
    assert p["cis"] == en
    assert any("раскладк" in x for x in p["fixes"])


def test_russian_layout_punctuation():
    s, fixes = clean("01" + GTIN + "21ab" + "э" + "ж" + "." + "Э")
    assert s.endswith("ab';/\"")


def test_kitu():
    p = parse("020460000000002221293720")
    assert p["kind"] == "kitu" and p["gtin"] == "04600000000022" and p["serial"] == "293720"


def test_sscc():
    p = parse("00146012345678901236")
    assert p["kind"] == "sscc"


def test_sscc_cis_does_not_depend_on_input():
    for raw in (SSCC, f"00{SSCC}", f"(00){SSCC}", f"]C100{SSCC}", f"(00){SSCC}(10)L1", f"00{SSCC}10L1{GS}3740"):
        p = parse(raw)
        assert p["ok"] and p["cis"] == f"00{SSCC}" and formats(p) == {"ki": f"00{SSCC}"}, raw


def test_ean13():
    p = parse("4601234567893")
    assert p["kind"] == "ean" and p["gtin"] == "04601234567893" and p["ok"]
    assert not parse("4601234567890")["ok"]


def test_tobacco_pack():
    p = parse(f"{GTIN}Ab-cD1e0123AbCd")
    assert p["kind"] == "tobacco_pack" and p["serial"] == "Ab-cD1e"


def test_garbage():
    p = parse("привет мир")
    assert not p["ok"] and p["kind"] == "unknown"


def test_quotes_and_spaces_removed():
    p = parse(f'"01{GTIN}21{SER13}"')
    assert p["cis"] == f"01{GTIN}21{SER13}"


def test_bad_signature_length():
    p = parse(f"01{GTIN}21{SER13}{GS}91EE12{GS}92short")
    assert not p["ok"] and any("92" in x for x in p["problems"])


def test_formats():
    f = formats(parse(full_gs()))
    assert f["ki"] == f"01{GTIN}21{SER13}"
    assert f["full"] == full_gs()
    assert f["brackets"] == f"(01){GTIN}(21){SER13}"          # для 1С — без криптохвоста
    assert f["hri"] == f"(01){GTIN}(21){SER13}(91)EE12(92){SIG44}"
    assert "\\u001d" in f["escaped"] and GS not in f["escaped"]
    assert parse(f["brackets"])["cis"] == f["ki"]   # туда и обратно


def test_leading_fnc1():
    # камера: ведущий FNC1 приходит как GS — есть; без него — дефект этикетки
    p = parse(GS + full_gs(), source="camera")
    assert p["fnc1"] == "GS" and p["ok"] and not p["hints"]
    p = parse(full_gs(), source="camera")
    assert p["fnc1"] == "" and not p["ok"] and any("FNC1" in x for x in p["problems"])
    # сканер: префикс ]d2 — есть; без признака — проверить нельзя, но это не ошибка
    p = parse("]d2" + full_gs())
    assert p["fnc1"] == "]d2" and p["ok"]
    p = parse(full_gs())
    assert p["fnc1"] == "" and p["ok"] and any("FNC1" in x for x in p["hints"])
    # запись 1С со скобками — FNC1 не оценивается
    assert parse(f"(01){GTIN}(21){SER13}")["fnc1"] is None



# ----- замечания ревью 0.1.0 -----

def test_lost_gs_between_91_and_92_is_restored():
    p = parse(f"01{GTIN}21{SER13}{GS}91EE1292{SIG44}")
    assert p["tail"] == {"91": "EE12", "92": SIG44} and p["crypto"]
    p = parse(f"01{GTIN}21abc123{GS}93Ab1x3103000450")
    assert p["tail"] == {"93": "Ab1x", "3103": "000450"}


def test_serial_longer_than_20_is_a_problem():
    p = parse(f"01{GTIN}21" + "A" * 30)
    assert not p["ok"] and any("20" in x for x in p["problems"])


def test_fixed_length_ai_wrong_length_or_not_digits():
    p = parse(f"(01){GTIN}(21)ABC(17)25")
    assert not p["ok"] and any("(17)" in x for x in p["problems"])
    p = parse(f"(01){GTIN}(21)ABC(3103)00045x")
    assert not p["ok"] and any("(3103)" in x for x in p["problems"])


def test_repeated_ai_is_a_problem():
    p = parse(f"(01){GTIN}(21)ABC(21)DEF")
    assert not p["ok"] and any("(21)" in x for x in p["problems"])


def test_known_serial_len_mismatch_is_not_certain():
    p = parse(f"01{GTIN}21ABCDEF", serial_len=3)
    assert not p["certain"] and any("3" in x for x in p["notes"])


def test_unicode_digits_do_not_crash():
    assert not gs1_check_ok("²" * 14)
    assert not gs1_check_ok("٤٦٠١٢٣٤٥٦٧٨٩٣")
    p = parse("²" * 14)
    assert not p["ok"]
    p = parse("01" + "٠٤٦٠١٢٣٤٥٦٧٨٩٣" + "21abc")
    assert not p["ok"]


def test_russian_layout_with_symbology_prefix():
    # префикс ]d2 при русской раскладке сканер печатает как «ъв2»
    en = f"01{GTIN}21qwerty1"
    ru = en.translate(str.maketrans("qwerty", "йцукен"))
    p = parse("ъв2" + ru)
    assert p["cis"] == en, p["problems"]
    assert any("]d2" in x for x in p["fixes"])


def test_sscc_with_junk_is_not_ok():
    p = parse(f"00146012345678901236{GS}XYZ")
    assert p["kind"] == "sscc" and not p["ok"]


def test_ki_with_ai00_stays_ki():
    p = parse(f"01{GTIN}21{SER13}{GS}00146012345678901236")
    assert p["kind"] == "ki" and p["cis"] == f"01{GTIN}21{SER13}"


def test_gs_typed_in_russian_layout_inside_serial_is_not_a_separator():
    # «<GS>» в русской раскладке — «БПЫЮ»; внутри серийного номера это текст, а не разделитель (как и до 0.1.2)
    p = parse(f"01{GTIN}21ФБПЫЮ10ДЩЕ{GS}931234")
    assert "10" not in p["tail"]


def test_russian_prefix_does_not_translate_ascii_code():
    code = f"01{GTIN}21A.B,C/D?E;F{GS}91EE12{GS}92" + "A/" + "A" * 42
    p = parse("ъв2" + code)
    assert p["serial"] == "A.B,C/D?E;F" and p["tail"]["92"].startswith("A/")


def test_russian_prefix_counts_as_fnc1():
    p = parse(f"ъв201{GTIN}21йцукен1", source="camera")
    assert p["fnc1"] == "]d2"


def test_ki_with_bad_sscc_check_digit_is_not_ok():
    p = parse(f"01{GTIN}21ABC123{GS}00146012345678901237")
    assert not p["ok"]


def test_sscc_with_extra_elements_is_not_ok():
    assert not parse("(00)146012345678901236(92)x")["ok"]


def test_formats_keep_ai00():
    p = parse(f"(01){GTIN}(21)ABC123(00)146012345678901236")
    assert "(00)146012345678901236" in formats(p)["hri"]


def test_code_with_both_sscc_and_gtin_is_ok():
    # GS1 разрешает (00) вместе с (01): логистическая единица, которая сама торговая единица
    p = parse("(00)146012345678901236(01)04601234567893(21)ABC123")
    assert p["ok"] and p["kind"] == "ki"


SSCC = "146012345678901236"
# КИТУ в формате GS1-128 (выдуманные значения): этикетка коробки с количеством, партией и сроком
KITU_FULL = f"01{GTIN}17311120" + "10ABC123" + "3700010" + "2100085"


def test_kitu_gs1_128_with_gs_offers_whole_string_first():
    p = parse(f"01{GTIN}17311120" + f"10ABC123{GS}3700010{GS}2100085")
    assert p["candidates"][0] == KITU_FULL
    assert f"01{GTIN}2100085" in p["candidates"]
    assert p["full"] == KITU_FULL


def test_kitu_gs1_128_without_gs_is_whole_string():
    p = parse(KITU_FULL)
    assert p["kind"] == "kitu" and p["cis"] == KITU_FULL and p["ok"]


def test_ki_with_crypto_tail_has_no_whole_string_candidate():
    p = parse(f"01{GTIN}21{SER13}{GS}91EE12{GS}92{SIG44}")
    assert p["candidates"] == [] and p["full"] == ""


def test_pallet_label_gs1_128_is_sscc():
    p = parse(f"(00){SSCC}(02){GTIN}(37)40(10)L1(17)311120")
    assert p["kind"] == "sscc" and p["ok"] and p["cis"] == f"00{SSCC}"
    assert p["tail"] == {"02": GTIN, "37": "40", "10": "L1", "17": "311120"}
    assert p["candidates"] == [f"00{SSCC}", f"00{SSCC}02{GTIN}3740" + "10L117311120"]


def test_sscc_with_order_number_is_ok():
    assert parse(f"(00){SSCC}(400)ZAKAZ-1")["ok"]


def test_formats_of_whole_string_kitu_is_just_the_code():
    assert formats(parse(KITU_FULL)) == {"ki": KITU_FULL}


def test_crypto_code_without_gs_is_not_whole_string_kitu():
    p = parse(f"01{GTIN}17311120" + "21ABC123" + "93ABCD")
    assert not p["ok"]


def test_incomplete_crypto_tail_gives_no_whole_string():
    p = parse(f"01{GTIN}21ABC123{GS}3740{GS}91EE12")
    assert p["full"] == "" and p["candidates"] == []


def test_formats_keep_logistic_ais():
    p = parse(f"01{GTIN}21ABC123{GS}400ZAKAZ")
    f = formats(p)
    assert "(400)ZAKAZ" in f["hri"] and f"{GS}400ZAKAZ" in f["full"]


# GS потерян только после серийного номера, дальше разделители на месте: хвост не должен прилипнуть к серийному

def test_lost_gs_between_serial_and_8005():
    for n in (6, 7, 8):
        serial = "Ab1cD2eF"[:n]
        code = f"01{GTIN}21{serial}8005012345{GS}93Xy1z"
        p = parse(code)
        assert p["cis"] == f"01{GTIN}21{serial}" and p["tail"] == {"8005": "012345", "93": "Xy1z"} and p["ok"]
        assert p["fixes"] == ["восстановлен GS между 21 и 8005"]
        # длину подтвердить нечем: вызывающая сторона может проверить в ЧЗ оба варианта
        assert not p["certain"] and p["candidates"] == [p["cis"], f"{p['cis']}8005012345"]
        known = parse(code, serial_len=n)
        assert known["cis"] == p["cis"] and known["certain"] and known["candidates"] == []
        assert not parse(code, serial_len=n + 1)["certain"]


def test_lost_gs_between_serial_and_93_before_weight():
    for serial in ("Ab1cD2", "Ab1cD2e"):
        code = f"01{GTIN}21{serial}93Xy1z{GS}3103000450"
        p = parse(code)
        assert p["cis"] == f"01{GTIN}21{serial}" and p["tail"] == {"93": "Xy1z", "3103": "000450"} and p["ok"]
        assert not p["certain"] and p["candidates"] == [p["cis"], f"{p['cis']}93Xy1z"]
        assert parse(code, serial_len=len(serial))["certain"]


def test_known_length_beats_usual_length():
    code = f"01{GTIN}21ABCDEFGHIJ8005012345{GS}93Xy1z"        # 10 + 8005 + МРЦ = 20, обычная длина
    assert parse(code)["serial"] == "ABCDEFGHIJ8005012345"
    p = parse(code, serial_len=10)
    assert p["serial"] == "ABCDEFGHIJ" and p["tail"]["8005"] == "012345" and p["certain"]


def test_serial_that_only_looks_like_a_tail_is_kept():
    def serial(code, **kw):
        p = parse(code, **kw)
        assert p["fixes"] == []
        return p["serial"]
    assert serial(f"01{GTIN}21abc8005012345{GS}93Xy1z") == "abc8005012345"                 # 13 символов, обычная длина
    assert serial(f"01{GTIN}21Ab1cD2e8005012345{GS}93Xy1z", serial_len=17) == "Ab1cD2e8005012345"  # длина известна
    assert serial(f"01{GTIN}21Ab1cD2e8005012345{GS}91EE12{GS}92{SIG44}") == "Ab1cD2e8005012345"    # хвост другой группы
    assert serial(f"01{GTIN}21Ab1cD2e8005012345") == "Ab1cD2e8005012345"                   # за ним ничего нет
    assert serial(f"(01){GTIN}(21)Ab1cD2e8005012345(93)Xy1z") == "Ab1cD2e8005012345"       # границы заданы скобками
    assert serial(f"01{GTIN}21Ab1cD293Xy1z{GS}93Ab1x{GS}3103000450") == "Ab1cD293Xy1z"     # 93 уже есть
    assert serial(f"01{GTIN}21Ab1cD293Xy1z{GS}3103000450", serial_len=12) == "Ab1cD293Xy1z"
