# ADR 0007: cytat może wskazywać blok faktów XBRL, a odpowiedź nie liczy sama

Status: przyjęty, 2026-12-07 (decyzja właściciela po pierwszych przebiegach agenta, etap 4).

## Kontekst

Blok `<facts>` (dane XBRL) jest źródłem liczb, ale guard akceptował z niego tylko same liczby: cytat o `chunk_id = facts` był odrzucany jako `unknown_chunk`. W raporcie AAPL 3 z 4 odrzuconych ustaleń opierały się wyłącznie na faktach (np. „wysoki dług względem gotówki”), więc nie miały żadnego ważnego cytatu i przepadały, choć ich liczby były poprawne. Dwa ustalenia zawierały liczby policzone przez model (68 208 + 9 906 = 78 114), które guard słusznie odrzucił. Drugi problem: model wpisywał identyfikator fragmentu (16 znaków szesnastkowych) w treść odpowiedzi, a guard czytał jego cyfry jako twierdzenia (q005).

## Decyzja

- Cytat może wskazywać blok faktów (`chunk_id = facts`). Jego `quote` musi występować dosłownie w tekście bloku (ta sama normalizacja i próg podobieństwa co dla fragmentów). Cytat faktów liczy się jako ważny cytat w regule „co najmniej jeden poprawny cytat”.
- Kod liczy wartości pochodne, których modele ciągle próbują same: zmianę rok do roku w procentach (przychody, wynik operacyjny, wynik netto, gotówka, nakłady inwestycyjne, dług całkowity) oraz dług całkowity (część bieżąca + długoterminowa). Są w bloku faktów z dopiskiem „(derived by code)” i `derived: true`. Model nie liczy liczb sam; liczba, której nie ma w dowodach ani w faktach, jest odrzucana jak dotąd.
- Identyfikatory fragmentów (16 znaków szesnastkowych) nie są liczbami: guard usuwa je z tekstu przed szukaniem liczb. Prompty mówią modelowi, by nie wpisywał identyfikatorów w treść odpowiedzi.
- Odmowy modelu (`insufficient_evidence=true`) przechodzą pełny guard. Bez ważnego cytatu są sprowadzane do stałego tekstu odmowy; z ważnym cytatem tekst zostaje razem z cytatami.

## Konsekwencje

- Mniej niesłusznie odrzuconych ustaleń finansowych; cytat faktów dalej można zweryfikować kodem.
- Użytkownik widzi jako źródło „XBRL facts” zamiast strony dokumentu; interfejs pokazuje to wprost (etykieta źródła).
- Odmowa napisana przez model, która nie ma cytatu, traci swoje sformułowanie i staje się stałym tekstem: tracimy trochę informacji (np. „pobrane fragmenty nie zawierają X”), zyskujemy brak niezweryfikowanych faktów w odmowach (q074, q097).
- Zmiana guarda i promptów (`qa_v4`, `report_v2`) wymaga pomiaru; `qa_v3` i `report_v1` zostają w repozytorium, by wyniki dały się odtworzyć.
