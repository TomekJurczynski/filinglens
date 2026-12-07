# ADR 0006: liczba w odpowiedzi może pochodzić z dowolnego fragmentu dowodów zapytania

Status: przyjęty, 2026-12-07 (decyzja właściciela po pomiarze bazowym, etap 3).

## Kontekst

Reguła z `docs/01-technical-spec.md`, sekcja 8.3, wymagała, by każda liczba w odpowiedzi występowała w **cytowanym** fragmencie. Pomiar bazowy na 80 pytaniach dev (`docs/eval-history.md`) pokazał, że 21 odpowiedzi przepada na tej regule, a w 13 z nich liczba była poprawna i leżała w innym fragmencie pobranym dla tego samego zapytania. Do tego dwa błędy tokenizacji: `10-Ks` liczyło się jako liczba 10, a liczby napisane w pytaniu użytkownika (np. 75 i 520 w pytaniu z fałszywą przesłanką), powtórzone w korekcie, były uznawane za twierdzenia bez źródła.

## Decyzja

- Liczba odpowiedzi musi występować (dokładnie, bez zaokrągleń) w którymkolwiek fragmencie `evidence` tego zapytania albo w bloku faktów XBRL, który dostał prompt. Wymóg co najmniej jednego poprawnego cytatu zostaje.
- `10-K`, `10-Q`, `8-K` i ich liczba mnoga nie są liczbami.
- Liczby napisane w pytaniu nie są twierdzeniami.
- Guard zapisuje, które liczby przeszły tylko dzięki niecytowanemu fragmentowi (`numbers_from_uncited`: liczba do identyfikatorów fragmentów). Ewaluacja oznacza przypadki, w których taki fragment pochodzi od innej spółki lub innego roku obrotowego niż każdy cytowany (`number_scope_mismatch`), czyli możliwe błędne przypisanie.

## Konsekwencje

- Mniej fałszywych odmów. Liczba zmyślona, której nie ma w żadnym pobranym fragmencie, nadal jest odrzucana.
- Słabsza gwarancja: liczba może stać przy cytacie, który jej nie zawiera. Dla odpowiedzi obejmujących wiele spółek lub lat liczba z fragmentu innej spółki może zostać przypisana błędnie, a guard tego sam nie wykryje. Wykrywa to pole `number_scope_mismatch` w wynikach ewaluacji, a po przebiegu kontrolnym jest raportowane jawnie.
- Liczba z pytania, którą odpowiedź potwierdza zamiast korygować („tak, 75%”), przejdzie. Ryzyko przyjęte; sędzia faithfulness ocenia treść odpowiedzi.
- Wynik nie jest porównywalny wprost z `dev-baseline-v0`: zmieniła się reguła, więc porównanie na poziomie pytań jest częścią raportu.
