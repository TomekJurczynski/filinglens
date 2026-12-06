# FilingLens — plan budowy krok po kroku

Plan dzieli projekt na 7 etapów i 48 przyrostów. Przyrost to jedna gałąź i jeden Pull Request. Każdy przyrost ma sugerowane commity, warunek ukończenia i, na końcu wersji, tag.

Szczegóły techniczne są w `01-technical-spec.md`, a kontrakt API, prompty i konfiguracja w `03-getting-started.md`.

## Jak czytać ten plan

- **Gałąź** zgodnie z rozdziałem 12.1 specyfikacji technicznej.
- **Commity** to sugerowane małe kroki w gałęzi (Conventional Commits, po angielsku). Każdy commit powinien przechodzić testy.
- **Merge przez squash:** na `main` trafia jeden commit z tytułem PR. Tytuł PR to pierwszy commit z listy albo jego uogólnienie, np. `feat(retrieval): add hybrid search with RRF`.
- **Gotowe, gdy** to warunek, bez którego PR nie jest mergowany. Do tego zawsze obowiązuje definicja ukończenia z rozdziału 13 specyfikacji technicznej.
- **Wydanie** na końcu każdej wersji: gałąź `chore/release-vX.Y.Z`, aktualizacja `CHANGELOG.md` i wersji w `pyproject.toml`, commit `chore(release): vX.Y.Z`, po merge'u tag `vX.Y.Z` na `main`.

| Etap | Przyrosty | Wersja | Dzień |
| --- | --- | --- | --- |
| 0 · Analiza | 0.1–0.4 | — | Dzień 0 |
| 1 · Projekt | 1.1–1.4 | — | Dzień 1 |
| 2 · Budowa RAG | 2.1–2.12 | v0.1.0, v0.2.0 | Dzień 2 |
| 3 · Ewaluacja bazowa | 3.1–3.7 (w tym 3.4a, 3.4b) | v0.3.0 | Dzień 3 |
| 4 · Agent | 4.3–4.10 | v0.4.0, v0.5.0 | Dzień 4 |
| 5 · Produkcja | 5.1–5.6 | v1.0.0 | Dzień 5 |
| 6 · Portfolio | 6.1–6.5 | — | Dzień 6 |

Harmonogram to jeden etap na dzień (dzień 0 = etap 0, dzień 1 = etap 1, …, dzień 6 = etap 6). Kolejność przyrostów i commity się nie zmieniają; agent zatrzymuje się po każdym etapie (raport etapu), a nie po każdym przyroście. Wyjątki opisuje `AGENTS.md`. Najbardziej ryzykowne są dzień 3 (fakty XBRL, okresy obrotowe, ewaluacja bazowa) i dzień 5 (pełna ewaluacja i wdrożenie); mogą potrwać dłużej niż jeden dzień.

---

## Etap 0 · Analiza

Etap bez kodu aplikacji. Wynik trafia do repozytorium jako dokumentacja i szkic zbioru pytań, więc pierwsze commity powstają jeszcze przed szkieletem projektu (na gałęzi `main`, bo nie ma jeszcze CI do ochrony).

### 0.1 Użytkownik i kluczowe pytania

- **Kroki:** opisz analityka docelowego i 5 pytań, na które system ma odpowiadać najlepiej.
- **Commity:**
  - `docs: add target user and five key questions`
- **Gotowe, gdy:** `docs/analysis.md` istnieje i ma 5 pytań z uzasadnieniem.

### 0.2 Dane źródłowe

- **Kroki:** pobierz po dwa ostatnie 10-K dla AAPL, WMT, COST do `data/raw/` (folder poza Gitem). Zapisz listę plików z adresami URL w EDGAR.
- **Commity:**
  - `docs: list source filings for AAPL, WMT and COST`
- **Gotowe, gdy:** 6 plików w `data/raw/` w konwencji nazw z dokumentu startowego; `docs/data-sources.md` z linkami.

### 0.3 Poznanie danych i szkic pytań

- **Kroki:** przeczytaj dokładnie Item 1A i Item 7 jednego raportu, a raport drugiej spółki przejrzyj pod kątem pytań porównawczych. Napisz 30 pytań z odpowiedziami wzorcowymi i dowodami `gold_evidence` (format z rozdziału 9.1 specyfikacji technicznej), bez `gold_chunk_ids`.
- **Commity:**
  - `eval(dataset): add 30 draft questions with reference answers`
- **Gotowe, gdy:** `evals/datasets/qa_draft.jsonl` ma 30 rekordów ze wszystkich 6 kategorii.

### 0.4 Rozpoznanie API SEC

- **Kroki:** wywołaj ręcznie `company_tickers.json`, `submissions` i `companyfacts` dla AAPL. Zanotuj strukturę odpowiedzi, limity i nazwy znaczników XBRL.
- **Commity:**
  - `docs: add SEC EDGAR API notes`
- **Gotowe, gdy:** `docs/edgar-notes.md` opisuje 3 endpointy z przykładami pól.

---

## Etap 1 · Projekt

### 1.1 Szkielet projektu — `chore/bootstrap`

- **Kroki:** uv z paczką `filinglens`, Python 3.12 przypięty przez `uv python pin 3.12`, struktura katalogów, ruff, mypy, pytest, pre-commit, `.gitignore` (rozszerzenie), Makefile, `LICENSE` (MIT, rok 2026, imię i nazwisko właściciela; zapytaj o nie przed dodaniem).
- **Commity:**
  - `chore: initialize uv project with src layout`
  - `chore: extend gitignore`
  - `chore: add mit license`
  - `chore: add ruff, mypy and pytest configuration`
  - `chore: add pre-commit with ruff, gitleaks and commitizen`
  - `chore: add pre-push hook with mypy and fast tests`
  - `chore: add makefile with dev targets`
  - `test: add smoke test for package import`
- **Gotowe, gdy:** `make lint type test` przechodzi na czystym klonie.

### 1.2 CI i decyzje — `ci/github-actions`

- **Kroki:** `ci.yml`, szablon PR, ADR 0001–0003, repozytorium na GitHubie (https://github.com/TomekJurczynski/filinglens już istnieje i jest podpięte jako `origin`; nie tworzymy nowego), upublicznienie repozytorium (po sprawdzeniu, że historia nie zawiera sekretów ani prywatnych danych), potem ochrona `main`.
- **Commity:**
  - `ci: add lint, type check and test workflow`
  - `ci: add gitleaks and coverage to workflow`
  - `ci: add dependabot for uv and github actions`
  - `docs: add pull request template`
  - `docs(adr): record langgraph, chroma and langfuse decisions`
- **Gotowe, gdy:** CI zielone na GitHubie; repozytorium publiczne; push bezpośrednio do `main` zablokowany.

### 1.3 Konfiguracja i logi — `feat/config-logging`

- **Kroki:** `Settings` z walidacją i profilami, `.env.example`, structlog z `request_id`.
- **Commity:**
  - `feat(config): add settings with validation and profiles`
  - `feat(config): add env example with all variables`
  - `feat(logging): add structured json logging with request id`
  - `test(config): reject missing sec user agent and invalid overlap`
- **Gotowe, gdy:** brak `SEC_USER_AGENT` zatrzymuje start z czytelnym komunikatem.

### 1.4 Schematy i interfejsy — `feat/schemas`

- **Kroki:** schematy `Citation`, `Finding`, `Report`, `Answer`, `Chunk` oraz schematy API. Protokoły `VectorStore`, `Retriever`, `LLMClient`.
- **Commity:**
  - `feat(core): add pydantic schemas for findings and reports`
  - `feat(core): add api request and response schemas`
  - `feat(core): define vector store, retriever and llm client protocols`
  - `test(core): reject unknown severity and findings without citations`
- **Gotowe, gdy:** testy schematów przechodzą; mypy strict bez błędów w `core/`.

---

## Etap 2 · Budowa RAG

### 2.1 Parser HTML — `feat/html-parser`

- **Kroki:** `mini_10k.html` w fixtures; parser z rozpoznaniem sekcji Item, tabelami jako tekst i numerem akapitu; rok obrotowy i koniec okresu z `dei:DocumentFiscalYearFocus` i `dei:DocumentPeriodEndDate`.
- **Commity:**
  - `test(ingestion): add trimmed 10-K html fixture`
  - `feat(ingestion): parse 10-K html into item sections`
  - `feat(ingestion): convert html tables to pipe-separated rows`
- **Gotowe, gdy:** test rozpoznaje Item 1, 1A i 7; tabela trafia do tekstu.

### 2.2 Parser PDF — `feat/pdf-parser`

- **Kroki:** `mini_report.pdf` w fixtures; pdfplumber strona po stronie z tabelami.
- **Commity:**
  - `test(ingestion): add three-page pdf fixture`
  - `feat(ingestion): parse pdf pages with tables and page numbers`
- **Gotowe, gdy:** każda strona ma numer, tabela jest w tekście strony.

### 2.3 Chunker — `feat/chunker`

- **Kroki:** podział po akapitach i zdaniach, zakładka, stabilne `chunk_id`, metadane.
- **Commity:**
  - `feat(ingestion): split documents into overlapping chunks`
  - `feat(ingestion): derive stable chunk ids from content position`
  - `test(ingestion): add property tests for chunk stability and coverage`
- **Gotowe, gdy:** testy hypothesis: to samo wejście daje te same ID, żaden tekst nie ginie.

### 2.4 Ingestia do Chromy — `feat/vector-ingestion`

- **Kroki:** embeddingi wsadowo, Chroma, `manifest.json`, CLI `filinglens ingest`.
- **Commity:**
  - `feat(retrieval): add chroma vector store implementation`
  - `feat(ingestion): embed and upsert chunks in batches`
  - `feat(ingestion): write index manifest with model and chunking settings`
  - `feat(cli): add ingest command for a folder of filings`
  - `test(ingestion): ingest fixture into temporary chroma and find known chunk`
- **Gotowe, gdy:** 6 raportów z `data/raw/` zaindeksowanych; ponowna ingestia nie dubluje fragmentów.

### 2.5 Klient LLM — `feat/llm-client`

- **Kroki:** warstwa nad LiteLLM: ponowienia, timeout, koszt, wyjście JSON ze schematem i jedna poprawka przy błędzie walidacji. `FakeLLM` do testów.
- **Commity:**
  - `feat(core): add litellm client with retries and cost tracking`
  - `feat(core): add structured output with one validation retry`
  - `test(core): add fake llm and test validation retry path`
- **Gotowe, gdy:** testy bez sieci pokrywają sukces, ponowienie i błąd po dwóch nieudanych próbach.

### 2.6 Q&A wektorowe i API — `feat/qa-vector`

- **Kroki:** retriever w trybie `vector`, prompt `qa_v1`, próg `MIN_RELEVANCE_SCORE`, FastAPI z `/health`, `/ready`, `/companies`, `/ask`, format błędów.
- **Commity:**
  - `feat(retrieval): add vector retrieval with company filter`
  - `feat(core): add qa prompt v1 with document tags`
  - `feat(core): return insufficient evidence below relevance threshold`
  - `feat(api): add health, ready, companies and ask endpoints`
  - `feat(api): add unified error format and request id middleware`
  - `test(api): add contract tests for ask and error codes`
- **Gotowe, gdy:** pytanie o Apple przez `/ask` zwraca odpowiedź z cytatem; pytanie bez odpowiedzi zwraca `insufficient_evidence`.
- **Wydanie:** `chore(release): v0.1.0` → tag `v0.1.0`.

### 2.7 BM25 z cache per spółka — `feat/bm25-index`

- **Commity:**
  - `feat(retrieval): add bm25 index per company`
  - `perf(retrieval): cache bm25 index by company and index version`
  - `test(retrieval): ingesting company b does not rebuild index of company a`
- **Gotowe, gdy:** test cache przechodzi (poprawka jakościowa nr 1).

### 2.8 RRF i tryb hybrydowy — `feat/hybrid-retrieval`

- **Commity:**
  - `feat(retrieval): add reciprocal rank fusion over chunk ids`
  - `feat(retrieval): add hybrid retrieval mode`
  - `test(retrieval): add property tests for rrf ordering and deduplication`
- **Gotowe, gdy:** RRF deduplikuje po `chunk_id`, a nie po tekście (poprawka nr 2).

### 2.9 Reranker — `feat/reranker`

- **Commity:**
  - `feat(retrieval): add cross-encoder reranker with lazy loading`
  - `feat(retrieval): add hybrid_rerank mode and mode switch in api`
- **Gotowe, gdy:** `/ask` przyjmuje trzy tryby; model rerankera ładuje się raz.

### 2.10 Citation guard — `feat/citation-guard`

- **Commity:**
  - `feat(guards): drop citations with unknown chunk ids`
  - `feat(guards): verify quotes against chunk text with fuzzy match`
  - `feat(guards): verify numbers in explanations against sources`
  - `feat(guards): count dropped findings`
  - `test(guards): reject fabricated ids, quotes and numbers`
- **Gotowe, gdy:** wszystkie przypadki z rozdziału 8.3 specyfikacji mają testy.

### 2.11 Ingestia przez API — `feat/ingest-endpoint`

- **Commity:**
  - `feat(api): add ingest endpoint for html and pdf uploads`
  - `feat(api): run ingestion as background job with status endpoint`
  - `feat(api): enforce file type, size and safe file names`
  - `test(api): reject unsupported types, oversized files and path traversal`
- **Gotowe, gdy:** wgranie pliku zwraca 202, a status przechodzi do `done`.

### 2.12 Interfejs Streamlit — `feat/streamlit-ui`

- **Commity:**
  - `feat(ui): add companies page with upload and job status`
  - `feat(ui): add questions page with expandable citations`
  - `feat(ui): add disclaimer footer`
- **Gotowe, gdy:** ręczny test end to end: wgranie, pytanie, cytaty.
- **Wydanie:** `chore(release): v0.2.0` → tag `v0.2.0`.

---

## Etap 3 · Ewaluacja bazowa

### 3.1 Narzędzie do oznaczania — `eval/labeling-helper`

- **Commity:**
  - `feat(evals): add cli to search candidate gold chunks for a question`
- **Gotowe, gdy:** dla pytania CLI pokazuje 10 kandydatów z `chunk_id`, wybór zapisuje do rekordu dosłowny cytat w `gold_evidence`, a `gold_chunk_ids` wyliczają się z cytatów dla bieżącego indeksu.

### 3.2 Zbiór 100 pytań — `eval/dataset-qa-v1`

- **Commity:**
  - `eval(dataset): verify gold evidence for first 30 questions`
  - `eval(dataset): add questions 31-100`
  - `eval(dataset): freeze qa_v1 and split 20 held-out questions`
- **Gotowe, gdy:** 100 rekordów, kategorie zgodne z rozdziałem 9.1, plik walidowany przez test schematu.

### 3.3 Metryki wyszukiwania i runner — `feat/eval-retrieval`

- **Commity:**
  - `feat(evals): add hit@k, mrr, recall@k and precision@k`
  - `test(evals): verify retrieval metrics on known rankings`
  - `feat(evals): add eval runner with versioned json and markdown results`
  - `feat(evals): retrieve per company and per year for comparison and yoy questions`
  - `chore: add make eval target`
- **Gotowe, gdy:** `make eval` zapisuje wynik z hashem commita i wersjami modelu, promptu i zbioru.

### 3.4 Sędziowie i kalibracja — `feat/eval-judges`

- **Commity:**
  - `feat(evals): add faithfulness and correctness judges`
  - `feat(evals): add refusal accuracy and citation validity metrics`
  - `eval(judges): calibrate judges on 30 manual ratings`
- **Gotowe, gdy:** zgodność sędziego z ręcznymi ocenami ≥ 85%, zapisana w `docs/eval-history.md`.

### 3.4a Klient EDGAR — `feat/edgar-client`

- **Commity:**
  - `test(edgar): add recorded edgar fixtures`
  - `feat(edgar): resolve ticker to cik with local cache`
  - `feat(edgar): list filings from submissions api`
  - `feat(edgar): add rate limiter, user agent and disk cache`
- **Gotowe, gdy:** testy z `respx` bez sieci; limit tempa sprawdzony testem.

### 3.4b Fakty finansowe — `feat/financial-facts`

- **Commity:**
  - `feat(edgar): load company facts into sqlite store`
  - `feat(edgar): map metrics to candidate xbrl tags`
  - `feat(edgar): compute percentage change in code and mark it as derived`
  - `test(edgar): pick latest filed fact and handle missing metrics`
- **Gotowe, gdy:** przychody AAPL za dwa lata zgadzają się z raportem.

### 3.5 Wersja bazowa i raport — `feat/baseline-report`

- **Commity:**
  - `feat(baseline): add fixed-query pipeline over eight analysis areas`
  - `feat(core): add report prompt v1`
  - `feat(baseline): pass xbrl facts to report and question answering`
  - `feat(api): add report endpoint with citation guard`
  - `feat(ui): add report page grouped by severity`
- **Fakty XBRL:** wersja bazowa dostaje je zarówno w raporcie, jak i w Q&A (nowy prompt `qa_v2` z blokiem `<facts>`): kod przekazuje wszystkie zmapowane metryki z ostatnich lat obrotowych, bez udziału modelu w ich wyborze.
- **Gotowe, gdy:** `/report` dla AAPL zwraca raport, w którym każde ustalenie ma zweryfikowany cytat.

### 3.6 Porównanie wyników — `feat/eval-compare`

- **Commity:**
  - `feat(evals): compare two runs and list regressed questions`
  - `chore: add make eval-compare target`
  - `feat(ui): add evaluation page`
- **Gotowe, gdy:** `make eval-compare BASE=main` pokazuje tabelę różnic.

### 3.7 Pomiar bazowy i eksperymenty — `eval/baseline-measurement`

- **Commity:**
  - `eval(retrieval): compare vector, hybrid and hybrid_rerank on qa_v1`
  - `eval(chunking): compare chunk sizes 600, 900 and 1200`
  - `docs: record baseline results in eval history`
- **Gotowe, gdy:** wynik bazowy i decyzja o rozmiarze fragmentu zapisane w `docs/eval-history.md`.
- **Wydanie:** `chore(release): v0.3.0` → tag `v0.3.0`.

---

## Etap 4 · Agent

Przyrosty 4.1 i 4.2 (klient EDGAR i fakty finansowe) przeniesiono do etapu 3 jako 3.4a i 3.4b (ADR 0004). Numeracja etapu 4 zaczyna się od 4.3.

### 4.3 Narzędzia agenta — `feat/agent-tools`

- **Commity:**
  - `feat(agent): add search_filings tool`
  - `feat(agent): add get_financial_table tool`
  - `feat(agent): add fetch_from_sec_edgar tool and edgar ingest endpoint`
  - `feat(agent): add compare_companies tool`
  - `test(agent): tools return errors as data`
- **Gotowe, gdy:** każde narzędzie ma test sukcesu i błędu; opisy narzędzi napisane jak instrukcja.

### 4.4 Graf agenta — `feat/agent-graph`

- **Commity:**
  - `feat(agent): add agent state`
  - `feat(agent): add plan and reflect prompts v1`
  - `feat(agent): add plan, act, tools, reflect, synthesize and guard nodes`
  - `feat(agent): enforce step, cost and no-progress stop conditions in code`
- **Do ustalenia przed implementacją:** definicja „niezależnych dowodów” w warunku stopu (rozdział 7.2 specyfikacji technicznej).
- **Gotowe, gdy:** agent generuje raport dla AAPL lokalnie.

### 4.5 Testy agenta — `test/agent-fake-llm`

- **Commity:**
  - `test(agent): verify tool call order with fake llm`
  - `test(agent): stop at step and cost limits`
  - `test(agent): stop when two steps add no new evidence`
- **Gotowe, gdy:** testy agenta działają w CI bez kluczy.

### 4.6 Tracing — `feat/langfuse-tracing`

- **Commity:**
  - `feat(observability): trace requests and agent nodes in langfuse`
  - `feat(api): return cost header and trace url`
- **Gotowe, gdy:** trace raportu pokazuje każdy węzeł z tokenami i kosztem.
- **Wydanie:** `chore(release): v0.4.0` → tag `v0.4.0`.

### 4.7 Agent kontra baseline — `eval/agent-vs-baseline`

- **Commity:**
  - `eval(agent): compare agent, baseline and second model on qa_v1`
  - `docs(adr): record decision on agent adoption`
- **Gotowe, gdy:** wynik w `docs/eval-history.md`; agent co najmniej tak dobry jak baseline w correctness (brama etapu 4).

### 4.8 Porównanie spółek — `feat/compare-endpoint`

- **Commity:**
  - `feat(api): add compare endpoint`
  - `feat(ui): add comparison page`
- **Gotowe, gdy:** porównanie WMT i COST pod kątem koncentracji geograficznej sprzedaży działa end to end.

### 4.9 Strumieniowanie postępu — `feat/report-streaming`

- **Commity:**
  - `feat(api): stream agent progress with server-sent events`
  - `feat(ui): show live agent steps on report page`
- **Gotowe, gdy:** UI pokazuje kroki agenta w trakcie generowania.

### 4.10 Ewaluacja w CI — `ci/eval-workflow`

- **Commity:**
  - `ci: add eval workflow on run-eval label`
  - `ci: fail eval when faithfulness or hit@5 drops by more than 0.03`
- **Gotowe, gdy:** PR z etykietą `run-eval` dostaje komentarz z tabelą różnic.
- **Wydanie:** `chore(release): v0.5.0` → tag `v0.5.0`.

---

## Etap 5 · Produkcja i wdrożenie

### 5.1 Odporność — `feat/resilience`

- **Commity:**
  - `feat(api): add rate limiting and api key auth`
  - `feat(core): add llm fallback model`
  - `feat(api): add request timeout`
- **Gotowe, gdy:** testy kontraktowe pokrywają 429, 502 i 504.

### 5.2 Wersje indeksu — `feat/reindex`

- **Commity:**
  - `feat(ingestion): detect index and settings mismatch on startup`
  - `feat(cli): add blue-green reindex command`
- **Gotowe, gdy:** zmiana `EMBED_MODEL` daje 503 na `/ready`, a `make reindex` to naprawia.

### 5.3 Bezpieczeństwo — `test/security`

- **Commity:**
  - `test(security): poisoned pdf does not change report`
  - `test(security): sanitize hostile file names`
- **Gotowe, gdy:** oba testy w CI.

### 5.4 Kontenery — `chore/docker`

- **Commity:**
  - `chore(docker): add multi-stage dockerfile with non-root user`
  - `chore(docker): add compose with api, ui and langfuse`
  - `chore: add make up, down and logs targets`
  - `ci: build docker image in ci workflow`
- **Gotowe, gdy:** `make up` uruchamia całość na czystym komputerze.

### 5.5 Wydanie automatyczne — `ci/release-workflow`

- **Commity:**
  - `ci: add release workflow with full eval and ghcr image`
  - `test(e2e): add smoke test with real llm`
- **Gotowe, gdy:** tag testowy (np. `v0.9.0-rc.1`) przechodzi cały workflow.

### 5.6 Dokumentacja i demo — `docs/release-1-0`

- **Commity:**
  - `eval: run full qa_v1 evaluation for release`
  - `docs: add readme with architecture and results table`
  - `docs: add demo instructions`
- **Gotowe, gdy:** kryteria sukcesu z rozdziału 2 specyfikacji technicznej spełnione; demo online działa.
- **Wydanie:** `chore(release): v1.0.0` → tag `v1.0.0`.

---

## Etap 6 · Portfolio

Cel: projekt, który da się pokazać w 30 sekund (okładka, GIF, jedno zdanie), w 3 minuty (case study) i w 30 minut (repozytorium). Szkice wszystkich tekstów i dwie grafiki są gotowe w `docs/portfolio/`; w tym etapie dopisujemy prawdziwe liczby i zrzuty z działającej wersji 1.0.

**`docs/portfolio/` jest tylko lokalny.** Folder jest w `.gitignore` i nigdy nie trafia do commitów. Do repozytorium wchodzą tylko: skrypt generujący wykresy, README, licencja i kopie kilku obrazów potrzebnych w README, trzymane w `docs/assets/`. Zrób kopię zapasową `docs/portfolio/` poza repozytorium (np. OneDrive), bo Git jej nie przechowuje.

Zasady: tylko liczby z `evals/results/` i Langfuse, nic szacowanego; na zrzutach żadnych kluczy, e-maili ani adresu `SEC_USER_AGENT`; przy raportach widoczne zastrzeżenie, że to nie porada inwestycyjna.

### 6.1 Wykresy wyników — `feat/portfolio-charts`

- **Kroki:** skrypt `scripts/make_portfolio_charts.py` generujący z plików `evals/results/`: (1) baseline vs agent vs drugi model (correctness, faithfulness, Hit@5), (2) koszt i czas na zapytanie, (3) tryby wyszukiwania `vector` / `hybrid` / `hybrid_rerank`. Wynik (PNG 1600 px i SVG) zapisuje do `docs/portfolio/assets/`, czyli poza Gitem.
- **Commity:**
  - `feat(scripts): generate portfolio charts from eval results`
  - `chore: add make portfolio-charts target`
- **Gotowe, gdy:** wykresy odtwarzają się jednym poleceniem (`make portfolio-charts`) i zgadzają z `docs/eval-history.md`.

### 6.2 Zrzuty ekranu i demo (lokalnie)

- **Kroki:** zrzuty 4 ekranów UI w szerokości 1440 px (Spółki, Pytania z rozwiniętym cytatem, Raport, Porównanie); zrzut trace z Langfuse z widocznymi krokami agenta; GIF 20–30 s (ScreenToGif na Windows): pytanie → odpowiedź → kliknięcie cytatu; aktualizacja diagramu architektury, jeśli się zmieniła. Wszystko do `docs/portfolio/assets/`.
- **Commity:** brak (materiały lokalne).
- **Gotowe, gdy:** każdy obraz ma tekst alternatywny w `copy-kit.md`, a GIF waży poniżej 8 MB.

### 6.3 Case study (lokalnie)

- **Kroki:** uzupełnij `docs/portfolio/case-study.md` (EN) i `case-study-pl.md` (PL): wyniki z 6.1, obrazy z 6.2, 3 najciekawsze decyzje z ADR, wnioski („co poszło inaczej, niż zakładałem”).
- **Commity:** brak (materiały lokalne).
- **Gotowe, gdy:** w obu plikach nie ma już znaczników `{{...}}`; tekst przeczytany na głos mieści się w 3 minutach.

### 6.4 README i wizytówka repozytorium — `docs/readme-showcase`

- **Kroki:** skopiuj do `docs/assets/` tylko obrazy, których używa README (okładka, „How it works”, GIF, wykres wyników). Napisz README w kolejności: okładka, jedno zdanie, odznaki (CI, pokrycie, wersja, licencja), GIF, „Jak to działa”, tabela wyników, szybki start w 3 poleceniach, architektura, link do case study na stronie portfolio i do demo. Na GitHubie: opis, tematy, obraz podglądu (`cover.png`), przypięcie repozytorium, notatki wydania v1.0.0 z tabelą metryk. Licencja MIT jest od przyrostu 1.1; sprawdź rok i nazwisko.
- **Commity:**
  - `docs: add showcase images for readme`
  - `docs: rewrite readme as project showcase`
- **Gotowe, gdy:** link do repozytorium wklejony w komunikatorze pokazuje okładkę, obca osoba uruchamia demo z README bez pytań, a `git status` nie pokazuje nic z `docs/portfolio/`.

### 6.5 Publikacja (poza repozytorium)

- **Kroki:** nagranie 2-minutowego wideo według skryptu z `copy-kit.md`; strona projektu w portfolio (układ w `docs/portfolio/README.md`); post na LinkedIn; punkty do CV.
- **Commity:** brak.
- **Gotowe, gdy:** strona w portfolio jest online i linkuje do repozytorium, demo i wideo; post opublikowany.
