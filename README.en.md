# markcode

[Русский](README.md)

Parse and validate Russian "Chestny ZNAK" (Честный знак) product marking codes (GS1 DataMatrix) in Python — offline,
no dependencies.

Generic GS1 parsers handle the standard but break on what real scanners, 1C and spreadsheets produce. markcode handles:

- codes with GS (`\x1d`) separators or a leading FNC1;
- **codes with GS lost** by keyboard-wedge scanners: the serial number boundary is found from the crypto tail on the
  right (`91`+`92`, `93`, `8005`+`93`, `93`+`3103`); ambiguous splits are returned as `candidates`;
- **1C bracket notation** `(01)…(21)…(91)…(92)…`, including brackets inside the serial number;
- GS written as text: `<GS>`, `{GS}`, `\x1d`, `\u001d`, `␝`, `<FNC1>`…;
- codes typed by a scanner in the **Russian keyboard layout**;
- scanner symbology prefixes `]d2`, `]C1`, `]Q3`;
- KITU (`02`), SSCC (`00`), GS1-128 package labels ((00)(02)(37)… — by SSCC; a KITU registered as a GS1-128 string — the whole string in `full` and `candidates`), EAN-13/EAN-8/UPC-A/GTIN-14, cigarette packs (29 chars, no AIs);
- glued scans and pasted lists.

It also explains what's wrong: bad GTIN check digit, incomplete tail, wrong `92` length, scanner not sending GS or
FNC1, label printed as plain DataMatrix instead of GS1 DataMatrix. Messages are in Russian.

## Install

```bash
pip install "markcode @ git+https://github.com/nikopol-z/markcode@v0.3.0"
pip install "markcode[image] @ git+https://github.com/nikopol-z/markcode@v0.3.0"   # photo/PDF reading, DataMatrix PNG
pip install "markcode[photo] @ git+https://github.com/nikopol-z/markcode@v0.3.0"   # + restoring codes from bad photos (numpy)
```

## Usage

```python
import markcode

p = markcode.parse("(01)04601234567893(21)5E-Jab'cd;SQ\"(91)EE12(92)C1zyBOaNmZ0zQlCy7reXXXXXXJWATR/CXWVk0xQtdsw=")
p["cis"], p["tail"], p["ok"]
markcode.formats(p)                 # ki, full (with GS), hri, brackets (1C), escaped, base64
ok, bad = markcode.parse_many(text)
markcode.cis_of(full_code); markcode.to_hri(full_code); markcode.parse_gtin("4601234567893")
```

## Shared test cases

[`cases/cases.json`](cases/README.md): input → expected fields. Run it from any language to keep implementations
consistent.

## Not included

No requests to Chestny ZNAK / SUZ APIs, no keys or crypto: only the code format is checked.

## License

[Apache-2.0](LICENSE). "Chestny ZNAK" is a trademark of CRPT; this project is not affiliated with it.
All codes in tests and examples are fictitious.
