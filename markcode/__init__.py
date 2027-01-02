"""markcode — разбор и проверка кодов маркировки «Честного знака» (GS1 DataMatrix) без обращения к ЧЗ."""
from .batch import cis_of, parse_gtin, parse_gtins, parse_many, split_glued, to_hri
from .core import AI, AI_NAMES, GS, SERIAL_LENGTHS, CodeError, clean, formats, gs1_check_ok, lead_fnc1, parse
from .label import DEFECTS, check_label

__version__ = "0.4.1"
__all__ = ["AI", "AI_NAMES", "DEFECTS", "GS", "SERIAL_LENGTHS", "CodeError", "check_label", "cis_of", "clean", "formats",
           "gs1_check_ok", "lead_fnc1", "parse", "parse_gtin", "parse_gtins", "parse_many", "split_glued", "to_hri"]
