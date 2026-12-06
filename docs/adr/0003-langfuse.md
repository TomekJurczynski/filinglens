# ADR 0003: Langfuse do śledzenia agenta i kosztów

Status: przyjęty, 2026-12-06.

## Kontekst

Bez śladów kroków agenta nie widać, dlaczego odpowiedź jest zła, ile kosztowała i gdzie agent zapętla się. Narzędzie powinno być otwarte i niezwiązane z jednym frameworkiem.

## Decyzja

Używamy Langfuse (chmura lub własny hosting w Dockerze). Każde zapytanie to trace, a węzły agenta, wywołania narzędzi i LLM to spany z wejściem, wyjściem, tokenami i kosztem. Integracja jest wyłączana przez `LANGFUSE_ENABLED=false`, a testy jej nie wymagają.

## Konsekwencje

- Koszt i opóźnienie każdego kroku są mierzalne, a wersja promptu trafia do trace.
- Dodatkowa zależność i konfiguracja kluczy; klucze tylko w `.env` i sekretach CI.
- Zamknięte alternatywy (LangSmith) odrzucone ze względu na związanie z LangChain.
- Integrację dodajemy w etapie 4.

Źródło: `docs/01-technical-spec.md`, rozdziały 4 i 9.4.
