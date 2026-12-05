# Prompt startowy dla Claude Code

Wklej poniższy tekst jako pierwszą wiadomość w nowej sesji Claude Code otwartej w folderze `D:\Programowanie z AI\FilingLens`.

```text
Zaczynamy budowę projektu FilingLens. Pracujemy w tym folderze.

1. Przeczytaj CLAUDE.md i AGENTS.md, a potem całą dokumentację w docs/: 01-technical-spec.md, 03-getting-started.md, 04-build-plan.md i 02-business-overview.md. Plan budowy (04) to kolejność pracy, a specyfikacja startowa (03) wygrywa przy rozbieżnościach.

2. Sprawdź moje środowisko i podaj wynik w tabeli: git, uv, Python 3.12 przez uv, make, gh (zalogowany?), Docker (potrzebny dopiero w etapie 5). Brakujące programy zainstaluj poleceniami z rozdziału 3 specyfikacji startowej albo podaj mi polecenia do uruchomienia, jeśli wymagają uprawnień administratora.

3. Zrób krótkie podsumowanie, jak rozumiesz projekt i plan (maks. 10 punktów), oraz listę pytań lub niejasności w dokumentacji, jeśli takie znajdziesz. Nie zmieniaj dokumentacji bez mojej zgody.

4. Potem zaczynamy od etapu 0 z planu budowy:
   - 0.1: zadaj mi pytania potrzebne do docs/analysis.md (użytkownik docelowy, 5 kluczowych pytań) i przygotuj plik z moich odpowiedzi.
   - 0.2: zapytaj mnie o imię i e-mail do SEC_USER_AGENT, a potem pobierz z SEC EDGAR po dwa ostatnie raporty 10-K dla AAPL, WMT i COST do data/raw/ (z nagłówkiem User-Agent, najwyżej kilka zapytań na sekundę) i przygotuj docs/data-sources.md.
   - 0.3 i 0.4 zrobimy razem: pomóż mi przeczytać Item 1A i Item 7 jednego raportu i ułożyć 30 pytań, a potem przejdź ze mną przez API EDGAR.
   Repozytorium git jest już zainicjowane i zsynchronizowane z GitHubem (dokumentacja, AGENTS.md, CLAUDE.md, .gitignore, .gitattributes). Plik .gitignore wyklucza m.in. data/, .env i docs/portfolio/; uzupełniaj go, ale nie usuwaj tych wpisów. Commity etapu 0 rób na main, jak w planie, i wypychaj je.

5. Repozytorium na GitHubie: https://github.com/TomekJurczynski/filinglens (prywatne), już podpięte jako origin. Nie twórz nowego; w przyroście 1.2 tylko to sprawdź i włącz ochronę gałęzi main. W przyroście 1.1 dodaj plik LICENSE (MIT) i przypomnij mi o tym, pytając o imię i nazwisko do licencji.

6. Po etapie 0 przechodzimy do przyrostów etapu 1 (1.1 → 1.4) i dalej według planu. Po każdym przyroście zatrzymaj się, podsumuj, co powstało i czego mam się z tego nauczyć, utwórz PR i czekaj na moje „ok”.

Zanim zaczniesz krok 4, poczekaj na moją odpowiedź na podsumowanie z kroku 3.
```

## Remote Control

Najpewniejszy sposób: w VS Code otwórz terminal (Ctrl+`) w folderze projektu i uruchom `claude --remote-control`. To jest zwykła sesja Claude Code, do której od razu można dołączyć z telefonu lub przeglądarki. Wklej w niej powyższy prompt.

Jeśli wolisz panel rozszerzenia Claude Code w VS Code, wpisz w nim `/remote-control`. Jeśli polecenie nie jest tam dostępne, użyj terminala, jak wyżej.
