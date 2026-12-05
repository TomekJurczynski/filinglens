# FilingLens — dane źródłowe

Raporty 10-K z publicznej bazy SEC EDGAR, pobrane 05.12.2026 do `data/raw/`. Katalog `data/` nie jest w Git.

## Spółki

| Spółka | Ticker | CIK | Rok obrotowy |
| --- | --- | --- | --- |
| Apple Inc. | AAPL | 0000320193 | 52/53 tygodnie, kończy się w ostatnią sobotę września |
| Walmart Inc. | WMT | 0000104169 | Rok kończy się 31 stycznia dla USA i Kanady, a pozostałe operacje zagraniczne są co do zasady raportowane według roku kalendarzowego z miesięcznym przesunięciem (do 31 grudnia). |
| Costco Wholesale Corp. | COST | 0000909832 | 52/53 tygodnie, kończy się w niedzielę najbliższą końca sierpnia |

CIK pochodzą z `https://www.sec.gov/files/company_tickers.json`.

## Pliki

Rok obrotowy pochodzi z pola `dei:DocumentFiscalYearFocus`, a koniec okresu i data złożenia z `submissions`.

| Plik | Spółka | Rok obrotowy | Koniec okresu | Złożony | Rozmiar (bajty) |
| --- | --- | --- | --- | --- | --- |
| `aapl_10-K_2025.html` | Apple Inc. | FY2025 | 27.09.2025 | 31.10.2025 | 1 520 319 |
| `aapl_10-K_2026.html` | Apple Inc. | FY2026 | 26.09.2026 | 03.11.2026 | 1 650 114 |
| `wmt_10-K_2025.html` | Walmart Inc. | FY2025 | 31.01.2025 | 14.03.2025 | 2 335 189 |
| `wmt_10-K_2026.html` | Walmart Inc. | FY2026 | 31.01.2026 | 13.03.2026 | 2 324 092 |
| `cost_10-K_2025.html` | Costco Wholesale Corp. | FY2025 | 31.08.2025 | 08.10.2025 | 1 439 073 |
| `cost_10-K_2026.html` | Costco Wholesale Corp. | FY2026 | 30.08.2026 | 07.10.2026 | 1 456 595 |

## Linki

| Plik | Accession number | Adres w EDGAR |
| --- | --- | --- |
| `aapl_10-K_2025.html` | `0000320193-25-000079` | [dokument](https://www.sec.gov/Archives/edgar/data/320193/000032019325000079/aapl-20250927.htm) |
| `aapl_10-K_2026.html` | `0000320193-26-000026` | [dokument](https://www.sec.gov/Archives/edgar/data/320193/000032019326000026/aapl-20260926.htm) |
| `wmt_10-K_2025.html` | `0000104169-25-000021` | [dokument](https://www.sec.gov/Archives/edgar/data/104169/000010416925000021/wmt-20250131.htm) |
| `wmt_10-K_2026.html` | `0000104169-26-000055` | [dokument](https://www.sec.gov/Archives/edgar/data/104169/000010416926000055/wmt-20260131.htm) |
| `cost_10-K_2025.html` | `0000909832-25-000101` | [dokument](https://www.sec.gov/Archives/edgar/data/909832/000090983225000101/cost-20250831.htm) |
| `cost_10-K_2026.html` | `0000909832-26-000093` | [dokument](https://www.sec.gov/Archives/edgar/data/909832/000090983226000093/cost-20260830.htm) |

## Sumy kontrolne

Wyniki ewaluacji są porównywalne tylko na tych samych plikach.

| Plik | SHA-256 |
| --- | --- |
| `aapl_10-K_2025.html` | `ace0248c1e494baa23d00401486725288a0334289316728732b9d28c6093a870` |
| `aapl_10-K_2026.html` | `24d43ecd0035cf450c97fd357889aa968ac5e655750ff264bb6caa83e1f2adb7` |
| `wmt_10-K_2025.html` | `2ffab71ae0da2f68af34568fe4a259956348233456f1aa964187d358f72b27a8` |
| `wmt_10-K_2026.html` | `81aed5cf203fe7699eb749e13b7fef380a8fa9635f2fd4f368869a4fb1c9bfc2` |
| `cost_10-K_2025.html` | `b087c50cc387084bc5f33315ce7dfe53033ceac1349361f3dedb4d26973f2a14` |
| `cost_10-K_2026.html` | `45d191cdf68f81b25d05cc62dbfc5b1fae5f0f581cdc69730ffa658ca35ef45a` |

Sprawdzenie w PowerShell, w folderze projektu:

```powershell
Get-FileHash data/raw/*.html -Algorithm SHA256 | Format-Table Hash, Path
```

`Get-FileHash` pokazuje sumę wielkimi literami; wielkość liter nie ma znaczenia.

## Okresy w porównaniach

Ten sam numer roku obrotowego nie oznacza tego samego okresu: Walmart FY2026 skończył się 31.01.2026, a Costco FY2026 30.08.2026.

**Zasada:** odpowiedzi porównawcze oraz odpowiedzi wzorcowe w zbiorze pytań zawsze podają okres każdej spółki, np. „Walmart FY2026, do 31.01.2026; Costco FY2026, do 30.08.2026”.

## Kontrola treści

Dla każdego z sześciu plików:

| Sprawdzenie | Wynik |
| --- | --- |
| Item 1A, Item 7, Item 8 | faktyczna treść w głównym dokumencie, nie odesłanie |
| „incorporated by reference” w odniesieniu do Item 7 lub 8 | nie znaleziono; trafienia przy sprawozdaniach dotyczą listy załączników |
| Wzmianka o Exhibit 13 | brak |

Metoda: automatyczny pomiar tekstu od nagłówka punktu do następnego nagłówka, wyszukanie fraz i przejrzenie początków oraz końców sekcji. Treść sekcji nie była czytana w całości.
