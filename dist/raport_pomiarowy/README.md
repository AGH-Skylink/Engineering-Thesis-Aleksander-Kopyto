# Raport pomiarowy NV Lab

## Nowe pomiary 21.12.2026 — Rabi i Pulsed ODMR, −10 dBm

Zakończono dwa dodatkowe skany sprzętowe z 640 punktami Rabiego i 968 punktami Pulsed ODMR, oba z 2048 uśrednieniami na fazę. Audyt potwierdził 1608 punktów i 3216 poprawnych przebiegów CH2.

- [Raport wysokiej rozdzielczości](wysoka_rozdzielczosc_20261221/raport_Rabi_Pulsed_8x.pdf) — porównanie sześciu modeli Rabiego, modeli widma, reszt oraz przedziałów bootstrapowych.
- [Wykres Rabiego](wysoka_rozdzielczosc_20261221/figures/rabi_8x.pdf) i [Pulsed ODMR](wysoka_rozdzielczosc_20261221/figures/pulsed_odmr_8x.pdf).
- [Modele Rabiego](wysoka_rozdzielczosc_20261221/rabi_modele.csv), [składowe](wysoka_rozdzielczosc_20261221/rabi_skladowe.csv), [modele ODMR](wysoka_rozdzielczosc_20261221/pulsed_modele.csv), [przedziały 95%](wysoka_rozdzielczosc_20261221/niepewnosci_bootstrap.csv).
- [Punkty Rabiego](wysoka_rozdzielczosc_20261221/punkty_rabi.csv) i [Pulsed ODMR](wysoka_rozdzielczosc_20261221/punkty_pulsed_odmr.csv) z fitami oraz resztami.
- [Manifest nowych pomiarów i surowe przebiegi](../campaign-20261221-high-precision/campaign.json).

## Kampanie z 20.12.2026

Zakończone skany sprzętowe: 31. Punkty: 2981.
Przebiegi: 6014. Poprawne według audytu: 31.

## Wyniki wysokiego AVER

| Tryb | Parametr | Fit ± u (gdy dostępna) | AVER |
|---|---|---:|---:|
| CW ODMR | f₀ | 2869.995 ± 0.080 MHz | 256× |
| CW ODMR | kontrast | 7.195 ± 0.096 p.p. | 256× |
| Pulsed ODMR | kontrast | 7.131 ± 0.110 p.p. | 512× |
| Rabi | fR | 2.188 ± 0.040 MHz | 1024× |
| T1 | T | 5.784 ± 0.292 ms | 512× |
| T2 echo | T | 66.251 ± 5.337 µs | 1024× |

## Pliki

- [Raport zbiorczy](raport_pomiarowy.pdf) — wszystkie metody, porównania, pole i literatura.
- [Atlas fitów](fity_wszystkich_skanow.pdf) — każdy ukończony skan, reszty i konfiguracja.
- [Parametry fitów](parametry_fitow.csv) — wyniki per skan, parametry, AVER, metadane i ścieżki surowe.
- [Punkty oraz wartości fitu](punkty_i_fity.csv) — oś w Hz lub s, oryginalne jednostki Y i reszty.
- [Wyniki zbiorcze](wyniki_zbiorcze.csv) — powtórzenia, dłuższa integracja oraz wysokie AVER.
- [Porównanie z literaturą](porownanie_literatura.csv) — publikacje, wartości liczbowe i warunki odniesienia.
- [Widma i pole](widma_i_pole.csv), [kształty linii](ksztalt_linii.csv), [Rabi a moc](rabi_moc.csv), [regresja mocy](rabi_regresja.csv), [kontrole](kontrole.csv), [okno odczytu](okno_odczytu.csv) i [uśrednianie](usrednianie.csv).
- [Audyt sekwencji TTL/IQ](sequence_audit.csv) — automatyczna kontrola czasu triggera, lasera, impulsów MW i faz echa.
- Katalog `figures/` zawiera wektorowe PDF-y i PNG 300 dpi.
- `analysis.json` zawiera podsumowanie i oryginalne manifesty kampanii.

Surowe dane pozostają w katalogach:
- [Trzy serie](../campaign-20261220/campaign.json) — manifest i pomiary.
- [Wysokie AVER](../campaign-20261220-high-avg/campaign.json) — manifest i pomiary.
- [Kontrole i moc](../campaign-20261220-controls/campaign.json) — manifest i pomiary.
- [GUI / AVER 4096](../campaign-20261220-gui-verification/campaign.json) — manifest i pomiary.

[Odczyt końcowy aparatury](stanowisko_koncowe.json) — ustawienia i potwierdzenie stanu wyjść.

Raport odtwarza `scripts/Create-MeasurementReport.py` z wyników istniejących kampanii. Szczegóły bibliograficzne są w `literatura/README.md`, schemat pracy w `docs/SCHEMAT_PRACY_INZYNIERSKIEJ.pdf`.
