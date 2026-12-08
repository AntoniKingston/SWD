# SafeCity 15 · Zadanie 2

Prototyp wspiera Wydział Zarządzania Kryzysowego w wyborze sieci miejsc ochrony na warszawskiej Pradze-Północ. Korzysta z sieci pieszej OpenStreetMap i ludności ze spisu GUS, a lokalizacje kandydackie, ich parametry i rozmieszczenie ludności w dzień przyjmuje na potrzeby demonstracji. [Raport Z2](zad2.pdf)

## Uruchomienie

Do wykonania poleceń użyj Pythona 3.12 i katalogu repozytorium.

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m streamlit run app.py
```

W PowerShell środowisko aktywuje polecenie `.\.venv\Scripts\Activate.ps1`. Aplikacja domyślnie działa lokalnie. Po instalacji pakietów wystarcza dołączony plik danych. [Otwórz aplikację](http://localhost:8501)

## Demonstracja

1. **Scenariusz bazowy.** Przy limicie 150 mln zł, marszu 4,5 km/h i doborze nocnym porównaj cztery strategie. W przebiegu z raportu AHP wskazuje budowę dedykowaną (19 200 osób, 31,3%), a najwyższe pokrycie osiąga hybryda (22 655 osób, 36,9%). Przelicz plany z limitem 60 mln zł, żeby zobaczyć, jak zmienia się pokrycie.
2. **Zmiana preferencji.** W polu „Priorytet rankingu” wybierz „Koszt przede wszystkim”. Prowadzi sieć rozproszona z pokryciem 4,5%. Opcja „Własne porównania (AHP)” otwiera formularz ocen. Wagi i punktację znajdziesz w zakładce „Porównanie” pod „Jak działa ranking AHP?”.
3. **Ten sam plan w dzień i w nocy.** Przy limicie 150 mln zł wybierz „Hybryda” w polu „Plan na mapie i wykresie”. W zakładce „Dzień i noc” porównaj przydział dla tych samych obiektów. W przebiegu z raportu to 22 850 osób w dzień i 22 655 w nocy. W „Zaawansowanych ustawieniach planu” możesz także dodać do porównania własny zestaw obiektów.
4. **Odporność.** Przełącz widok na „Dzień z utrudnieniem”, aby na mapie zobaczyć wpływ zamkniętego przejścia. W zakładce „Dzień i noc” sekcja „Odporność planów na zmiany warunków” pokazuje Maximin i Hurwicza. W zaawansowanych ustawieniach planu można też zmienić prędkość marszu, np. z 4,5 do 3,0 km/h.
5. **Brak wariantu.** Ustaw budżet 0 i kliknij „Przelicz plany”. W „Porównaniu” pojawi się minimalny limit inwestycyjny wymagany przez każdą strategię.

PuLP/CBC dobiera wielkość i lokalizacje przy zadanym limicie nakładów. Każdy automatyczny plan ma status obliczeń. Gdy obowiązuje limit czasu, wybór lokalizacji może zależeć od przebiegu pracy solvera. Porównanie dzień/noc ponownie przydziela miejsca przy stałym zestawie obiektów.

## Kod i weryfikacja

| Element | Funkcja |
|---|---|
| `swd/prepare.py` | Przygotowanie wyciągu GIS z GUS i OSM |
| `data/praga_polnoc.json.gz`, `swd/data.py` | Lokalny wyciąg, siatka ludności, graf i katalog opcji |
| `swd/optimization.py`, `swd/model.py` | Dobór lokalizacji i pojemności, trasy, alokacja i ocena scenariuszy |
| `swd/preferences.py` | AHP, porównania parami i kontrola spójności |
| `app.py`, `swd/map_view.py`, `swd/charts.py` | Interfejs Streamlit, interaktywna mapa i wykresy |

```bash
python -m unittest discover -s tests -v
```

Testy obejmują granicę 15 minut, pojemność i bilans ludności, dobór lokalizacji w budżecie, AHP,
scenariusze oraz obsługę formularza Streamlit.

## Pochodzenie wyciągu GIS

- **GUS.** Spis NSP 2021 w siatce EPSG:3035 o boku 125 m. Do analizy przyjęto 228 zamieszkanych pól, których środki leżą w granicy dzielnicy, łącznie 61 418 osób. [Metadane GUS](https://portal.geo.stat.gov.pl/aktualnosci/dane-tabelaryczne-o-ludnosci-krajowej-z-nsp-2021-w-siatce-kwadratow-125m-x-125m-udostepnione-do-pobrania/) · [Archiwum tabel](https://geo.stat.gov.pl/atom-web/download/?fileId=219f0aa4aad8ef6a3058001b73ddf3ed&name=Grid_125_XLS.zip)
- **OpenStreetMap.** Granica administracyjna relacji 2553341 i sieć piesza z migawki `2026-05-31T22:37:44Z`. Składowe OSM wyciągu pochodzą od © OpenStreetMap contributors i są dostępne na licencji ODbL 1.0. [Granica](https://www.openstreetmap.org/relation/2553341) · [Licencja i atrybucja](https://www.openstreetmap.org/copyright)
- **Założenia.** Noc przybliża rozmieszczenie ze spisu. W dzień przenosi się modelowo 20% osób do trzech rejonów aktywności dziennej. W utrudnieniu jeden odcinek przejścia zostaje wyłączony. Katalog zawiera 129 hipotetycznych opcji w 61 polach lokalizacji.

Gotowy wyciąg jest częścią repozytorium. Jego metadane zawierają adresy źródeł i SHA-256 pobranych plików. Aby przygotować wyciąg ponownie, zapisz archiwum GUS i odpowiedź Nominatim oraz użyj poniższego zapytania Overpass do pobrania sieci pieszej w formacie XML. [Odpowiedź Nominatim](https://nominatim.openstreetmap.org/lookup?osm_ids=R2553341&format=jsonv2&polygon_geojson=1)

```text
[out:xml][timeout:35];
way["highway"]["area"!="yes"]
   ["highway"!~"abandoned|bus_guideway|construction|cycleway|motor|no|planned|platform|proposed|raceway|razed"]
   ["foot"!="no"]["service"!="private"]["access"!~"private|no"]
   (52.227,20.976,52.306,21.094);
(._;>;);
out body;
```

Nowsze ekstrakty OSM mogą dać inne wyniki i wymagają sprawdzenia odcinka użytego w utrudnieniu. [Dokumentacja Overpass](https://wiki.openstreetmap.org/wiki/Overpass_API)

```bash
python -m swd.prepare --boundary praga-boundary.json --osm praga-walk.osm \
    --census Grid_125_XLS.zip --output praga_polnoc_nowe.json.gz
```

Źródło raportu jest w pliku [zad2.tex](zad2.tex). Polecenie `latexmk -pdf zad2.tex` kompiluje go w środowisku TeX Live.
