# Porównanie dwóch kierunków pola cewki

## Stan stanowiska 29 grudnia 2026

**CH4 pozostaje wyłączony.** Po wcześniejszej próbie przy 0,5 A (0,435 V i 0,4995 A, czyli 0,8709 Ω) zmniejszono nastawę prądu HMP4040 do 0,300 A. Powtórny odczyt na wyłączonym kanale potwierdził 0 A i 0 V. **Seria z ujemnym przyrostem pola pozostaje planem.**

NVLab wyłącza cewkę przy odczycie U/I ≥ 0,900 Ω lub prądzie powyżej 0,300 A. Po takim zdarzeniu nadzorca kampanii blokuje automatyczne ponowienie. Próg oporu działa programowo podczas nadzorowania cewki. Obejmuje także przewody i styki. Przed serią sprawdź stan uzwojenia i połączeń po zmianie oporu. W starszej kampanii przy 1,130 A plik CSV kończy się stanem STOPPED, choć manifest pozostał w stanie RUNNING.

## Znaczenie znaku

Pojedynczy kanał [HMP4040](../literatura/Rohde_Schwarz_HMP_Series_User_Manual.pdf#page=43) ma zakres napięcia od 0 do 32 V. Kierunek odnosi się do oryginalnego połączenia cewki podczas kalibracji. Zmiana kierunku prądu wymaga fizycznego odwrócenia podłączenia przez osobę na stanowisku przy wyłączonym zasilaniu i po zaniku prądu. Przed pracą należy ponownie sprawdzić stan wyjść i brak napięcia. Program nie wykrywa zamiany przewodów.

W oknie skanowania pola wybierz **6 pól · 0,100–0,300 A**. Po potwierdzonej zmianie podłączenia wybierz **Potwierdzam fizyczne odwrócenie przewodów (−B)**. Ten wybór opisuje kierunek cewki. HMP4040 nadal otrzymuje wyłącznie dodatnie nastawy. W kampanii i zapisie pojedynczego skanu zapisują się polaryzacja, współczynnik kalibracji i pole zadane. Odczyty prądu zachowują znak podany przez przyrząd.

Przyrost pola wynosi ΔB = s·k·I, gdzie s = ±1 i k ≈ 0,55273 mT/A według dotychczasowej kalibracji. Jest to składowa wzdłuż osi cewki względem 0 A. Pole otoczenia pozostaje obecne. Odległość linii pojedynczego dubletu daje moduł projekcji, a sam znak wymaga niezależnej informacji. Dopasowanie przy 0 A daje efektywne rozszczepienie uwzględniające również nierozdzielone pole otoczenia.

## Siatka i weryfikacja

Najpierw rejestrowane jest widmo CW przy 0 A. Sześć nastaw wynosi 0,100, 0,127, 0,162, 0,207, 0,264 i 0,300 A. Trzy mają odpowiedniki w ukończonej części kampanii wysokiej rozdzielczości. Pozostałe wartości służą do zagęszczenia siatki w dostępnym zakresie. Maksymalny szacowany przyrost pola wynosi 0,166 mT.

Model spinu 1 przewiduje położenia przejść dla czterech orientacji NV i trzech składowych ¹⁴N. W przedziałach przecinających okna ±4 MHz krok 200 kHz dzielony jest przez cztery. CW i Pulsed ODMR używają tych samych częstotliwości. Pełna lista w Hz trafia do konfiguracji. Plan powstaje przed skanem z kalibracji, więc po zmianie położenia próbki trzeba sprawdzić, czy linie nadal leżą w gęstych oknach.

Poniższe polecenie uruchamia symulację z katalogu projektu. Dane symulowane nie służą do kalibracji.

```powershell
$env:PYTHONPATH = "src"
.\.venv312\Scripts\python.exe -m nv_lab.field_campaign --output-dir build/symulacja-6-pol --reversed-coil --focus-resonances --cw-step-mhz .20 --currents 0 .1 .127 .162 .207 .264 .3 --pulse-currents .1 .127 .162 .207 .264 .3 --cw-averages 256 --pulse-averages 512 --t1-averages 512 --t2-averages 1024 --relaxation-spacing log --minutes 120
```

[Test na widmie ze stanowiska i poprzedni plan sprzed zmiany limitu](../dist/raport_pomiarowy/weryfikacja_20261229/siatka_i_widmo.pdf) · [Plan CSV](../dist/raport_pomiarowy/weryfikacja_20261229/plan_6_pol_limit_0300A.csv) · [Audyt wcześniejszych skanów](../dist/raport_pomiarowy/weryfikacja_20261229/audyt.csv)
