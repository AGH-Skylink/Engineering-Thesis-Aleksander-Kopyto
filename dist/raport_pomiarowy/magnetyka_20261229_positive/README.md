# Kampania pomiarowa w funkcji pola magnetycznego

Stan kampanii **ERROR**. Ukończono 1/31 zaplanowanych kombinacji, 1 poprawnych skanów (łącznie z powtórzeniami) i 487 punktów.

HMP4040 CH4, cewka 100 zwojów, RF −10 dBm. Maksymalna nastawa 0.3 A. Maksymalny zarejestrowany prąd 0.0392 A, liczba odczytów nadzorcy 985. Stan końcowy OFF, prąd 0.0000 A.

## Model linii ODMR

Widma CW i Pulsed dopasowano dubletami spinu 1, f∓ = D ∓ √(E² + (γB∥ + A∥m_I)²), z nierozdzieloną strukturą ¹⁴N (A∥ = −2,16 MHz). Widmo CW przy 0 A daje D = 2870.002 ± 0.022 MHz, E = 1.590 ± 0.033 MHz i FWHM składowej 7.04 MHz. Pojedynczy Lorentz daje FWHM 11.60 MHz i BIC wyższe o 316.

Rozszczepienie zeropolowe 2E wynika z naprężeń sieci i lokalnych pól elektrycznych (Mrózek, praca doktorska [K02], rozdz. 2.1, rys. 2.3b). Satelity ¹³C leżą około ±60 MHz od D (rys. 2.6a), poza zakresem skanów. Liczbę rozróżnialnych grup orientacji NV w każdym widmie wybiera BIC, a γB∥ ograniczono do 1.3-krotności pola z kalibracji odniesienia powiększonej o 0.06 mT pola resztkowego.

## Kalibracja

- Oś pola wykorzystuje współczynnik kalibracji odniesienia 0.55273 mT/A.

## Wyniki według prądu

| I (A) | B z modelu (mT) | B∥ grup CW (mT) | FWHM CW (MHz) | Kontrast CW (%) | Kontrast Pulsed (%) | Rabi (MHz) | Pierwsze maks. (ns) | T1 (ms) | T2 (µs) |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 0 | 0.0000 | — | 7.04 | 5.875 | — | — | — | — | — |
| 0.1 | 0.0553 | — | — | — | — | — | — | — | — |
| 0.127 | 0.0702 | — | — | — | — | — | — | — | — |
| 0.162 | 0.0895 | — | — | — | — | — | — | — | — |
| 0.207 | 0.1144 | — | — | — | — | — | — | — | — |
| 0.264 | 0.1459 | — | — | — | — | — | — | — | — |
| 0.29 | 0.1603 | — | — | — | — | — | — | — | — |

B∥ grup to projekcje rozróżnionych dubletów. Kontrasty odpowiadają maksimum dopasowanego profilu, a FWHM szerokości składowej dubletu. Rabi porównuje parę odczytów z impulsem MW i bez niego. Pierwsze maksimum dopasowanej krzywej wyznacza robocze π, zaokrąglone do 5 ns przy konfigurowaniu kolejnych sekwencji.

Wartości T1 i T2 obejmują rozpoznane dopasowania (R² ≥ 0,5, ΔBIC > 6, pierwszy punkt ≤ 0,3τ i zakres ≥ 2τ). Puste komórki oznaczają brak przewidzianego skanu albo brak rozpoznanego parametru. Przy rozdzieleniu widma kalibracja impulsów korzysta z wybranej gałęzi rezonansowej. Zależności od pola obejmują więc również zmianę wzbudzanej grupy NV.

Dla małych pól wzrost T1 może być związany z osłabieniem relaksacji krzyżowej pomiędzy orientacjami NV, opisanej przez Mrózka i in. [L04] oraz Jarmolę i in. [L06]. Porównanie czasów T2 wymaga uwzględnienia też orientacji, struktury nadsubtelnej i składu próbki.

## Pliki

- [Raport PDF](raport_cewki_i_pola.pdf) i [wszystkie dopasowania z resztami](fity_pola.pdf).
- [Parametry fitów](parametry_fitow.csv), [punkty pomiarowe](punkty_pola.csv), [audyt danych](wyniki_i_audyt.csv).
- [Kalibracja ODMR](kalibracja_odmr.csv), [model spin-1](model_spin1_pole.csv), [walidacja modelu](model_spin1_walidacja.csv), [dane kalibracji JSON](kalibracja.json).
- [Statusy wszystkich prób](status_skanow.csv).
- Surowe CSV, JSON i dzienniki JSONL znajdują się w kampanii `dist\campaign-field-20261229-positive`.
- [Publikacje i instrukcje sprzętu](../../../literatura/README.md), [schemat pracy inżynierskiej](../../../docs/SCHEMAT_PRACY_INZYNIERSKIEJ_20261223.pdf).
