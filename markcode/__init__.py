"""markcode — разбор и проверка кодов маркировки «Честного знака» (GS1 DataMatrix) без обращения к ЧЗ."""
from .batch import cis_of, parse_gtin, parse_gtins, parse_many, split_glued, to_hri
from .core import AI, AI_NAMES, GS, SERIAL_LENGTHS, CodeError, clean, formats, gs1_check_ok, lead_fnc1, parse

__version__ = "0.1.3"
__all__ = ["AI", "AI_NAMES", "GS", "SERIAL_LENGTHS", "CodeError", "cis_of", "clean", "formats", "gs1_check_ok",
           "lead_fnc1", "parse", "parse_gtin", "parse_gtins", "parse_many", "split_glued", "to_hri"]
