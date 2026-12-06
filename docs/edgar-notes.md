# FilingLens — notatki o danych z EDGAR

Szkic. Opis API (`company_tickers.json`, `submissions`, `companyfacts`) dojdzie w przyroście 0.4.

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
