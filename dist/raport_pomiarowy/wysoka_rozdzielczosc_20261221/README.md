# Rabi i Pulsed ODMR — pomiary 8×, 21.12.2026

Wszystkie nowe pomiary wykonano przy mocy **−10 dBm** i uśrednianiu oscyloskopu **2048× na fazę**. Kampania trwała od 02:54 do 08:37. Ukończono 1608 punktów i 3216 przebiegów CH2 z prawidłowym AVER i triggerem.

| Wynik | Wartość | Przedział 95% (bootstrap blokowy) |
|---|---:|---:|
| Rabi — dominująca częstość | 2,0817 MHz | 2,0447–2,1151 MHz |
| Rabi — słabsza częstość | 2,8233 MHz | 2,7260–2,9350 MHz |
| Rabi — maksimum pierwszego cyklu | 158,17 ns | 157,08–159,49 ns |
| Pulsed ODMR — środek widma | 2870,5758 MHz | 2870,5444–2870,6115 MHz |
| Pulsed ODMR — FWHM | 9,681 MHz | 9,586–9,788 MHz |
| Pulsed ODMR — amplituda trypletu Voigta | 6,558 p.p. | 6,496–6,621 p.p. |

Model dwóch oscylacji daje R² = 0,98790, wobec 0,96503 dla jednej tłumionej oscylacji. Błąd walidacji blokowej spada z 0,191 do 0,116 p.p. Słabsza składowa występuje również w poprzednim niezależnym skanie. Jej czas zaniku jest nierozpoznany w zakresie długości impulsu 15–900 ns.

Dodatkowo przebadano model trzech składowych z komponentem około 4,6 MHz. Jego wyniki i weryfikacja z wcześniejszą serią znajdują się na ostatniej stronie raportu. Dwie główne składowe są roboczym modelem do kalibracji impulsu.

## Raport i dane

- [Raport PDF](raport_Rabi_Pulsed_8x.pdf)
- [Wykres Rabi (PDF)](figures/rabi_8x.pdf)
- [Wykres Pulsed ODMR (PDF)](figures/pulsed_odmr_8x.pdf)
- [Punkty Rabi i wszystkie fity](punkty_rabi.csv)
- [Punkty Pulsed ODMR i wszystkie fity](punkty_pulsed_odmr.csv)
- [Porównanie modeli Rabi](rabi_modele.csv), [parametry składowych](rabi_skladowe.csv), [modele linii ODMR](pulsed_modele.csv)
- [Eksploracyjny model trzech składowych](rabi_trzy_skladowe.csv) i [punkty z porównaniem dwóch i trzech](rabi_trzy_punkty.csv)
- [Przedziały bootstrapowe](niepewnosci_bootstrap.csv) i [audyt przebiegów](audyt.csv)
- [Pełna analiza](analysis.json), [manifest kampanii](../../campaign-20261221-high-precision/campaign.json), [stan końcowy aparatury](../../campaign-20261221-high-precision/stanowisko_koncowe.json)

Raport jest odtwarzalny za pomocą `scripts/Create-HighPrecisionReport.py`. Literatura wykorzystana w interpretacji znajduje się w katalogu `literatura`, w szczególności L17, L20 i L21.
