# Kampania pomiarowa w funkcji pola magnetycznego

Stan kampanii **COMPLETED**. Ukończono 23/23 zaplanowanych kombinacji, 28 poprawnych skanów (łącznie z powtórzeniami) i 3992 punktów.

HMP4040 CH4, cewka 100 zwojów, RF −10 dBm. Maksymalna nastawa 2,98 A. Maksymalny zarejestrowany prąd 2.9800 A, liczba odczytów nadzorcy 41019. Stan końcowy OFF, prąd 0.0000 A.

## Kalibracja

- Efektywna projekcja z rozszczepienia grup zewnętrznych 0.44539 ± 0.00230 mT/A (R² = 0.999947).
- Moduł pola z modelu spin-1 0.55273 mT/A ± 0.00357 mT/A (niepewność lokalnego fitu).
- Przy 2.98 A model daje 1.6471 mT w próbce. Geometria środka cewki daje 3.8821 mT.
- Walidacja z pomijaniem całych widm daje zakres 0.55133–0.56431 mT/A. Model zakłada cztery orientacje NV i liniową zależność pola od prądu.
- Niezależne dopasowanie widm impulsowych daje 0.53501 mT/A (-3.2% względem CW). Rozbieżność wskazuje na wrażliwość wspólnego modelu na kontrasty i szerokości linii.

## Wyniki według prądu

| I (A) | B z modelu (mT) | B∥ grupy (mT) | Kontrast CW (%) | Kontrast Pulsed (%) | Rabi (MHz) | Pierwsze maks. (ns) | T1 (ms) | T2 (µs) |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 0 | 0.0000 | — | 6.639 | 6.221 | 1.612 | 201.515 | 5.481 | 68.334 |
| 0.5 | 0.2764 | — | 5.266 | — | — | — | — | — |
| 1 | 0.5527 | — | 3.499 | 2.339 | 2.245 | 204.912 | 8.500 | 23.416 |
| 1.5 | 0.8291 | 0.6758 | 2.883 | — | — | — | — | — |
| 2 | 1.1054 | 0.8938 | 2.860 | 2.301 | 1.601 | 259.330 | 6.688 | 13.406 |
| 2.5 | 1.3818 | 1.1192 | 2.635 | — | — | — | — | — |
| 2.98 | 1.6471 | 1.3341 | 2.706 | 2.313 | 1.613 | 229.796 | 3.560 | 8.351 |

Kontrasty odpowiadają amplitudzie dominującej dopasowanej linii. Rabi porównuje parę odczytów z impulsem MW i bez niego. Pierwsze maksimum dopasowanej krzywej wyznacza robocze π, zaokrąglone do 5 ns przy konfigurowaniu kolejnych sekwencji.

Wartości T1 i T2 obejmują rozpoznane dopasowania (R² ≥ 0,5, ΔBIC > 6, pierwszy punkt ≤ 0,3τ i zakres ≥ 2τ). Puste komórki oznaczają brak przewidzianego skanu albo brak rozpoznanego parametru. Przy rozdzieleniu widma kalibracja impulsów korzysta z wybranej gałęzi rezonansowej. Zależności od pola obejmują więc również zmianę wzbudzanej grupy NV.

Dla małych pól wzrost T1 może być związany z osłabieniem relaksacji krzyżowej pomiędzy orientacjami NV, opisanej przez Mrózka i in. [L04] oraz Jarmolę i in. [L06]. Porównanie czasów T2 wymaga uwzględnienia też orientacji, struktury nadsubtelnej i składu próbki.

## Pliki

- [Raport PDF](raport_cewki_i_pola.pdf) i [wszystkie dopasowania z resztami](fity_pola.pdf).
- [Parametry fitów](parametry_fitow.csv), [punkty pomiarowe](punkty_pola.csv), [audyt danych](wyniki_i_audyt.csv).
- [Kalibracja ODMR](kalibracja_odmr.csv), [model spin-1](model_spin1_pole.csv), [walidacja modelu](model_spin1_walidacja.csv), [dane kalibracji JSON](kalibracja.json).
- [Statusy wszystkich prób](status_skanow.csv) i [porównanie okien odczytu](okna_odczytu_finalne.csv).
- Surowe CSV, JSON i dzienniki JSONL znajdują się w kampanii `dist\campaign-field-20261222`.
- [Publikacje i instrukcje sprzętu](../../../literatura/README.md), [schemat pracy inżynierskiej](../../../docs/SCHEMAT_PRACY_INZYNIERSKIEJ_20261222.pdf).

## Ko?cowa kontrola fizycznego stanowiska

Odczyt 22.12.2026 17:27 potwierdzi? wszystkie wyj?cia HMP4040 OFF, CH4 0,000 A przy nastawach 5 V i 2,98 A, SG386 RF OFF przy ?10 dBm oraz brak streamingu Pulse Streamera. Oscyloskop odpowiedzia? poprawnie, kolejka b??d?w SCPI zwr?ci?a zero. [Zapis odczytu JSON](../../campaign-field-20261222/stanowisko_koncowe.json).
