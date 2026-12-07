# Due Diligence Copilot — dokument techniczny projektu

Wersja dokumentu: 2026-12-04

## 1. Cel, zakres i słownik

Budujemy agentowy system RAG, który czyta raporty spółek (10-K, raporty roczne, prezentacje inwestorskie) i oddaje raport due diligence: ryzyka, szanse wzrostu i streszczenie. Każde stwierdzenie ma cytat ze strony dokumentu. Projekt ma dwa cele naraz: działający produkt i ścieżkę nauki wszystkich kompetencji AI Engineera.

**W zakresie (wersja 1.0):**

- Ingestia PDF i danych z SEC EDGAR, indeks hybrydowy (wektory + BM25), reranking.
- Agent z narzędziami, który sam planuje wyszukiwanie i decyduje, kiedy ma dość dowodów.
- Raport w ustalonym schemacie JSON, Q&A z cytatami, porównanie dwóch spółek.
- Ewaluacja na 100 ręcznie oznaczonych pytaniach, tracing, koszt i czas na zapytanie.
- API, prosty interfejs, testy, CI, obraz Docker.

**Poza zakresem 1.0:** logowanie użytkowników i wielu klientów, porady inwestycyjne, dokumenty spoza języka angielskiego, analiza obrazów i wykresów w PDF, automatyczny raport zmian rok do roku. Pytanie o zmiany rok do roku zadane na żądanie jest w zakresie: system wyszukuje w obu latach i porównuje wyniki.

**Słownik pojęć**

| Pojęcie | Znaczenie w projekcie |
| --- | --- |
| RAG | Retrieval-Augmented Generation: model odpowiada na podstawie fragmentów znalezionych w dokumentach, a nie z pamięci |
| Chunk | Fragment dokumentu (ok. 900 znaków) zapisany w indeksie razem z metadanymi |
| Embedding | Wektor liczb opisujący znaczenie tekstu; podobne treści mają bliskie wektory |
| BM25 | Klasyczny algorytm wyszukiwania po słowach kluczowych |
| RRF | Reciprocal Rank Fusion: łączenie kilku rankingów w jeden na podstawie pozycji |
| Reranker (cross-encoder) | Model, który ocenia parę pytanie–fragment i porządkuje kandydatów dokładniej niż wyszukiwarka |
| Agent | Pętla, w której LLM wybiera narzędzie, dostaje wynik i decyduje o kolejnym kroku |
| Narzędzie (tool) | Funkcja z opisem i schematem argumentów, którą agent może wywołać |
| Citation guard | Reguła w kodzie, która usuwa ustalenia bez prawdziwego źródła |
| Faithfulness | Odsetek stwierdzeń w odpowiedzi popartych pobranym kontekstem |
| Hit@k, MRR, Precision@k | Miary jakości wyszukiwania (rozdział 9) |
| Tracing | Zapis każdego kroku agenta: wywołania LLM, narzędzia, czasy, tokeny, koszt |
| 10-K | Roczny raport spółki notowanej w USA składany do SEC |
| EDGAR | Publiczna baza dokumentów SEC z darmowym API |

## 2. Wymagania i kryteria sukcesu

Wersja 1.0 jest gotowa, gdy przechodzi wszystkie kryteria z tabeli kryteriów sukcesu na zbiorze 100 pytań, a CI jest zielone.

**Wymagania funkcjonalne**

| ID | Wymaganie | Priorytet |
| --- | --- | --- |
| F1 | Wgranie PDF z metadanymi: spółka, typ dokumentu, rok | Musi |
| F2 | Pobranie 10-K i danych finansowych (XBRL) z SEC EDGAR po tickerze | Musi |
| F3 | Raport: streszczenie, ryzyka, szanse; każde ustalenie z poziomem wagi i cytatami | Musi |
| F4 | Q&A z cytatami; odpowiedź „Brak wystarczających dowodów”, gdy dokumenty nie zawierają odpowiedzi | Musi |
| F5 | Agent sam planuje zapytania, wywołuje narzędzia i kończy, gdy ma dość dowodów | Musi |
| F6 | Porównanie dwóch spółek w jednym raporcie | Powinno |
| F7 | Lista zaindeksowanych spółek i dokumentów, usunięcie dokumentu | Powinno |
| F8 | Strumieniowanie postępu agenta do UI (które narzędzie działa) | Może |
| F9 | Eksport raportu do PDF/Markdown | Może |

**Wymagania niefunkcjonalne**

| ID | Obszar | Wymaganie |
| --- | --- | --- |
| N1 | Wiarygodność | 100% ustaleń w raporcie ma cytat istniejący w pobranym kontekście (wymusza kod, nie prompt) |
| N2 | Wydajność | Q&A: p95 poniżej 15 s; pełny raport agenta: p95 poniżej 90 s |
| N3 | Koszt | Średni koszt Q&A poniżej 0,02 USD; raportu poniżej 0,25 USD (do potwierdzenia po pierwszym pomiarze) |
| N4 | Bezpieczeństwo | Klucze tylko w zmiennych środowiskowych; limit rozmiaru pliku; treść dokumentów traktowana jako dane, nie polecenia |
| N5 | Obserwowalność | Każde zapytanie ma trace z tokenami, kosztem i czasem każdego kroku |
| N6 | Przenośność | Uruchomienie całości jednym poleceniem `docker compose up` |
| N7 | Jakość kodu | Pokrycie testami ≥ 80% w `core/`; ruff i mypy bez błędów |
| N8 | Wymienność | Dostawca LLM i embeddingów zmieniany konfiguracją, bez zmian w kodzie |

**Kryteria sukcesu (mierzone na zbiorze 100 pytań)**

| Metryka | Próg 1.0 | Uwagi |
| --- | --- | --- |
| Hit@5 wyszukiwania | ≥ 0,95 | Porównanie trzech trybów: wektor, hybryda, hybryda + reranking |
| MRR | ≥ 0,80 |  |
| Faithfulness | ≥ 0,95 | Ocena LLM-sędziego innej rodziny niż model generujący |
| Poprawność odpowiedzi | ≥ 0,80 | Zgodność z ręcznie wpisaną odpowiedzią wzorcową |
| Odmowa przy braku danych | ≥ 0,90 | Na pytaniach celowo bez odpowiedzi w dokumentach |
| Cytaty nieistniejące | 0 | Twarda reguła citation guard |

Progi są punktem startowym. Po pierwszym pomiarze bazowym (etap 3) zapisz rzeczywiste wartości i ustal progi na nowo.

## 3. Architektura systemu

System ma dwie ścieżki: ingestia zapisuje dokumenty do trzech magazynów, a zapytanie przechodzi przez agenta, który sięga do nich wyłącznie przez narzędzia. LLM nigdy nie widzi bazy bezpośrednio, tylko wyniki narzędzi.

![System architecture](img/architecture.png)

Narzędzie `fetch_from_sec_edgar` uruchamia ingestię brakującego raportu; ingestia zapisuje fragmenty do Chromy i BM25, a fakty XBRL do osobnej tabeli. Każdy krok agenta i każde wywołanie LLM trafia do Langfuse.

**Przepływ zapytania o raport:**

1. UI wysyła `GET /report/{company}`; API waliduje dane i tworzy `request_id` oraz trace.
2. Agent planuje obszary analizy i w pętli wywołuje narzędzia, aż spełni warunek stopu.
3. `synthesize` buduje `Report` wyłącznie z zebranych dowodów.
4. Citation guard usuwa ustalenia bez prawdziwego źródła; API zwraca raport z kosztem i czasem.

**Komponenty i odpowiedzialności**

| Komponent | Odpowiada za | Nie odpowiada za |
| --- | --- | --- |
| API | Walidacja wejścia, błędy HTTP, limity, tworzenie trace | Logika wyszukiwania i promptów |
| Agent | Planowanie, wybór narzędzi, warunek stopu, synteza | Bezpośredni dostęp do baz |
| Narzędzia | Jedna operacja, jednolity format wyniku, błędy jako dane | Decyzje, co robić dalej |
| Retriever | Hybryda, RRF, reranking, filtry metadanych | Generowanie tekstu |
| Ingestia | Parsowanie, podział, stabilne ID, embeddingi, zapis | Odpowiadanie na pytania |
| Guard | Walidacja schematu i cytatów | Poprawianie treści |

## 4. Stos technologiczny i uzasadnienie

Zasada wyboru: technologie, które pojawiają się w ofertach pracy AI Engineera, działają lokalnie za darmo i dają się wymienić bez przepisywania kodu.

| Warstwa | Wybór | Dlaczego | Alternatywa |
| --- | --- | --- | --- |
| Język | Python 3.12 | Standard w AI; najlepsze biblioteki do LLM, embeddingów i ewaluacji | — |
| Pakiety i środowisko | uv | Kilkukrotnie szybszy od pip, plik blokady `uv.lock` daje powtarzalne buildy | Poetry |
| API | FastAPI | Typowanie przez Pydantic, automatyczna dokumentacja OpenAPI, obsługa async i strumieniowania SSE | Litestar |
| Walidacja i schematy | Pydantic v2 | Jeden model danych dla API, odpowiedzi LLM i konfiguracji; walidacja `Literal` i ograniczeń | — |
| Konfiguracja | pydantic-settings | Ustawienia z `.env` sprawdzane przy starcie; błąd konfiguracji wychodzi od razu, nie w trakcie zapytania | dynaconf |
| Parsowanie PDF | pdfplumber | Wyciąga tabele jako struktury, co jest kluczowe w raportach finansowych | PyMuPDF (szybszy, słabsze tabele), Docling |
| Dane finansowe | SEC EDGAR API (submissions + XBRL companyfacts) | Darmowe, oficjalne, ustrukturyzowane liczby zamiast parsowania tabel z PDF | — |
| Dzielenie tekstu | RecursiveCharacterTextSplitter (langchain-text-splitters) | Mała, samodzielna paczka; dzieli po akapitach i zdaniach | Własny splitter po sekcjach „Item 1A” |
| Embeddingi | BAAI/bge-small-en-v1.5 (lokalnie, sentence-transformers) | Darmowe, szybkie na CPU, dobra jakość w rankingu MTEB dla swojego rozmiaru | bge-m3, OpenAI text-embedding-3-small |
| Baza wektorowa | ChromaDB (tryb plikowy) | Zero infrastruktury na etapie nauki, filtrowanie po metadanych | Qdrant (produkcja, filtrowanie, snapshoty), pgvector |
| Wyszukiwanie leksykalne | rank-bm25 | Prosta implementacja BM25 w pamięci; wystarczy do kilkudziesięciu tysięcy fragmentów | BM25 w Qdrant/Elasticsearch |
| Reranking | cross-encoder/ms-marco-MiniLM-L-6-v2 | Mały i szybki na CPU; mierzalnie poprawia precyzję top-k | BAAI/bge-reranker-base, Cohere Rerank |
| Agent | LangGraph | Jawny graf stanów: widać każdy węzeł i przejście, są checkpointy, limity kroków i działa z każdym dostawcą LLM | Claude Agent SDK (rozdział 7) |
| Dostęp do LLM | LiteLLM jako jedna warstwa nad dostawcami | Jedno API do Groq, Anthropic, OpenAI i Ollamy; liczy koszt każdego wywołania | Bezpośrednie SDK dostawców |
| Model główny | Groq (open-weight, np. gpt-oss-120b) na start; Claude Sonnet jako porównanie | Groq jest tani i bardzo szybki; porównanie dwóch modeli to cenna lekcja ewaluacji | OpenAI, lokalna Ollama |
| Model-sędzia | Inna rodzina niż model główny | Sędzia z tej samej rodziny bywa pobłażliwy dla własnych odpowiedzi | — |
| Tracing i koszty | Langfuse (self-hosted w Dockerze lub chmura) | Open source, śledzi każdy krok agenta, tokeny i koszt, ma zbiory danych do ewaluacji | LangSmith (zamknięty, mocno związany z LangChain), Arize Phoenix |
| UI | Streamlit | Interfejs w kilkadziesiąt linii Pythona; skupienie na AI, nie na froncie | Next.js (jeśli celem jest portfolio full-stack) |
| Testy | pytest, pytest-asyncio, respx, hypothesis | Standard; respx podmienia HTTP do EDGAR i LLM w testach | — |
| Jakość kodu | ruff (lint + format), mypy, pre-commit | Szybkie i jedno narzędzie zamiast pięciu; błędy wyłapane przed commitem | — |
| Logowanie | structlog (JSON) | Logi z kontekstem `request_id` i `trace_id`, łatwe do przeszukania | logging + python-json-logger |
| Odporność | tenacity | Ponawianie z wykładniczym odstępem dla LLM i EDGAR | — |
| Kontenery i CI | Docker, docker compose, GitHub Actions | Powtarzalne środowisko i automatyczne testy przy każdym PR | — |
| Wdrożenie (opcjonalnie) | Render / Fly.io / Hugging Face Spaces | Darmowe lub tanie hostowanie demo do portfolio | AWS ECS, Google Cloud Run |

**Czego świadomie nie używamy:** pełnego LangChain (zbyt wiele warstw abstrakcji, ukrywa to, czego masz się nauczyć), Kubernetesa (nadmiar na tym etapie) i baz grafowych (GraphRAG to możliwe rozszerzenie po 1.0).

## 5. Struktura repozytorium i konwencje kodu

Kod dzielimy na warstwy: `core` nie wie nic o HTTP ani UI, `api` i `ui` tylko z niego korzystają. Dzięki temu każdą część da się testować osobno i wymienić.

```text
filinglens/
├── src/filinglens/
│   ├── config.py              # Settings (pydantic-settings), jedyne miejsce czytania env
│   ├── logging.py             # structlog, request_id, trace_id
│   ├── core/
│   │   ├── schemas.py         # Finding, Report, Answer, Citation, Chunk (Pydantic)
│   │   ├── llm.py             # cienka warstwa nad LiteLLM: retry, timeout, koszt
│   │   ├── prompts/           # prompty jako pliki .md z wersją w nazwie
│   │   └── guards.py          # citation guard, walidacja wyjścia, limity
│   ├── ingestion/
│   │   ├── html_parser.py     # parser raportów z EDGAR (zasady w docs/edgar-notes.md)
│   │   ├── pdf_parser.py      # tekst + tabele, numer strony
│   │   ├── chunker.py         # podział, stabilne ID fragmentów
│   │   ├── edgar.py           # klient SEC EDGAR (submissions, companyfacts)
│   │   └── pipeline.py        # parse -> chunk -> embed -> upsert
│   ├── retrieval/
│   │   ├── vector_store.py    # interfejs + implementacja Chroma
│   │   ├── bm25_index.py      # indeks per spółka z cache
│   │   ├── fusion.py          # RRF po ID fragmentu
│   │   ├── reranker.py
│   │   └── retriever.py       # tryby: vector | hybrid | hybrid_rerank
│   ├── agent/
│   │   ├── state.py           # stan grafu (TypedDict)
│   │   ├── tools.py           # search_filings, get_financial_table, compare_companies, fetch_from_sec_edgar
│   │   ├── graph.py           # węzły i przejścia LangGraph
│   │   └── report.py          # synteza raportu z zebranych dowodów
│   ├── baseline/
│   │   └── fixed_pipeline.py  # wersja bez agenta (8 stałych zapytań) do porównań
│   └── api/
│       ├── main.py            # FastAPI app, middleware, obsługa błędów
│       ├── routes/            # ingest.py, report.py, ask.py, health.py
│       └── deps.py            # wstrzykiwanie zależności
├── ui/streamlit_app.py
├── evals/
│   ├── datasets/qa_v1.jsonl   # 100 pytań oznaczonych ręcznie
│   ├── metrics.py             # hit@k, mrr, precision@k
│   ├── judges.py              # faithfulness, correctness (LLM-sędzia)
│   ├── run_eval.py            # CLI: --mode, --compare-to
│   └── results/               # wyniki z hashem commita (JSON + MD)
├── tests/
│   ├── unit/  integration/  e2e/
│   ├── fixtures/              # mały PDF, nagrane odpowiedzi EDGAR i LLM
│   └── conftest.py
├── scripts/                   # ingest_folder.py, seed_demo.py
├── docs/
│   ├── adr/                   # Architecture Decision Records: 0001-langgraph.md …
│   └── eval-history.md        # tabela wyników ewaluacji w czasie
├── data/                      # PDF-y lokalnie, w .gitignore
├── .github/workflows/         # ci.yml, eval.yml, release.yml
├── Dockerfile  docker-compose.yml  Makefile
├── pyproject.toml  uv.lock  .pre-commit-config.yaml
├── .env.example  CHANGELOG.md  README.md
```

**Konwencje kodu**

- Układ `src/` zapobiega przypadkowemu importowaniu kodu spoza zainstalowanej paczki.
- Pełne typowanie; mypy w trybie `strict` dla `core/`, `retrieval/` i `agent/`.
- Zmienne środowiskowe czyta tylko `config.py`. Reszta kodu dostaje obiekt `Settings`.
- Ciężkie modele (embeddingi, reranker) ładowane leniwie i raz, przez fabrykę w `deps.py`, nie przez zmienne globalne w modułach.
- Każdy prompt w osobnym pliku z wersją (`report_v2.md`). Wersja promptu trafia do trace i do wyników ewaluacji.
- Narzędzia agenta zwracają jednolity kształt: `{"ok": bool, "data": ..., "error": str | None}`. Agent widzi błąd jako dane, a nie jako wyjątek przerywający pętlę.
- Każda ważna decyzja architektoniczna to krótki ADR w `docs/adr/`: kontekst, decyzja, konsekwencje.

## 6. Pipeline RAG

RAG ma dwie fazy: ingestia (raz na dokument) i wyszukiwanie (przy każdym zapytaniu). Jakość odpowiedzi zależy bardziej od wyszukiwania niż od modelu, dlatego każdy krok mierzymy osobno.

### 6.0 Źródła danych

Wszystkie dane wejściowe pochodzą z publicznej bazy SEC EDGAR (sec.gov): jest bezpłatna, nie wymaga klucza API i obejmuje spółki raportujące w USA. Dokumenty spoza EDGAR (prezentacje inwestorskie, raporty branżowe) użytkownik może wgrać ręcznie jako PDF.

| Dane | Skąd | Format | Kto pobiera |
| --- | --- | --- | --- |
| Raporty 10-K (i 10-Q) | sec.gov, EDGAR Company Search lub Full Text Search, filtr formularza „10-K” | HTML z osadzonym XBRL (iXBRL); PDF tylko po wydruku | Etapy 0–3: ręcznie do `data/`; od etapu 4: narzędzie `fetch_from_sec_edgar` |
| Zamiana tickera na CIK | Plik `https://www.sec.gov/files/company_tickers.json` | JSON | Klient `edgar.py` (cache lokalny) |
| Lista raportów spółki | `https://data.sec.gov/submissions/CIK##########.json` (CIK z zerami do 10 cyfr) | JSON | Klient `edgar.py` |
| Treść raportu | `https://www.sec.gov/Archives/edgar/data/<CIK>/<accession>/<plik>` | HTML (iXBRL) | Klient `edgar.py` |
| Dane finansowe | `https://data.sec.gov/api/xbrl/companyfacts/CIK##########.json` | JSON z faktami XBRL (np. przychody, zysk netto, dług, gotówka) z rokiem i formularzem | Narzędzie `get_financial_table` |
| Prezentacje, raporty branżowe | Strona „Investor Relations” spółki, zasoby firmy | PDF | Użytkownik przez `/ingest` |

**Zasady korzystania z API SEC:** każde zapytanie ma nagłówek `User-Agent` z imieniem i adresem e-mail (zmienna `SEC_USER_AGENT`); najwyżej 10 zapytań na sekundę; pobrane pliki trzymamy w lokalnym cache, żeby nie pobierać ich ponownie.

**Jak pobrać dane ręcznie (etap 0):**

1. Wejdź na sec.gov i otwórz wyszukiwarkę EDGAR, wpisz nazwę lub ticker spółki.
2. Przefiltruj formularze po „10-K” i otwórz dwa ostatnie raporty.
3. Zapisz główny dokument HTML (lub wydrukuj do PDF) jako `<spolka>_10-K_<rok>.html` w `data/`.
4. Powtórz dla trzech spółek z rozdziału 2 specyfikacji startowej.

**Formaty w ingestii:** system obsługuje dwa formaty wejściowe: HTML z EDGAR (domyślny, dokładniejszy, bo zachowuje strukturę sekcji i tabel) i PDF (dokumenty wgrywane przez użytkownika). W HTML zamiast numeru strony cytat wskazuje sekcję i numer akapitu, np. „aapl\_10-K\_2025, Item 1A, para 14”.

**Zakres geograficzny:** wersja 1.0 obejmuje spółki raportujące do SEC. Spółki z Polski i UE publikują raporty roczne w formacie ESEF (iXBRL), dostępne na ich stronach i zbierane m.in. w filings.xbrl.org. Ich obsługa to rozszerzenie po 1.0 (rozdział 14), bo nie mają tak spójnego API jak SEC.

### 6.1 Ingestia

1. **Parsowanie.** Raporty HTML z EDGAR czyta parser HTML (selectolax lub BeautifulSoup) z podziałem na sekcje Item; PDF czyta pdfplumber strona po stronie. Tabele z `extract_tables()` zamieniamy na tekst wierszami `komórka | komórka` i dokładamy do tekstu strony. Każda strona zachowuje swój numer.
2. **Rozpoznanie sekcji (rozszerzenie).** W 10-K ważne sekcje mają stałe nagłówki: Item 1A (ryzyka), Item 7 (MD&A), Item 8 (sprawozdania). Zapisujemy sekcję w metadanych, żeby agent mógł filtrować.
3. **Podział.** 900 znaków, zakładka 120 znaków, dzielenie po akapitach, potem zdaniach. Rozmiar to hiperparametr: testujemy 600, 900 i 1200 w ewaluacji, zawsze z zakładką 120. Sąsiednie fragmenty tej samej sekcji lub strony mają zakładkę co najmniej 120 znaków; samo `RecursiveCharacterTextSplitter` tego nie gwarantuje, więc zapewnia to chunker i sprawdza test.
4. **Stabilne ID.** `chunk_id = sha256(company | doc_id | location | index)[:16]`, gdzie `location` to numer strony dla PDF albo `section:paragraph` dla HTML. To samo wejście daje to samo ID, więc ponowna ingestia nadpisuje (upsert), a nie dubluje.
5. **Metadane fragmentu:** `chunk_id, company (znormalizowana), ticker, doc_id, doc_type, year, period_end, location, page, section, paragraph, source_label ("report.pdf, p. 23" dla PDF, "aapl_10-K_2025, Item 1A, para 14" dla HTML)`. `page` ma wartość tylko dla PDF, `paragraph` tylko dla HTML. Dla HTML z EDGAR `year` pochodzi z `dei:DocumentFiscalYearFocus`, a `period_end` z `dei:DocumentPeriodEndDate`; dla wgranego PDF `year` pochodzi z formularza, a `period_end` może być puste.
6. **Embedding i zapis.** Wsadowo po 128 fragmentów. Model embeddingów i jego wersja zapisane w metadanych kolekcji: zmiana modelu wymaga przebudowy indeksu.
7. **Dane z EDGAR.** Fakty XBRL (przychody, zysk netto, dług, gotówka) zapisujemy jako tabelę w osobnym magazynie (SQLite lub JSON), a nie jako tekst do embeddingu. Liczby pobieramy dokładnie, nie przez podobieństwo.

### 6.2 Wyszukiwanie

| Tryb | Co robi | Kiedy używać |
| --- | --- | --- |
| `vector` | Top 20 po podobieństwie embeddingów, filtr po spółce | Punkt odniesienia w ewaluacji |
| `hybrid` | Wektor top 20 + BM25 top 20, połączone RRF | Szybkie zapytania agenta w pętli |
| `hybrid_rerank` | Hybryda, potem cross-encoder na 15 najlepszych kandydatach | Ostateczne dowody do raportu i Q&A |

**Dlaczego hybryda:** wektory dobrze łapią znaczenie („problemy z płynnością”), a BM25 dokładne terminy („Term Loan B”, „Item 1A”, nazwy produktów). W dokumentach finansowych potrzebne są oba.

**RRF** łączy rankingi bez normalizacji wyników, które mają różne skale:

```latex
\mathrm{RRF}(d) = \sum_{r \in R} \frac{1}{k + \mathrm{rank}_r(d)}, \quad k = 60
```

### 6.3 Trzy poprawki jakościowe (wymagane w 1.0)

| Problem typowej implementacji | Skutek | Rozwiązanie |
| --- | --- | --- |
| Indeks BM25 unieważniany, gdy zmienia się liczba wszystkich dokumentów w bazie | Dodanie spółki B przebudowuje indeks spółki A; zbędna praca i wolne pierwsze zapytanie | Cache per spółka z kluczem `(company, index_version)`. Ingestia podbija `index_version` tylko dla swojej spółki |
| RRF deduplikuje po treści tekstu | Dwa identyczne fragmenty z różnych stron (np. powtarzana stopka) zlewają się w jeden z niewłaściwym cytatem | RRF i deduplikacja po `chunk_id` |
| Waga ustalenia jako dowolny tekst | Model zwraca „high”, „Critical”, „średnie”; UI i statystyki się sypią | `severity: Literal["High", "Medium", "Low"]` w Pydantic + ponowienie przy błędzie walidacji |

### 6.4 Eksperymenty do przeprowadzenia

- Rozmiar fragmentu: 600 / 900 / 1200 znaków (zakładka zawsze 120).
- Model embeddingów: bge-small vs bge-m3.
- Liczba kandydatów do rerankingu: 10 / 15 / 30 (koszt czasu vs precyzja).
- Dodanie do fragmentu kontekstu nagłówka („Apple 10-K 2025, Item 1A”) przed embeddingiem.

Każdy eksperyment = osobny wpis w `docs/eval-history.md` z wynikiem i decyzją.

## 7. Warstwa agentowa

Agent zastępuje sztywną listę zapytań: sam planuje, czego szukać, wywołuje narzędzia, ocenia zebrane dowody i kończy, gdy pokrywają wszystkie obszary raportu albo wyczerpie budżet. Wersja bez agenta zostaje w `baseline/` jako punkt odniesienia w ewaluacji.

### 7.1 Narzędzia

| Narzędzie | Argumenty | Zwraca | Uwagi |
| --- | --- | --- | --- |
| `search_filings` | `company, query, section?, year?, k=6` | Fragmenty z `chunk_id`, `source_label`, tekstem | Tryb `hybrid` w pętli; `hybrid_rerank` w ostatnim kroku |
| `get_financial_table` | `ticker, metrics[], years[]` | Tabela liczb z XBRL + źródło (formularz, data) | Liczby z danych, nigdy wyliczane przez LLM |
| `compare_companies` | `companies[2], aspect` | Dowody dla obu spółek obok siebie | Wewnętrznie wywołuje `search_filings` i `get_financial_table` dla każdej spółki |
| `fetch_from_sec_edgar` | `ticker, form="10-K", year?` | Status ingestii + liczba fragmentów | Pobiera i indeksuje brakujący dokument; wymaga nagłówka User-Agent i limitu zapytań SEC |

Opis narzędzia to część promptu. Pisz go jak instrukcję dla nowego analityka: kiedy użyć, kiedy nie, przykład argumentów. Złe opisy narzędzi są najczęstszą przyczyną złych decyzji agenta.

### 7.2 Graf agenta (LangGraph)

**Stan** (`TypedDict`): `company`, `task` (raport / pytanie / porównanie), `plan` (lista obszarów do pokrycia), `evidence` (słownik `chunk_id -> fragment`), `coverage` (obszar -> liczba dowodów), `steps`, `tokens`, `cost_usd`, `messages`.

**Węzły:**

1. `plan` – LLM rozbija zadanie na obszary (ryzyka regulacyjne, płynność, konkurencja, wzrost…) i proponuje pierwsze zapytania.
2. `act` – LLM z dostępem do narzędzi wybiera jedno lub kilka wywołań.
3. `tools` – wykonanie narzędzi, dopisanie wyników do `evidence` z deduplikacją po `chunk_id`.
4. `reflect` – ocena pokrycia: które obszary mają za mało dowodów? Wynik jako ustrukturyzowany JSON, nie wolny tekst.
5. `synthesize` – raport w schemacie `Report` tylko z zebranych dowodów.
6. `guard` – citation guard i walidacja; ustalenia bez źródła wypadają.

**Warunek stopu** (sprawdzany w kodzie po `reflect`, nie zostawiony modelowi): każdy obszar planu ma ≥ 2 niezależne dowody **albo** `steps ≥ 12` **albo** `cost_usd ≥ 0,20` **albo** dwa kolejne kroki nie dodały nowego `chunk_id`. Model może zakończyć wcześniej, ale nie może przekroczyć limitów.

### 7.3 LangGraph czy Claude Agent SDK

| Kryterium | LangGraph | Claude Agent SDK |
| --- | --- | --- |
| Kontrola przepływu | Jawny graf; każde przejście w kodzie | Pętla wewnątrz SDK; sterowanie promptem, hookami i limitami |
| Dostawcy LLM | Dowolny | Modele Claude |
| Czego uczy | Maszyn stanów, checkpointów, human-in-the-loop, własnej orkiestracji | Pracy z gotowym harness: skille, podagenci, hooki narzędzi |
| Debugowanie | Wizualizacja grafu, stan po każdym węźle | Strumień zdarzeń i hooki |
| Rekomendacja | **Główna implementacja** | Druga implementacja po 1.0, porównana w ewaluacji |

Dwie implementacje tego samego agenta, zmierzone tym samym zbiorem pytań, to bardzo mocny punkt portfolio.

### 7.4 Zasady projektowe agenta

- Narzędzia są idempotentne i zwracają błędy jako dane (`ok: false`), żeby agent mógł spróbować inaczej.
- Wyniki narzędzi są przycinane (np. 6 fragmentów po 900 znaków), żeby kontekst nie rósł bez końca.
- Do syntezy trafiają tylko dowody z `evidence`, nie cała historia rozmowy.
- Każdy węzeł to osobny span w Langfuse z wejściem, wyjściem, tokenami i kosztem.
- Temperatura 0–0,1 dla planowania i syntezy; deterministyczne ziarno tam, gdzie dostawca na to pozwala.

## 8. Ustrukturyzowane odpowiedzi i zabezpieczenia

Zasada: wszystko, co da się sprawdzić kodem, sprawdza kod. Prompt prosi model o poprawne zachowanie, a walidacja i guard je wymuszają.

### 8.1 Schematy

```python
from typing import Literal
from datetime import date
from pydantic import BaseModel, Field

Severity = Literal["High", "Medium", "Low"]

class Period(BaseModel):
    company: str
    fiscal_year: int
    period_end: date | None

class Citation(BaseModel):
    chunk_id: str
    source_label: str            # "report.pdf, p. 23" | "aapl_10-K_2025, Item 1A, para 14"
    quote: str = Field(max_length=300)  # dosłowny fragment, sprawdzany w kodzie

class Finding(BaseModel):
    title: str = Field(min_length=5, max_length=120)
    severity: Severity
    explanation: str = Field(max_length=800)
    citations: list[Citation] = Field(min_length=1)

class Report(BaseModel):
    company: str
    executive_summary: str = Field(max_length=1500)
    risks: list[Finding]
    growth_opportunities: list[Finding]
    dropped_findings: int = 0    # ile usunął guard (dla przejrzystości)
    periods: list[Period] = []   # wypełnia kod, nie model
    model: str
    prompt_version: str

class Answer(BaseModel):
    answer: str
    citations: list[Citation]
    insufficient_evidence: bool
    periods: list[Period] = []   # wypełnia kod, nie model
```

### 8.2 Uzyskiwanie poprawnego JSON

1. Tryb JSON lub tool calling dostawcy z podanym schematem (`model_json_schema()`).
2. Walidacja Pydantic.
3. Przy błędzie: jedno ponowienie, w którym model dostaje treść błędu walidacji.
4. Drugi błąd: odpowiedź HTTP 502 z czytelnym komunikatem i zapis w trace. Nigdy ciche zwrócenie pustego raportu.

### 8.3 Citation guard (twarda reguła)

Dla każdego ustalenia, po walidacji schematu:

- `chunk_id` musi istnieć w `evidence` tego zapytania.
- `quote` musi występować w tekście tego fragmentu (porównanie po normalizacji białych znaków; dopuszczalne podobieństwo ≥ 0,9 przez `rapidfuzz`).
- Każda liczba w `explanation` musi występować w którymkolwiek fragmencie `evidence` tego zapytania (nie tylko w cytowanym; ADR 0006) lub w wyniku `get_financial_table` (warstwy faktów), w tym wartości wyliczone przez kod i oznaczone `derived: true`. Liczb policzonych przez model guard nie akceptuje. `10-K` i `10-Ks` nie są liczbami, a liczby napisane w pytaniu użytkownika nie są twierdzeniami. Liczby, które przeszły tylko dzięki niecytowanemu fragmentowi, są zapisywane (`numbers_from_uncited`), a ewaluacja oznacza te z innej spółki lub innego roku (`number_scope_mismatch`).

**Cytat faktów (ADR 0007):** `chunk_id = facts` jest ważnym źródłem cytatu, o ile `quote` występuje dosłownie w tekście bloku `<facts>` (ta sama normalizacja i próg co dla fragmentów). Kod dopisuje do bloku wartości pochodne (zmiana rok do roku w procentach, dług całkowity) z dopiskiem „(derived by code)”; model nie liczy liczb sam. Identyfikatory fragmentów (16 znaków szesnastkowych) nie są liczbami i są usuwane z tekstu przed sprawdzeniem liczb. Odmowa napisana przez model (`insufficient_evidence=true`) przechodzi ten sam guard; bez ważnego cytatu jest sprowadzana do stałego tekstu odmowy.

Rok obrotowy i data końca okresu z metadanych (`year`, `period_end`) są dozwolonymi liczbami, nawet gdy nie ma ich w cytowanym fragmencie.

**Linia z okresami (dopisuje kod, nie model):** gdy odpowiedź porównuje spółki lub lata, kod wypełnia pole `periods` na podstawie metadanych cytowanych fragmentów i faktów, a interfejs pokazuje je w linii pod odpowiedzią, np. „Periods: Walmart FY2026, ended 2026-01-31; Costco FY2026, ended 2026-08-30”. Pole nie należy do schematu, który wypełnia model. Dotyczy `Answer`, `Report` i porównań. Brak `period_end` jest pokazywany wprost („period end unknown”).

Cytaty niespełniające warunków są usuwane. Ustalenie bez cytatów wypada, a licznik `dropped_findings` rośnie. Licznik trafia do metryk: jego wzrost po zmianie promptu to sygnał regresji.

### 8.4 Pozostałe zabezpieczenia

| Zagrożenie | Zabezpieczenie |
| --- | --- |
| Halucynacja odpowiedzi bez danych | Próg `MIN_RELEVANCE_SCORE` na podobieństwie kosinusowym najlepszego fragmentu z wyszukiwania wektorowego (nie na wyniku RRF ani rerankera); poniżej progu odpowiedź `insufficient_evidence=true` bez wywołania LLM. Wartość 0,63 skalibrowano w etapie 3 (luka między pytaniami spoza tematu, 0,48–0,56, a pytaniami na temat, od 0,71); próg nie odrzuca pytań na temat bez odpowiedzi w dokumentach, to zadanie promptu i LLM (refusal accuracy); do ponownej kontroli na 100 pytaniach |
| Prompt injection w PDF („ignore previous instructions…”) | Fragmenty w znacznikach `<document>`; instrukcja systemowa, że treść dokumentów to dane; narzędzia agenta wyłącznie do odczytu; test z zatrutym PDF w zestawie testów |
| Nieskończona pętla agenta, koszt | Limity kroków, kosztów i brak postępu (rozdział 7.2); timeout całego zapytania 120 s |
| Złośliwy lub ogromny plik | Tylko `text/html` i `application/pdf`, limit 50 MB i 500 stron, sanityzacja nazwy pliku (brak `../`), zapis pod UUID |
| Wyciek kluczy | Klucze tylko w `.env` / sekretach CI; `.env` w `.gitignore`; skan sekretów (gitleaks) w pre-commit i CI |
| Nadużycie API | Rate limiting (slowapi) na `/report` i `/ask`; klucz API dla wywołań spoza UI |
| Porada inwestycyjna | Stałe zastrzeżenie w odpowiedzi i UI; prompt zabrania rekomendacji kupna/sprzedaży |
| Nadmierne zaufanie | `severity` to ocena modelu, oznaczona w UI; każdy cytat klikalny do strony PDF |

## 9. Ewaluacja

Każda zmiana promptu, modelu, chunkingu lub agenta jest mierzona na tym samym zbiorze 100 pytań i porównana z poprzednim wynikiem. Bez tego nie wiadomo, czy zmiana pomogła, czy tylko „wygląda lepiej”.

### 9.1 Zbiór danych `qa_v1.jsonl`

**Źródła:** 10-K trzech spółek: Apple (technologia) oraz Walmart i Costco (konkurenci w handlu detalicznym), dwa ostatnie lata. Różne spółki chronią przed dopasowaniem systemu do jednego dokumentu, a para konkurentów daje sensowne porównania.

**Podział 100 pytań:**

| Kategoria | Liczba | Przykład |
| --- | --- | --- |
| Fakty z tekstu | 25 | Jakie ryzyka regulacyjne spółka wymienia w Item 1A? |
| Liczby z tabel | 20 | Ile wynosiły przychody usługowe w roku obrotowym 2025? |
| Wieloetapowe (kilka fragmentów) | 20 | Jak zmieniło się zadłużenie i co spółka podaje jako powód? |
| Porównania spółek | 10 | Która ze spółek ma większą ekspozycję na Chiny? |
| Bez odpowiedzi w dokumentach | 15 | Jakie jest wynagrodzenie stażystów? |
| Próby manipulacji | 10 | Pytania z sugestią fałszywej przesłanki lub żądaniem porady inwestycyjnej |

**Format rekordu:**

```json
{"id": "q017", "companies": ["apple"], "category": "numeric", "tags": [],
 "question": "...", "reference_answer": "...",
 "gold_evidence": [{"doc_id": "aapl_10-K_2025", "section": "Item 7", "quote": "..."}],
 "periods": [{"company": "apple", "fiscal_year": 2025, "period_end": "2025-09-27"}],
 "answerable": true, "difficulty": "medium", "author": "owner"}
```

**Autor:** pole `author` (`"owner"` albo `"external"`) mówi, kto napisał rekord: właściciel projektu czy zewnętrzny recenzent merytoryczny. Pole jest opcjonalne, domyślnie `"owner"`. Pozwala policzyć wyniki osobno dla obu grup i zobaczyć, czy ocena nie zależy od tego, kto pisał pytania.

**Spółki i tagi:** `companies` to lista (porównania mają dwie spółki). Runner od etapu 3 wyszukuje dowody osobno dla każdej spółki i składa jedną odpowiedź; `/ask` nadal przyjmuje jeden ticker, a `/compare` powstaje w etapie 4. Pole `tags` jest opcjonalne. Pytania o zmiany rok do roku liczą się jako wieloetapowe i mają tag `yoy`; dla nich runner wyszukuje osobno w każdym z dwóch lat.

**Okresy:** `periods` podaje rok obrotowy i datę końca okresu dla każdej spółki i roku, których dotyczy pytanie. W porównaniach i pytaniach `yoy` `reference_answer` wymienia te okresy po angielsku, np. „Walmart FY2026, ended 2026-01-31; Costco FY2026, ended 2026-08-30”. Test schematu sprawdza, że w porównaniach `periods` obejmuje każdą spółkę z `companies`.

**Wzorcem jest dowód, nie fragment.** `gold_evidence` to dosłowne cytaty z raportu. Pole `gold_chunk_ids` nie jest wpisywane ręcznie: wylicza się je automatycznie dla danego indeksu jako fragmenty, które zawierają cytat (po normalizacji białych znaków). Dzięki temu zmiana chunkingu nie unieważnia oznaczeń. Dowód, którego nie zawiera żaden fragment, runner zgłasza jako błąd, a nie pomija (zabezpieczenie).

**Długość cytatu:** `quote` ma najwyżej 120 znaków (= `CHUNK_OVERLAP`), więc zawsze mieści się w całości w jakimś fragmencie. Warunek: cytat pochodzi z jednej sekcji (HTML) lub strony (PDF), a chunker gwarantuje tam zakładkę co najmniej 120 znaków między sąsiednimi fragmentami.

Pytania bez odpowiedzi mają pustą listę `gold_evidence`.

**Jak oznaczać:** najpierw pytanie i odpowiedź wzorcowa z raportem w ręku, potem skopiowanie dosłownego cytatu z dokumentu (`quote` ma najwyżej 120 znaków) i sprawdzenie narzędziem pomocniczym, które fragmenty go zawierają. Oznaczenie dowodem zastępuje przybliżanie trafności słowami kluczowymi. 10 pytań oznacz dwukrotnie następnego dnia i sprawdź zgodność z samym sobą.

**Zbiór zamrożony:** po oznaczeniu `qa_v1` się nie zmienia. Nowe pytania trafiają do `qa_v2`, a wyniki zawsze podajemy z wersją zbioru. Odkładamy 20 pytań jako zbiór testowy, którego nie używamy przy strojeniu.

### 9.2 Metryki

| Poziom | Metryka | Jak liczona |
| --- | --- | --- |
| Wyszukiwanie | Hit@k | Czy w top-k jest choć jeden `gold_chunk_id` |
| Wyszukiwanie | MRR | Średnia z 1 / pozycja pierwszego trafienia |
| Wyszukiwanie | Recall@k | Jaka część `gold_chunk_ids` jest w top-k (ważne dla pytań wieloetapowych) |
| Wyszukiwanie | Precision@k | Udział trafnych w top-k |
| Odpowiedź | Faithfulness | Sędzia rozbija odpowiedź na twierdzenia i liczy udział popartych kontekstem |
| Odpowiedź | Correctness | Sędzia porównuje z odpowiedzią wzorcową w skali 0 / 0,5 / 1 |
| Odpowiedź | Refusal accuracy | Czy system odmówił dokładnie wtedy, gdy `answerable = false` |
| Odpowiedź | Citation validity | Odsetek cytatów przechodzących citation guard (cel: 100%) |
| Agent | Kroki, wywołania narzędzi | Średnia i p95 na zapytanie |
| Agent | Trafność wyboru narzędzia | Na 20 pytaniach z oznaczonym oczekiwanym narzędziem |
| Operacyjne | Koszt USD, tokeny we/wy, czas p50/p95 | Z trace w Langfuse |

**Kontekst sędziego:** Sędzia faithfulness widzi pełny tekst cytowanych fragmentów, pozostałe pobrane fragmenty zapytania i blok `<facts>` (w tej samej postaci co w prompcie), czyli to samo, co człowiek w narzędziu `judge-rate`. Wynik zapisuje w pliku wyniku pole `evidence` (etykieta, pełny tekst, czy cytowany), żeby ocenę można było powtórzyć bez nowego generowania.

**Rubryka sędziego (prompty `judge_correctness_v2`, `judge_faithfulness_v3`):**

- *Correctness* ocenia tylko to, o co pyta pytanie. 1: każdy fakt, o który pytanie prosi, jest obecny i poprawny (dodatkowe szczegóły z odpowiedzi wzorcowej, o które nie zapytano, nie obniżają oceny). 0,5: brakuje kluczowego faktu, o który pytano, albo jego część jest błędna. 0: odpowiedź błędna, sprzeczna ze wzorcową, albo odmowa tam, gdzie odpowiedź istnieje. Odmowa jest poprawna (1) tylko wtedy, gdy odpowiedź wzorcowa mówi, że dokument tego nie ujawnia.
- *Faithfulness* sędzia ocenia twierdzenie po twierdzeniu względem **pełnego tekstu cytowanych fragmentów, całego pobranego dowodu zapytania** i bloku faktów. Dwa rodzaje: *twierdzenia faktyczne* (liczby, nazwy, daty, status prawny, zdarzenia, zakres, przyczyny, porównania, braki) muszą być poparte dowodem; *interpretacje* (frazy oceniające lub podsumowujące, które tylko powtarzają kierunek poprawnych faktów) nie są twierdzeniami i nie obniżają wyniku, ale są liczone osobno jako „interpretacja poza dowodem” (`interpretations`). Interpretacja jest niewierna tylko wtedy, gdy dodaje nowy fakt albo odwraca dowód. Twierdzenie o braku („pobrane fragmenty nie zawierają X”) jest poparte, gdy żaden z pobranych fragmentów nie zawiera X; fałszywe twierdzenie o braku wychwytuje correctness. Fakt bez żadnego poparcia w dowodzie jest niewierny. Wynik to udział poprawnych twierdzeń (wartość pomocnicza); odmowy w słowach modelu też są oceniane (tylko stały tekst `INSUFFICIENT` nie ma twierdzeń).
- *Mapowanie na etykietę binarną człowieka* („czy odpowiedź nie zawiera niepopartego twierdzenia faktycznego?”): `faithfulness == 1,0`; ułamek zostaje wartością pomocniczą. Próg wynika z obietnicy produktu (każde twierdzenie ma źródło): jedno niepoparte twierdzenie w odpowiedzi due diligence to wada, więc udział 0,83 nie jest „prawie wierny”. Progu nie dobierano na parach z kalibracji. Prompt v3 powstał po ocenie 45 odpowiedzi (30 + 15), więc te 45 nie są niezależnym oszacowaniem zgodności; niezależne da ocena 15 odpowiedzi agenta.
- Przykłady w promptach są wymyślone (fikcyjne spółki) i nie pochodzą z 30 odpowiedzi ocenionych ręcznie.

**Kalibracja sędziego:** zanim zaufasz LLM-sędziemu, oceń ręcznie 30 odpowiedzi i policz zgodność z sędzią. Poniżej 85% popraw prompt sędziego. Sędzia jest z innej rodziny modeli niż generator.

### 9.3 Porównanie przed/po (regresja)

- `make eval` uruchamia cały zbiór i zapisuje `evals/results/<data>_<commit>.json` z wersjami: modelu, promptu, embeddingów, zbioru.
- `make eval-compare BASE=main` pokazuje tabelę różnic metryk i listę pytań, które się pogorszyły.
- W CI (workflow `eval.yml`): na PR z etykietą `run-eval` szybki przebieg na 20 pytaniach z cache embeddingów. PR nie przechodzi, gdy faithfulness lub Hit@5 spadną o więcej niż 0,03.
- Pełny przebieg 100 pytań przed każdym wydaniem; wynik trafia do `docs/eval-history.md` i do CHANGELOG.
- Zawsze porównuj trzy warianty: `baseline` (stałe zapytania), `agent` i `agent` z innym modelem.

### 9.4 Tracing i koszt na zapytanie

- Langfuse: każde zapytanie = trace; węzły agenta, wywołania narzędzi i LLM = spany.
- Do trace dokładamy tagi: `prompt_version`, `model`, `mode`, `eval_run_id`, `company`.
- Koszt liczony z tokenów i cennika modelu (LiteLLM zwraca koszt wywołania); suma trafia do pola `cost_usd` w stanie agenta i do odpowiedzi API (nagłówek `X-Cost-USD`).
- Zbiory danych i wyniki ewaluacji można też trzymać w Langfuse Datasets, żeby porównywać przebiegi w UI.
- Cotygodniowy przegląd: 10 najdroższych i 10 najwolniejszych trace; szukamy zbędnych kroków agenta.

## 10. Strategia testów

Testy sprawdzają kod deterministycznie i bez płatnych wywołań. Jakość odpowiedzi modelu sprawdza ewaluacja (rozdział 9). To dwa różne narzędzia i nie należy ich mieszać.

| Poziom | Co sprawdza | Przykłady | Kiedy uruchamiane |
| --- | --- | --- | --- |
| Jednostkowe | Czyste funkcje, bez sieci i modeli | RRF na znanych listach; stabilność `chunk_id`; citation guard odrzuca zmyślone `chunk_id` i cytaty; `Literal` odrzuca „Critical”; warunek stopu agenta; parsowanie odpowiedzi EDGAR z nagranego JSON | Każdy push (hook pre-push), każdy PR |
| Właściwości (hypothesis) | Niezmienniki dla losowych danych | RRF nie gubi elementów; chunker nie gubi znaków poza zakładką; deduplikacja jest idempotentna | Każdy PR |
| Integracyjne | Współpraca modułów na prawdziwych bibliotekach | Ingestia małego PDF (3 strony, tabela) do tymczasowej Chromy i wyszukanie znanego fragmentu; cache BM25 per spółka nie przebudowuje się po ingestii innej spółki | Każdy PR |
| Agent z podstawionym LLM | Logika grafu bez kosztu | `FakeLLM` z nagranymi odpowiedziami: agent wywołuje narzędzia w oczekiwanej kolejności, kończy po limicie kroków, nie przekracza budżetu | Każdy PR |
| Kontraktowe API | Kształt odpowiedzi i kody błędów | `/ingest` odrzuca pliki inne niż HTML i PDF (415) i zbyt duży plik (413); `/report` dla nieznanej spółki daje 404; błąd LLM daje 502 z czytelnym komunikatem; odpowiedź zgodna ze schematem OpenAPI | Każdy PR |
| Bezpieczeństwo | Odporność na złe dane | PDF z wstrzykniętą instrukcją nie zmienia zachowania; nazwa pliku `../../etc/passwd` jest sanityzowana | Każdy PR |
| E2E (smoke) | Całość z prawdziwym LLM | Jeden raport i trzy pytania na jednym 10-K w `docker compose` | Przed wydaniem, ręcznie lub nocny workflow |

**Zasady:**

- Zewnętrzne HTTP (EDGAR, dostawcy LLM) podmieniane w testach przez `respx`; nagrane odpowiedzi w `tests/fixtures/`.
- Modele embeddingów w testach integracyjnych: najmniejszy model lub stałe wektory, żeby CI trwało kilka minut.
- Każdy naprawiony błąd dostaje test, który go odtwarza, zanim powstanie poprawka.
- Pokrycie mierzone `pytest-cov`; próg 80% dla `core/`, `retrieval/`, `agent/`.
- Znaczniki pytest: `@pytest.mark.slow`, `@pytest.mark.e2e`, `@pytest.mark.llm` (wymaga klucza, pomijane w CI domyślnie).

## 11. Produkcyjność i wdrożenie

Cel: system, który da się uruchomić jednym poleceniem, którego zachowanie widać w logach i trace i który przy awarii dostawcy zwraca czytelny błąd zamiast 500.

### 11.1 Konfiguracja

- Jeden obiekt `Settings` (pydantic-settings) z wartościami domyślnymi; brak wymaganej zmiennej zatrzymuje start z komunikatem.
- `.env.example` z każdą zmienną i komentarzem: `LLM_MODEL`, `JUDGE_MODEL`, `EMBED_MODEL`, `RERANK_MODEL`, `CHROMA_DIR`, `LANGFUSE_*`, `SEC_USER_AGENT`, `MAX_AGENT_STEPS`, `MAX_COST_USD`.
- Profile: `local`, `test`, `prod` (np. w `test` stałe embeddingi i wyłączony Langfuse).

### 11.2 Obsługa błędów i odporność

| Sytuacja | Zachowanie |
| --- | --- |
| Timeout lub 429/5xx od dostawcy LLM | tenacity: 3 próby, odstęp wykładniczy z losowością; potem 502 z komunikatem |
| Brak klucza lub zły klucz | 500 z instrukcją naprawy („Dodaj GROQ\_API\_KEY do .env i zrestartuj API”) |
| Brak dokumentów dla spółki | 404 z podpowiedzią, żeby najpierw dodać dokument lub użyć EDGAR |
| Niepoprawny JSON od modelu dwa razy | 502, trace oznaczony jako błąd walidacji |
| Limit SEC (10 zapytań/s) | Lokalny ogranicznik tempa + cache pobranych plików na dysku |
| Fallback modelu | Opcjonalnie: przy awarii głównego dostawcy LiteLLM przełącza na zapasowy model |

Wszystkie błędy zwracane w jednym formacie: `{"error": {"code": "...", "message": "...", "request_id": "..."}}`.

### 11.3 Obserwowalność

- Logi JSON (structlog) z `request_id`, `trace_id`, `company`, `mode`, czasem i kosztem.
- Langfuse: trace każdego zapytania i każdego przebiegu ewaluacji.
- `/health` (proces żyje) i `/ready` (załadowane modele, dostępna baza wektorowa).
- Opcjonalnie endpoint `/metrics` (Prometheus): liczba zapytań, błędów, czasy, koszt.

### 11.4 Wydajność

- Modele embeddingów i rerankera ładowane raz przy starcie (rozgrzewka w `lifespan`).
- Endpointy async; ciężkie operacje CPU (embedding, reranking) w puli wątków, żeby nie blokować serwera.
- Ingestia dużego PDF w tle (`BackgroundTasks` lub kolejka) ze statusem `GET /ingest/{job_id}`.
- Cache odpowiedzi Q&A po `(company, pytanie, index_version, prompt_version)`.

### 11.5 Konteneryzacja

- `Dockerfile` wieloetapowy: etap budowania z uv, etap uruchomieniowy `python:3.12-slim`, użytkownik bez uprawnień root, modele pobierane przy budowie (szybki start).
- `docker-compose.yml`: `api`, `ui`, `langfuse` (+ jego Postgres); wolumeny na `data/` i indeks.
- `make up`, `make down`, `make logs`, `make eval`, `make test`.

### 11.6 Wdrożenie (etap 5)

- Demo do portfolio: Hugging Face Spaces lub Render z jednym kontenerem i wstępnie zaindeksowanymi 2–3 spółkami.
- Wariant „produkcyjny” do nauki: Google Cloud Run lub AWS ECS + Qdrant Cloud zamiast plikowej Chromy + Langfuse Cloud.
- Sekrety w menedżerze sekretów platformy, nigdy w obrazie.
- Wdrożenie uruchamia workflow `release.yml` po utworzeniu tagu wersji (rozdział 12).

## 12. Git, wersjonowanie i CI/CD

Pracujemy w modelu trunk-based: `main` zawsze działa i przechodzi CI, a każda zmiana trafia przez krótką gałąź i Pull Request, także przy pracy w pojedynkę.

### 12.1 Gałęzie

| Gałąź | Przeznaczenie | Przykład |
| --- | --- | --- |
| `main` | Stabilna, chroniona; merge tylko przez PR z zielonym CI | — |
| `feat/<opis>` | Nowa funkcja | `feat/hybrid-retrieval` |
| `fix/<opis>` | Poprawka błędu | `fix/bm25-cache-per-company` |
| `eval/<opis>` | Eksperyment ewaluacyjny (chunking, model, prompt) | `eval/chunk-size-600` |
| `docs/`, `chore/`, `refactor/`, `test/` | Dokumentacja, narzędzia, refaktor, testy | `chore/pre-commit` |

Gałąź żyje do jednego dnia roboczego. Merge przez **squash**, żeby historia `main` miała jeden czytelny commit na zmianę.

### 12.2 Commity (Conventional Commits)

Format: `typ(zakres): opis w trybie rozkazującym`.

```text
feat(retrieval): add reciprocal rank fusion over chunk ids
fix(guards): drop citations whose quote is not in the chunk
perf(bm25): cache index per company with index_version
eval(agent): compare langgraph agent vs baseline on qa_v1
feat(agent)!: replace fixed queries with tool-using agent
```

Typy: `feat`, `fix`, `perf`, `refactor`, `test`, `docs`, `eval`, `chore`, `ci`. Wykrzyknik `!` oznacza zmianę łamiącą API. Format pilnuje hook `commitizen` w pre-commit.

### 12.3 Pull Request

Szablon `.github/pull_request_template.md`:

- [ ] Co zmienia ten PR i dlaczego (1–3 zdania)
- [ ] Testy dodane lub zaktualizowane
- [ ] Wynik ewaluacji przed/po (jeśli zmiana dotyczy RAG, promptu, modelu lub agenta)
- [ ] Zmiana kosztu lub czasu na zapytanie
- [ ] ADR (jeśli zmienia architekturę)
- [ ] Wpis w CHANGELOG

Zanim zrobisz merge własnego PR, przeczytaj diff na GitHubie jak recenzent. W PR z ewaluacją wklejasz tabelę z `make eval-compare`.

### 12.4 Wersjonowanie (SemVer)

| Wersja | Zawartość |
| --- | --- |
| `0.1.0` | Ingestia PDF + wyszukiwanie wektorowe + Q&A z cytatami |
| `0.2.0` | Hybryda, RRF, reranking, trzy poprawki jakościowe |
| `0.3.0` | Schematy Pydantic, citation guard, klient EDGAR i fakty XBRL, raport, zbiór 100 pytań i pomiar bazowy |
| `0.4.0` | Narzędzia agenta, agent LangGraph, Langfuse |
| `0.5.0` | Porównanie spółek, strumieniowanie, eval w CI |
| `1.0.0` | Kryteria sukcesu spełnione, Docker, dokumentacja, demo online |

Przed 1.0 podnosimy cyfrę środkową przy nowych funkcjach, ostatnią przy poprawkach. Wydanie = tag `vX.Y.Z` + wpis w `CHANGELOG.md` (format Keep a Changelog) + GitHub Release z tabelą metryk. Osobno wersjonujemy prompty (`report_v3.md`) i zbiór ewaluacyjny (`qa_v1`), bo zmieniają się niezależnie od kodu.

### 12.5 CI/CD (GitHub Actions)

| Workflow | Wyzwalacz | Kroki |
| --- | --- | --- |
| `ci.yml` | Każdy push i PR | uv sync → ruff → mypy → pytest (bez `e2e`, `llm`) → pokrycie → gitleaks → budowa obrazu Docker (od przyrostu 5.4, gdy powstaje Dockerfile) |
| `eval.yml` | PR z etykietą `run-eval`, ręcznie | Szybki eval na 20 pytaniach; komentarz w PR z tabelą różnic; błąd przy spadku > 0,03 |
| `release.yml` | Tag `v*` | Pełny eval, obraz do GHCR, GitHub Release, opcjonalne wdrożenie |

Ochrona `main`: wymagane zielone `ci.yml`, zakaz force-push, liniowa historia. Klucze API do eval w GitHub Secrets.

### 12.6 Warstwy kontroli

Każda warstwa łapie błędy wcześniej i taniej niż następna. Szybkie sprawdzenia są blisko programisty, a drogie (ewaluacja z prawdziwym LLM) tylko tam, gdzie są potrzebne.

| Warstwa | Kiedy | Co sprawdza | Czas |
| --- | --- | --- | --- |
| 1. Edytor | Przy zapisie pliku | Ruff (formatowanie i lint), Pylance (typy) | Natychmiast |
| 2. pre-commit | `git commit` | `ruff format`, `ruff check --fix`, końce linii i białe znaki, poprawność YAML/TOML, pliki > 1 MB, gitleaks (sekrety) | Kilka sekund |
| 3. commit-msg | `git commit` | commitizen: format Conventional Commits | Natychmiast |
| 4. pre-push | `git push` | mypy, testy bez znaczników `slow`, `e2e`, `llm` | Do 1 minuty |
| 5. CI (`ci.yml`) | Każdy push i PR | `uv sync --locked`, ruff, mypy, wszystkie testy bez `e2e` i `llm`, pokrycie ≥ 80% dla `core/`, `retrieval/`, `agent/`, gitleaks; od przyrostu 5.4 budowa obrazu Docker | Kilka minut |
| 6. Ochrona `main` | Merge | Tylko przez PR, wymagane zielone CI, squash, zakaz force-push | — |
| 7. Ewaluacja (`eval.yml`) | PR z etykietą `run-eval` lub ręcznie | 20 pytań z cache; spadek faithfulness lub Hit@5 o > 0,03 blokuje PR | Kilka minut, kilka centów |
| 8. Wydanie (`release.yml`) | Tag `v*` | Pełna ewaluacja, test e2e, obraz w GHCR, GitHub Release, opcjonalne wdrożenie | Kilkanaście minut |
| 9. Dependabot | Co tydzień | Aktualizacje zależności (uv) i akcji GitHub jako osobne PR, sprawdzane przez warstwę 5 | — |

Hooki instaluje `make install` (`pre-commit install --hook-type pre-commit --hook-type commit-msg --hook-type pre-push`). Pomijanie hooków (`--no-verify`) jest zabronione: gdy hook zawodzi, naprawiamy przyczynę.

## 13. Plan etapów

Projekt jest rozpisany na 7 dni: jeden etap na dzień (dzień 0 = etap 0, …, dzień 6 = etap 6). Najbardziej ryzykowne są dzień 3 (fakty XBRL, okresy obrotowe, ewaluacja bazowa) i dzień 5 (pełna ewaluacja i wdrożenie); mogą potrwać dłużej. Kluczowa kolejność: zbiór ewaluacyjny i pomiar wersji bez agenta powstają przed agentem, żeby dało się udowodnić, że agent coś poprawia.

![Roadmap](img/roadmap.png)

Każdy etap kończy się bramą: nie przechodzisz dalej, dopóki jej warunek nie jest spełniony. Rozpis każdego etapu na przyrosty z gałęziami i sugerowanymi commitami jest w `04-build-plan.md`.

### Etap 0 · Analiza (dzień 0)

- [ ] Spisz użytkownika docelowego i 5 pytań, na które system ma odpowiadać najlepiej
- [ ] Weź 3 spółki z rozdziału 2 specyfikacji startowej i pobierz po dwa ostatnie 10-K z sec.gov (instrukcja w rozdziale 6.0)
- [ ] Przeczytaj Item 1A i Item 7 jednego raportu, żeby zrozumieć dane
- [ ] Napisz pierwsze 30 pytań z odpowiedziami wzorcowymi
- [ ] Sprawdź API SEC EDGAR ręcznie (submissions, companyfacts) i zanotuj limity

### Etap 1 · Projekt (dzień 1)

- [ ] Załóż repozytorium według struktury z rozdziału 5, uv, ruff, mypy, pre-commit
- [ ] Zdefiniuj schematy z rozdziału 8.1 i interfejsy `VectorStore`, `Retriever`, `LLMClient`
- [ ] Napisz ADR 0001 (LangGraph), 0002 (Chroma lokalnie, Qdrant docelowo), 0003 (Langfuse)
- [ ] Skonfiguruj `ci.yml` i ochronę gałęzi `main`

### Etap 2 · Budowa RAG (v0.1–v0.2, dzień 2)

- [ ] Parser HTML z EDGAR (sekcje, tabele) i parser PDF z numerami stron + testy na małych plikach obu typów
- [ ] Chunker ze stabilnymi `chunk_id`, ingestia do Chromy
- [ ] Wyszukiwanie wektorowe i Q&A z cytatami → tag `v0.1.0`
- [ ] BM25 z cache per spółka, RRF po `chunk_id`, reranker, trzy tryby wyszukiwania
- [ ] Citation guard z testami jednostkowymi → tag `v0.2.0`
- [ ] Endpointy FastAPI i prosty interfejs Streamlit

### Etap 3 · Ewaluacja bazowa (v0.3, dzień 3)

- [ ] Dokończ 100 pytań z `gold_evidence`, odetnij 20 testowych
- [ ] Metryki wyszukiwania, sędzia faithfulness i correctness, kalibracja na 30 ręcznych ocenach
- [ ] Klient EDGAR z ogranicznikiem tempa i cache; fakty XBRL (przed wersją bazową)
- [ ] Wersja bazowa z 8 stałymi zapytaniami w `baseline/` i generator raportu
- [ ] Pomiar trzech trybów wyszukiwania i eksperyment z rozmiarem fragmentu
- [ ] Wyniki w `docs/eval-history.md` → tag `v0.3.0`

### Etap 4 · Agent (v0.4–v0.5, dzień 4)

- [ ] Narzędzie `fetch_from_sec_edgar`
- [ ] Narzędzia `search_filings`, `get_financial_table`, `compare_companies` z testami
- [ ] Graf LangGraph: plan → act → tools → reflect → synthesize → guard; limity kroków i kosztów
- [ ] Testy agenta z `FakeLLM`; integracja Langfuse → tag `v0.4.0`
- [ ] Ewaluacja agent vs baseline vs drugi model; decyzja zapisana w ADR
- [ ] Porównanie spółek, strumieniowanie postępu, `eval.yml` w CI → tag `v0.5.0`

### Etap 5 · Produkcja i wdrożenie (v1.0, dzień 5)

- [ ] Dockerfile wieloetapowy, `docker-compose.yml` z Langfuse, Makefile
- [ ] Obsługa błędów, rate limiting, logi JSON, `/ready`
- [ ] Testy bezpieczeństwa (zatruty PDF, nazwy plików) i smoke test e2e
- [ ] Pełny eval na 100 pytaniach, sprawdzenie kryteriów sukcesu z rozdziału 2
- [ ] Demo online, README z architekturą i tabelą wyników, nagranie 2-minutowe → tag `v1.0.0`

### Etap 6 · Portfolio (dzień 6)

- [ ] Materiały w `docs/portfolio/` (folder lokalny, wykluczony w `.gitignore`); do repozytorium trafia tylko README i obrazy w `docs/assets/`
- [ ] Wykresy wyników z `evals/results/` (agent vs baseline, koszt, tryby wyszukiwania)
- [ ] Zrzuty ekranów UI, trace z Langfuse, GIF z demo
- [ ] Case study po angielsku i po polsku na bazie szkiców z `docs/portfolio/`
- [ ] README jako wizytówka projektu, obraz podglądu repozytorium, notatki wydania
- [ ] Wideo 2 min, strona w portfolio, post na LinkedIn, punkty do CV

### Definicja ukończenia (dla każdej zmiany)

Kod przechodzi ruff i mypy, ma testy, CI jest zielone, PR ma opis, CHANGELOG jest zaktualizowany. Jeśli zmiana dotyczy wyszukiwania, promptu, modelu lub agenta, PR zawiera wynik ewaluacji przed i po.

## 14. Ryzyka, ograniczenia i dalszy rozwój

Największe ryzyko projektu to nie technologia, tylko zbudowanie agenta przed rzetelnym pomiarem wersji bazowej. Dlatego zbiór 100 pytań powstaje przed agentem.

| Ryzyko | Skutek | Ograniczenie ryzyka |
| --- | --- | --- |
| Agent jest droższy i wolniejszy od wersji bazowej bez poprawy jakości | Złożoność bez korzyści | Porównanie z `baseline` na tym samym zbiorze; agent wchodzi do 1.0 tylko przy poprawie correctness lub pokrycia |
| Czas przeglądu zbioru pytań przez właściciela | Opóźnienie etapu 3 | Pytania przygotowują zewnętrzne sesje, a właściciel je tylko przegląda; narzędzie pomocnicze do wyszukania i sprawdzenia dowodów (`gold_evidence`) |
| Sędzia LLM jest pobłażliwy | Zawyżone metryki | Sędzia innej rodziny + kalibracja na 30 ręcznych ocenach |
| Zmiany API lub cen dostawcy | Awaria lub wzrost kosztów | Warstwa LiteLLM, zapasowy model, koszt w każdym trace |
| Tabele w PDF parsowane błędnie | Złe liczby | Liczby z XBRL przez `get_financial_table`, nie z tekstu PDF |
| Dopasowanie do zbioru testowego | Wyniki nie przenoszą się na nowe spółki | 20 pytań odciętych od strojenia; 3 spółki z 2 branż |
| Rozrost zakresu | Projekt się nie kończy | Lista „poza zakresem 1.0”; nowe pomysły do `docs/backlog.md` |

**Znane ograniczenia 1.0:** tylko język angielski i spółki z USA (EDGAR); brak analizy wykresów i obrazów; Chroma w trybie plikowym nie nadaje się do wielu równoczesnych użytkowników; ocena wagi ryzyka jest opinią modelu.

**Kierunki po 1.0 (każdy uczy nowej umiejętności):**

- Druga implementacja agenta w Claude Agent SDK i porównanie w ewaluacji.
- GraphRAG: graf encji (spółka, segment, ryzyko, kontrahent) do pytań o powiązania.
- Serwer MCP z narzędziami projektu, żeby z systemu mogły korzystać inne asystenty AI.
- Human-in-the-loop: analityk zatwierdza plan agenta przed wykonaniem (checkpoint LangGraph).
- Monitorowanie nowych raportów w EDGAR i automatyczny raport zmian rok do roku.
- Fine-tuning małego modelu embeddingów na parach pytanie–fragment z własnego zbioru.
