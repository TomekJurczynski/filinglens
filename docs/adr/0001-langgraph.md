# ADR 0001: LangGraph jako główna implementacja agenta

Status: przyjęty, 2026-12-06.

## Kontekst

Agent planuje, wywołuje narzędzia, ocenia pokrycie obszarów i syntetyzuje raport. Potrzebujemy jawnej kontroli nad przepływem, limitów kroków i kosztów oraz działania z różnymi dostawcami LLM. Projekt ma też uczyć, jak agent działa w środku.

## Decyzja

Agent jest grafem stanów w LangGraph (`plan → act → tools → reflect → synthesize → guard`). Warunek stopu sprawdza kod po węźle `reflect`, a nie model. Claude Agent SDK jest rozważany jako druga implementacja po wersji 1.0 i porównany w ewaluacji na tym samym zbiorze pytań.

## Konsekwencje

- Każde przejście jest w kodzie, a stan po każdym węźle da się obejrzeć i przetestować z `FakeLLM`.
- Działamy z dowolnym dostawcą LLM przez LiteLLM.
- Płacimy zależnością od LangGraph i jego modelu stanu. Pełnego LangChain nie używamy.
- Zależność dodajemy dopiero w etapie 4.

Źródło: `docs/01-technical-spec.md`, rozdziały 4, 7.2 i 7.3.
