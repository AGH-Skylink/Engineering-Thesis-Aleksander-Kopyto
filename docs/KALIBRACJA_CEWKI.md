# Cewka kwadratowa i kalibracja pola

## Obowiązujące limity od 29.12.2026

Na wyłączonym kanale CH4 ustawiono i sprawdzono **0,300 A**. NVLab ogranicza nastawy do tej wartości. Przy odczycie powyżej 0,300 A lub rezystancji U/I co najmniej **0,900 Ω** program wyłącza cewkę. Kontrola rezystancji wymaga odczytów programu i przepływu prądu. Przy 0 A nie ma pomiaru oporu. Dane i limity z grudniowych kampanii poniżej opisują historyczne warunki pomiarów.

[Odczyt CH4](../dist/CH4_limit_0300A_20261229.json) · [Plan po zmianie limitów](SKAN_ODWROCONEJ_CEWKI.md)

## Stanowisko 21.12.2026

Podłączono cewkę do **CH4 HMP4040** (HAMEG, numer 015386823, firmware SW2.21). Interfejs HO720 o numerze USB `014862160` odpowiada przez zainstalowany sterownik FTDI D2XX pod adresem `FTDI::014862160::INSTR`. Komunikacja SCPI działa przy 115200 baud, 8N1. `INST?` zwraca `OUTP4`, dlatego sterownik rozpoznaje zarówno `OUT4`, jak i `OUTP4`.

| Parametr | Wartość |
|---|---:|
| Liczba zwojów N | 100 |
| Wewnętrzny bok | 80 mm |
| Zewnętrzny bok | 90 mm |
| Grubość osiowa uzwojenia (przyjęta) | 20 mm |
| Maksymalny prąd | 3 A |
| Maksymalna nastawa robocza | 2,98 A |
| Zmierzona rezystancja | 0,841 Ω |
| Średnia długość przewodu | ok. 34 m |
| Szacowany przekrój miedziany | ok. 0,70 mm² |
| Szacowana średnica miedziana | ok. 0,94 mm |
| Moc Joule'a przy 3 A | ok. 7,57 W |

Rezystancję obliczono ze stabilnych odczytów `MEAS:VOLT?` i `MEAS:CURR?` przy 0,1, 0,25 i 0,5 A. Zapisano medianę 0,84067 Ω i odchylenie standardowe 0,00302 Ω. Pierwsze odczyty po włączeniu mają opóźnienie około sekundy. Szacunek przekroju zakłada przewód miedziany i rezystywność w temperaturze 20°C. Rezystancja przewodów przyłączeniowych oraz temperatura wpływają na ten wynik.

W kampanii 22.12.2026 przy nastawie 0,5 A mediana pierwszych 20 stabilnych odczytów U/I wyniosła **0,80884 Ω** (odchylenie 0,00192 Ω). Tę niższą wartość przyjęto jako punkt odniesienia nadzorcy, z progiem chłodzenia 0,84928 Ω i przerwaniem zasilania przy 0,87355 Ω. Odczyty wraz z czasem i wartościami prądu są w `dist/hmp4040_coil_cold_20261222.json`. Oszacowanie wymiarów przewodu nadal opiera się na wcześniejszej charakterystyce elektrycznej.

## Pole obliczeniowe

Dla pojedynczego kwadratowego zwoju o boku (a), prądzie (I) i pozycji (z) wzdłuż osi, z prawa Biota–Savarta otrzymujemy

\[
B_z(a,z)=\frac{\mu_0 I a^2}{2\pi\left(z^2+a^2/4\right)\sqrt{z^2+a^2/2}}.
\]

W środku cienkiego zwoju (B_z(a,0)=2\sqrt{2}\mu_0 I/(\pi a)). Dla 100 zwojów o boku 85 mm otrzymalibyśmy około 1,331 mT/A. Przyjmując równomierne rozłożenie przewodu między bokami 80–90 mm i od −10 do +10 mm wzdłuż osi, numeryczna całka daje **1,30272 mT/A** w geometrycznym środku cewki.

| Prąd (A) | Pole modelowe (mT) | Pole modelowe (G) | Moc (W) |
|---:|---:|---:|---:|
| 0,0 | 0,000 | 0,00 | 0,00 |
| 0,5 | 0,651 | 6,51 | 0,21 |
| 1,0 | 1,303 | 13,03 | 0,84 |
| 1,5 | 1,954 | 19,54 | 1,89 |
| 2,0 | 2,605 | 26,05 | 3,36 |
| 2,5 | 3,257 | 32,57 | 5,25 |
| 2,98 | 3,882 | 38,82 | 7,47 |

Położenie próbki, rzeczywiste rozmieszczenie zwojów i kierunek pola względem osi krystalograficznych NV określą wynik eksperymentalny. Z rozszczepienia pary rezonansów otrzymuje się projekcję (B_{\parallel,i}=(f_{+,i}-f_{-,i})/(2\gamma_e)), gdzie \(\gamma_e\approx28{,}025\ \mathrm{MHz/mT}\). Przy rozdzielonych czterech projekcjach moduł pola można obliczyć z \(|B|=\sqrt{(3/4)\sum_i B_{\parallel,i}^2}\). Zależność projekcji od zmierzonego prądu wyznacza współczynnik kalibracji rzutowany na daną oś NV.

Dodatkowo z niezmiennika śladu kwadratu hamiltonianu spinu 1 otrzymuje się \(B^2=[(f_-^2+f_+^2-f_- f_+-D^2)/3-E^2]/\gamma_e^2\). W raporcie oszacowanie to wykorzystuje D z widma przy 0 A i zakłada E ≈ 0. Jest wrażliwe na zmianę D z temperaturą oraz przypisanie środków linii, dlatego należy traktować je jako sprawdzenie modelu pola. Podstawowe oszacowanie projekcji z rozszczepienia jest mniej wrażliwe na wspólne przesunięcie D. Wyprowadzenie zgodne z modelem spin-1 [L01], zastosowanie do pary rezonansów opisują Chen i in. [L24, s. 9].

## Kalibracja doświadczalna z 22.12.2026

Siedem widm CW ODMR przy −10 dBm obejmuje prądy od 0 do 2,98 A. Przy 1,5 A i wyższych rozróżniono trzy grupy linii. Zewnętrzna para daje następujące wartości efektywnej projekcji.

| Prąd (A) | f− (MHz) | f+ (MHz) | B∥ grupy (mT) |
|---:|---:|---:|---:|
| 1,50 | 2851,339 | 2889,220 | 0,6758 |
| 2,00 | 2845,161 | 2895,258 | 0,8938 |
| 2,50 | 2839,036 | 2901,765 | 1,1192 |
| 2,98 | 2832,866 | 2907,644 | 1,3341 |

Dopasowanie liniowe względem rzeczywistego prądu daje współczynnik **0,44539 ± 0,00230 mT/A** (R² = 0,999947, wyraz wolny 0,00584 mT). Przy 2 A i 2,98 A kontrola Pulsed ODMR daje odpowiednio 0,9099 i 1,3609 mT, różnice względem CW wynoszą 0,0161 i 0,0268 mT. Zewnętrzne grupy mogą zawierać nakładające się przejścia dwóch orientacji NV.

Wspólne dopasowanie wszystkich siedmiu oryginalnych widm przez diagonalizację hamiltonianu spin-1, z czterema osiami NV, stałym D, E = 0 i niezależnym FWHM każdego widma, daje **B/I = 0,55273 ± 0,00357 mT/A** (lokalna niepewność fitu). W pomijaniu kolejnych całych widm wynik mieści się w zakresie 0,55133–0,56431 mT/A. Wariant zmiennego D daje 0,55257 mT/A, a przy ustalonym E = 1,5 MHz otrzymano 0,55146 mT/A. Najlepszy model E = 0 z kierunkiem swobodnym ma R² poszczególnych widm 0,876–0,967 oraz BIC niższe o 121,84 od modelu [110]. Kierunek w jednej z równoważnych baz kryształu ma składowe około [0,720; 0,686; 0,103].

Niezależne dopasowanie wspólnego modelu spin-1 do czterech widm Pulsed ODMR daje 0,53501 ± 0,00374 mT/A przy kierunku swobodnym oraz 0,55571 ± 0,00389 mT/A przy kierunku [110]. Model swobodny uzyskuje R² 0,785–0,968. Jego współczynnik jest o około 3,2% niższy od wyniku CW, co pokazuje wrażliwość kalibracji na amplitudy i szerokości przejść oraz warunki ich wzbudzania. Główna kalibracja korzysta z siedmiu widm CW.

Model daje moduł pola cewki w próbce około **1,647 mT (16,47 G)** przy 2,98 A. W przypadku równomiernego uzwojenia i położenia na osi pole o takim współczynniku odpowiadałoby odległości około 42,4 mm od środka cewki. Faktyczne położenie próbki i kierunek względem układu laboratoryjnego wymagają osobnego pomiaru. Niejednorodność pola, E, gęstość defektów i zależności amplitud od orientacji wnoszą dodatkową niepewność modelu.

Pełne dane są w `dist/raport_pomiarowy/magnetyka_20261222/kalibracja_odmr.csv`, `model_spin1_pole.csv`, `model_spin1_widma.csv`, `model_spin1_walidacja.csv`, `odmr_pulsed_kontrola_pola.csv` i `kalibracja.json`. Dopasowanie modelu znajduje się w `src/nv_lab/core/field_calibration.py`.

## Akwizycja w funkcji prądu

W menu **Skanowanie → Pole magnetyczne · kampania HMP4040** wybiera się zakres prądów, tryby i uśrednianie. W każdym prądzie CW ODMR lokalizuje rezonanse. Rabi dobiera długość impulsu, a Pulsed ODMR, T1 i echo T2 używają skalibrowanej częstotliwości i π. Moc RF wynosi −10 dBm.

CLI (z katalogu projektu):

```powershell
.\.venv312\Scripts\python.exe -m nv_lab.field_campaign --hardware --output-dir dist\campaign-field-01 --currents 0 0.5 1 1.5 2 2.5 2.98 --pulse-currents 0 1 2 2.98 --cw-averages 64 --pulse-averages 256 --t1-averages 128 --stop-file build\field-campaign.stop
```

Wznowienie korzysta z ukończonych widm i kalibracji π oraz tworzy nowe katalogi prób dla brakujących pomiarów. `--repeat-unidentified` umożliwia powtórzenie nieudanych dopasowań z większą liczbą uśrednień. Podaj nową ścieżkę pliku STOP, jeśli poprzedni plik istnieje.

```powershell
.\.venv312\Scripts\python.exe -m nv_lab.field_campaign --hardware --output-dir dist\campaign-field-01 --resume --repeat-unidentified --cw-averages 128 --pulse-averages 1024 --t1-averages 512 --t2-averages 1024 --t1-points 61 --t2-points 101 --relaxation-spacing log --stop-file build\field-campaign-resume.stop
```

W kampanii z 22.12.2026 powtórzenia T1 i T2 korzystają z tych ustawień. Oś logarytmiczna zwiększa zagęszczenie punktów w początkowej fazie zaniku. Okno całkowania CH2 wynosi 0,7–4,5 µs. Wyniki porównania innych okien na tych samych zarejestrowanych przebiegach są w `okna_odczytu_finalne.csv`.

Zasilacz ma osobny proces nadzorczy. Dla każdej grupy punktów ustala prąd, mierzy napięcie i prąd, ogranicza czas zasilania oraz kontroluje wzrost rezystancji. W dniu 22.12.2026 potwierdzono nastawy statyczne CH4 wynoszące 5 V i 2,98 A przy wyłączonym wyjściu, z pozostałymi kanałami wyłączonymi. Podczas skanu napięcie zgodności jest dobierane na podstawie zmierzonej rezystancji cewki, a nastawa prądu nie przekracza 2,98 A. Dane katalogowe HMP4040 [S05, s. 9] określają dokładność nastawy prądu jako ±(0,1% + 5 mA) i odczytu jako ±(0,1% + 2 mA), co przy 2,98 A daje odpowiednio około 8 i 5 mA w warunkach specyfikacji. Prąd 3 A lub wyższy powoduje wyłączenie. Wzrost oporu o 5% uruchamia przerwę chłodzącą przy załączaniu, wzrost o 8% podczas pomiaru przerywa zasilanie. Cewka jest wyłączana po każdym skanie, przy STOP i przy utracie procesu akwizycji. Zapis `coil_snapshot` zawiera odczyty przed i po każdym punkcie oraz stan końcowy. Przerwanie CLI następuje również po utworzeniu pliku wskazanego przez `--stop-file`.

Test rzeczywisty ARB na CH4 wykazał, że po skończonym przebiegu firmware SW2.21 potrafi przywrócić prąd około 1 A mimo wcześniejszego ustawienia statycznego 0 V. Nadzorca wykorzystuje bezpośrednio `OUTP 0`, `OUTP?` i odczyt prądu. Oba testy zakończyły się potwierdzonym OFF. 

## Wyniki zakończonej kampanii

W dniu 22.12.2026 o 13:17 zakończono 23/23 planowanych kombinacji, 28 poprawnych skanów i 3992 punkty. Wszystkie cztery wartości T1 i T2 spełniają przyjęte kryteria rozpoznania parametru. Przy prądach niezerowych wykorzystano dokładniejsze powtórzenia z AVER 512 dla T1 i 1024 dla T2.

| Prąd (A) | Pole z modelu spin-1 (mT) | T1 (ms) | T2 echo (µs) |
|---:|---:|---:|---:|
| 0,00 | 0,000 | 5,48 ± 0,73 | 68,33 ± 9,50 |
| 1,00 | 0,553 | 8,50 ± 1,46 | 23,42 ± 2,89 |
| 2,00 | 1,105 | 6,69 ± 1,41 | 13,41 ± 1,87 |
| 2,98 | 1,647 | 3,56 ± 0,88 | 8,35 ± 1,47 |

Podane niepewności są lokalnymi niepewnościami dopasowania wykładniczego. Częstotliwości wzbudzania przy 0, 1, 2 i 2,98 A wynoszą odpowiednio około 2870,134, 2870,242, 2845,161 i 2832,866 MHz. Przy rozdzielonych rezonansach zmienia się wzbudzana grupa orientacji NV. Zachowano wszystkie cztery przerwane próby wraz z przyczynami zatrzymania i błędami VISA.

Nadzorca zasilacza zarejestrował 41 019 odczytów i maksymalny prąd 2,980 A. Dodatkowy fizyczny odczyt o 17:27 potwierdził CH4 OFF, 0 A, nastawę 5 V i limit 2,98 A oraz OFF RF SG386 i brak streamingu Pulse Streamera. [Odczyt końcowy](../dist/campaign-field-20261222/stanowisko_koncowe.json). Pełny [raport PDF](../dist/raport_pomiarowy/magnetyka_20261222/raport_cewki_i_pola.pdf) i [parametry CSV](../dist/raport_pomiarowy/magnetyka_20261222/parametry_fitow.csv) zawierają wyniki, dopasowania, kontrolę okien oraz porównanie literaturowe.

## Dłuższa kampania i kontrola nagrzewania, 23.12.2026

W kampanii ośmiu pól z AVER CW 256 zachowano pięć pełnych pól, 26 poprawnych skanów i 12 169 punktów. Przy nastawie 1,13 A wzrost rezystancji podczas dłuższej akwizycji osiągnął około 0,868 Ω. Nadzorca wyłączał cewkę i wykonywał próby gotowości po przerwach. Po dłuższym utrzymywaniu się rezystancji ponad progiem 0,84928 Ω przerwano szósty skan na 73/807 punktach o 21:54. Potwierdzono fizycznie OFF i 0 A. Następnie zaplanowano godzinę całkowitego chłodzenia, odczyt U/I przy 0,5 A i wznowienie po potwierdzeniu gotowości.

W implementacji wprowadzono dłuższe przerwy między oknami zasilania zależne od prądu oraz przyrostu rezystancji. Przy wzroście o 2% i 3,5% przerwa wynosi odpowiednio co najmniej 45 s i 120 s. Progi nagrzewania 5% i 8% oraz limit nastawy 2,98 A zachowano. Odczyty przed i po punktach, próby gotowości oraz przerwane skany są dokumentowane w raporcie i CSV `termika_cewki.csv`.

## Dane i źródła

- [Parametry i profil cewki](../dist/kalibracja_cewki.json), [odczyty przy ustalonych prądach](../dist/hmp4040_coil_stability_20261221.json), [identyfikacja i stan OFF](../dist/hmp4040_snapshot_20261221.json).
- Pavić, Ferković i Leniček (2011), *Preparation of the national magnetic field standard in Croatia*, PDF 2, prawo Biota–Savarta dla zwojów kwadratowych. [Artykuł](https://www.imeko.org/publications/tc11-2011/IMEKO-TC11-2011-19.pdf).
- NBS Handbook 100, *Copper Wire Tables*, rezystywność i współczynnik temperaturowy miedzi. [PDF NIST](https://nvlpubs.nist.gov/nistpubs/Legacy/HB/nbshandbook100.pdf).
- [Chipaux i in. (2015)](https://doi.org/10.1140/epjd/e2015-60080-1), rekonstrukcja pola z czterech orientacji NV. Lokalny PDF L12.
- [Instrukcja HMP](../literatura/Rohde_Schwarz_HMP_Series_User_Manual.pdf), rozdziały 7 i 8.6, 8.10. [FTDI D2XX Programmer's Guide](https://ftdichip.com/wp-content/uploads/2025/06/D2XX_Programmers_Guide.pdf).
- [Karta katalogowa HMP](../literatura/Rohde_Schwarz_HMP_Series_Datasheet.pdf), wersja 02.01, s. 9, dokładność i rozdzielczość nastaw i odczytów.
