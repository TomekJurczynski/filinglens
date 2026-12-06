# FilingLens — notatki o danych z EDGAR

Wnioski z ręcznego rozpoznania API SEC EDGAR (przyrost 0.4) i z sześciu raportów. Odpowiedzi API pobrał `scripts/probe_edgar.py` dla AAPL do `data/edgar_samples/` (poza Gitem); poniżej są tylko krótkie wycinki. Tagi sprawdzono tylko dla Apple; dla Walmarta i Costco zrobi to przyrost 3.4b.

## API SEC EDGAR

### Zasady dostępu

- **Limit:** do 10 zapytań na sekundę na adres IP. Skrypt odstępuje zapytania o 0,15 s; w aplikacji robi to ogranicznik tempa (3.4a).
- **User-Agent:** każde zapytanie musi mieć nagłówek z nazwą i adresem e-mail (`SEC_USER_AGENT`, tylko ASCII). Bez niego SEC odrzuca zapytania.
- **Zawartość:** odpowiedzi to JSON, bez uwierzytelniania i bez klucza API. Adres CIK ma 10 cyfr z zerami z przodu (`0000320193`).

### 1. `company_tickers.json`

- **URL:** `https://www.sec.gov/files/company_tickers.json` (ok. 790 KB, 10 341 spółek).
- **Struktura:** obiekt, którego klucze to numery `"0"`, `"1"`, …, a wartości to rekordy.
- **Przykład:** `{"cik_str": 320193, "ticker": "AAPL", "title": "Apple Inc."}`.
- **Do czego:** zamiana tickera na CIK. `cik_str` to liczba, więc przed użyciem w URL trzeba ją dopełnić do 10 cyfr.

### 2. `submissions`

- **URL:** `https://data.sec.gov/submissions/CIK0000320193.json` (ok. 160 KB).
- **Pola główne:** `cik`, `name`, `tickers`, `exchanges`, `sic`, `fiscalYearEnd` (np. `"0925"`, czyli MMDD, przybliżony koniec roku), `filings`.
- **`filings.recent`:** kolumny jako równoległe tablice o tej samej długości (do 1001 pozycji): `accessionNumber`, `filingDate`, `reportDate`, `form`, `primaryDocument`, `isInlineXBRL`, `size` i inne. Pozycję `i` czyta się jako `recent["form"][i]`, `recent["accessionNumber"][i]` itd.
- **`filings.files`:** lista dodatkowych plików ze starszymi zgłoszeniami (u Apple jedna pozycja z lat 1994–2015).
- **Przykład 10-K:** `form = "10-K"`, `accessionNumber = "0000320193-26-000026"`, `reportDate = "2026-09-26"`, `filingDate = "2026-11-03"`, `primaryDocument = "aapl-20260926.htm"`.
- **Adres raportu:** `https://www.sec.gov/Archives/edgar/data/{cik bez zer}/{accession bez myślników}/{primaryDocument}`.
- **Uwaga:** `fiscalYearEnd` jest przybliżony (Apple ma lata 52/53-tygodniowe), więc daty okresów bierzemy z `reportDate` i z pól `dei` raportu.

### 3. `companyfacts`

- **URL:** `https://data.sec.gov/api/xbrl/companyfacts/CIK0000320193.json` (ok. 3,9 MB, więc pobieramy raz i trzymamy w cache).
- **Ścieżka do liczby:** `facts` → taksonomia (`us-gaap`, `dei`, `ffd`) → tag → `units` → jednostka (`USD`) → lista wpisów. Tag ma też `label` i `description`.
- **Wpis:** `start` (tylko przepływy), `end`, `val`, `accn`, `fy`, `fp`, `form`, `filed`, `frame` (opcjonalne).

```json
{"start": "2025-09-28", "end": "2026-09-26", "val": 158063000000,
 "accn": "0000320193-26-000026", "fy": 2026, "fp": "FY",
 "form": "10-K", "filed": "2026-11-03", "frame": "CY2026"}
```

- **`fy` i `fp` opisują raport, nie okres liczby.** W raporcie z `accn = 0000320193-26-000026` wszystkie trzy lata `OperatingIncomeLoss` mają `fy = 2026`, choć kończą się 2024-09-28, 2025-09-27 i 2026-09-26. Okres rozpoznajemy po `start` i `end` (zasada niżej).
- **Brak wymiarów:** wpisy nie mają pól segmentu ani kraju, więc podziału przychodów według regionu nie weźmiemy z `companyfacts`. Takie dane są w tekście not.
- **Wpisów jest dużo:** `OperatingIncomeLoss` ma 237 wpisów (kwartały, lata, kolejne raporty). Filtrowanie jest obowiązkowe.

### Znaczniki XBRL dla pięciu pytań

Sprawdzone na `aapl_companyfacts.json`, wartości z raportu FY2026 (w USD).

| Pytanie z `analysis.md` | Tag (`us-gaap`) | Uwagi |
| --- | --- | --- |
| 1. Ryzyka operacyjne i łańcucha dostaw | — | Tekst Item 1A, bez liczb XBRL. |
| 2. Przychody | `RevenueFromContractWithCustomerExcludingAssessedTax` | 478 834 mln. `Revenues` ma u Apple tylko 11 starych wpisów, a `SalesRevenueNet` jest oznaczony jako przestarzały (2018). Kolejność kandydatów z 03 (7.1) jest więc właściwa. |
| 2. Zysk operacyjny | `OperatingIncomeLoss` | 158 063 mln. Zysk netto: `NetIncomeLoss` (132 175 mln). |
| 3. Dług długoterminowy | `LongTermDebtNoncurrent` oraz `LongTermDebtCurrent`; łącznie `LongTermDebt` | 68 208 mln + 9 906 mln = 78 114 mln, czyli `LongTermDebt` obejmuje część bieżącą. Papiery komercyjne to osobny tag `CommercialPaper` (1 997 mln). Spłata w ciągu roku: `LongTermDebtMaturitiesRepaymentsOfPrincipalInNextTwelveMonths` (9 991 mln). Dalsze terminy bierzemy z tekstu noty. |
| 3. Płynność | `CashAndCashEquivalentsAtCarryingValue` | 36 305 mln; opis płynności to tekst Item 7. |
| 4. Koncentracja geograficzna | — | Tekst i noty; `companyfacts` nie ma podziału na regiony. |
| 5. Nowe ryzyka i postępowania | — | Porównanie tekstu Item 1A i Item 3 dwóch raportów. |

### Wybór okresu

Zasada z `03-getting-started.md` (7.1), potwierdzona na danych Apple:

1. Filtruj `form == "10-K"` i `fp == "FY"`.
2. Przepływy (przychody, zyski, capex): `end` = koniec żądanego roku obrotowego, a `end − start` mieści się w 350–380 dniach.
3. Stany (gotówka, dług): `end` = koniec roku obrotowego, bez `start`.
4. Gdy ten sam okres występuje kilka razy (rok porównawczy w kolejnych raportach), bierz wpis z najnowszym `filed`.

## Uwagi dla parsera


Obserwacje z sześciu raportów z [data-sources.md](data-sources.md), do wykorzystania w przyroście 2.1.

- **Nagłówki Item w różnych formatach:** np. `Item 1A.`, `Item 1A—`, `ITEM 1A.`. Rozpoznawanie nie może zależeć od wielkości liter ani od znaku po numerze.
- **Spis treści:** w sprawdzonych plikach nagłówki Item 1A, 7 i 8 występują po dwa razy. Wystąpienie ze spisu treści trzeba pominąć.
- **Ukryte treści inline XBRL:** blok `ix:header` i elementy ze stylem `display:none` nie są częścią czytanego tekstu i nie mogą trafić do fragmentów.
- **Powtarzające się nagłówki i stopki stron:** np. „Apple Inc. | 2026 Form 10-K | 19” albo „Table of Contents” z numerem strony. Trzeba je usunąć, bo przecinają akapity i zaśmiecają fragmenty.
- **Elementy w linii a odstępy:** `ix:nonFraction`, `ix:nonNumeric`, `span` i podobne elementy nie mogą wprowadzać spacji. W źródle jest `$<ix:nonFraction>100</ix:nonFraction>&#160;million`, czyli tekst ma brzmieć „$100 million”, a nie „$ 100 million”. Zamiana każdego znacznika na spację psuje 6 z 65 cytatów z `qa_draft.jsonl`. Spacją rozdzielamy dopiero elementy blokowe (`p`, `div`, `tr`, `td`).
- **Zagnieżdżone znaczniki `ix:`:** wartość pola `dei` może zawierać w sobie inny element `ix:nonNumeric` (np. `dei:DocumentPeriodEndDate` w raporcie Walmarta obejmuje `dei:CurrentFiscalYearEndDate`). Tekst pola trzeba składać ze wszystkich elementów potomnych.

## Do ustalenia w etapie 1

### Cytaty-wiersze tabel

Table-row quotes: normalize once the HTML parser (stage 1) defines table text format.

6 cytatów w `evals/datasets/qa_draft.jsonl` to wiersze tabel zapisane z `|` między komórkami. Format zostawiamy bez zmian do czasu, aż parser HTML (etap 1) określi, jak tabela trafia do tekstu fragmentu.

| Pytanie | Dokument | Cytat |
| --- | --- | --- |
| q002 | wmt_10-K_2026 | `Operating income \| 29,825 \| 29,348 \| 27,012 \|` |
| q003 | wmt_10-K_2026 | `Balances as of January 31, 2026 \| $ \| 3,542 \| $ \| 34,624 \| $ \| 38,166 \|` |
| q003 | wmt_10-K_2026 | `Thereafter \| 23,255 \|` |
| q021 | wmt_10-K_2026 | `Operating income \| $ \| 5,103 \| $ \| 5,501 \| $ \| 4,909 \|` |
| q023 | wmt_10-K_2026 | `Total Capital Expenditures \| $ \| 26,642 \|` |
| q028 | wmt_10-K_2026 | `Operating income \| 29,825 \| 29,348 \| 27,012 \|` |

Obserwacja, nie decyzja: te cytaty odpowiadają zapisowi „każda komórka `<td>` kończy się ` | `”, łącznie z osobnymi komórkami dla `$`. Czy parser tak zapisze tabele, rozstrzyga etap 1. Gdy format się zmieni, cytaty trzeba przepisać, a runner (3.x) zgłosi je jako błąd, bo żaden fragment ich nie zawiera.
