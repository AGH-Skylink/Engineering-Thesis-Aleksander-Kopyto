# Skąd czasy i jak sprawdzić pomiar

Poniżej opisano wartości robocze i zmiany sprawdzone 8 i 20 grudnia 2026 r. na stanowisku
z DSO-X 3034A. Surowe przebiegi prób są w `dist/pulsed-repair`.

## Pochodzenie wartości

| Parametr | Wartość robocza | Pochodzenie i ograniczenie |
|---|---:|---|
| Inicjalizacja / laser odczytu | 2 ms | `laser_time=2000000` w `prace_mrozka/NV-Mariusz_v6(1).py`, linia 387. Nowy cykl ma osobną inicjalizację i odczyt. |
| Trigger | 300 ns | `tr_time=300`, linia 390 tego samego kodu. |
| Guard I/Q | 500 ns | `laser_delay=500`, linia 391. W Pulsed ODMR i Rabi trigger wyprzedza laser OFF o 400 ns. |
| Laser TTL | ON=0, OFF=1 | Kod wykonawczy i potwierdzenie użytkownika. Wizualizacja starego kodu ma inną polaryzację. |
| π | 150 ns | Pierwsze maksimum zmierzonego Rabi przy 2870 MHz i −10 dBm. |
| π/2 | 75 ns | Wartość robocza, połowa szerokości π przy tych samych ustawieniach RF. |
| Sweep T1 | 100–1000 µs | Zakres demonstracyjny. Stary kod wczytuje `T11/T12` z `PARAMETERS.txt`, którego nie dostarczono. |
| Uśrednienia | 16 | Konfigurowalny wybór roboczy, nie odtworzona wartość historycznego `PRECISION`. |
| Czas ustalania SG386 | 20 ms | Konfigurowalna wartość robocza; wymaga sprawdzenia stabilizacji rzeczywistego toru. |
| Przebieg oscyloskopu | 20 µs, 1000 próbek | Wybór roboczy dla początkowej fluorescencji; nie zastępuje pełnego przebiegu 2 ms. |
| Tło | Końcówka ciemnej przerwy | Dla krótkich sekwencji 400–100 ns przed laser ON. W T1 i echu 0–200 ns od triggera. |
| Sygnał | 700–1050 ns, Pulsed ODMR w skalibrowanym profilu 700–2000 ns od laser ON | Okno zaczyna się za zmierzonym zboczem CH2. |
| Referencja | 1400–600 ns przed laser OFF | Powstaje podczas pompowania w Pulsed ODMR i Rabi. T1 i echo używają średniej z dwóch późnych poziomów 5–10 µs po laser ON jako wspólnej skali. |

Symulator używa **fikcyjnego** T1=350 µs i π=100 ns, zanikającego impulsu
fluorescencji oraz rezonansów 2,864 i 2,876 GHz. Te stałe służą sprawdzeniu
reakcji programu, nie opisują próbki ani wyników doktorskich.

## Definicja nowej sekwencji

`inicjalizacja → guard → slot π → τ → laser odczytu`.
W T1 **τ jest od końca slotu π do laser ON**. Referencja rezerwuje ten sam
slot, ale nie podaje π; laser i trigger mają identyczne czasy w obu fazach.
To jawna definicja nowej implementacji, nie identyczna oś dawnego programu:
tam `dark_time` obejmowało cały odcinek laser OFF i impuls MW.

Pulsed ODMR i Rabi używają 3 ms laser ON oraz odpowiednio 3 i 5 µs ciemności.
W skalibrowanym Pulsed ODMR automatyczne położenie π zostawia 500 ns ochrony I/Q
i 400 ns na tło przed odczytem. Dla π = 150 ns MW zaczyna się 1950 ns po laser OFF.
W Rabi, T1 i echu roboczy odstęp od laser OFF do pierwszego impulsu wynosi 1 µs. Ponowne włączenie lasera zaczyna
odczyt i przygotowuje stan przed następną ciemną przerwą.
Pulsed ODMR zmienia częstotliwość przy stałym π. Rabi zmienia szerokość impulsu.
Pole sygnału po odjęciu tła jest zapisywane w V·s. Okna zaczynające się po 700 ns od laser ON
uwzględniają zmierzone opóźnienie toru AOM i fotodiody.
I/Q przygotowuje I=0,5 V przed bramką MW, Q=0 V; końcowe czasy analogowe
leżą na siatce 8 ns, cykl jest dopełniony stanem OFF do wielokrotności 8 ns.
Ograniczenia te sprawdzono w [API Pulse Streamera](https://www.swabianinstruments.com/static/documentation/PulseStreamer/sections/api-doc.html).

## Oscyloskop: co przejęto ze starego kodu

Zachowano model DSO-X 2014A, CH2 jako sygnał, CH1 jako trigger dodatni 0,25 V,
D0 jako źródło triggera, uśrednianie AVER, WORD i kolejność LSBF.
Mapowanie kanałów można zmienić w ustawieniach.

W pracy Mikołaja Kałdana (rys. 7–8, kod na s. 29–30) trigger poprzedzał
wyłączenie lasera pompującego, a ciemna przerwa w przykładzie ODMR trwała 3 µs.
W jednym przebiegu porównywano fluorescencję po MW z fluorescencją przed MW.
Pulsed ODMR i Rabi stosują tę referencję w każdej z dwóch faz. Kontrast na wykresie
to 100 × (r_bezMW − r_zMW) / r_bezMW, gdzie r jest znormalizowanym odczytem.
W próbie `HW_RABI_110520_RF_OFF` z wyjściem
SG386 wyłączonym zanika przesunięcie późnego poziomu obserwowane z RF. Użycie
osobnej późnej referencji dla obu faz tłumiło różnicę we wcześniejszym odczycie.

Sterownik czyści poprzedni TER, przełącza akwizycję, wysyła `:RUN`, sprawdza
kolejkę błędów i daje 20 ms na rozpoczęcie akwizycji. Pulse Streamer następnie
wystawia D0. Po serii oscyloskop musi potwierdzić świeży TER i pełne `WAV:COUN?`.
Rejestr AER nie jest warunkiem startu. Przy brakującym triggerze lub niepełnej
średniej powtarza tę samą fazę po ponownym uzbrojeniu i wyzerowaniu średniej.
Odwrócony odczyt CH2 przerywa pomiar z komunikatem o polaryzacji.
WORD jest bez znaku (`UNS 1`), a napięcie liczone z aktualnej preambuły:
`(kod − YReference) × YIncrement + YOrigin`.
Brakujące i obcięte próbki kończą pomiar błędem. Nie przeniesiono arbitralnego
offsetu 32767 ani skali `SIGNAL_SCALE/8192`.

Stare `ACQ:COMP NORM` pominięto: dokumentacja 2000 X-Series dla tej komendy
przewiduje COMPLETE=100. Źródło: [Keysight Programmer’s Guide](https://www.keysight.com/cd/en/assets/9018-06893/programming-guides/9018-06893.pdf),
s. 170, 200, 204–205, 736–745 i 755. Dla NORM transferu przewidziano do
1000 punktów; przy niewystarczającej rozdzielczości skróć zakres czasu.

Przełączenie NORM→AVER przed każdą fazą służy wyzerowaniu wcześniejszej średniej.
Skala i pozycja pionowa fotodiody są wspólnym ustawieniem wszystkich trybów.
Sterownik zapisuje również rzeczywisty zakres, V/div, offset, sondę i podstawę czasu.

## Jak uzyskać wiarygodność na stanowisku

1. **Kod i GUI:** uruchom testy, pomiary na symulatorze, STOP i wstrzyknięcie awarii.
   To dowodzi działania sprawdzonych ścieżek programu, nie poprawności eksperymentu.
2. **Komunikacja:** porównaj IDN i adresy z fizycznymi urządzeniami. Sam `*IDN?`
   potwierdza wyłącznie łączność i identyfikację.
3. **Skala oscyloskopu:** przy widocznym stabilnym sygnale użyj w konsoli
   **Skala WORD/ASCII (STOP)**. Program porówna dwa kodowania tego samego
   zatrzymanego rekordu i pozostawi oscyloskop w STOP. Akceptacja: zgodność do
   dwóch kroków kwantyzacji oraz zgodność z napięciem odczytanym na panelu.
4. **Czasy:** obejrzyj D0, D1, D3 i detektor; zmierz polaryzację, szerokość π,
   wyprzedzenie triggera i rzeczywisty moment narastania światła. Wykres sekwencji
   pokazuje żądane poziomy, nie oscyloskopowy pomiar opóźnień.
5. **Kalibracja fizyczna:** znajdź rezonans CW; π wyznacz z pomiaru oscylacji Rabi
   przy tej samej mocy. Aplikacja zapisuje skan Rabi do dalszej analizy.
   Inicjalizację, tło i okna można sprawdzić na przebiegu i zmienić w **CZASY / OKNA**.
6. **Krótki T1 / Pulsed ODMR:** 3–5 punktów, sprawdź surowe pary i uśrednienia.
   Normalizacja `r=(sygnał−tło)/(referencja−tło)`. Pulsed ODMR i Rabi pokazują
   kontrast procentowy, T1 i echo różnicę odczytów.
   Powtórz serię i porównaj ze sprawdzonym starym programem przy równoważnych
   definicjach czasu. Nie uruchamiaj obu aplikacji równocześnie na tych samych sesjach.
7. **Zatrzymanie:** potwierdź na urządzeniach RF OFF i laser OFF. Sam zapis
   „procedura OFF zakończona” nie mierzy fizycznego stanu wyjść.

Menu **Analiza** dopasowuje pojedynczą linię Lorentza, tłumioną sinusoidę Rabi
albo zanik wykładniczy T1/T2. Pokazuje parametry modelu i R². Oszacowanie
niepewności parametrów pozostaje elementem analizy naukowej danych surowych.

## Walidacja stanowiska 20 grudnia 2026 r.

Na DSO-X 3034A (MY53160630, firmware 02.66.2024012316) wykonano test D0 przy
RF OFF i wyłączonych bramkach optycznej oraz mikrofalowej. Odebrano po 1000 próbek
z potwierdzeniem świeżego triggera i pełnych średnich 1, 16 i 128. Odczyt AER
wynosił w tych próbach +1. Osobny test integracyjny odtwarza AER = 0 przez całą
akwizycję oraz osobno brak TER i niepełny AVER. AER jest rejestrem zdarzeń
kasowanym przy odczycie. [Keysight 3000 X-Series, s. 206 i 239](https://www.keysight.com/cm/en/assets/9018-06894/programming-guides/9018-06894.pdf#page=206).

W aktualnym Rabi przy 2870 MHz i −10 dBm (40 punktów, AVER 128) maksimum
zmierzonego kontrastu wypada przy 150 ns (5,89%). Dopasowana tłumiona sinusoida
ma pierwsze maksimum przy 155 ns, fR ≈ 2,36 MHz i R² ≈ 0,833. Półokres modelu
wynosi 212 ns. W profilu zachowano szerokość 150 ns odpowiadającą zmierzonemu
maksimum, a π/2 = 75 ns jest wartością roboczą.

Każdy z poniższych skanów obejmował 2858–2884 MHz, 27 punktów, krok 1 MHz oraz
moc SG386 −10 dBm. Pulsed ODMR używał 3 ms laser ON, 3 µs laser OFF, π = 150 ns,
AVER 128, skali CH2 50 mV/div i offsetu 0 V. CW używał AVER 16.

| Próba | Koniec π → odczyt | Okno sygnału | Maks. kontrast | Pik ponad średnią punktów bocznych | Odch. std. bocznych |
| --- | ---: | ---: | ---: | ---: | ---: |
| Pulsed, wcześniejszy MW | 1,85 µs | 0,7–1,05 µs | 6,61% | 6,04 p.p. | 0,63 p.p. |
| Pulsed, późniejszy MW | 0,90 µs | 0,7–1,05 µs | 6,71% | 6,14 p.p. | 0,67 p.p. |
| Pulsed, późniejszy MW, powtórka | 0,90 µs | 0,7–1,05 µs | 7,16% | 6,32 p.p. | 0,91 p.p. |
| Pulsed, wcześniejszy MW, powtórka | 1,85 µs | 0,7–1,05 µs | 6,95% | 6,31 p.p. | 0,56 p.p. |
| CW | — | — | 6,56% | 4,95 p.p. | 0,60 p.p. |
| Pulsed, profil końcowy | 0,90 µs | 0,7–2,00 µs | 6,79% | 6,12 p.p. | 0,35 p.p. |

Punkty boczne zdefiniowano jako f ≤ 2863 MHz lub f ≥ 2878 MHz. Ich rozrzut
obejmuje kształt skrzydeł rezonansu i dryft. Kolejność skanów odwrócono w powtórce.
W obu skanach z późniejszym MW wydłużenie okna do 2 µs w analizie surowego
przebiegu zmniejszyło rozrzut bocznych punktów przy zbliżonej wysokości piku.
Końcowy pomiar nowego okna potwierdził 6,79% i R² = 0,971 dla pojedynczej
linii Lorentza (f₀ ≈ 2870,58 MHz, FWHM ≈ 10,36 MHz).
Na podstawie tych prób w `dist/kalibracja_impulsowa.json` ustawiono automatyczne
położenie π i okno 700–2000 ns. Wyniki dwóch par pomiarowych nie wyznaczają
statystycznej istotności niewielkiej różnicy między wcześniejszym a późniejszym MW.

Dłuższa przerwa po π pozwala relaksacji podłużnej osłabić populację przygotowaną
przez MW. Możliwość skrócenia tej przerwy, kalibracja π i dopasowanie okna
odczytu do rzeczywistego toru optycznego są podstawą techniki impulsowej.
[Dréau i in., Phys. Rev. B 84, 195204 (2011)](https://arxiv.org/abs/1108.0178).
Prace zespołu dostępne lokalnie opisują wykorzystanie pierwszego ekstremum Rabi
do oszacowania π w tych pomiarach. Zob. M. Kałdan, praca licencjacka, s. 13–16;
M. Mrózek, rozprawa doktorska, rozdz. 2.3.

Wszystkie pięć trybów ukończyło rzeczywiste pomiary. T1 i echo sprawdzono
w krótkich seriach 5-punktowych, wystarczających do kontroli akwizycji. Surowe
JSON i CSV, wykres porównawczy PDF oraz tabela `porownanie.csv` znajdują się w
`dist/pulsed-repair/mm-20261220`. Test samego D0 zapisano w
`dist/pulsed-repair/trigger_verification_20261220.json`.
Spakowany `NVLab.exe` ukończył dodatkowy rzeczywisty skan 3-punktowy z włączonym
AVER 128 i profilem końcowym. Wynik znajduje się w podkatalogu `exe-final`.
Wersja uruchamiana ze skrótu jest zawsze publikowana jako `dist/NVLab.exe`.

## T2: oddzielny protokół echa Hahna

Sekwencja: `π/2 — τ — π — τ — ±π/2`, po inicjalizacji i przed odczytem optycznym.
Oś to **t=2τ**, suma obu swobodnych odcinków, bez szerokości impulsów. Każdy
odcinek ma całkowitą liczbę ns; oś jest jawnie zaokrąglana do parzystych ns.
Referencja ma te same cyfrowe impulsy i przeciwną fazę końcowego π/2:
I=−0,5 V zamiast +0,5 V, Q=0. Wynik jest różnicą znormalizowanych odczytów
180°−0°. Bezwzględny znak zależy od fizycznej konwencji faz toru; sprawdź go
przy kalibracji. T2 wymaga zewnętrznego I/Q. Parametry π/2 i π są niezależne.

Stary kod v6, linie 561–571, zawiera sekwencję ECHO i sterowanie fazą I/Q;
nowa wersja jawnie wybiera dwie fazy ostatniego impulsu. Przykład publikacyjny
takiego odczytu różnicowego: [Coherent quantum control of nitrogen vacancy spin
with nanoscale magnets, Nature Communications (2026)](https://www.nature.com/articles/s41467-026-73087-z).
Źródło wspiera metodę, nie wartości czasów dla tego stanowiska.

Roboczy zakres T2: 5–200 µs; fikcyjny model symulatora: T2=80 µs i wykładnik 1,4.
Nie modeluje modulacji ESEEM ani całego hamiltonianu NV. Nie jest to T2* (Ramsey).
Przed pomiarem wymagane są kalibracja obu obrotów, sprawdzenie przełączenia fazy
i porównanie przebiegów z urządzeń. Aplikacja nie wyznacza jeszcze dopasowanego T2.
