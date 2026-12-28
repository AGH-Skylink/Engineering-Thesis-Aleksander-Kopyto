# Model dubletów spinu 1 dla widm w funkcji pola

Widmo CW przy 0 A dopasowano dubletem D ± √(E² + (A·m_I)²) ze strukturą 14N: D = 2869.968 ± 0.038 MHz, E = 1.604 ± 0.067 MHz, FWHM = 7.53 ± 0.18 MHz.
Rozszczepienie zeropolowe wynika z naprężeń sieci i lokalnych pól elektrycznych (Mrózek, praca doktorska, rozdz. 2.1, rys. 2.3b). Satelity 13C leżą około ±60 MHz od D (rys. 2.6a), poza zakresem tych widm.

| Tryb | B cewki (mT) | Lorentz: linie, R² | Dublety: K, R² | ΔBIC | B∥ (mT) |
|---|---:|---|---|---:|---|
| CW ODMR | 0.000 | 1, 0.9760 | 1, 0.9835 | 145 | 0.00000 |
| CW ODMR | 0.055 | 1, 0.9755 | 1, 0.9852 | 196 | 0.04016 |
| CW ODMR | 0.090 | 1, 0.9729 | 1, 0.9850 | 231 | 0.06399 |
| CW ODMR | 0.146 | 1, 0.9674 | 1, 0.9838 | 274 | 0.08917 |
| CW ODMR | 0.237 | 1, 0.9498 | 1, 0.9776 | 341 | 0.13150 |
| CW ODMR | 0.385 | 1, 0.9270 | 2, 0.9650 | 403 | 0.02753, 0.30833 |
| Pulsed ODMR | 0.055 | 1, 0.9670 | 1, 0.9853 | 567 | 0.00000 |
| Pulsed ODMR | 0.090 | 1, 0.9656 | 1, 0.9853 | 597 | 0.03847 |
| Pulsed ODMR | 0.146 | 1, 0.9526 | 1, 0.9854 | 827 | 0.07810 |
| Pulsed ODMR | 0.237 | 2, 0.9753 | 2, 0.9797 | 138 | 0.06837, 0.19461 |
| Pulsed ODMR | 0.385 | 1, 0.9125 | 2, 0.9665 | 662 | 0.02040, 0.30212 |

ΔBIC > 10 oznacza bardzo silne wsparcie modelu dubletów względem dopasowania sumą funkcji Lorentza.
Gdy γB∥ < E, rozszczepienie rośnie w przybliżeniu jak E + (γB∥)²/(2E), więc najmniejsze pola słabo wyznaczają B∥.

Wspólny model CW ODMR o najniższym BIC: E dopasowane + 14N, wspólna FWHM, kierunek 110, |B|/I = 0.5355 ± 0.0056 mT/A, E = 1.695 MHz. Pełne porównanie: [model_wspolny.csv](model_wspolny.csv).
Wspólny model Pulsed ODMR o najniższym BIC: E dopasowane + 14N, wspólna FWHM, kierunek 110, |B|/I = 0.5241 ± 0.0030 mT/A, E = 1.330 MHz. Pełne porównanie: [model_wspolny.csv](model_wspolny.csv).

Pliki: [porownanie_modeli.pdf](porownanie_modeli.pdf), [dopasowania_dubletow.csv](dopasowania_dubletow.csv).
Polecenie: `python scripts/Compare-ODMRLineModels.py --campaign dist/campaign-field-20261222-log8-hires`
