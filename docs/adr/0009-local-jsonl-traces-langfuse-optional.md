# ADR 0009: ślad każdego zapytania w lokalnym pliku JSONL, Langfuse tylko jako opcjonalny eksporter

Status: przyjęty, 2026-12-07 (decyzja właściciela przy przyrost 4.6; zmienia ADR 0003 w części „jak”, nie „po co”).

## Kontekst

ADR 0003 wybrał Langfuse jako narzędzie do śledzenia zapytań, tokenów i kosztu. Agent z pętlą został zamknięty (ADR 0008), więc produktem jest potok wyszukiwanie, synteza, guard. Langfuse wymaga konta w chmurze albo Dockera (Postgres), a domyślna ścieżka uruchomienia (`make api`) ma działać bez żadnej usługi zewnętrznej.

## Decyzja

- Domyślnie każde zapytanie `/ask` i `/report` zapisuje jedną linię JSON w `<DATA_DIR>/traces/<data>.jsonl` (`TRACE_ENABLED`, `TRACE_DIR`). Linia ma: `trace_id` (równy `request_id`), tagi (spółka, tryb, model, liczba znaków pytania), czas całości, koszt, status, oraz listę etapów (`retrieval`, `synthesis`, `guard`, dla raportu te same po obszarze i `summary`) z czasem, tokenami, kosztem, identyfikatorami fragmentów i wynikiem guarda (`answered`, `refused_by_model`, `replaced_by_guard`, `relevance_gate`).
- Odpowiedź ma nagłówki `X-Cost-USD` i `X-Trace-Id`.
- Teksty (prompt, pytanie, odpowiedź modelu) nie trafiają do śladu, chyba że `TRACE_DEBUG=true`. Klucze API i podobne wartości są wycinane w `scrub` przy zapisie atrybutu (po nazwie klucza i po kształcie wartości).
- Langfuse jest drugim, opcjonalnym eksporterem (`LANGFUSE_ENABLED=true` i klucze w `.env`), domyślnie wyłączonym. Wysyła ślady przez publiczne API (`/api/public/ingestion`, HTTP, httpx) bez SDK, więc nie dodaje zależności ani wymogu Dockera. Błąd eksportera (lokalnego lub Langfuse) jest logowany i nigdy nie psuje zapytania.
- Zadania i spany agenta (LangGraph) nie są częścią tego śladu: agent jest eksperymentem.

## Konsekwencje

- Ślad działa bez sieci i bez kont; odczyt to `jq` albo kilka linii Pythona. Przeglądanie w przeglądarce wymaga Langfuse (eksporter gotowy, niesprawdzony na prawdziwej instancji: testy używają respx).
- Spec (rozdziały 7 i 11) mówi „Langfuse” jako domyślne narzędzie; wdrożenie jest zgodne co do treści śladu, a różni się domyślnym miejscem zapisu. `docker-compose` z Langfuse (przyrost 5.4) stanie się opcją.
- Nagłówek `X-Trace-Id` jest równy `X-Request-ID`: jeden identyfikator do logów i śladu.
