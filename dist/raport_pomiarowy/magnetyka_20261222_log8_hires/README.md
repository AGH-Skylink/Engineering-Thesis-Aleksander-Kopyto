# Kampania pomiarowa w funkcji pola magnetycznego

Stan kampanii **RUNNING**. Ukończono 26/41 zaplanowanych kombinacji, 26 poprawnych skanów (łącznie z powtórzeniami) i 12169 punktów.

HMP4040 CH4, cewka 100 zwojów, RF −10 dBm. Maksymalna nastawa 2,98 A. Maksymalny zarejestrowany prąd 1.1360 A, liczba odczytów nadzorcy 234919. Stan końcowy oczekuje na końcowe potwierdzenie OFF.

## Model linii ODMR

Widma CW i Pulsed dopasowano dubletami spinu 1, f∓ = D ∓ √(E² + (γB∥ + A∥m_I)²), z nierozdzieloną strukturą ¹⁴N (A∥ = −2,16 MHz). Widmo CW przy 0 A daje D = 2869.968 ± 0.038 MHz, E = 1.604 ± 0.067 MHz i FWHM składowej 7.53 MHz. Pojedynczy Lorentz daje FWHM 11.08 MHz i BIC wyższe o 145.

Rozszczepienie zeropolowe 2E wynika z naprężeń sieci i lokalnych pól elektrycznych (Mrózek, praca doktorska [K02], rozdz. 2.1, rys. 2.3b). Satelity ¹³C leżą około ±60 MHz od D (rys. 2.6a), poza zakresem skanów. Liczbę rozróżnialnych grup orientacji NV w każdym widmie wybiera BIC, a γB∥ ograniczono do 1.3-krotności pola z kalibracji odniesienia powiększonej o 0.06 mT pola resztkowego.

## Kalibracja

- Efektywna projekcja zewnętrznego dubletu 0.43601 ± 0.05787 mT/A (R² = 0.949801). Przy małym polu dublet uśrednia nierozdzielone grupy orientacji.
- Moduł pola ze wspólnego modelu spinu 1 ([110], E dopasowane, ¹⁴N, wspólna FWHM): 0.53546 mT/A ± 0.00561 mT/A (niepewność lokalnego fitu), E = 1.695 ± 0.027 MHz.
- Poprzedni model z E = 0 daje 0.51460 mT/A przy BIC wyższym o 827.
- Przy 2.98 A model daje 1.5957 mT w próbce. Geometria środka cewki daje 3.8821 mT.
- Walidacja z pomijaniem całych widm daje zakres 0.48049–0.53846 mT/A. Model zakłada cztery orientacje NV i liniową zależność pola od prądu.
- Niezależne dopasowanie widm impulsowych daje 0.52408 mT/A (-2.1% względem CW) i E = 1.330 MHz. Różnica E między metodami odzwierciedla inną szerokość i kształt linii.
- Dodatnie wartości pola rozmieszczono logarytmicznie, a widmo przy 0 A stanowi odniesienie kalibracyjne.

## Wyniki według prądu

| I (A) | B z modelu (mT) | B∥ grup CW (mT) | FWHM CW (MHz) | Kontrast CW (%) | Kontrast Pulsed (%) | Rabi (MHz) | Pierwsze maks. (ns) | T1 (ms) | T2 (µs) |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 0 | 0.0000 | — | 7.53 | 5.919 | — | — | — | — | — |
| 0.1 | 0.0535 | 0.040 | 7.10 | 5.731 | 5.168 | 0.918 | 219.653 | 6.532 | 80.553 |
| 0.162 | 0.0868 | 0.064 | 7.05 | 5.555 | 4.931 | 1.528 | 201.317 | 5.731 | 76.339 |
| 0.264 | 0.1414 | 0.089 | 7.14 | 5.242 | 4.585 | 0.957 | 208.813 | 6.101 | 56.869 |
| 0.428 | 0.2292 | 0.131 | 7.94 | 4.634 | 3.814 | 1.109 | 186.676 | 6.815 | 38.707 |
| 0.696 | 0.3727 | 0.028, 0.308 | 6.80 | 3.553 | 2.835 | 1.668 | 189.354 | 5.987 | 28.893 |
| 1.13 | 0.6051 | — | — | — | — | — | — | — | — |
| 1.835 | 0.9826 | — | — | — | — | — | — | — | — |
| 2.98 | 1.5957 | — | — | — | — | — | — | — | — |

B∥ grup to projekcje rozróżnionych dubletów. Kontrasty odpowiadają maksimum dopasowanego profilu, a FWHM szerokości składowej dubletu. Rabi porównuje parę odczytów z impulsem MW i bez niego. Pierwsze maksimum dopasowanej krzywej wyznacza robocze π, zaokrąglone do 5 ns przy konfigurowaniu kolejnych sekwencji.

Wartości T1 i T2 obejmują rozpoznane dopasowania (R² ≥ 0,5, ΔBIC > 6, pierwszy punkt ≤ 0,3τ i zakres ≥ 2τ). Puste komórki oznaczają brak przewidzianego skanu albo brak rozpoznanego parametru. Przy rozdzieleniu widma kalibracja impulsów korzysta z wybranej gałęzi rezonansowej. Zależności od pola obejmują więc również zmianę wzbudzanej grupy NV.

Dla małych pól wzrost T1 może być związany z osłabieniem relaksacji krzyżowej pomiędzy orientacjami NV, opisanej przez Mrózka i in. [L04] oraz Jarmolę i in. [L06]. Porównanie czasów T2 wymaga uwzględnienia też orientacji, struktury nadsubtelnej i składu próbki.

## Pliki

- [Raport PDF](raport_cewki_i_pola.pdf) i [wszystkie dopasowania z resztami](fity_pola.pdf).
- [Parametry fitów](parametry_fitow.csv), [punkty pomiarowe](punkty_pola.csv), [audyt danych](wyniki_i_audyt.csv).
- [Kalibracja ODMR](kalibracja_odmr.csv), [model spin-1](model_spin1_pole.csv), [walidacja modelu](model_spin1_walidacja.csv), [dane kalibracji JSON](kalibracja.json).
- [Statusy wszystkich prób](status_skanow.csv).
- Surowe CSV, JSON i dzienniki JSONL znajdują się w kampanii `dist\campaign-field-20261222-log8-hires`.
- [Publikacje i instrukcje sprzętu](../../../literatura/README.md), [schemat pracy inżynierskiej](../../../docs/SCHEMAT_PRACY_INZYNIERSKIEJ_20261223.pdf).
- [Porównanie modeli linii, rysunki do pracy](model_dubletow/README.md).
- [Porównanie okien odczytu](okna_odczytu_finalne.csv).
- [Termika cewki i przerwy chłodzenia](termika_cewki.csv).
