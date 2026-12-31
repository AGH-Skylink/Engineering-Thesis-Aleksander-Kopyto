# Schodki w widmach CW ODMR, 29.12.2026

Schodki na zboczu linii to artefakt oscyloskopu, a nie struktura widma. Oscyloskop pracuje przy 50 mV/dz, a sygnał fotodiody ma 27,4 mV. Jeden poziom zapisu odpowiada 0,46 p.p. kontrastu. Po uśrednieniu 256 przebiegów szum jest za mały, żeby rozmyć sygnał między poziomami, więc średnie RF OFF i RF ON przyklejają się do poziomów. Spłaszczony wierzchołek jest za to prawdziwy. Najlepiej opisuje go dublet D ± E, czyli model, którego używa już program.

## Skąd schodki

- Wszystkie widma CW mierzono przy 50 mV/dz i offsecie 0. Kampania pola ma te wartości na sztywno w `src/nv_lab/field_campaign.py` (linie 247, 252 i 334, także dla pomiarów impulsowych).
- Dane WORD mają krok 7,85 µV, ale zajęty jest tylko co szesnasty poziom. Rzeczywisty krok wynosi 125,6 µV, czyli 12 bitów na zakres przetwornika. Sygnał 27,4 mV zajmuje około 218 poziomów, a kontrast 6% to tylko 13 poziomów.
- Po AVER 256 szum wewnątrz rekordu wynosi σ = 0,21 poziomu. Rekord ma 2–3 różne wartości ([rys. d](schodki_diagnoza.png)), a średnia z 1000 próbek prawie nie wychodzi poza najbliższy poziom ([rys. c](schodki_diagnoza.png)).
- W najnowszym widmie (kampania 29.12, 0 A) gęsta siatka 0,05 MHz zaczyna się przy 2863,9 MHz. Kontrast rośnie tam o 0,04 p.p. na punkt, czyli około 11 punktów przypada na jeden poziom. RF ON stoi na tym samym poziomie przez kilka kolejnych częstotliwości (np. 212 ×5, 211 ×6, 209 ×7), a potem przeskakuje o cały poziom. Na rzadkiej siatce schodki giną w szumie.

![Diagnoza](schodki_diagnoza.png)

## Uśrednianie

| Pomiar | AVER | Szum w rekordzie (poziomy) | Szum kontrastu poza linią (p.p.) |
|---|---:|---:|---:|
| test 29.12 (`dist/HW_CW_ODMRtest.json`) | 32 | 0,56 | 0,118 |
| kampania 22.12, 0 A | 256 | 0,21 | 0,220 |
| kampania 29.12, 0 A (w toku) | 256 | 0,21 | 0,265 |

- Więcej uśrednień daje większy szum. Przy AVER 32 szum sam rozmywa sygnał między poziomami. Przy AVER 256 rozmycia nie ma, więc zostaje szum kwantyzacji około q/√6 = 0,19 p.p. Bez kwantyzacji AVER 256 dałoby około 0,04 p.p. (1/√N od AVER 32).
- Symulacja tego samego widma ([rys. c](usrednianie.png)): przy 50 mV/dz zbocza mają schodki. Przy 5 mV/dz krok wynosi 0,045 p.p., a przy 2 mV/dz 0,018 p.p., i schodki znikają.
- Łączenie sąsiednich punktów (kampania 22.12, krok 0,15 MHz) obniża szum z 0,220 do 0,057 p.p. przy 8 punktach, a FWHM rośnie z 7,53 do 7,57 MHz. Zmniejsza to szum, ale nie usuwa przyczyny.
- Po odjęciu kwantyzacji z reszt najlepszego modelu zostaje około 0,15 p.p. To najpewniej dryf lasera między odczytami RF OFF i RF ON. Przy AVER 256 każdy z nich trwa ponad 5 s.

![Uśrednianie](usrednianie.png)

## Dopasowania

Porównano dziewięć modeli z liniowym tłem: RMSE, AICc, BIC, statystyka Durbina–Watsona (DW ≈ 2 oznacza reszty bez struktury) i 5-krotna walidacja krzyżowa na przeplatanych punktach. Pełne wyniki są w [porownanie_modeli.csv](porownanie_modeli.csv).

| Model | Parametry | RMSE 22.12 (p.p.) | ΔBIC 22.12 | ΔBIC test 29.12 | DW 22.12 | E (MHz) | FWHM (MHz) |
|---|---:|---:|---:|---:|---:|---:|---:|
| Dublet Lorentza D ± E | 6 | 0,240 | 0 | 0 | 2,16 | 2,33 | 7,67 |
| Dublet + ¹⁴N (model programu) | 6 | 0,240 | 0,6 | 1,4 | 2,15 | 1,60 | 7,53 |
| Dublet Voigta + ¹⁴N | 7 | 0,240 | 6,6 | 6,0 | 2,15 | 1,60 | 7,53 |
| Dublet asymetryczny | 8 | 0,239 | 7,5 | 8,9 | 2,18 | 2,32 | 7,63 |
| Super-Lorentz (p = 2,82) | 6 | 0,243 | 9,0 | 8,3 | 2,11 | — | 11,48 |
| Voigt | 6 | 0,253 | 42 | 40 | 1,94 | — | 11,38 |
| Tryplet ¹⁴N, E = 0 | 5 | 0,263 | 68 | 48 | 1,80 | — | 9,23 |
| Gauss | 5 | 0,275 | 103 | 45 | 1,65 | — | 11,58 |
| Lorentz | 5 | 0,290 | 145 | 75 | 1,48 | — | 11,08 |

- Pojedyncze linie (Lorentz, Gauss, Voigt) zostawiają w resztach kształt W wokół 2870 MHz. Nie odtwarzają płaskiego wierzchołka.
- Sama struktura ¹⁴N bez E (tryplet) też nie wystarcza (ΔBIC 68). Rozszczepienie E jest potrzebne.
- Dublet D ± E i dublet z ¹⁴N są statystycznie nierozróżnialne. Różnią się tylko tym, co nazywają E: bez ¹⁴N model wpisuje rozszczepienie nadsubtelne w E = 2,33 MHz, a z ¹⁴N daje E = 1,60 MHz. Stała A∥ = −2,16 MHz jest znana, więc fizycznie poprawny jest model programu. W pracy warto zaznaczyć, że wartość E zależy od założonego modelu, bo przy FWHM 7,5 MHz struktura ¹⁴N nie jest rozdzielona.
- Dodatkowe parametry nic nie dają. Dublet Voigta ma składową Gaussa równą zeru, więc linie są lorentzowskie. Dublet asymetryczny ma nieco różne składowe (amplituda 4,5 i 3,6 p.p., FWHM 8,3 i 7,0 MHz), ale amplituda i szerokość są silnie skorelowane, a BIC tego nie uzasadnia (ΔBIC 7,5).
- Super-Lorentz dobrze oddaje kształt, ale jego parametry nie mają znaczenia fizycznego. Nadaje się na kontrolę, a nie do kalibracji.
- Reszty modelu programu mają DW = 2,15, a ich średnia krocząca jest płaska ([rys. c](dopasowania_22_12.png)). W widmie nie zostaje żadna niewyjaśniona struktura, tylko szum.
- Niepewności modelu programu z bootstrapu reszt (200 losowań) zgadzają się z macierzą kowariancji: D ± 0,037 MHz, E ± 0,062 MHz, FWHM ± 0,19 MHz.

![Dopasowania 22.12](dopasowania_22_12.png)

[Dopasowania dla testu z 29.12 (AVER 32)](dopasowania_test_29_12.png)

Wcześniejsza analiza z obrazka wykresu (D = 2870,01 MHz, 2E = 4,67 MHz, FWHM 7,11 MHz, RMSE 0,27 p.p.) zgadza się z dubletem D ± E bez ¹⁴N z tej tabeli. Proponowane tam testy (gęstszy krok, seria mocy, przemiatanie w obie strony, dłuższe ustalanie) nie wykryłyby tej przyczyny. Gęstszy krok uwidacznia schodki jeszcze bardziej.

## Co zmienić

1. **CW:** skala 5 mV/dz i offset równy poziomowi RF OFF (około 27,5 mV). Jeden poziom wynosi wtedy 0,045 p.p., a ekran obejmuje ±20 mV wokół offsetu. Przy 2 mV/dz poziom spada do 0,018 p.p., ale margines na dryf lasera jest mniejszy.
2. **Pomiary impulsowe:** jeśli rekord zawiera odcinki bez lasera, offset trzeba dobrać tak, żeby cały przebieg mieścił się na ekranie, np. 5 mV/dz i offset około połowy sygnału. Sprawdź flagę przesterowania w zapisie.
3. Dopóki skala jest 50 mV/dz, AVER 32–64 daje mniejszy szum niż AVER 256.
4. W programie: kampania pola wpisuje skalę na sztywno. Potrzebna jest opcja skali i offsetu w CLI i oknie kampanii, ewentualnie automatyczny offset z pierwszego punktu i ostrzeżenie, gdy kontrast obejmuje mniej niż około 20 poziomów.
5. Opcjonalnie, na dryf lasera: kolejność odczytów OFF–ON–ON–OFF albo naprzemienna w kolejnych punktach.

Bieżąca kampania `campaign-field-20261229-positive` ma w repozytorium stan RUNNING (widmo 0 A: 165 z 487 punktów) i działa przy 50 mV/dz. Jej widma CW będą miały te same schodki.

## Pliki i polecenie

- [schodki_diagnoza.png](schodki_diagnoza.png), [usrednianie.png](usrednianie.png), [dopasowania_22_12.png](dopasowania_22_12.png), [dopasowania_test_29_12.png](dopasowania_test_29_12.png) (także w PDF).
- [porownanie_modeli.csv](porownanie_modeli.csv), [podsumowanie.json](podsumowanie.json).

```powershell
$env:PYTHONPATH = "src"
.\.venv\Scripts\python.exe scripts/Analyze-CWQuantization.py
```
