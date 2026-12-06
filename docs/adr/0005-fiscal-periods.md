# ADR 0005: okresy obrotowe w metadanych i odpowiedziach

Status: przyjęty, 2026-12-05.

## Kontekst

Lata obrotowe spółek kończą się w różnych miesiącach: Walmart FY2026 skończył się 31.01.2026, a Costco FY2026 30.08.2026. Sam numer roku sugeruje ten sam okres, a model widzący tylko etykietę źródła nie zna daty końca okresu.

## Decyzja

- Fragmenty mają metadane `year` i `period_end`, z `dei:DocumentFiscalYearFocus` i `dei:DocumentPeriodEndDate`.
- Prompty dostają okres w atrybucie `period` i mają go podawać w porównaniach.
- Pole `periods` w odpowiedzi wypełnia kod z metadanych użytych źródeł; interfejs pokazuje je pod odpowiedzią.
- Rekord ewaluacji ma pole `periods`.

## Konsekwencje

- Okresy są poprawne także wtedy, gdy model zignoruje instrukcję.
- Sędzia faithfulness ocenia tekst modelu, a nie linię z kodu, której nie ma w kontekście dokumentów.
- Dla wgranych PDF data końca okresu może być nieznana.
- Kontekst przekazywany sędziemu faithfulness to fragmenty w tej samej postaci co w prompcie, razem ze znacznikami `<document>` i atrybutem `period`, oraz blok `<facts>` w tej samej postaci co w prompcie, żeby okresy i liczby z XBRL podane przez model nie były oceniane jako niepoparte.
