"""Несколько кодов сразу, GTIN из штрихкода, КИ из полного кода. Все коды выдуманные."""
import pytest

from markcode import GS, CodeError, cis_of, parse_gtin, parse_gtins, parse_many, split_glued, to_hri

K1 = "0104600000000015" + "21" + "ABCDEFGHIJKLM"   # серийный 13 символов (обувь, легпром)
K2 = "0104600000000022" + "21" + "NNNNNNNNNNNNN"
KM = "0104600000000039" + "21" + "mlk123"          # молоко: серийный 6 символов
TAIL88 = "91EE06" + GS + "92" + "a" * 88
TAIL44 = "91EE06" + GS + "92" + "b" * 44


def test_parse_many_lines_and_garbage():
    ok, bad = parse_many(f"{K1}{GS}{TAIL88}\n\nмусор\r\n{KM}{GS}93abCD\n")
    assert [p["cis"] for p in ok] == [K1, KM] and bad == ["мусор"]
    assert all(p["ok"] for p in ok)


def test_parse_many_does_not_split_on_gs():
    # str.splitlines() считает GS переводом строки — код не должен развалиться на части
    ok, bad = parse_many(K1 + GS + TAIL44)
    assert len(ok) == 1 and not bad and ok[0]["tail"]["92"] == "b" * 44


def test_glued_scans_are_split():
    line = K1 + TAIL88.replace(GS, "") + K2 + TAIL44.replace(GS, "")
    assert split_glued(line) == [K1 + TAIL88.replace(GS, ""), K2 + TAIL44.replace(GS, "")]
    ok, bad = parse_many(line)
    assert [p["cis"] for p in ok] == [K1, K2] and not bad


def test_without_gs_tail_cut_from_right():
    ok, _ = parse_many("\n".join([K1 + TAIL88.replace(GS, ""), K2 + TAIL44.replace(GS, ""), KM + "93abCD",
                                  KM + "93abCD3103001250"]))
    assert [p["cis"] for p in ok] == [K1, K2, KM, KM]
    assert ok[3]["tail"] == {"93": "abCD", "3103": "001250"}
    # хвост есть, а GS нет — касса такой код не примет: это проблема, но КИ получен
    assert all(not p["ok"] for p in ok)


def test_known_codes_resolve_ambiguous_boundary():
    code = "0104600000000015" + "21" + "abcdefg93wxyz"   # серийный 13 или серийный 7 + 93(4)
    ok, _ = parse_many(code)
    assert not ok[0]["certain"]
    ok, _ = parse_many(code, known={"0104600000000015" + "21" + "abcdefg"})
    assert ok[0]["cis"].endswith("21abcdefg") and ok[0]["tail"] == {"93": "wxyz"} and ok[0]["certain"]
    ok, _ = parse_many(code, serial_len=13)
    assert ok[0]["cis"] == code and ok[0]["certain"]


def test_parse_many_rejects_ean_and_sscc():
    ok, bad = parse_many("4601234567893\n00146012345678901236")
    assert not ok and len(bad) == 2


def test_cis_of():
    assert cis_of(K1 + GS + TAIL88) == K1
    assert cis_of(f"(01)04600000000015(21)ABCDEFGHIJKLM(91)EE06(92)xyz") == K1
    with pytest.raises(CodeError):
        cis_of("hello")
    with pytest.raises(CodeError):
        cis_of("0104600000000015" + "21" + "abcdefg93wxyz")      # граница неоднозначна
    assert cis_of("0104600000000015" + "21" + "abcdefg93wxyz", serial_len=7) == "0104600000000015" + "21" + "abcdefg"


def test_to_hri():
    assert to_hri(K1 + GS + TAIL44) == "(01)04600000000015(21)ABCDEFGHIJKLM(91)EE06(92)" + "b" * 44
    assert to_hri(KM + GS + "93abCD" + GS + "3103001250") == "(01)04600000000039(21)mlk123(93)abCD(3103)001250"
    with pytest.raises(CodeError):
        to_hri("4601234567893")


def test_parse_gtin_variants_and_check_digit():
    assert parse_gtin("4601234567893") == "04601234567893"           # EAN-13
    assert parse_gtin("]E04601234567893") == "04601234567893"        # с префиксом сканера
    assert parse_gtin("96385074") == "00000096385074"                # EAN-8
    assert parse_gtin("036000291452") == "00036000291452"            # UPC-A
    assert parse_gtin("4601234567890") is None                       # неверная контрольная цифра
    assert parse_gtin(KM + GS + "93abCD") == "04600000000039"         # код маркировки
    assert parse_gtin("(01)04600000000039(21)abc") == "04600000000039"
    assert parse_gtin("]d2" + GS + K1 + GS + TAIL44) == "04600000000015"
    ok, bad = parse_gtins("4601234567893\n4601234567893\n\nмусор\n4600000000053")
    assert ok == ["04601234567893", "04601234567893", "04600000000053"] and bad == ["мусор"]


def test_cis_of_rejects_bad_gtin_check_digit():
    with pytest.raises(CodeError):
        cis_of("0104601234567890" + "21" + "abc")


def test_long_glued_line_is_fast():
    import time
    t = time.perf_counter()
    split_glued("01046012345678932191" * 5000)
    assert time.perf_counter() - t < 1.0


def test_parse_gtin_russian_layout_with_prefix():
    assert parse_gtin("ъв2" + K1) == "04600000000015"


def test_parse_gtin_ean_with_russian_prefix():
    assert parse_gtin("ъУ04601234567893") == "04601234567893"


def test_to_hri_of_whole_string_kitu_needs_gs():
    import pytest
    from markcode import CodeError
    from markcode.batch import to_hri
    with pytest.raises(CodeError):          # без GS границы переменных AI не определить
        to_hri("01" + "04601234567893" + "17311120" + "21ABC123")
