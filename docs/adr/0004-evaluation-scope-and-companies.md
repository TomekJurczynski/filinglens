# ADR 0004: zakres ewaluacji, kolejność faktów XBRL i dobór spółek

Status: przyjęty, 2026-12-05. Numery 0001–0003 są zarezerwowane dla decyzji z przyrostu 1.2.

## Kontekst

Przegląd pięciu kluczowych pytań (`docs/analysis.md`) wykazał, że:

- rekord ewaluacji miał jedno pole `company`, a porównania są mierzone, zanim powstanie `/compare`;
- baza faktów XBRL powstawała po wersji bazowej, która już miała z niej korzystać;
- JPMorgan nie konkuruje z żadną z pozostałych spółek, a użytkownik docelowy porównuje cel przejęcia z konkurentami.

## Decyzja

1. Rekord ewaluacji ma listę `companies` i opcjonalne `tags` (`yoy` dla pytań rok do roku). Runner wyszukuje osobno dla każdej spółki i składa jedną odpowiedź.
2. Klient EDGAR i fakty XBRL przechodzą przed wersję bazową (przyrosty 3.4a i 3.4b). Wersja bazowa korzysta z tych samych faktów co agent, żeby porównanie agent kontra baseline mierzyło sam mechanizm agenta, a nie dostęp do danych.
3. JPMorgan (JPM) zastępujemy spółką Costco (COST), bezpośrednim konkurentem Walmarta.

## Konsekwencje

- Etap 3 jest dłuższy, a etap 4 krótszy; wydanie 0.3.0 obejmuje klienta EDGAR i fakty.
- Zbiór obejmuje dwie branże zamiast trzech i żadnego banku: słabiej sprawdza uogólnianie, a specyfika sprawozdań bankowych jest nieprzetestowana.
- Żadna spółka nie ma roku kalendarzowego: Apple i Costco mają lata 52/53-tygodniowe, a Walmart kończy rok 31 stycznia.

## Otwarte

Jak odpowiedź cytuje liczbę pochodzącą tylko z faktów XBRL (`Finding` wymaga cytatu z fragmentu).

Proponowany kierunek: `Citation` ma jeden z dwóch rodzajów:

- cytat z fragmentu (`chunk_id`, `quote`),
- fakt XBRL (`tag`, `value`, `unit`, `period_end`, `accession_number`).

Citation guard sprawdza fakt w bazie faktów tak samo, jak cytat we fragmencie. Ostateczna decyzja zapadnie w przyroście 3.5.
