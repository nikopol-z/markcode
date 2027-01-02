# markcode

[English](README.en.md)

Разбор и проверка кодов маркировки «Честного знака» (GS1 DataMatrix) на Python — без обращения к ЧЗ и без
зависимостей.

Обычные GS1-парсеры понимают стандарт, но ломаются на том, что реально приходит со сканера, из 1С и из Excel.
markcode разбирает именно такие строки:

- код с разделителями GS (`\x1d`) или ведущим FNC1, как его отдаёт камера или настроенный сканер;
- **код без GS** — сканер в режиме клавиатуры их теряет; граница серийного номера находится по криптохвосту
  справа (`91`+`92`, `93`, `8005`+`93`, `93`+`3103`), а если вариантов несколько — они возвращаются в `candidates`;
- **запись 1С со скобками** `(01)…(21)…(91)…(92)…`, в том числе со скобкой внутри серийного номера;
- GS, записанный текстом: `<GS>`, `{GS}`, `\x1d`, `\u001d`, `␝`, `<FNC1>`…;
- код, набранный сканером при **русской раскладке** (`й` → `q`, `э` → `'`, `ж` → `;`…);
- префиксы символики сканера `]d2`, `]C1`, `]Q3`;
- КИТУ (`02`), SSCC (`00`), этикетка упаковки GS1-128 ((00)(02)(37)… — по SSCC; КИТУ строкой GS1-128 — вся строка в `full` и `candidates`), EAN-13/EAN-8/UPC-A/GTIN-14, пачка сигарет (29 символов без AI);
- склеенные в одну строку сканы и вставка списком.

И подсказывает, что не так: неверная контрольная цифра GTIN, неполный хвост, подпись `92` не той длины,
сканер не передаёт GS или FNC1, код напечатан как обычный DataMatrix вместо GS1 DataMatrix.

## Установка

```bash
pip install "markcode @ git+https://github.com/nikopol-z/markcode@v0.4.1"
# с чтением кодов с фото/PDF и печатью DataMatrix:
pip install "markcode[image] @ git+https://github.com/nikopol-z/markcode@v0.4.1"
# то же и восстановление кодов с плохих фото (numpy):
pip install "markcode[photo] @ git+https://github.com/nikopol-z/markcode@v0.4.1"
```

Python 3.10+.

## Примеры

```python
import markcode

p = markcode.parse("(01)04601234567893(21)5E-Jab'cd;SQ\"(91)EE12(92)C1zyBOaNmZ0zQlCy7reXXXXXXJWATR/CXWVk0xQtdsw=")
p["kind"]      # 'ki'
p["cis"]       # '0104601234567893215E-Jab\'cd;SQ"'   — КИ без криптохвоста
p["tail"]      # {'91': 'EE12', '92': 'C1zy…'}
p["ok"]        # True
p["problems"]  # []

markcode.formats(p)   # {'ki', 'full' (с GS), 'hri' (скобки с хвостом), 'brackets' (для 1С), 'escaped', 'base64'}

# GS потерян, граница серийного номера неоднозначна
p = markcode.parse("010460123456789321abcdefg93wxyz")
p["certain"], p["candidates"]       # False, ['…21abcdefg', '…21abcdefg93wxyz']
markcode.parse("010460123456789321abcdefg93wxyz", serial_len=7)["tail"]   # {'93': 'wxyz'}

# вставка списком
ok, bad = markcode.parse_many(text)        # разобранные коды и нераспознанные строки
markcode.cis_of(full_code)                 # короткий КИ или CodeError
markcode.to_hri(full_code)                 # '(01)…(21)…(91)…(92)…'
markcode.parse_gtin("4601234567893")       # '04601234567893' (None при неверной контрольной цифре)

# markcode[image]
from markcode.image import decode_file, datamatrix_png
decode_file(open("label.pdf", "rb").read(), "label.pdf")   # полные коды с GS
datamatrix_png(full_code)                                   # PNG с GS1 DataMatrix (проверяется обратным чтением)
```

### Ошибки печати этикетки

```python
from markcode import DEFECTS, check_label
r = read_photo(data)
res = check_label(r.codes[0], r.gs1.get(r.codes[0]))   # содержимое DataMatrix и был ли в нём ведущий FNC1
res["defects"]        # ['no_fnc1', 'brackets']; тексты — в DEFECTS
res["variants"]       # [{'cis', 'defects', 'fixed'}]: несколько, если без GS граница серийного номера неоднозначна
if len(res["variants"]) == 1 and res["variants"][0]["fixed"]:     # вариантов несколько — верный тот, чей cis есть в ЧЗ
    datamatrix_png(res["variants"][0]["fixed"])        # верный GS1 DataMatrix; fixed пуст, если криптохвоста нет или он неполный
```

Только для кода, прочитанного с изображения. Скан и вставленный текст так проверять нельзя: GS и FNC1 теряют сканер и
мессенджеры, а этикетка исправна. Примеры для других языков — `cases/labels.json`.

### Плохие фото

```python
from markcode.image import read_photo, read_photos
r = read_photo(data)                       # секунды: zxing и повторы с обработкой снимка
if not r.codes and not r.sscc and r.suspect:   # не прочиталось, но участок, похожий на DataMatrix, есть
    r = read_photo(data, deep=True)        # до 45 с: разбор по сетке клеток
r = read_photos([data1, data2], gtin="…")  # не взялось: ещё одно фото того же кода и/или GTIN с этикетки, до 90 с
r.codes, r.sscc, r.restored                # restored — код восстановлен, попросите сверить
```

Разбор по сетке (`markcode/grid.py`) сам находит код на снимке, подгоняет сетку по опорным линиям символа,
определяет тёмные и светлые клетки и исправляет ошибки кодом Рида–Соломона. Если ошибок слишком много, сетка
уточняется по самому коду: рисуется ожидаемая картинка, и снимок подгоняется под неё, по кругу. Нейросетей и внешних сервисов нет.
Код отдаётся, только если коррекция сошлась с запасом и контрольная цифра GTIN верна. Замер на искусственно
испорченных снимках: `python tools/photo_bench.py`.

Результат `parse()` — словарь: `kind`, `cis`, `gtin`, `serial`, `tail`, `elements`, `crypto`, `certain`,
`candidates`, `fnc1`, `input` (как распознан ввод), `fixes` (что исправлено), `problems`, `notes`, `hints`, `ok`.

## Общий набор примеров

[`cases/cases.json`](cases/README.md) — эталон «вход → ожидаемый результат». Его можно прогнать в своей реализации
на любом языке (1С, C++, JS…), чтобы разбор совпадал. Нашли ошибку — сначала пример, потом исправление.

## Чего здесь нет

Запросов в ЧЗ / СУЗ / ГИС МТ, ключей и криптографии: библиотека проверяет только формат кода. Подлинность и статус
кода знает только «Честный знак».

## Лицензия

[Apache-2.0](LICENSE). «Честный знак» — товарный знак ООО «Оператор-ЦРПТ»; проект с ним не связан.
Все коды в тестах и примерах выдуманные.
