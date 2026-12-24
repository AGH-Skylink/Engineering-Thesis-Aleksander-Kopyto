# Wymagania, testy i dowody realizacji

## Stan projektu 23.12.2026

140 testów źródeł zakończyło się poprawnie 23.12.2026. Fizyczna kampania
magnetyczna z 22.12 obejmuje 23 zaplanowane kombinacje, 28 poprawnych skanów
i 3992 punkty. Wszystkie wybrane dopasowania spełniają kryteria rozpoznania
parametru. Kolejna kampania obejmuje osiem dodatnich pól logarytmicznych
i widmo odniesienia przy 0 A. Jej manifest rejestruje bieżący stan.

Kody dowodów używane w tabeli:

- **A** – [manifest rzeczywistej kampanii](../dist/campaign-field-20261222/campaign.json) i [wyniki z audytem](../dist/raport_pomiarowy/magnetyka_20261222/wyniki_i_audyt.csv).
- **B** – [raport w mT](../dist/raport_pomiarowy/magnetyka_20261222_mT/raport_cewki_i_pola.pdf) i [parametry fitów](../dist/raport_pomiarowy/magnetyka_20261222_mT/parametry_fitow.csv).
- **C** – [odczyt końcowy fizycznych urządzeń](../dist/campaign-field-20261222/stanowisko_koncowe.json).
- **D** – [manifest kampanii logarytmicznej](../dist/campaign-field-20261222-log8-hires/campaign.json) i [plan](../dist/campaign-field-20261222-log8-hires/plan_pola.csv).
- **E** – [test gotowego EXE w symulatorze](../build/nvlab-dec23-cooling-smoke/report.json) i [kampania testowa ośmiu pól](../build/nvlab-dec23-cooling-sim/campaign.json).

Instrukcja testu stanowiskowego jest w [URUCHOMIENIE_ODMR.md](URUCHOMIENIE_ODMR.md).

| ID | Wymaganie | Weryfikacja | Stan |
|---|---|---|---|
| FR-01 | CW ODMR, Pulsed ODMR, Rabi, T1 i T2 echo | `tests/test_ui.py`, A, E | Zrealizowane na sprzęcie |
| FR-02 | Konfiguracja częstotliwości i mocy MW z limitami | `tests/test_hardware_integration.py`, A, C | Zrealizowane, kampania −10 dBm |
| FR-03 | Generator wzorców laser, MW, trigger i I/Q | `tests/test_pulsed.py`, A | Zrealizowane, świeży trigger i AVER potwierdzane |
| FR-04 | T1 z parami referencja/π i sweepem τ | Testy sekwencji, A, B | Cztery rozpoznane czasy przy różnych polach |
| FR-05 | Podgląd sekwencji z kompilatora używanego do akwizycji | `core/pulsed.py`, `tests/test_ui.py`, E | Zrealizowane |
| FR-06 | Zapis przebiegów, ratio, kontrastu i metadanych | `experiments/storage.py`, A | CSV/JSON/JSONL, audyt rekonstrukcji |
| FR-07 | Diagnostyka urządzeń i czytelny stan połączenia | Lokalne serwery SCPI, C | SG386, DSO-X3034A, Pulse Streamer, HMP4040 |
| FR-08 | STOP i bezpieczny stan po pomiarze lub awarii | Testy błędów, A, C | Potwierdzony RF OFF, prąd 0 A, brak streamingu |
| FR-09 | Sterowanie cewką, odczyt prądu i granica 3 A | `hardware/coil_guard.py`, `tests/test_field_campaign.py`, A, C | Maks. nastawa i odczyt 2,98 A, 41 019 odczytów nadzorcy |
| FR-10 | Fit widm, Rabi, T1/T2 i kalibracja pola | `core/magnetics.py`, `core/rabi.py`, `core/field_calibration.py`, B | Zrealizowane, kontrola CW/Pulsed |
| FR-11 | Sterowanie kampanią z GUI/CLI, wznowienie, pola logarytmiczne | `field_campaign.py`, `ui/field_scan.py`, D | Zrealizowane, kampania logarytmiczna w toku |
| NFR-01 | GUI responsywne podczas pomiaru | Wątek Qt, `tests/test_ui.py`, E | Test programu wykonany |
| NFR-02 | Kwantowane czasy i walidacja sekwencji | Testy kompilatora, A | Potwierdzone metadane triggera i AVER |
| NFR-03 | Powtarzalna konfiguracja i identyfikator pomiaru | A, B | Odtworzenie sygnału z surowych danych |
| NFR-04 | Ochrona informacji przy publicznym udostępnieniu | Przegląd eksportu przed publikacją | Do sprawdzenia w finalnym pakiecie pracy |
| NFR-05 | Ocena niepewności i powtarzalności między pomiarami | B, kampanie z 20–22.12 | Niepewności fitów dostępne, przydatne dodatkowe identyczne powtórzenia przy wybranych polach |

## Protokół testu laboratoryjnego — do wypełnienia
Data: [ ] / Operator: [ ] / Wersje software/firmware: [ ] / Stanowisko: [ ]
Połączenie D0/D1/D3/A0/A1: [ ] / Stan logiczny laser ON/OFF: [ ]
Limit RF: [ ] / Limit lasera: [ ] / Trigger oscyloskopu: [ ]
Test triggera: oczekiwane [ ], zaobserwowane [ ], dowód [ ]
Test czasu pulse: oczekiwane [ ], zaobserwowane [ ], przyrząd [ ]
Test STOP i awarii: oczekiwane [ ], zaobserwowane [ ]
T1: zakres τ [ ], punkty [ ], powtórzenia [ ], dataset [ ], rezultat [ ]
Wniosek: [ ] / Podpis opiekuna stanowiska, jeśli wymagany: [ ]

## Ryzyka z analizy wersji v6
- `preview_sequence`: laser_on=1, ale `run`: laser_on=0 (niezgodność podglądu).
- `dark_time` w T1 to nie samo τ po π; w kompilatorze używaj jawnego τ.
- `pulse.stream()` jest oczekiwany czasowo przez `sleep`, a nie monitorowany sprzętowo.
- Prosty odczyt SCPI binarnego może błędnie traktować nagłówek, signed/unsigned i scaling.
- `PARAMETERS.txt` i wiele parametrów globalnych utrudniają odtwarzalność.
- Flaga STOP nie jest natychmiastowym awaryjnym wyłączeniem.

## Porównanie implementacji do rozdziału inżynierskiego

Poniższe zestawienie wynika z inspekcji `prace_mrozka/NV-Mariusz_v6(1).py`
oraz aktualnych źródeł NVLab. Wyniki sprzętowe nowego programu dokumentują A–D.

| Obszar | Historyczny v6 | NVLab |
|---|---|---|
| Organizacja | Funkcja `run` zawiera ustawienia aparatury, kompilację i obsługę GUI (od l. 345) | Silniki eksperymentów, adaptery, kompilator i GUI w oddzielnych modułach |
| Polaryzacja lasera | `preview_sequence` l. 236 ustawia ON=1, `run` l. 382 ON=0 | Jedna konfiguracja polaryzacji w `StationConfig`, wspólny kompilator |
| Synchronizacja | `:RUN` l. 548, `stream` i oczekiwanie czasu z `GUI.update` l. 614–625 | RUN i trigger D0, monitorowanie zakończenia sekwencji, potwierdzenie świeżego TER oraz COUN |
| Skalowanie przebiegu | `yoff=32767`, `ymult=SIGNAL_SCALE/8192` l. 629–632, ręczny odbiór binarny | Preambuła i kalibracja każdej akwizycji, detekcja obcięcia oraz walidacja metadanych |
| Zapis | Nagłówek parametrów i pary argument/wynik TXT l. 470–475, 676–681 | JSON/CSV/JSONL z surowymi przebiegami, sekwencjami, identyfikatorami, przebiegiem kampanii i odczytami cewki |
| Prezentacja | Normalizacja do maksimum l. 684–690 | Oś w jednostkach naturalnych i równoległa oś znormalizowana, fit i reszty |
| Pole magnetyczne | Zewnętrzna konfiguracja stanowiska | Sterowanie HMP4040 CH4, nadzorca prądu i kalibracja ODMR, skany pola w mT |
| Walidacja | Inspekcja kodu i historyczne wyniki laboratorium | Testy jednostkowe, integracyjne, symulowane kampanie oraz rzeczywiste powtórzenia z audytem |

Wyciągi kodu w pracy powinny mieć wskazane pliki i autorstwo. Porównanie czasu
wykonania i powtarzalności między wersjami wymagałoby identycznej konfiguracji
eksperymentu oraz udokumentowanej procedury sprzętowej.
