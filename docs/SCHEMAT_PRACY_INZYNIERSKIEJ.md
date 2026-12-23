# Schemat pracy inżynierskiej

**Proponowany tytuł**

Projekt i walidacja oprogramowania do automatyzacji spektroskopii ODMR oraz pomiarów relaksacji spinowej centrów NV w diamencie.

Praca powinna połączyć fizykę mierzonego układu z własnym projektem inżynierskim, implementacją, walidacją aparatury i analizą wyników. Proponowany układ obejmuje około 45–60 stron tekstu, rysunków i tabel, bez aneksów. Ostateczne proporcje należy dopasować do tematu uzgodnionego z promotorem i wzoru projektu dyplomowego WFiIS AGH.

**Mapa materiałów**

- `literatura/README.md` zawiera identyfikatory [L01]–[L24] publikacji, [S01]–[S05] instrukcji i danych katalogowych oraz ich pliki PDF i DOI. Numery stron PDF w tym planie są liczone od pierwszej strony pliku.
- [K01] to `prace_mrozka/Mikołaj_Kałdan_praca_licencjacka.pdf`, praca z 2020 r. o impulsowej manipulacji spinem. [K02] to `prace_mrozka/DOKTORSKA_MM.pdf`, rozprawa Mariusza Mrózka.
- `dist/campaign-20261220/`, `dist/campaign-20261220-high-avg/` i `dist/campaign-20261220-controls/` zawierają rzeczywiste kampanie. Manifest każdego katalogu wskazuje wszystkie skany, parametry, CSV, JSON i logi. `analysis/report.pdf` oraz `analysis/campaign_results.csv` zawierają dopasowania poszczególnych serii.
- `dist/raport_pomiarowy/` zawiera zbiorczy raport, porównanie literaturowe, wykresy i tabele przeznaczone do rozdziału wynikowego. Zrzuty UI znajdują się w `dist/campaign-20261220/screenshots/`.
- `dist/campaign-field-20261222/` zawiera sprzętową kampanię w funkcji prądu cewki CH4, a `dist/raport_pomiarowy/magnetyka_20261222/` raport, kalibrację pola, dane punktowe i fity wszystkich trybów.

**Tok pracy**

1. Uzasadnienie i cel → 2. Fizyka NV oraz metody pomiarowe → 3. Stanowisko → 4. Projekt systemu → 5. Implementacja i walidacja → 6. Wyniki → 7. Dyskusja i wnioski.

## 1. Wstęp i cel projektu (3–4 strony)

### 1.1. Motywacja i zastosowania centrów NV

Omówić wykorzystanie spinów centrów NV w magnetometrii, pomiarach koherencji i badaniach materiałów. Wyjaśnić znaczenie powtarzalnej akwizycji i sterowania parametrami eksperymentu dla pomiaru laboratoryjnego.

**Materiały do napisania.** [L02] wprowadzenie i §2, [L03] §I–II, [L12] abstrakt i wprowadzenie, [K02] Wstęp. Wybrać dwa przykłady zastosowań z publikacji, opisać je własnymi słowami.

### 1.2. Problem inżynierski i stan początkowy

Scharakteryzować stanowisko, zastane skrypty oraz potrzebę dostępu do różnych trybów pomiarowych z jednego programu. Opisać konkretne trudności ze świeżością triggera, zakresem oscyloskopu, parametrami impulsów i zapisem surowych danych.

**Materiały do napisania.** `prace_mrozka/NV-Mariusz_v6(1).py`, `docs/AUDYT_ODMR_STANOWISKA.txt`, `docs/TRIGGERY_STANOWISKA.txt`, `docs/WYMAGANIA_I_TESTY.md`. W rozdziale zaprezentować jeden przykład błędu wraz z datowanym logiem i skutkiem dla pomiaru.

### 1.3. Cel, zakres i kryteria sukcesu

Zdefiniować cel jako program obsługujący CW ODMR, Pulsed ODMR, Rabi, T1 i echo Hahna T2, z pomiarami parowanymi, kontrolą sekwencji, CLI, GUI i obliczaniem pola. Kryteria oprzeć na rzeczywistych skanach, kompletnym zapisie, jakości fitu i odtwarzalności.

**Materiały do napisania.** `docs/PLAN_REALIZACJI.md`, `docs/WYMAGANIA_I_TESTY.md`, `docs/MAGNETYKA.md`, oba manifesty kampanii i zbiorczy raport. Własny wkład opisać zgodnie z rzeczywistym pochodzeniem kodu i pracą wykonaną przy wsparciu AI.

### 1.4. Organizacja dalszych rozdziałów

W kilku zdaniach przedstawić powiązanie teorii, projektu, implementacji i wyników. Wskazać, gdzie umieszczono pełne dane, instrukcję i kod.

**Materiały do napisania.** Niniejszy plan, `README.md`, `docs/ARCHITEKTURA.md`, katalogi `src/nv_lab/`, `tests/`, `dist/raport_pomiarowy/`.

## 2. Podstawy fizyczne (9–12 stron)

### 2.1. Budowa centrum NV i poziomy energetyczne

Przedstawić defekt azot–wakancja, stan NV⁻, spin S = 1, trzy podpoziomy stanu podstawowego i rozszczepienie D ≈ 2,87 GHz. Narysować własny schemat poziomów z oznaczeniem mₛ = 0, ±1.

**Materiały do napisania.** [L01] §2–4 (str. PDF 4–45, wybór fragmentów o strukturze i spinie), [L02] §2.1, [K01] PDF 4–7, [K02] rozdz. 1. Użyć publikacji [L01/L02] jako źródła fizyki, wcześniejsze prace potraktować jako kontekst.

### 2.2. Inicjalizacja optyczna i fluorescencyjny odczyt

Wyjaśnić pompowanie światłem zielonym, selektywne przejścia bezpromieniste, różnicę fluorescencji podpoziomów i detekcję fotodiodą. Narysować schemat inicjalizacji, ciemności i odczytu, zaznaczyć okna pomiarowe.

**Materiały do napisania.** [L01] część o cyklu optycznym, [L08] §II.A (PDF 1–2), [L03] § dotyczący odczytu spinowego, [K01] PDF 6–7 i 12, przykładowe rzeczywiste surowe przebiegi z raportu kampanii.

### 2.3. CW ODMR, kontrast i szerokość linii

Wyprowadzić definicję C = (S_OFF − S_ON)/S_OFF, związek częstotliwości z energią oraz znaczenie f₀, FWHM i kształtu Lorentza. Omówić poszerzenie mocą mikrofal, wpływ światła i odczyt parowany.

**Materiały do napisania.** [L07] §I–III i rys. 2–3, [L05] PDF 4–6 (konfokalne ODMR, szerokość około 10 MHz), [L08] §II, [K02] §2.2.1–2.2.3, plik `dist/256usr.json` i bieżące CW z kampanii. Własny schemat porównania RF ON/OFF będzie rysunkiem do tego podrozdziału.

### 2.4. Rozszczepienie Zeemana i wyznaczanie pola

Opisać hamiltonian spinowy w przybliżeniu niskiego pola, D, E oraz γ ≈ 28,025 MHz/mT. Dla pary przejść wyprowadzić |B równ.| = sqrt(((f+−f−)/2)^2−E^2)/γ. Następnie pokazać cztery osie tetraedryczne, moduł z czterech projekcji i rekonstrukcję wektora po przypisaniu znaków.

**Materiały do napisania.** [L12] §2–3 i rys. 1–3, [L13] PDF 2–3, [L15] PDF 1–3, [L02] §2.1–2.2, [K02] §2.2.1 i [K01] tabela 2 (PDF 13). `src/nv_lab/core/magnetics.py` i `docs/MAGNETYKA.md` zawierają dokładnie model użyty w programie. Wykres modelu z zakładki Interpretacja może ilustrować przejście od jednej szerokiej linii do dubletu.

### 2.5. Pulsed ODMR

Omówić inicjalizację, przerwę ciemną, stały czas π, skan częstotliwości i powtórny odczyt. Wyjaśnić związek długości impulsu z szerokością wzbudzenia, znaczenie momentu π przed odczytem i wpływ okna integracji na kontrast.

**Materiały do napisania.** [L08] §III i rys. 5–6 (PDF 5–7), [L09] §II.B.2 (PDF 2), [K01] PDF 12–13, `docs/CZASY_I_WALIDACJA.md`, konkretne sekwencje i przebiegi z JSON Pulsed ODMR. Narysować własny harmonogram na podstawie zapisanej sekwencji.

### 2.6. Oscylacje Rabiego i dobór impulsów π, π/2

Przedstawić zależność prawdopodobieństwa przejścia od długości impulsu, częstości i odstrojenia. Wyjaśnić fit tłumionej oscylacji, fR, połowę okresu i pierwsze maksimum sygnału. Opisać zależność fR od amplitudy MW i proporcjonalność do pierwiastka z mocy przy stałym torze.

**Materiały do napisania.** [L07] §II.A, [L05] PDF 4 (fR 1,2 i 1,6 MHz), [L09] PDF 2 (około 12 MHz), [L16] PDF 8 (fit z fazą i robocza kalibracja π), [L17] rys. 4 i równania 5–7 (oscylacje odstrojenia), [K01] PDF 14–17, tabela 3 i rys. 15, [K02] §2.3. Wykresy i wartości z pomiarów Rabi w obu kampaniach oraz dodatkowym skanie mocy będą źródłem części wynikowej.

### 2.7. Relaksacja podłużna T1

Wyjaśnić relaksację spin–sieć, zanik populacji po inicjalizacji i inwersji oraz sens pomiaru bez/z π. Zapisać model A exp(−τ/T1)+C, zaznaczyć poziom 1/e. Omówić temperaturę i relaksację między podzespołami NV.

**Materiały do napisania.** [L04] PDF 2–8, szczególnie rys. 2 i 7, [L06] PDF 1–4 oraz tab. S2 na PDF 6, [K01] PDF 18–20, [K02] §2.4.1. Własne wyniki T1 są źródłem ilustracji dopasowania.

### 2.8. Relaksacja poprzeczna T2 i echo Hahna

Przedstawić koherencję spinu, swobodną precesję, impuls π odwracający ewolucję i końcowy π/2. Zdefiniować całkowity czas swobodnej ewolucji t = 2τ oraz różnicę faz 0°/180°. Krótko omówić metodę Ramseya i T2*, a dla danych echa model prosty i rozciągnięty.

**Materiały do napisania.** [L10] PDF 2–4, rys. 2–3, [L11] PDF 1–4, [L09] §II.B.4, [L16] PDF 8–10 (pracownia dydaktyczna), [L17] rys. 7, [L19] rys. 3 (echo geometryczne przy zerowym polu), [K01] PDF 21–26, [K02] §2.4.2, `compile_echo` w `src/nv_lab/core/pulsed.py`. Własna sekwencja i rysunek zaniku T2 mają wspólną oś 2τ.

### 2.9. Uśrednianie, niepewność i interpretacja fitu

Rozróżnić sprzętowe uśrednianie oscyloskopu, parę referencyjną, integrację czasową i niezależne powtórzenia. Omówić odchylenie standardowe pomiędzy skanami, niepewność lokalną z kowariancji fitu, R² i BIC. Wskazać wpływ dryftu, temperatury, szerokości linii, niejednorodności pola MW, nieskalibrowanej osi krystalicznej oraz obcięcia sygnału.

**Materiały do napisania.** [L03] części o czułości i spin readout, [L07] §I–III, [L11] model rozciągnięty, [L14] pomiar dD/dT wraz z notatką `literatura/Acosta_2011_errata_notatka.md`, [S01] sekcje AVER i preambuły, `src/nv_lab/campaign_analysis.py`, `analysis/window_comparison.csv`, `analysis/campaign_summary.csv` i `dist/raport_pomiarowy/usrednianie.csv`.

## 3. Stanowisko badawcze (5–7 stron)

### 3.1. Próbka i układ optyczny

Opisać faktycznie użyty diament, geometrię oświetlenia i detekcji. Ustalić w dzienniku stanowiska sygnaturę próbki, producenta, koncentrację defektów i orientację powierzchni. W pracy Kałdana W7 była próbką HPHT z ok. 20 ppm NV; tę informację przypisać do pomiarów historycznych do czasu identyfikacji obecnej próbki. Wskazać AOM TB-3000 i odwrócone bramkowanie według bieżącej konfiguracji.

**Materiały do napisania.** `stanowiskoStol.jpg`, `oscyloskopODMRCW.jpg`, [K01] PDF 7–10, tabela 1 i rys. 6, [K02] §2.1, informacje z dziennika stanowiska i identyfikacja urządzeń. Rysunki i nazwy elementów z prac historycznych opisać jako takie, bieżące modele potwierdzić na etykietach.

### 3.2. Tor mikrofalowy SG386, przełącznik i antena

Przedstawić generator, zewnętrzne I/Q, tor wzmacniania, przełączenie antena/SWR i terminacja 50 Ω. Wyjaśnić moc w dBm i rozróżnić nastawę generatora od mocy przy próbce. Podać faktyczny zakres zastosowany w pomiarach (−10, −25 i niższe nastawy według manifestów).

**Materiały do napisania.** [S02] rozdz. pracy z I/Q, FREQ, AMPR, ENBR, [K01] PDF 9–10, `src/nv_lab/hardware/sg386.py`, `docs/SG386_CONNECTION.md`, aktualny schemat i logi sprzętowe.

### 3.3. Swabian Pulse Streamer 8/2 i sygnały TTL/IQ

Opisać rozdzielczość cyfrową 1 ns, analogową 8 ns, D0 trigger, D1 RF, D3 AOM aktywny w LOW, A0/A1 dla I/Q. Przedstawić diagram fazowy CW, Pulsed, Rabi, T1 i T2 z wartościami startów, guard i triggera.

**Materiały do napisania.** [S03] rozdz. 2 i 4.3–4.5, `src/nv_lab/core/pulsed.py`, `src/nv_lab/core/sequences.py`, `src/nv_lab/hardware/station.py`, `docs/TRIGGERY_STANOWISKA.txt`, sekwencje `points[].sequences` w JSON.

### 3.4. Oscyloskop DSO-X3034A i akwizycja

Opisać CH1 trigger, CH2 fotodiodę, CH3 odczyt anteny, CH4 MODULATION OUT, skalę pionową, podstawę czasu, AVER, odczyt WORD/LSBF i preambułę. Wyjaśnić potwierdzenie świeżego triggera, liczbę uśrednień i detekcję obciętych danych.

**Materiały do napisania.** [S01] rozdz. ACQuire, TRIGger, WAVeform i rejestry zdarzeń AER/TER, `src/nv_lab/hardware/dsox2014a.py`, `docs/AUDYT_ODMR_STANOWISKA.txt`, `metadata.preamble`, `metadata.waveform_count`, `metadata.trigger_verified` w JSON. Zdjęcia ekranu i zrzuty Pomiary jako ilustracja.

### 3.5. Cewki i zasilacz HMP4040

Opisać podłączoną cewkę kwadratową na CH4, 100 zwojów, boki 8 i 9 cm, grubość 2 cm, rezystancję i pole z prawa Biota–Savarta. Przedstawić pracę CV/CC, odczyt nastaw i rzeczywistych prądów oraz ograniczenie 2,98 A i 5 V. Rozszerzenie do trzech cewek wymaga zmierzonej macierzy K wyrażonej w mT/A.

**Materiały do napisania.** [S04] rozdz. 2, 8.3–8.7, [S05] s. 9, [L22], [L23], `src/nv_lab/hardware/hmp4040.py`, `hardware/hameg_usb.py`, `hardware/coil_guard.py`, `docs/KALIBRACJA_CEWKI.md`, profil `dist/kalibracja_cewki.json` i raport magnetyczny z 22.12.2026.

## 4. Projekt systemu oprogramowania (7–9 stron)

### 4.1. Wymagania funkcjonalne i techniczne

Zebrać wymagania dotyczące pięciu trybów, bieżących przebiegów, zdalnej komunikacji, doboru parametrów, stop, danych, kampanii, fitów i obliczania pola. W tabeli powiązać wymagania z testami oraz konkretnym plikiem lub ekranem.

**Materiały do napisania.** `docs/WYMAGANIA_I_TESTY.md`, `docs/PLAN_REALIZACJI.md`, ostatnie wersje `README.md`, `tests/`, manifesty kampanii. Każde wymaganie powiązać z dowodem wykonania.

### 4.2. Analiza kodu historycznego

Pokazać, jak skrypty `NV-Mariusz` konfigurowały przyrządy, programowały sekwencje, uśredniały i zapisywały sygnały. Porównać obieg danych, różne warianty sygnałów i obsługę błędów. Opisać powód wydzielenia modułów.

**Materiały do napisania.** `prace_mrozka/NV-Mariusz(1).py`, `NV-Mariusz_v6(1).py`, `docs/AUDYT_ODMR_STANOWISKA.txt`, [K01] rozdz. 3.2 i załącznik kodowy. Cytować krótkie fragmenty z podaniem pochodzenia zamiast przenosić cały kod.

### 4.3. Architektura warstwowa i model portów

Narysować schemat zależności GUI/CLI → silniki pomiaru → interfejsy urządzeń → sterowniki PyVISA/QCoDeS/PulseStreamer oraz zapis. Wyjaśnić wspólny silnik dla symulatora i aparatury.

**Materiały do napisania.** `docs/ARCHITEKTURA.md`, `src/nv_lab/core/ports.py`, `hardware/station.py`, `hardware/simulators.py`, `experiments/cw_odmr.py`, `experiments/pulsed.py`. Wygenerować własny diagram klas/komponentów z aktualnego kodu.

### 4.4. Synchronizacja, stan eksperymentu i STOP

Przedstawić kolejność konfiguracja → uzbrojenie RUN → sekwencja → TER/AVER → odczyt → zapis → OFF. Opisać szczególny problem zdarzenia AER w 3034A, ponawianie fazy, timeout i zamykanie sesji podczas błędu lub STOP.

**Materiały do napisania.** [S01] obsługa AER, TER, WAV:COUN?, [S03] start/stream/hasFinished/final, `hardware/dsox2014a.py`, `experiments/pulsed.py`, `measurement.py`, rzeczywiste logi dawnych błędów i zakończonych skanów.

### 4.5. Model sekwencji i danych pomiarowych

Omówić reprezentację odcinków czasowych, poziomów logicznych, faz I/Q, konfigurację i walidację, `Waveform`, punkty pomiarowe, dziennik JSONL, JSON i CSV. Zademonstrować, jak parametryzowane są zakresy częstotliwości, długości MW i czasy ewolucji.

**Materiały do napisania.** `src/nv_lab/core/odmr.py`, `pulsed.py`, `sequences.py`, `experiments/storage.py`, próbka rzeczywistego pliku `HW_*.json`, `docs/CZASY_I_WALIDACJA.md`.

### 4.6. Projekt interfejsu i kampanii CLI

Opisać cztery zakładki Pomiary, Magnetyka, Ustawienia i Interpretacja wyników, wątki robocze, przyciski stanu, podgląd oscyloskopu, import kampanii i eksport. Uzasadnić rozdzielenie metody pomiarowej od GUI oraz automatyczne powtórzenia.

**Materiały do napisania.** `src/nv_lab/ui/main_window.py`, `ui/acquisition.py`, `ui/interpretation.py`, `ui/magnetics.py`, `measurement.py`, `campaign.py`, `dist/campaign-20261220/screenshots/`. Zrzuty końcowej aplikacji i schemat przepływu CLI będą własnymi rysunkami.

### 4.7. Projekt analizy numerycznej i obliczania pola

Opisać wybór Lorentza i liczby linii, tłumionej sinusoidy, zaniku wykładniczego, reszt i niepewności. Wyjaśnić automatyczne sugestie par Zeemana, identyfikację osi i niezależne pole cewek z kalibracji.

**Materiały do napisania.** `core/fitting.py`, `core/magnetics.py`, `campaign_analysis.py`, `ui/spectrum_panel.py`, `ui/interpretation.py`, [L07], [L08], [L10], [L11], [L12]. Zacytować definicje modeli wraz z ich założeniami.

## 5. Implementacja, kalibracja i walidacja (7–9 stron)

### 5.1. Środowisko, biblioteki i wersja wykonywalna

Przedstawić Python, PySide6, pyqtgraph, NumPy/SciPy, PyVISA, QCoDeS, klient Swabian i PyInstaller. Podać wersje z aktualnego środowiska oraz sposób uruchomienia `NVLab.exe` i CLI.

**Materiały do napisania.** `pyproject.toml`, `requirements-lab-py312.txt`, `NVLab.spec`, `scripts/Build-EXE.ps1`, `docs/WERSJA_EXE.md`, raport smoke-test z aktualnego builda.

### 5.2. Implementacja sterowników i kontroli aparatury

Przedstawić identyfikację IDN, nastawianie SG386, konfigurację zakresów, binarny odczyt oscyloskopu i sterowanie Pulse Streamerem. Opisać komendy HMP i weryfikację trzech odczytów.

**Materiały do napisania.** `hardware/sg386.py`, `dsox2014a.py`, `station.py`, `hmp4040.py`, [S01]–[S04], logi IDN i ewentualne testy podłączenia. Wybrane krótkie schematy SCPI do aneksu.

### 5.3. Testy automatyczne, symulatory i przypadki błędów

Opisać testy kompilatora, konfiguracji kanałów, fikcyjnych odpowiedzi SCPI, średnich, wznowienia, importu danych, rozdzielonego dubletu i HMP. Podać rzeczywistą liczbę testów, wyniki i przykłady regresji.

**Materiały do napisania.** `tests/test_hardware_integration.py`, `test_pulsed.py`, `test_scope_ranging.py`, `test_magnetics.py`, `test_campaign_analysis.py`, `test_ui.py`, log testów oraz raport smoke-test. Dodatkowo walidacja rzeczywistej ścieżki GUI w `dist/campaign-20261220-gui-verification/` i `scripts/Check-PhysicalUI.py`. Wyniki symulacji oznaczyć w tekście i rysunkach.

### 5.4. Kalibracja częstotliwości, impulsów i okien

Opisać wyznaczenie f₀ z CW, dobór π na podstawie pierwszego maksimum Rabiego, powiązanie z połową okresu, dobór π/2 oraz wpływ opóźnienia optycznego. Wyjaśnić wybór okna 0,7–4,5 µs na pierwszej serii i niezależną walidację na następnych powtórzeniach.

**Materiały do napisania.** `dist/kalibracja_impulsowa.json`, `dist/campaign-20261220/campaign.json`, `analysis/window_comparison.csv`, surowe przebiegi i rysunki 0,7–4,5 µs w raporcie. [L08] §III, [K01] PDF 12–18.

### 5.5. Procedury kampanii sprzętowych i pomiary kontrolne

Przedstawić zakresy osi, liczbę punktów, moce, AVER i czasy inicjalizacji obu kampanii. Opisać kolejność badań, trzy powtórzenia dla powtarzalności, wysokie AVER, niższe moce, pomiary poza rezonansem i badanie zależności Rabiego od mocy. Podać daty, liczbę rzeczywiście ukończonych skanów i stany cleanup.

**Materiały do napisania.** `dist/campaign-20261220/campaign.json`, `dist/campaign-20261220-high-avg/campaign.json`, manifest kampanii kontrolnej, `analysis/campaign_results.csv`, logi oraz `src/nv_lab/campaign.py`. Tabela warunków powinna pochodzić z konkretnych konfiguracji JSON, z jednostkami i identyfikatorami skanów.

### 5.6. Procedura dopasowania i oceny wiarygodności

Opisać obliczenie kontrastu, filtrowanie niekompletnych skanów, weryfikację `waveform_count` i `trigger_verified`, odtworzenie sygnału z przebiegów, zgodność CSV/JSON, fit każdej serii, średnią i rozrzut. Uzasadnić porównanie okien bez zmiany surowych danych.

**Materiały do napisania.** `src/nv_lab/campaign_analysis.py`, `scripts/Create-MeasurementReport.py`, `analysis/analysis.json`, `campaign_results.csv`, `window_comparison.csv`, `dist/raport_pomiarowy/ksztalt_linii.csv` (porównanie Lorentza, Gaussa i Voigta), zbiorczy raport. [L03] i [L11] w odniesieniu do odczytu i modeli zaniku.

## 6. Wyniki pomiarowe i interpretacja (10–14 stron)

### 6.1. CW ODMR i wpływ mocy mikrofal

Zaprezentować trzy powtórzenia, średnie widmo i skan o wysokim AVER. W tabeli podać f₀, FWHM, kontrast, R², SD oraz moc. Porównać profile −10, −25 i −35 dBm, jeśli skany zostały ukończone. Omówić wymianę kontrast–szerokość.

**Materiały do napisania.** Raport, `analysis/mean_CW_-10dBm.csv`, `mean_CW_-25dBm.csv`, odpowiednie pliki wysokiego AVER, [L07] rys. 2–3, [L05] PDF 5 (szerokość ok. 10 MHz), [K02] §2.2.2. Własny rysunek z dopasowaniem i resztami.

### 6.2. Pulsed ODMR i kontrast odczytu

Pokazać widmo, fit każdego powtórzenia, uśrednione widmo i porównanie z CW przy tej samej nastawie mocy. Zestawić FWHM i amplitudę, opisać sekwencję 3 ms pompowania, przerwę ciemną i impuls przed odczytem. Pokazać efekt dłuższego okna integracji.

**Materiały do napisania.** Raporty obu kampanii, `mean_PULSED_ODMR_-10dBm.csv`, `window_comparison.csv`, [L08] rys. 5–6, [L09] §II.B.2, [K01] PDF 12–13. Wykorzystać rzeczywiste zapisane przebiegi CH2 i ich okna.

### 6.3. Rabi i kalibracja impulsów

Przedstawić oscylacje, parametry fR, czas obwiedni, pierwsze maksimum i połowę okresu wraz z niepewnością. Jeżeli zebrano różne moce, dopasować fR do 10^(P_dBm/20) oraz omówić ograniczenia przy krótkiej koherencji i różnych warunkach anteny.

**Materiały do napisania.** Skan Rabi z obu kampanii, tabela fitów, dodatkowy skan mocy, [L05] PDF 4, [L09] PDF 2, [L07] §II, [L16] rys. 4(e) (2,69 ± 0,02 MHz, π 144 ns), [L17] rys. 4(b) (wpływ nierozdzielonych przejść i odstrojenia), [K01] PDF 15–17 i tabela 3. Porównywać fR w Hz, wyraźnie odróżniając od Ω w rad/s.

### 6.4. T1 i powtarzalność relaksacji podłużnej

Pokazać pary surowego sygnału, różnicę odczytów, fit A exp(−τ/T1)+C oraz rozrzut T1. Porównać zakres do 25 ms z wartością dopasowaną i wykazać, czy obejmuje kilka okresów zaniku. Zestawić oryginalne i wydłużone okno odczytu.

**Materiały do napisania.** Raporty, `mean_T1_-10dBm.csv`, logi skanów, [L06] tabela S2 (6 ms przy 300 K i 25 G), [L04] rys. 7 (wpływ pola), [L16] rys. 3(b) (1,64 ± 0,25 ms), [K01] tabela 4 (W7 w zerowym polu, 3,121 ± 0,044 ms). Koniecznie odnotować różnicę warunków i nieznaną sygnaturę bieżącej próbki.

### 6.5. T2 echo i kontrola odpowiedzi poza rezonansem

Pokazać sekwencję fazową, fit zaniku względem całkowitego czasu 2τ, R², niepewności oraz wyniki kontroli poza rezonansem. Ocenić, czy zanik fazowo-cyklowanego sygnału jest powtarzalny, oraz porównać prosty i rozciągnięty model, jeżeli BIC to uzasadnia.

**Materiały do napisania.** Raporty główne i kontrolne, `mean_T2_-10dBm.csv`, [L10] rys. 2 (23–631 µs przy różnych orientacjach i próbkach), [L11] rys. 1–2, [L17] rys. 7 (63 ± 10 µs przy 5,84 mT), [L18] tabela 1 (57 ± 4 oraz 58 ± 8 µs w próbkach HPHT przy 86,5 G), [K01] tabela 5 (W7 około 0,333 µs w zerowym polu). Różnicę względem W7 potraktować jako temat do dyskusji, z uwzględnieniem rzeczywistej identyfikacji próbki i kalibracji π/π2.

### 6.6. Interpretacja magnetyczna widm

Przedstawić dopasowane częstotliwości i FWHM, próbę rozdzielenia linii przy mniejszych mocach, przykład obliczenia projekcji z pary Zeemana oraz warunki uzyskania wektora. Dla nierozdzielonego rezonansu omówić skalę δf/(2γ) i wymagane dane z kalibracji, zamiast przypisywać wartość pola do częstotliwości samego maksimum.

**Materiały do napisania.** Raport magnetometryczny, `dist/raport_pomiarowy/magnetyka_20261222/kalibracja_odmr.csv`, `model_spin1_pole.csv`, `model_spin1_widma.csv`, `model_spin1_walidacja.csv`, `odmr_pulsed_kontrola_pola.csv` i `kalibracja.json`. [L12], [L13], [L15], [L14], [L24]. Opisać rozszczepienie zewnętrznych grup, wspólne dopasowanie hamiltonianu spinu 1 do siedmiu widm oraz ograniczenia rekonstrukcji orientacji NV.

### 6.7. Dynamika spinu w funkcji pola cewki

Zestawić Rabi, π, T1 i echo T2 dla 0, 1, 2 i 2,98 A, odnosząc prądy do doświadczalnej kalibracji pola. Porównać widma CW i Pulsed ODMR, fit każdego zaniku i niepewność. Omówić wpływ przejścia od nierozdzielonych orientacji do wybranej zewnętrznej grupy rezonansowej oraz zmian uśredniania i gęstości osi czasu. Wskazać kontrolę prądu i nagrzewania, błędy VISA oraz powtórzenia.

**Materiały do napisania.** `dist/campaign-field-20261222/campaign.json`, `campaign.log`, `dist/raport_pomiarowy/magnetyka_20261222/parametry_fitow.csv`, `punkty_pola.csv`, `fity_pola.pdf`, `wyniki_i_audyt.csv`, `okna_odczytu_finalne.csv` i `raport_cewki_i_pola.pdf`. [L04]–[L06], [L10]–[L11], [L16]–[L18].

Dodatkowa kampania `dist/campaign-field-20261222-log8-hires/` obejmuje osiem dodatnich pól 0,055–1,647 mT rozmieszczonych logarytmicznie, jedno widmo odniesienia przy 0 A oraz czterokrotnie gęstsze osie pomiarowe. Plan obejmuje 21 662 punkty, 41 kombinacji i moc −10 dBm. Po ukończeniu wykorzystać finalny manifest, wyniki i raport z `dist/raport_pomiarowy/magnetyka_20261222_log8_hires/`. Raport wcześniejszej kampanii z osiami i legendami w mT jest w `dist/raport_pomiarowy/magnetyka_20261222_mT/`.

### 6.8. Zestawienie rezultatów z literaturą i niepewności

Ułożyć tabelę zawierającą własny parametr ± SD pomiędzy powtórzeniami, wynik wysokiego AVER ± niepewność fitu, wartość porównawczą, metodę, próbkę i warunki odniesienia. Omówić, które porównania dotyczą podobnej skali fizycznej, a które ilustrują wpływ różnic materiałowych.

**Materiały do napisania.** `dist/raport_pomiarowy/porownanie_literatura.csv`, zbiorczy raport, [L04]–[L11], [L14], [K01]. Każdą liczbę z publikacji powiązać z tabelą, rysunkiem lub rozdziałem; niepewność zapisywać zgodnie z definicją w źródle.

## 7. Dyskusja, wnioski i dalszy rozwój (3–5 stron)

### 7.1. Ocena realizacji projektu inżynierskiego

Powiązać cele z odpowiednimi funkcjami GUI, CLI, testami, zapisami i pomiarami. Pokazać zrealizowane funkcje, odtwarzalność konfiguracji i liczbę zakończonych skanów.

**Materiały do napisania.** Tabela wymagań z rozdziału 4, raport testów, `NVLab.exe`, zrzuty, oba manifesty kampanii, raport zbiorczy. Wnioski opierać na rzeczywistych dowodach.

### 7.2. Ograniczenia eksperymentalne i fizyczne

Omówić wpływ kontrastu, szerokości, temperatury, mocy i jakości próbki, dokładność π/π2, zakresów pomiaru i nagrzewanie cewki. W przypadku pola wyjaśnić różnicę między obliczeniem geometrii środka cewki, rozszczepieniem grup, modelem spin-1 i pełną rekonstrukcją osi. Odróżnić niepewność statystyczną od systematycznej.

**Materiały do napisania.** [L03], [L04], [L07], [L11], [L13], [L14], raport błędów i kontroli, `docs/MAGNETYKA.md`, rzeczywiste porównania z [K01]. Zawrzeć stan identyfikacji próbki i kalibracji, zgodny z dziennikiem laboratorium.

### 7.3. Kierunki rozwoju i podsumowanie

Opisać możliwe przyszłe pomiary pola z biasem, kalibrację trzech osi cewek, pomiar Ramseya, badania zależności od temperatury/mocy i automatyczny dobór okien. W ostatniej części podsumować osiągnięcia projektu i jego przydatność dla stanowiska.

**Materiały do napisania.** [L02], [L03], [L12], [L15], kod obliczania pola i HMP, ograniczenia z rozdziału 7.2 oraz cele uzgodnione z promotorem.

## Bibliografia i aneksy

- Bibliografia naukowa — wszystkie pozycje z `literatura/README.md`, DOI, autorzy, rok, tytuł. Cytować wersję opublikowaną, korzystając z zapisanego publicznego manuskryptu. Dodatkowo [K01], [K02] i dokumentacja producentów.
- Aneks A — tabela mapowania kanałów oraz schemat elektryczny/optyczny. Materiały `docs/TRIGGERY_STANOWISKA.txt`, własne zdjęcia i [S01]–[S04].
- Aneks B — reprezentatywne sekwencje CW/Pulsed/Rabi/T1/T2 i okna. Materiały `points[].sequences`, `config` oraz podgląd kompilatora.
- Aneks C — sposób uruchomienia programu, CLI, struktura JSON/CSV i wynik testów. Materiały `docs/URUCHOMIENIE_ODMR.md`, `docs/MAGNETYKA.md`, `tests/` i raport smoke-test.
- Aneks D — indeks surowych pomiarów, identyfikatory skanów, pliki fitów i rysunki. Materiały oba manifesty kampanii, kampania kontrolna oraz `dist/raport_pomiarowy/`.
- Aneks E — deklaracja pochodzenia kodu, w tym zakres wykorzystania AI i historycznych skryptów. Materiały `docs/ETYKA_AI.md` i uzgodnienia z promotorem.

Formularz strony tytułowej i aktualną procedurę złożenia projektu sprawdzić w oficjalnych materiałach [WFiIS AGH — projekty i prace dyplomowe](https://www.fis.agh.edu.pl/studenci/projekty-i-prace-dyplomowe/page) oraz w [wytycznych AGH dotyczących AI](https://www.agh.edu.pl/pracownicy/aktualnosci/detail/wytyczne-dotyczace-odpowiedzialnego-wykorzystania-ai-w-procesie-ksztalcenia-w-agh).

## Mapa gotowych rysunków i tabel

Rysunki w `dist/raport_pomiarowy/figures/` występują w formacie wektorowym PDF i jako PNG 300 dpi. W pracy opisać metodę, jednostkę, parametry nastaw, liczbę punktów i odpowiednie niepewności na podstawie manifestów oraz tabel.

- Rozdziały 3.3, 5.4. `sekwencja_pulsed_odmr`, `sekwencja_rabi`, `sekwencja_t1`, `sekwencja_t2`. Rzeczywiste wzorce TTL/IQ z zapisanych sekwencji. Tabela `sequence_audit.csv` sprawdza zgodność czasów triggera, impulsów, odczytu i faz.
- Rozdziały 5.4, 6.8. `usrednianie_snr`. Porównanie SNR reszt fitu po ustaleniu okna i zwiększeniu AVER. Dane `usrednianie.csv`, `okno_odczytu.csv`.
- Rozdziały 6.1–6.5. `cw_porownanie`, `pulsed_odmr_porownanie`, `rabi_porownanie`, `t1_porownanie`, `t2_porownanie`. Punkty, fit średniej, rozrzut i pomiary z wysokim AVER. Tabele `wyniki_zbiorcze.csv`, `parametry_fitow.csv`.
- Rozdział 6.3. `rabi_moc`. Zależność częstotliwości oscylacji od pierwiastka mocy generatora; `rabi_moc.csv`, [K01] rys. 15.
- Rozdziały 6.4 i 6.5. `kontrole_poza_rezonansem`, `kontrole.csv`. Porównanie zaniku przy rezonansowej i odstrojonej częstotliwości MW.
- Rozdział 6.6. `widma_pole_magnetyczne` i `ksztalty_linii`. Ocena rozdzielania rezonansów i wrażliwości parametrów na Lorentza, Gaussa oraz Voigta. Tabele `widma_i_pole.csv`, `ksztalt_linii.csv`. `pole_modelowe` przedstawia jawnie teoretyczny przykład czterech projekcji, modułu i wektora B.
- Rozdziały 6.6–6.7. `magnetyka_20261222/raport_cewki_i_pola.pdf`, `kalibracja_odmr.csv`, `model_spin1_pole.csv`, `parametry_fitow.csv`, `fity_pola.pdf`. Rzeczywiste widma w funkcji prądu, pole z dopasowania i dynamika spinu w funkcji pola.
- Rozdział 6.8. `porownanie_literatura.csv`. Każdy wiersz podaje wartość własną, wynik odniesienia, warunki badań i konkretne źródło z biblioteki.
- Aneks D. `fity_wszystkich_skanow.pdf` oraz `punkty_i_fity.csv`. Kompletny atlas dopasowań, reszt i identyfikatorów pomiarów.

## Dane i materiały do uzupełnienia przed napisaniem pracy

Stan 23.12.2026. Fizyczna kampania magnetyczna z 22.12 zawiera 28 poprawnych skanów, 3992 punkty i rozpoznane dopasowania wszystkich 23 kombinacji. Kolejna kampania o większej rozdzielczości jest w toku. Szczegółowe pytania do promotora zawiera `docs/SPOTKANIE_Z_PROMOTOREM.md`.

### Najważniejsze informacje eksperymentalne

- Sygnatura, sposób wytworzenia i wymiary bieżącego diamentu. Dostępne stężenia NV i P1, orientacja kryształu oraz temperatura. Potwierdzenie, czy próbka odpowiada W7 opisanej w [K01].
- Dokładne modele lasera, AOM, fotodiody i przedwzmacniacza. Długość fali, moc optyczna na próbce, wzmocnienie i pasmo detekcji oraz parametry anteny i tłumienie toru MW.
- Zmierzone położenie próbki względem cewki CH4 i kierunek jej osi. Jeżeli dostępny, niezależny odczyt pola gaussomierzem dla kilku prądów.

### Dodatkowe pomiary i ocena niepewności

- Ukończenie kampanii ośmiu pól oraz audyt wyników, fitów i stanów aparatury.
- Dwa lub trzy identyczne niezależne powtórzenia przy wybranych polach (np. niskim, środkowym i wysokim). Porównanie rozrzutu parametrów między pomiarami z niepewnością pojedynczego fitu.
- Jeżeli promotor uzna za przydatne, porównanie starego i nowego programu przy możliwie tym samym eksperymencie CW. Udokumentować czas akwizycji, uzyskaną krzywą, zapis danych i procedurę zakończenia.

### Materiały inżynierskie i redakcyjne

- Aktualny diagram architektury `docs/ARCHITEKTURA.md`, schemat okablowania i zdjęcia faktycznego stanowiska, przykładowe sekwencje oraz zrzuty GUI.
- Macierz wymagań i dowodów `docs/WYMAGANIA_I_TESTY.md`, raport testów wersji wykonywalnej, instrukcja użytkownika i opis decyzji projektowych.
- Tabela wyników z jednostkami i niepewnościami, odniesienia do publikacji, indeks surowych danych i opis własnego wkładu.
- Ostateczny tytuł, szablon pracy, zasady cytowania kodu historycznego oraz deklaracje wymagane w uzgodnionym trybie złożenia pracy.
