# Magnetyka i kampanie pomiarowe NV Lab

## Okno programu

Normalne uruchomienie `dist/NVLab.exe` udostępnia cztery obszary na górnym pasku.

- **Pomiary** obejmuje CW ODMR, Pulsed ODMR, Rabi, T1 i echo Hahna T2,
  podgląd sekwencji, trzy przebiegi oscyloskopu w jednym wierszu, konsolę i dopasowanie krzywych.
- **Magnetyka** zawiera widmo ODMR, dopasowanie rezonansów, tabelę ich par,
  obliczenie pola oraz obsługę trzech cewek zasilanych przez HMP4040.
- **Ustawienia** zawierają połączenia, mapowanie kanałów, ustawienia symulatorów
  oraz adres, kanały i macierz kalibracji cewek.
- **Interpretacja wyników** wczytuje zapisy JSON/CSV i manifesty kampanii.
  Pokazuje punkty, fit, reszty, parametry i ich znaczenie, kontekst wybranych
  publikacji oraz interaktywny model dubletu Zeemana z regulowanymi B, E i FWHM.
  Dla Rabi zaznacza pierwsze maksimum i połowę okresu, a dla T1/T2 czas 1/e obwiedni.
  Słabe dopasowania (R² < 0,5 lub ΔBIC ≤ 6 względem stałego poziomu) oznacza jako opisowe.
  Import skanów kontrolnych z kampanii oznacza ich pochodzenie i cel.

Domyślna moc generatora SG386 wynosi −10 dBm. Uśredniania oscyloskopu są
wybierane strzałkami jako potęgi dwójki od 1 do 4096. Ustawienie dotyczy
aktywnej akwizycji oscyloskopu i wszystkich jej kanałów.

## Wyznaczanie pola z ODMR

Wybierz **Ostatni ODMR** lub **Wczytaj widmo**. Program przyjmuje JSON lub CSV
z CW ODMR albo Pulsed ODMR i zachowuje informację o pochodzeniu danych.
Rezonanse dopasowywane są do sumy funkcji Lorentza z liniowym tłem. Liczbę
linii wybiera BIC, a proponowane pary wymagają rozdzielonych maksimów i zgodności
środków. Można wprowadzić zmierzone częstotliwości par ręcznie.

Dla małych pól model osiowy spinu NV daje

\[
 f_\pm \simeq D\pm\sqrt{(\gamma B_\parallel)^2+E^2},\qquad
 |B_\parallel|=\frac{\sqrt{[(f_+-f_-)/2]^2-E^2}}{\gamma},
 \quad \gamma\simeq 28.025\ \mathrm{MHz/mT}.
\]

Wartość `E (ZFS)` pochodzi z kalibracji rozszczepienia przy znanym polu
zerowym. Domyślne `E = 0` jest założeniem modelowym. Linie w parze muszą
odpowiadać przejściom tej samej orientacji NV. Rozszczepienie nadsubtelne
oraz naprężenie mogą dodatkowo zmieniać widmo. Jedna rozdzielona para daje
wartość bezwzględną projekcji pola, z lokalną niepewnością częstotliwości fitu.
Przykładowy dublet 2858,23 i 2881,77 MHz przy `E = 0` daje projekcję około 0,42 mT.

Osie tetraedryczne NV mają postać `(1,1,1)`, `(1,−1,−1)`, `(−1,1,−1)`
i `(−1,−1,1)`, podzieloną przez √3. Cztery projekcje z różnych orientacji
wyznaczają `|B| = sqrt(3/4 · suma(B_parallel²))`. Przypisanie co najmniej trzech
linii do osi oraz znaków projekcji umożliwia obliczenie wektora B w układzie
krystalicznym `[100]/[010]/[001]`. Dla czterech podpisanych projekcji program
wyświetla również resztę dopasowania wektorowego. Orientację osi i znak
można ustalić ze znanego pola polaryzującego lub osobnej kalibracji.

Przy nierozdzielonym pojedynczym rezonansie widok wyświetla brak pary.
Do liczbowego obliczenia pola wymagane jest rozszczepienie częstotliwości pary. Dokładność przy dużych polach,
istotnych składowych poprzecznych lub silnym rozszczepieniu od naprężeń
wymaga pełnego modelu hamiltonianu spinu i kalibracji E.

### Dublet zeropolowy i małe pola

W zespole centrów NV rezonans przy zerowym polu jest dubletem D ± E,
pochodzącym od naprężeń sieci i lokalnych pól elektrycznych (Mrózek,
praca doktorska, rozdz. 2.1, rys. 2.3b). Satelity ¹³C leżą około ±60 MHz
od D (rys. 2.6a). Dla każdej grupy orientacji

\[
 f_\pm = D \pm \sqrt{E^2 + (\gamma B_\parallel + A_\parallel m_I)^2},
 \qquad A_\parallel(^{14}\mathrm{N}) = -2{,}16\ \mathrm{MHz}.
\]

Gdy γB∥ < E, rozszczepienie rośnie w przybliżeniu jak E + (γB∥)²/(2E),
a nie liniowo. `fit_zero_field_doublet` wyznacza D, E i FWHM z widma przy 0 A.
`fit_spin1_doublets` dopasowuje kolejne widma jako dublety symetryczne
względem D przy znanym E, a liczbę grup wybiera BIC. `doublet_pairs` zamienia
dublety na pary Zeemana dla `estimate_field(pairs, E)`. `fit_field_model`
przyjmuje `fit_strain=True`, `hyperfine=True` i `shared_width=True`.

`analyze_spectrum(series, line_model=..., strain_mhz=..., max_axial_mhz=...)`
wybiera model linii dla całego programu. `"auto"` (domyślnie) zastępuje sumę
funkcji Lorentza dubletami, gdy BIC spada o więcej niż 6. Z podanym E każdy
dublet daje B∥. Bez E porównywany jest jeden dublet o swobodnym
półrozszczepieniu Δ = √(E² + (γB∥)²), bo pojedyncze widmo nie rozdziela E od B∥.
`max_axial_mhz` ogranicza γB∥ do oczekiwanego pola. Bez tej granicy BIC potrafi
dopasować falowanie tła widm impulsowych jako dodatkowe grupy NV.

W zakładce **Magnetyka** pole **Model linii** przełącza dopasowanie
(automatyczny, dublety, suma Lorentza). Przycisk **E z tego widma (B = 0)**
dopasowuje dublet zeropolowy i wpisuje E, które obowiązuje dla kolejnych widm.
**B maks.** ogranicza |B∥| dubletów, a **Dopasuj** powtarza dopasowanie.
Zakładka **Interpretacja wyników** opisuje dublety i podaje ΔBIC względem
dopasowania funkcjami Lorentza. Kampania pola zapisuje w kalibracji CW pole
`doublet_model`: przy 0 A z wyznaczonym E, a dla kolejnych prądów z tym E
i granicą z pola cewki. Częstotliwość MW sekwencji impulsowych wybiera
nadal dotychczasowa kalibracja liniowa.

W kampanii `campaign-field-20261222-log8-hires` dublet daje E = 1,60 ± 0,07 MHz
i FWHM składowej 7,5 MHz zamiast 11,1 MHz dla jednego Lorentza. ΔBIC wynosi
138–827 względem dopasowania funkcjami Lorentza w każdym widmie CW i Pulsed.
Wspólny model CW ([110], E dopasowane, ¹⁴N, wspólna FWHM) daje
|B|/I = 0,5355 ± 0,0056 mT/A i E = 1,695 ± 0,027 MHz. Jego BIC jest niższe
o 827 od modelu E = 0. Raport pola korzysta z tego modelu:

```powershell
.\.venv\Scripts\python.exe scripts/Create-FieldReport.py --campaign dist/campaign-field-20261222-log8-hires --output dist/raport_pomiarowy/magnetyka_20261222_log8_hires
.\.venv\Scripts\python.exe scripts/Compare-ODMRLineModels.py --campaign dist/campaign-field-20261222-log8-hires
```

Porównanie modeli linii jest w `dist/raport_pomiarowy/magnetyka_20261222_log8_hires/model_dubletow/`.
Pliki CSV skanów nie są wersjonowane. Gdy ich brak, audyt raportu sprawdza
tylko zapis JSON, a kolumna `csv_consistent` w `wyniki_i_audyt.csv` ma wartość pustą.

Wykresy raportów mają styl zbliżony do Origin (`nv_lab.plot_style`): zamkniętą
czarną ramkę, podziałki skierowane do wewnątrz na czterech osiach, czcionkę Arial,
legendę w ramce oraz klasyczną kolejność kolorów i symboli Origin.

**Zapisz wynik pola** zachowuje źródło widma, E, pary, projekcje, moduł, wektor
i jego resztę w JSON. Rekonstrukcję pola z orientacji NV opisują następujące publikacje.
[Chipaux i in., Magnetic imaging with an ensemble of NV centers](https://arxiv.org/abs/1410.0178),
[Proximity-Induced Artefacts in Magnetic Imaging with NV Ensembles](https://doi.org/10.3390/s18041290).

## Trzy cewki i HMP4040

1. Wybierz **Stanowisko — sprzęt** i backend VISA używany na komputerze.
2. W obszarze **Magnetyka** kliknij **Wykryj**, ewentualnie wpisz adres
   zasilacza. Dla LAN działa IP lub `TCPIP0::adres::5025::SOCKET`. Dla portu
   szeregowego można podać `COM3` albo `ASRL3::INSTR`. Parametry portu
   znajdują się w **Ustawienia → Cewki / HMP4040**.
3. **Połącz** sprawdza `*IDN?`, model HMP4040 i odczytuje nastawy oraz
   rzeczywiste prądy, napięcia i stany kanałów. Na stanowisku podłączono
   cewkę X do CH4 HMP4040 o numerze seryjnym 015386823. Adres działającego
   interfejsu USB HO720 to `FTDI::014862160::INSTR`. Pozostałe kanały
   można aktywować w ustawieniach po fizycznym podłączeniu cewek.
4. Wprowadź prąd zadany i limit napięcia dobrane do danej cewki.
   **Ustaw prądy** przesyła nastawy. **Włącz/Wyłącz** steruje wybranym kanałem.
   **Wyłącz cewki** wyłącza podłączone kanały.
   W odczycie widoczne są faktyczne wartości `MEAS:CURR?` i `MEAS:VOLT?`.
5. Zasilacz pracuje jako źródło napięciowo-prądowe. Na stanowisku granica
   prądu cewki wynosi 3 A, maksymalna nastawa robocza 2,98 A, a limit napięcia
   CH4 wynosi 5 V. Otrzymanie zadanego prądu zależy od napięcia i obciążenia.
   Sterowanie znakiem prądu wymaga odpowiedniego zewnętrznego układu.

Sterownik HMP4040 korzysta z `INST OUTn`, `APPL`, `APPL?`, `OUTP`, `OUTP?`
i `SYST:ERR?`. Weryfikuje wybór kanału, nastawy i stan wyjścia. Połączenie
oraz wykrywanie są operacjami odczytu; zmiany wyjść następują po poleceniach
operatora. Stan połączenia i odczyty są prezentowane w Magnetyce, a ostatni
odczyt ze znacznikiem czasu może znaleźć się w JSON następnego pomiaru.
Polecenia i limity opisano w instrukcji producenta.
[R&S HMP Series User Manual, rozdziały 8.3–8.7](https://scdn.rohde-schwarz.com/ur/pws/dl_downloads/pdm/cl_manuals/user_manual/1178_6833_01/HMPSeries_UserManual_en_05.pdf).

### Kalibracja pola od cewek

Włącz opcję użycia macierzy kalibracji w ustawieniach cewek, gdy jest już
zmierzona macierz K (mT/A). Jej trzy kolumny określają zmianę wektora pola
przy zmianie o 1 A odpowiednio w cewce X, Y i Z. Pomiar zmian pola względem
prądu zerowego daje znaki, skale i ewentualne sprzężenia między osiami.
Na przykład z macierzy diagonalnej `diag(2, −4, 1)` mT/A przy rzeczywistych
prądach `[0,5; 0,2; 0]` A wynika pole `[1,0; −0,8; 0]` mT. Macierz może
uwzględnić dowolne znane kierunki cewek w wybranym układzie współrzędnych.
Program wylicza `B_cewek = K · I_odczytane`, obok pola z widma. Dla pojedynczej
cewki CH4 można wyświetlić model geometryczny oraz skalarną kalibrację ODMR.
Szczegóły pomiaru oporu, rozszczepienia i wspólnego modelu spin-1 znajdują się
w [KALIBRACJA_CEWKI.md](KALIBRACJA_CEWKI.md). Ustawienia są
zapisywane w `local_config.json` obok aplikacji, z osobną sekcją `magnetics`.

## Kampania pomiarowa z CLI

Polecenie uruchomione z katalogu repozytorium wykonuje trzy serie wszystkich
pięciu metod oraz dwa węższe widma przy −25 dBm. Pierwsze widmo i Rabi służą
do roboczego dopasowania częstotliwości i pierwszego maksimum. Kolejne
serie mierzą według ustalonych wartości.

```powershell
.\.venv312\Scripts\python.exe -m nv_lab.campaign --hardware --station-config dist/local_config.json --output-dir dist/kampania-nowa --rounds 3 --minutes 140 --narrow-survey
.\.venv312\Scripts\python.exe -m nv_lab.campaign_analysis dist/kampania-nowa
```

Kampania zapisuje manifest, logi, surowe JSON, CSV i dzienniki każdego skanu.
Analiza weryfikuje przebiegi, odtwarza sygnał z okien, porównuje CSV z JSON,
dopasowuje każdą serię i średnią, wyznacza rozrzut między seriami oraz
przygotowuje PDF i tabele w katalogu `analysis`. Wyniki uzyskane przez ponowną
integrację zapisanych przebiegów są dostępne w `window_comparison.csv`.
Można powtórzyć wybrane tryby z `--modes RABI PULSED_ODMR T1 T2`, podać
`--readout-window-ns 700 4500` oraz `--fixed-calibration` z ustalonym f i π.
Opcja `--high-averages` wybiera profil 256–1024 AVER i węższą oś CW.
Podczas kampanii ten sam zestaw urządzeń jest obsługiwany kolejno przez CLI.

Archiwum z 20.12.2026 obejmuje kampanie `campaign-20261220`,
`campaign-20261220-high-avg`, `campaign-20261220-controls` oraz
`campaign-20261220-gui-verification` w katalogu `dist`. Ostatnia kampania
potwierdza normalny START w GUI przy AVER 4096 i sprzętowy pomiar z gotowego
`NVLab.exe --measure`. Wyniki zbiorcze oraz porównanie publikacji przygotowuje
polecenie działające na istniejących zapisach.

```powershell
./.venv312/Scripts/python.exe scripts/Create-MeasurementReport.py
```

Wyniki są w [dist/raport_pomiarowy/README.md](../dist/raport_pomiarowy/README.md).
Zapisany [końcowy odczyt aparatury](../dist/raport_pomiarowy/stanowisko_koncowe.json)
potwierdził wyłączenie RF SG386 i brak aktywnego streamingu Pulse Streamera.
W kampaniach z 20.12.2026 HMP4040 nie pojawiał się w zasobach VISA. W dniu
21.12.2026 potwierdzono komunikację przez zainstalowany interfejs HO720/FTDI.

## Kampania w funkcji pola magnetycznego

W menu **Skanowanie → Pole magnetyczne · kampania HMP4040** wybiera się
prądy, zakres częstotliwości CW, liczbę punktów i uśredniania. Rabi dobiera
impuls dla rezonansu przy danym prądzie. Osobny proces kontroluje rzeczywisty
prąd i napięcie, czas zasilania oraz opór cewki. Odczyt ≥3 A blokuje dalsze
załączanie. Cewka jest wyłączana po każdym skanie.

```powershell
.\.venv312\Scripts\python.exe -m nv_lab.field_campaign --hardware --output-dir dist\campaign-field-nowy --currents 0 0.5 1 1.5 2 2.5 2.98 --pulse-currents 0 1 2 2.98 --cw-averages 64 --pulse-averages 256 --t1-averages 128 --t2-averages 256 --stop-file build\magnetyka.stop
```

Te same parametry można przekazać gotowemu EXE z katalogu głównego projektu.
Argument `--report` wskazuje plik logu procesu bez konsoli.

```powershell
.\dist\NVLab.exe --field-campaign --report build\magnetyka-cli.log --hardware --output-dir dist\campaign-field-exe --currents 0 0.5 1 1.5 2 2.5 2.98 --pulse-currents 0 1 2 2.98 --cw-averages 64 --pulse-averages 256 --t1-averages 512 --t2-averages 1024 --t1-points 61 --t2-points 101 --relaxation-spacing log --stop-file build\magnetyka-exe.stop
```

Wznowienie wykorzystuje ukończone CW i kalibracje Rabi. Opcja
`--repeat-unidentified` ponawia skany relaksacji z nierozpoznanym parametrem.
`--relaxation-spacing log` zagęszcza krótkie czasy T1 i T2.

```powershell
.\.venv312\Scripts\python.exe -m nv_lab.field_campaign --hardware --output-dir dist\campaign-field-nowy --resume --repeat-unidentified --t1-averages 512 --t2-averages 1024 --t1-points 61 --t2-points 101 --relaxation-spacing log --stop-file build\magnetyka-resume.stop
```

Rzeczywista kampania z 22.12.2026 jest w `dist/campaign-field-20261222/`.
Raport, kalibracja, surowe punkty, odczyty prądu oraz fity są w
`dist/raport_pomiarowy/magnetyka_20261222/`.

## Osiem pól logarytmicznych · pomiary o większej rozdzielczości

Menu kampanii pozwala wybrać bezpośrednio pole w mT, liczbę dodatnich pól
i rozkład logarytmiczny. Przeliczenie wykorzystuje współczynnik kalibracji
ODMR zapisany w profilu cewki. Przy 0 A wykonywane jest dodatkowe widmo CW
ustalające odniesienie częstotliwości. Pole oznacza przyrost od cewki.

W kampanii `dist/campaign-field-20261222-log8-hires` wybrano pola około
0,055, 0,090, 0,146, 0,237, 0,385, 0,625, 1,014 i 1,647 mT. Krok CW wynosi
0,15 MHz. Liczby punktów Rabi, Pulsed ODMR, T1 i T2 wynoszą odpowiednio
561, 709, 241 i 401. Uśredniania sprzętowe wynoszą 256 dla CW, 512 dla
Rabi, Pulsed ODMR i T1 oraz 1024 dla T2. Moc RF −10 dBm, granica mierzonego
prądu 3 A i maksymalna nastawa 2,98 A pozostają takie jak w kalibracji.
Plan w `plan_pola.csv` obejmuje 21 662 punkty i 41 kombinacji trybu oraz pola.

```powershell
.\dist\NVLab.exe --field-campaign --report build\magnetyka-log8.log --hardware --output-dir dist\campaign-field-log8 --log-fields 0.05527 1.64713 8 --cw-step-mhz .15 --cw-averages 256 --pulse-averages 512 --t1-averages 512 --t2-averages 1024 --rabi-points 561 --odmr-points 709 --t1-points 241 --t2-points 401 --relaxation-spacing log --minutes 3600 --stop-file build\magnetyka-log8.stop
```

Raporty i legendy wykorzystują pole w mT, a dodatnie pola logarytmiczną oś.
Prąd, napięcie i odczyty nadzorcy pozostają dostępne w CSV i audycie kampanii.
Przeliczony raport z pierwszej kampanii jest w
`dist/raport_pomiarowy/magnetyka_20261222_mT/`. Raporty cząstkowe i końcowy
nowej kampanii trafiają do `dist/raport_pomiarowy/magnetyka_20261222_log8_hires/`.
