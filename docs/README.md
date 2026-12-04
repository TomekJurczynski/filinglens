# Dokumentacja projektu FilingLens

| Plik | Zawartość |
| --- | --- |
| [01-technical-spec.md](01-technical-spec.md) | Architektura, stos technologiczny, struktura repo, RAG, agent, zabezpieczenia, ewaluacja, testy, produkcja, Git, plan etapów, ryzyka |
| [02-business-overview.md](02-business-overview.md) | Problem, rozwiązanie, użytkownicy, jak to działa, technologie, ryzyka, koszty i mapa rozwoju |
| [03-getting-started.md](03-getting-started.md) | Nazwy, spółki startowe, setup Windows, pełny `.env.example`, kontrakt API, obszary analizy, prompty startowe, ekrany UI, wersje indeksu, fixtures |
| [04-build-plan.md](04-build-plan.md) | Plan krok po kroku: 7 etapów (z portfolio), 48 przyrostów z gałęziami, sugerowanymi commitami, warunkami ukończenia i wydaniami |
| [claude-code-kickoff-prompt.md](claude-code-kickoff-prompt.md) | Prompt rozpoczynający budowę w Claude Code i uruchomienie Remote Control |
| `portfolio/` (lokalnie, poza Gitem) | Materiały do portfolio: okładka, grafika „How it works”, case study EN/PL, hasła, opisy, CV, post, skrypt wideo |
| [img/](img/) | Diagramy: architektura systemu i plan etapów |

Przy rozbieżnościach obowiązuje kolejność: 03 → 04 → 01. Zasady dla agentów AI są w `AGENTS.md` (i `CLAUDE.md` dla Claude Code) w katalogu głównym projektu, po angielsku. Wszystkie nazwy plików w repozytorium są po angielsku; treść dokumentacji może być po polsku.

Katalogi, które powstaną w trakcie pracy:

- `adr/`: Architecture Decision Records (0001-langgraph.md, …)
- `eval-history.md`: historia wyników ewaluacji
- `analysis.md`, `data-sources.md`, `edgar-notes.md`: wyniki etapu 0
