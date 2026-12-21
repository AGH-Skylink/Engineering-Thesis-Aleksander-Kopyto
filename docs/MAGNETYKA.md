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
   rzeczywiste prądy, napięcia i stany trzech kanałów. Domyślne mapowanie
   X/Y/Z to CH1/CH2/CH3, można przypisać dowolne trzy różne kanały 1–4.
4. Wprowadź prąd zadany i limit napięcia dobrane do danej cewki.
   **Ustaw prądy** przesyła nastawy. **Włącz/Wyłącz** steruje wybranym kanałem.
   **Wyłącz 3 cewki** wyłącza trzy zmapowane kanały niezależnie od pozostałego kanału.
   W odczycie widoczne są faktyczne wartości `MEAS:CURR?` i `MEAS:VOLT?`.
5. Zasilacz pracuje jako źródło napięciowo-prądowe z dodatnim prądem
   zadanym w zakresie 0–10 A i napięciem do 32 V. Otrzymanie zadanego prądu
   zależy od limitu napięcia, obciążenia i limitów mocy przyrządu.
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
Program wylicza `B_cewek = K · I_odczytane`, obok pola z widma. Ustawienia są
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
HMP4040 nie pojawił się w wykrytych zasobach VISA.
