# ADR 0002: Chroma lokalnie, Qdrant jako cel produkcyjny

Status: przyjęty, 2026-12-06.

## Kontekst

Na etapie nauki i ewaluacji potrzebujemy bazy wektorowej bez infrastruktury, z filtrowaniem po metadanych (spółka, rok, sekcja). Wdrożenie produkcyjne może wymagać snapshotów i skalowania.

## Decyzja

Używamy ChromaDB w trybie plikowym. Dostęp przechodzi przez interfejs `VectorStore`, więc wymiana na Qdrant (lub pgvector) nie zmienia reszty kodu. Wyszukiwanie leksykalne to osobny indeks BM25 w pamięci (`rank-bm25`), łączony z wektorowym przez RRF po `chunk_id`.

## Konsekwencje

- Zero infrastruktury w etapach 2–4.
- Interfejs `VectorStore` jest obowiązkowy: żaden moduł poza `retrieval/vector_store.py` nie importuje Chromy.
- Zmiana bazy lub modelu embeddingów wymaga przebudowy indeksu (`INDEX_SCHEMA_VERSION`).
- Przy dziesiątkach tysięcy fragmentów BM25 w pamięci wystarcza; powyżej trzeba go przenieść do bazy.

Źródło: `docs/01-technical-spec.md`, rozdział 4.
