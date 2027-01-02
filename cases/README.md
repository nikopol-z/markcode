# Общий набор примеров / Shared test cases

`cases.json` — эталон разбора кодов маркировки: что подаём на вход и что должно получиться.
Его прогоняют все реализации (Python — `tests/test_cases.py`; другие языки — своим раннером),
чтобы разбор везде совпадал. Все коды выдуманные.

Нашли ошибку в разборе — сначала добавьте сюда пример, который её воспроизводит, потом исправляйте код.

## Формат

```json
{"version": 1, "cases": [
  {"id": "ki_full_gs", "description": "…", "input": "01…21…\u001d91…\u001d92…",
   "serial_len": 13, "source": "camera",
   "expect": {"kind": "ki", "gtin": "…", "serial": "…", "cis": "…", "tail": {"91": "…", "92": "…"},
              "crypto": true, "certain": true, "ok": true, "candidates": ["…"], "fnc1": "GS"}}
]}
```

- `input` — строка как её отдаёт сканер/камера/вставка; GS — символ U+001D (в JSON `\u001d`).
- `serial_len`, `source` — необязательные параметры разбора (известная длина серийного номера; `camera`).
- `expect` — сравниваются только перечисленные поля:
  - `kind`: `ki` (код идентификации), `kitu`, `sscc`, `ean`, `tobacco_pack`, `unknown`;
  - `cis` — КИ без криптохвоста (`01<GTIN>21<серийный>`), для SSCC всегда `00` + 18 цифр; пусто, если не получен;
  - `tail` — элементы хвоста по AI (`91`, `92`, `93`, `8005`, `3103`…; у пачки сигарет — `МРЦ`, `код`);
  - `certain` — граница серийного номера определена однозначно; иначе варианты в `candidates`;
  - `ok` — код корректен и без проблем.

## Format (EN)

`cases.json` is the reference for parsing Russian "Chestny ZNAK" marking codes (GS1 DataMatrix): input string →
expected fields. Every implementation runs it. `input` uses U+001D as GS. Only the fields listed in `expect`
are compared. All codes are fictitious.

## labels.json — ошибки печати этикетки

Содержимое DataMatrix, прочитанное с изображения, → что напечатано неверно и каким код должен быть (`check_label`).

- `gs1` — был ли в символе ведущий FNC1; `null` — неизвестно.
- `defects` — ошибки, общие для всех вариантов: `no_fnc1`, `brackets`, `no_gs`, `gs_text`, `prefix`, `no_crypto`, `bad_tail`.
- `variants` — варианты кода, вероятные первыми: `cis` (по нему верный вариант ищут в ЧЗ), свои `defects` и `fixed` —
  полный код с GS для печати; пусто, если собрать его не из чего.

EN: defects of a printed label. `gs1` tells whether the symbol had a leading FNC1 (`null` — unknown); `fixed` is the full
code to print as a GS1 DataMatrix, empty if it cannot be rebuilt.
