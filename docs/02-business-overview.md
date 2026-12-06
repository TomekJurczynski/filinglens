# Due Diligence Copilot — dokument biznesowy

Wersja dokumentu: 2026-12-04

## Streszczenie

Due Diligence Copilot skraca wstępną analizę spółki z dni do minut: czyta jej raporty, wskazuje ryzyka i szanse wzrostu, a każdy wniosek opiera na cytacie z konkretnej strony dokumentu. Analityk nie musi ufać maszynie na słowo. Może jednym kliknięciem sprawdzić źródło.

System nie zastępuje analityka i nie daje rekomendacji inwestycyjnych. Przejmuje najbardziej pracochłonną część: wyszukanie, zebranie i uporządkowanie faktów z setek stron. Człowiekowi zostawia ocenę i decyzję.

Trzy cechy odróżniają projekt od zwykłego czatu z dokumentem:

- **Wiarygodność sprawdzana automatycznie.** Wniosek bez prawdziwego źródła jest usuwany przed pokazaniem użytkownikowi.
- **Samodzielne prowadzenie analizy.** System sam decyduje, czego szukać, pobiera brakujące raporty i kończy, gdy ma wystarczająco dowodów.
- **Mierzona jakość.** Każda wersja jest sprawdzana na 100 pytaniach z ręcznie przygotowanymi odpowiedziami. Wiadomo, jak często system ma rację i ile kosztuje jedno zapytanie.

## Problem

Due diligence to w dużej mierze ręczne czytanie. Roczny raport spółki giełdowej w USA (10-K) ma zwykle ponad sto stron, a rzetelna analiza wymaga kilku takich dokumentów, porównania lat i zestawienia z konkurencją.

**Co dziś boli:**

| Problem | Skutek dla firmy |
| --- | --- |
| Analityk spędza większość czasu na szukaniu i przepisywaniu faktów | Drogi specjalista robi pracę, którą da się zautomatyzować; mniej czasu na właściwą ocenę |
| Ryzyka są rozproszone po różnych sekcjach i latach | Łatwo przeoczyć istotny sygnał, np. nową sprawę sądową albo zmianę warunków zadłużenia |
| Wstępna ocena wielu kandydatów jest kosztowna | Firma analizuje mniej okazji, niż mogłaby, albo robi to powierzchownie |
| Zwykłe czaty AI odpowiadają pewnie, ale bez źródła | Nie da się ich użyć w pracy, w której każde twierdzenie musi być udokumentowane |
| Wyniki zależą od osoby | Dwie analizy tej samej spółki wyglądają różnie; trudno je porównać |

Najważniejsza bariera dla AI w tej branży to zaufanie. System, który czasem zmyśla liczby, jest bezużyteczny, nawet jeśli zwykle ma rację. Dlatego projekt traktuje weryfikowalność jako wymaganie podstawowe, a nie dodatek.

## Rozwiązanie i propozycja wartości

Użytkownik wpisuje nazwę spółki lub wgrywa jej dokumenty i po kilkudziesięciu sekundach dostaje uporządkowany raport z cytatami. Może też zadać konkretne pytanie albo porównać dwie spółki.

**Co dostaje użytkownik:**

- **Raport wstępny:** streszczenie, lista ryzyk i lista szans wzrostu. Każda pozycja ma wagę (wysoka, średnia, niska), krótkie uzasadnienie i odnośnik do strony źródła.
- **Odpowiedzi na pytania** w rodzaju „Jak zmieniło się zadłużenie i dlaczego?”, z cytatami. Gdy dokumenty nie zawierają odpowiedzi, system mówi to wprost, zamiast zgadywać.
- **Porównanie dwóch spółek** w wybranym obszarze, np. ekspozycji na jeden rynek.
- **Dokładne liczby finansowe** pobierane z oficjalnych danych regulatora, a nie odczytywane z tekstu.

**Wartość dla organizacji**

| Obszar | Dziś | Z systemem |
| --- | --- | --- |
| Czas wstępnej analizy jednej spółki | Godziny lub dni pracy analityka | Minuty na raport + czas analityka na weryfikację i ocenę |
| Liczba analizowanych kandydatów | Ograniczona czasem zespołu | Więcej spółek sprawdzonych wstępnie przy tym samym zespole |
| Spójność | Zależna od osoby | Ta sama struktura raportu dla każdej spółki |
| Weryfikowalność | Ręczne przypisy | Każdy wniosek z klikalnym źródłem |
| Koszt jednej analizy | Czas specjalisty | Zakładany koszt technologii poniżej 0,25 USD na raport (do potwierdzenia pomiarem) |

Rzeczywiste oszczędności czasu zostaną zmierzone w pilotażu; powyższa tabela opisuje oczekiwany kierunek, a nie zmierzone wartości.

## Użytkownicy i scenariusze użycia

Główny użytkownik to analityk, który musi szybko zrozumieć spółkę i udokumentować swoje wnioski.

| Użytkownik | Potrzeba | Przykładowe użycie |
| --- | --- | --- |
| Analityk funduszu private equity lub venture capital | Szybka selekcja kandydatów do inwestycji | Raport wstępny dla 10 spółek z branży przed spotkaniem komitetu |
| Doradca M&A, konsultant | Przegląd celu przejęcia i jego konkurentów | Porównanie ryzyk regulacyjnych celu i dwóch konkurentów |
| Analityk kredytowy w banku | Ocena płynności i zadłużenia kredytobiorcy | Pytania o terminy zapadalności długu i kowenanty |
| Dział zakupów, ocena dostawców | Stabilność kluczowego dostawcy | Raport o ryzykach finansowych i operacyjnych dostawcy |
| Inwestor indywidualny, student finansów | Zrozumienie spółki bez czytania 150 stron | Pytania w języku naturalnym z cytatami do nauki |

**Scenariusz przykładowy:** analityczka przygotowuje się do rozmowy o potencjalnej inwestycji. Wpisuje ticker spółki. System sam pobiera dwa ostatnie raporty roczne, przegląda sekcje o ryzykach, wynikach i zadłużeniu, a po minucie pokazuje raport. Analityczka klika trzy najważniejsze ryzyka, sprawdza cytaty w oryginale i zadaje dwa pytania uzupełniające. Całość zajmuje kwadrans zamiast popołudnia.

## Jak to działa

![System architecture](img/architecture.png)


System działa jak młodszy analityk z bardzo dobrą biblioteką i bardzo surowym przełożonym.

1. **Biblioteka.** Raporty spółki są dzielone na krótkie fragmenty, a każdy fragment dostaje „etykietę”: spółka, dokument, rok, strona. Dzięki temu system znajduje potrzebny akapit w sekundy, zarówno po słowach kluczowych, jak i po znaczeniu („problemy z płynnością” znajdzie też fragment o „ograniczonym dostępie do finansowania”).
2. **Plan.** Przed rozpoczęciem system ustala, jakie obszary musi pokryć: ryzyka prawne, zadłużenie, konkurencja, źródła wzrostu.
3. **Zbieranie dowodów.** Dla każdego obszaru szuka fragmentów, a liczby pobiera z oficjalnych danych finansowych regulatora. Jeśli brakuje raportu, sam go pobiera.
4. **Ocena kompletności.** Po każdej rundzie sprawdza, czy ma wystarczająco dowodów. Ma też twarde limity czasu i kosztu, więc nie błądzi w nieskończoność.
5. **Raport.** Pisze raport wyłącznie na podstawie zebranych fragmentów.
6. **Kontrola.** „Surowy przełożony” to automatyczna reguła: każdy cytat jest porównywany z oryginałem, a każda liczba musi występować w źródle. Wniosek, który nie przejdzie kontroli, znika z raportu.

W tle każde zapytanie jest zapisywane krok po kroku: co system zrobił, ile to trwało i ile kosztowało. Zespół widzi więc nie tylko wynik, ale też drogę do niego.

## Technologie i dlaczego takie

Technologie dobrano pod trzy cele biznesowe: niski koszt startu, brak uzależnienia od jednego dostawcy i możliwość udowodnienia jakości liczbami.

| Element | Technologia | Dlaczego to dobre dla biznesu |
| --- | --- | --- |
| Model językowy | Wymienny: Groq (modele otwarte) lub Claude, przez jedną warstwę dostępu | Brak uzależnienia od dostawcy; można wybrać tańszy lub dokładniejszy model bez przebudowy systemu |
| Wyszukiwanie w dokumentach | Połączenie wyszukiwania po znaczeniu i po słowach kluczowych, z dodatkowym sortowaniem | Znajduje i ogólne pojęcia, i dokładne nazwy (instrumentów dłużnych, sekcji raportu) |
| Modele do wyszukiwania | Otwarte modele uruchamiane lokalnie | Zerowy koszt za użycie; dokumenty nie muszą opuszczać infrastruktury firmy |
| Dane finansowe | Oficjalne API amerykańskiego regulatora (SEC EDGAR) | Darmowe, aktualne, ustrukturyzowane liczby z pierwszej ręki |
| Prowadzenie analizy | LangGraph, otwarta biblioteka do budowy agentów | Każdy krok jest jawny i kontrolowalny; łatwo dodać zatwierdzanie przez człowieka |
| Monitorowanie jakości i kosztów | Langfuse (open source) | Pełna historia każdego zapytania i jego kosztu; może działać na serwerach firmy |
| Aplikacja | Python, FastAPI, Streamlit, Docker | Popularne i dobrze wspierane narzędzia; łatwo znaleźć ludzi do utrzymania; uruchomienie jednym poleceniem |

**Na czym polega przewaga tego podejścia:** większość składników to open source, więc system można uruchomić w całości we własnej infrastrukturze. To ważne dla firm, które nie mogą wysyłać poufnych dokumentów do zewnętrznych usług. Płatny jest wyłącznie model językowy, a i ten można zastąpić modelem uruchamianym lokalnie.

## Wiarygodność, ryzyka i zgodność

Zaufanie jest budowane mechanizmami, które da się sprawdzić, a nie obietnicą, że „AI się nie myli”.

**Jak system zapewnia wiarygodność:**

- Każdy wniosek ma cytat i numer strony; wnioski bez źródła są automatycznie usuwane.
- Gdy dokumenty nie zawierają odpowiedzi, system odpowiada „brak wystarczających dowodów”.
- Liczby finansowe pochodzą z danych regulatora, a nie z interpretacji tekstu przez model.
- Jakość jest mierzona na stałym zestawie 100 pytań z odpowiedziami przygotowanymi przez człowieka. Nowa wersja, która wypada gorzej, nie trafia do użytkowników.

**Ryzyka biznesowe**

| Ryzyko | Jak je ograniczamy |
| --- | --- |
| Użytkownik traktuje raport jako ostateczną opinię | Wyraźne oznaczenie, że raport jest materiałem wstępnym; waga ryzyka opisana jako ocena modelu; łatwy dostęp do źródeł |
| Błąd w raporcie prowadzi do złej decyzji | Obowiązkowa weryfikacja cytatów przez analityka przy decyzjach; metryki trafności jawne dla użytkowników |
| Wzrost cen lub awaria dostawcy modelu | Możliwość zmiany dostawcy w konfiguracji; monitorowanie kosztu każdego zapytania |
| Poufność dokumentów klienta | Możliwość uruchomienia całości we własnej infrastrukturze, z lokalnym modelem |
| Złośliwa treść w dokumencie próbująca zmanipulować system | Treść dokumentów traktowana jako dane; narzędzia systemu tylko odczytują; testy na celowo zatrutych plikach |

**Zgodność i ograniczenia odpowiedzialności:** system nie udziela porad inwestycyjnych ani rekomendacji kupna lub sprzedaży, a każdy raport zawiera takie zastrzeżenie. Wersja 1.0 obsługuje dokumenty w języku angielskim i spółki raportujące do SEC; inne rynki wymagają podłączenia ich źródeł danych. Przy wdrożeniu u klienta trzeba ustalić zasady przechowywania dokumentów i dzienników zapytań zgodnie z jego polityką danych (w UE m.in. RODO).

## Koszty, miary sukcesu i mapa rozwoju

![Roadmap](img/roadmap.png)


Wersja 1.0 powstaje w około 6 dni (etapy 0–5, po jednym na dzień) przy minimalnych kosztach infrastruktury. Płatne są głównie wywołania modelu językowego.

**Koszty (założenia do potwierdzenia pomiarem)**

| Pozycja | Założenie |
| --- | --- |
| Infrastruktura w fazie budowy | Lokalnie lub darmowe plany hostingu demo |
| Model językowy: jedno pytanie | Poniżej 0,02 USD |
| Model językowy: pełny raport | Poniżej 0,25 USD |
| Dane finansowe (SEC EDGAR) | Bezpłatne |
| Narzędzia monitorowania | Open source, bezpłatne przy samodzielnym utrzymaniu |

**Miary sukcesu**

| Miara | Cel wersji 1.0 |
| --- | --- |
| Trafność odpowiedzi na zestawie 100 pytań | Co najmniej 80% |
| Wnioski poparte źródłem | Co najmniej 95% stwierdzeń; 0 zmyślonych cytatów |
| Poprawna odmowa, gdy brak danych | Co najmniej 90% |
| Czas pełnego raportu | Poniżej 90 sekund w 95% przypadków |
| Oszczędność czasu analityka (pilotaż) | Do zmierzenia z 2–3 użytkownikami |

**Mapa rozwoju**

| Etap | Zakres | Wartość |
| --- | --- | --- |
| 1.0 | Raport, pytania, porównanie dwóch spółek, pomiar jakości | Działające narzędzie do wstępnej analizy |
| 1.x | Zatwierdzanie planu analizy przez analityka, eksport do PDF | Większa kontrola człowieka nad procesem |
| 2.0 | Automatyczne monitorowanie nowych raportów i raport zmian rok do roku | Wczesne ostrzeganie o nowych ryzykach w portfelu |
| 2.x | Mapa powiązań (spółki, kontrahenci, segmenty) | Odpowiedzi na pytania o zależności, np. wspólnych dostawców |
| Później | Inne rynki i języki, integracja z narzędziami firmy | Szersza grupa klientów |

Najbliższy krok po wersji 1.0 to krótki pilotaż z kilkoma analitykami, który zastąpi założenia z tej sekcji zmierzonymi wartościami.
