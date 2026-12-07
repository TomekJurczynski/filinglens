# ADR 0008: produktem jest baseline z zakresem per spółka (rung 1), agent zostaje udokumentowanym eksperymentem

Status: przyjęty, 2026-12-07 (reguła akceptacji zapisana przed pomiarem w `docs/eval-history.md`; wynik bramki 1 negatywny).

## Kontekst

Etap 4 miał pokazać, czy agent bije prostszy system. Mierzone i porównywane na tych samych 80 pytaniach dev (24 w bramce 1), z tym samym sędzią (Sonnet, rubryka v3), z zakresami wyprowadzonymi z tekstu pytania (nie z rekordu zbioru):

- agent z pętlą (LangGraph, plan, szukanie, refleksja z werdyktami, do 12 kroków) na 32 pytaniach: poprawność 0,52 (tyle co baseline B), wierność 65% wobec 74%, koszt ok. 2 razy wyższy, wysoki szum między przebiegami (w 8 z 10 pytań poprawność zmieniła się między trzema przebiegami);
- drabinka: rung 1 (jedna grupa na spółkę) poprawność 0,700 i wierność binarna 85%; rung 2 (grupa na dokument, spółka i rok) 0,700 i 78%, bez przewagi nad rung 1 (7 lepiej, 6 gorzej);
- rung 3, dwustopniowy agent bez pętli (jedno wywołanie dzieli pytanie na podpytania z tagami spółka i rok sprawdzanymi przez kod, wyszukiwanie po podpytaniach, jedno wywołanie syntezy, ten sam guard; powrót do rung 1, gdy podział nic nie daje).

## Wynik bramki 1 (24 pytania multi_hop i comparison, rung 3 wobec rung 1)

| | rung 1 | rung 3 |
|---|---|---|
| poprawność | 0,354 | 0,396 |
| wierność binarna | 77,3% (n=22) | 76,2% (n=21) |
| koszt generatora na pytanie | 0,0018 USD | 0,0025 USD (1,4 razy) |

Pary: 4 lepiej, 3 gorzej, 17 bez zmian. Zasada wymagała wygranych ≥ 1,5 razy porażki, czyli co najmniej 5 wygranych przy 3 porażkach. Warunek niespełniony; różnica jednego lub dwóch pytań mieści się w szumie. Model dzielił pytania słabo: 16 z 24 dostało 2 podpytania, 7 jedno, 1 cztery (średnio 1,8); powrotu do rung 1 nie było ani razu, kod nie odrzucił ani jednego tagu.

## Decyzja

- Produktem jest rung 1: wyszukiwanie z jedną grupą na spółkę wymienioną w pytaniu (wszystkie lata), prompt `qa_v4`, fakty XBRL jako cytowalny blok, pełny guard (ADR 0006, 0007).
- Pełny przebieg 80 pytań dla rung 3 nie został uruchomiony (zasada: tylko po przejściu bramki 1).
- Agent z pętlą i dwustopniowy zostają w repozytorium jako udokumentowane eksperymenty z numerami przebiegów; nie są domyślną ścieżką API.

## Konsekwencje

- Wynik negatywny jest wynikiem: dla tego korpusu (6 dokumentów) i modelu generującego gpt-oss-120b wyszukiwanie hybrydowe z rerankerem i zakresem per spółka wystarcza; przewaga agenta wymagałaby lepszego dzielenia pytań (np. mocniejszy model planujący), a próba pokazała, że ten model rzadko dzieli.
- Najsłabsze kategorie (wieloetapowe 0,375, porównania 0,31 w rung 1) zostają otwartym problemem. Hipotezy na później: powtarzanie nagłówka tabeli w podzielonych tabelach, prefiks „spółka, dokument, sekcja” przed embeddingiem, mocniejszy model generujący (drugi model ma zatwierdzony limit 2,0 USD).
- Pozostałe przyrosty etapu 4 (trace'owanie, endpoint porównania, streaming, ewaluacja w CI) dotyczą agenta; ich zakres do decyzji właściciela.
