# Wersja 1.1

Wersja 1.1 obejmuje zmiany od commitu `2da5181` „Pomiary magnetyczne, wersja 1.0” (23.12.2026) do `87b4706` „Nowe sposoby detekcji” (29.12.2026). Stan sprawdzono 29.12.2026: przechodzi 166 testów, a porównanie poleceń sterowników z kodem sprzed zmian daje wynik „transkrypty zgodne”.

Numer w `pyproject.toml` (0.0.1) nie był zmieniany. „1.1” to nazwa tego zestawu zmian.

Sterowniki QCoDeS, model dubletów, styl wykresów i szkielet pracy przygotowano z Claude Code. Szczegóły są w [ETYKA_AI.md](ETYKA_AI.md).

## Najważniejsze zmiany

| Obszar | Zmiana |
|---|---|
| Model linii ODMR | Widma są dopasowywane dubletami spinu 1 zamiast sumą funkcji Lorentza. |
| Kalibracja pola | Wspólny model CW daje B/I = 0,5355 ± 0,0056 mT/A i E = 1,695 MHz. |
| Sterowniki | Oscyloskop, HMP4040 i Pulse Streamer mają sterowniki QCoDeS. Wszystkie przyrządy działają teraz przez QCoDeS. |
| Wykresy | Raporty mają styl zbliżony do Origin. |
| Kampania pola | Przerwy chłodzenia cewki zależą od prądu i wzrostu rezystancji. Raport zawiera termikę cewki. |
| Praca | Szkielet w LaTeX-u ma 7 rozdziałów i budżet 30 stron. |

## Czego wersja 1.1 jeszcze nie ma

- Sterowników QCoDeS nie uruchomiono na stanowisku. Zgodność poleceń sprawdzono tylko na atrapach łącza.
- EXE nie został przebudowany, więc `dist/NVLab.exe` nie zawiera zmian 1.1. Na tym komputerze plik ma datę 17.11.2026 i SHA-256 `0D947625E3C7FD35610DA2762B908F305B61F84AEE18C24BE667C7C5B55E89DC`. To nie jest wersja z 23.12 opisana w [WERSJA_EXE.md](WERSJA_EXE.md).
- W `.venv312`, z którego buduje się EXE, brakuje scipy (wymaganego w `requirements-lab-py312.txt` w wersji 1.18.1). Bez niego 40 testów analizy i GUI kończy się tam błędem.
- Manifest kampanii `campaign-field-20261222-log8-hires` w repozytorium ma stan RUNNING (26/41 kombinacji). Końcowy manifest trzeba pobrać ze stanowiska.
- Model dubletów nie wpływa jeszcze na częstotliwość MW sekwencji impulsowych. Wybiera ją dotychczasowa kalibracja liniowa.

## 1. Model linii ODMR: dublety spinu 1

Przy zerowym polu rezonans zespołu centrów NV jest dubletem D ± E. Rozszczepienie pochodzi od naprężeń sieci i lokalnych pól elektrycznych (Mrózek, praca doktorska, rozdz. 2.1, rys. 2.3b). Satelity ¹³C leżą około ±60 MHz od D, poza zakresem skanów. Dla każdej grupy orientacji program dopasowuje

f± = D ± √(E² + (γB∥ + A∥·m_I)²), A∥(¹⁴N) = −2,16 MHz.

Gdy γB∥ < E, rozszczepienie rośnie w przybliżeniu jak E + (γB∥)²/(2E). Dlatego najmniejsze pola słabo wyznaczają B∥.

Nowe i zmienione funkcje:

- `fit_zero_field_doublet` (`core/magnetics.py`) wyznacza D, E i FWHM z widma przy 0 A.
- `fit_spin1_doublets` dopasowuje kolejne widma przy znanym E. Liczbę grup orientacji wybiera BIC.
- `doublet_pairs` zamienia dublety na pary Zeemana dla `estimate_field(pairs, E)`.
- `fit_field_model` (`core/field_calibration.py`) ma opcje `fit_strain`, `hyperfine` i `shared_width`.
- `analyze_spectrum` (`campaign_analysis.py`) wybiera model linii dla całego programu. Tryb `"auto"` (domyślny) przechodzi na dublety, gdy BIC spada o więcej niż 6. `max_axial_mhz` ogranicza γB∥, bo bez tej granicy BIC dopasowuje falowanie tła widm impulsowych jako dodatkowe grupy NV.

W zakładce **Magnetyka** pole **Model linii** przełącza dopasowanie: automatyczny, dublety albo suma Lorentza. Przycisk **E z tego widma (B = 0)** dopasowuje dublet zeropolowy i wpisuje E dla kolejnych widm. **B maks.** ogranicza |B∥|, a **Dopasuj** powtarza dopasowanie. **Interpretacja wyników** opisuje dublety i podaje ΔBIC względem sumy funkcji Lorentza. Kampania pola zapisuje w kalibracji CW pole `doublet_model`.

Wyniki z kampanii `campaign-field-20261222-log8-hires`:

| Wielkość | Wartość |
|---|---|
| D (CW, 0 A) | 2869,968 ± 0,038 MHz |
| E (CW, 0 A) | 1,604 ± 0,067 MHz |
| FWHM składowej dubletu | 7,53 MHz (jeden Lorentz: 11,08 MHz) |
| ΔBIC względem sumy Lorentzów | 138–827, w każdym widmie CW i Pulsed |
| B/I, wspólny model CW | 0,5355 ± 0,0056 mT/A, E = 1,695 ± 0,027 MHz |
| B/I, model z E = 0 | 0,5146 mT/A, BIC wyższe o 827 |
| B/I, Pulsed ODMR | 0,5241 ± 0,0030 mT/A (−2,1% względem CW), E = 1,330 MHz |
| B/I, walidacja z pomijaniem całych widm | 0,480–0,538 mT/A |

Wspólny model zakłada kierunek [110], dopasowane E, strukturę ¹⁴N i wspólną FWHM. Podane niepewności są niepewnościami lokalnego fitu.

```powershell
.\.venv\Scripts\python.exe scripts/Create-FieldReport.py --campaign dist/campaign-field-20261222-log8-hires --output dist/raport_pomiarowy/magnetyka_20261222_log8_hires
.\.venv\Scripts\python.exe scripts/Compare-ODMRLineModels.py --campaign dist/campaign-field-20261222-log8-hires
```

Porównanie modeli jest w `dist/raport_pomiarowy/magnetyka_20261222_log8_hires/model_dubletow/`. Pełny opis: [MAGNETYKA.md](MAGNETYKA.md), sekcja „Dublet zeropolowy i małe pola”.

## 2. Raporty i wykresy

- Nowy moduł `nv_lab/plot_style.py` daje styl zbliżony do Origin: zamkniętą czarną ramkę, podziałki do wewnątrz na czterech osiach, czcionkę Arial, legendę w ramce oraz klasyczną kolejność kolorów i symboli Origin. Korzystają z niego `Create-MeasurementReport.py`, `Create-FieldReport.py` i `Compare-ODMRLineModels.py`.
- `Create-FieldReport.py` ma strony modelu linii i wspólnego modelu spinu 1. Opcja `--figures KATALOG` zapisuje każdy wykres jako osobny PDF; tak powstał `praca/rysunki/pole/`.
- Raport pola ma stronę termiki cewki i plik `termika_cewki.csv` z próbami po przerwach i danymi nieukończonych skanów.
- Pliki CSV skanów nie są wersjonowane. Gdy ich brak, audyt raportu sprawdza tylko zapis JSON, a kolumna `csv_consistent` w `wyniki_i_audyt.csv` jest pusta.
- Nowy skrypt `Collect-ThesisFigures.py` kopiuje rysunki raportów, zrzuty GUI i zdjęcia stanowiska do `praca/rysunki`. Zdjęcia zmniejsza do 1800 px, żeby katalog mieścił się na Overleafie.

## 3. Kampania pola i nadzór cewki

W kampanii z 23.12.2026 przy nastawie 1,13 A rezystancja uzwojenia wzrosła do około 0,868 Ω. Szósty skan przerwano na 73/807 punktach, a stan OFF i 0 A potwierdzono fizycznie. Po tej kampanii wydłużono przerwy między oknami zasilania (`FieldAtPoints._cooling_rest` w `field_campaign.py`):

| Warunek | Przerwa |
|---|---|
| I ≤ 1 A | 1 s |
| I > 1 A | 5·I² s (I w A), co najmniej 5 s |
| I > 1 A i wzrost rezystancji ≥ 2% | co najmniej 45 s |
| I > 1 A i wzrost rezystancji ≥ 3,5% | co najmniej 120 s |
| nadzorca zgłasza nagrzanie | co najmniej 60 s przed kolejną próbą |

Progi nagrzewania 5% i 8% oraz limit nastawy 2,98 A pozostały bez zmian. Opis: [KALIBRACJA_CEWKI.md](KALIBRACJA_CEWKI.md), sekcja „Dłuższa kampania i kontrola nagrzewania”.

Do repozytorium dodano dane i raporty kampanii z 20–23.12.2026: zbiorczy [raport pomiarowy](../dist/raport_pomiarowy/README.md), raporty magnetyczne `magnetyka_20261221`, `magnetyka_20261222` i `magnetyka_20261222_log8_hires`, pliki `dist/HW_*.json` oraz `dist/NVLab_dokumentacja_ODMR.pdf`. Kampania log8-hires obejmuje osiem dodatnich pól 0,055–1,647 mT rozmieszczonych logarytmicznie i widmo przy 0 A. Zapisany stan: 26/41 kombinacji, 12 169 punktów, maksymalny prąd 1,136 A i 234 919 odczytów nadzorcy.

## 4. Sterowniki QCoDeS

| Przyrząd | Klasa | Plik | Łącze |
|---|---|---|---|
| Keysight DSO-X3034A / 2014A | `KeysightInfiniiVision` | `hardware/qcodes_drivers/keysight_infiniivision.py` | USB VISA |
| R&S HMP4040 | `RohdeSchwarzHMP4040` | `hardware/qcodes_drivers/rohde_schwarz_hmp4040.py` | VISA albo HO720 (FTDI D2XX) |
| Swabian Pulse Streamer 8/2 | `SwabianPulseStreamer` | `hardware/qcodes_drivers/swabian_pulse_streamer.py` | klient `pulsestreamer` 2.1.2 (JSON-RPC) |
| SRS SG386 | `SG386`, bez zmian | `hardware/sg386.py` | LAN |

Sterownik wysyła polecenia i przelicza odpowiedzi. Procedury `dsox2014a.py`, `hmp4040.py` i `station.py` ustalają kolejność poleceń i sprawdzają każdy krok: `:SYST:ERR?`, świeży trigger TER, liczbę uśrednień COUN i przesterowanie. Sterownik jest właścicielem łącza i zamyka je przy zamknięciu albo po zwolnieniu obiektu. Każde łącze może mieć tylko jeden sterownik.

HMP4040 wybiera wyjście poleceniem `INST OUTn` i po bloku przywraca poprzedni wybór. Pulse Streamer nie odczytuje stanu wyjść, więc sterownik pamięta ostatnio ustawiony stan. Kanały cyfrowe są ograniczone do 0–7, a napięcia analogowe do ±1 V.

Weryfikacja:

- `scripts/Compare-DriverTranscripts.py` puszcza te same procedury przez adaptery z rewizji `f8dd1df` i przez nowy kod. Ciągi poleceń są identyczne: 185 wywołań oscyloskopu, 83 wywołania HMP4040 oraz strumienie Rabi, Pulsed ODMR, T1 i T2. Sprawdzono w Pythonie 3.14 z QCoDeS 0.62.0 i w Pythonie 3.12 z QCoDeS 0.63.0. Kontrola negatywna, czyli zmiana formatu jednej liczby, została wykryta. Ponowne uruchomienie 29.12.2026 dało „transkrypty zgodne”.
- `tests/test_qcodes_drivers.py` zawiera 16 testów.
- Testy wykryły błąd, który poprawiono: parametr kanału HMP4040 użyty poza blokiem `selected(n)` nie wybierał wyjścia.

Inne zmiany:

- Usunięto `qcodes_adapter_TODO.py` i `swabian_adapter_TODO.py`.
- Dekodowanie preambuły oscyloskopu (`decode_waveform`) przeniesiono do `hardware/infiniivision_format.py`.
- `hameg_usb.py` ma atrybuty `timeout` i `resource_name`.
- Ze sterowników korzystają też `coil_guard.py`, `diagnostics.py`, `ui/live_scope.py` i `scripts/Read-StationSnapshot.py`.
- Bezpośrednie polecenia SCPI zostały wyłącznie w diagnostyce, która tylko odczytuje stan: `check_scope` w `hardware/diagnostics.py`, `read_queries` w `scripts/Read-StationSnapshot.py` i `hardware/check_sg386.py`.

```powershell
$env:PYTHONPATH='src'; .\.venv\Scripts\python.exe scripts/Compare-DriverTranscripts.py
```

## 5. Praca inżynierska w LaTeX-u

Szkielet pracy jest w [praca/](../praca/README.md) od 25.12.2026. Układ wzorowano na pracach Zeppa i Grzywy z `literatura/`. Po ustaleniu limitu wydziału (26–35 stron, najlepiej 30) szkielet skrócono z 12 rozdziałów i 4 dodatków do 7 rozdziałów bez dodatków.

| Część | Strony |
|---|---|
| Strona tytułowa, Streszczenie z Abstract (jedna strona), spis treści | 3 |
| 1. Wstęp | 2 |
| 2. Magnetometr z centrami NV i stanowisko pomiarowe | 5 |
| 3. Projekt oprogramowania | 5,5 |
| 4. Procedury pomiarowe i interfejs użytkownika | 3,5 |
| 5. Weryfikacja działania | 2 |
| 6. Wyniki pomiarów i dyskusja | 5,5 |
| 7. Podsumowanie (z podrozdziałem o narzędziach AI) | 1,5 |
| Bibliografia | 2 |
| Razem | 30 |

- Założono, że liczy się cały PDF, tak jak u Zeppa (26 stron) i Grzywy (35 stron). Trzeba to potwierdzić z promotorem albo w dziekanacie.
- W pracy jest 8 rysunków, 7 tabel i 1 listing (sterownik SG386). Wyjęte elementy leżą w `praca/rozdzialy/rezerwa.tex`, który nie jest kompilowany.
- `\szkictrue` / `\szkicfalse` w `main.tex` przełącza szkic i wersję końcową. Makro `\strony{n}` pokazuje w szkicu budżet podrozdziału.
- Szkic ma 27 stron (przed skróceniem 58). Wersja końcowa bez tekstu ma 17 stron, więc na tekst zostaje około 13 stron, czyli mniej więcej 6000 słów. Obie wersje kompilują się bez niezdefiniowanych odnośników.
- Oświadczenie o użyciu AI jest podrozdziałem 7.3. Instrukcja uruchomienia, format danych i atlas dopasowań zostają w dokumentacji repozytorium.
- PDF szkicu: [SCHEMAT_PRACY_LATEX_20261225.pdf](SCHEMAT_PRACY_LATEX_20261225.pdf).

## 6. Testy

W wersji 1.0 przechodziło 136 testów (`docs/WERSJA_EXE.md` w commicie `2da5181`). W wersji 1.1 przechodzi 166 testów i 64 podtesty (`.venv`, Python 3.14, 29.12.2026). Nowe pliki to `test_qcodes_drivers.py` (16 testów) i `test_plot_style.py` (2 testy). Rozszerzono `test_magnetics.py`, `test_campaign_analysis.py`, `test_field_campaign.py` i `test_ui.py`.

```powershell
$env:PYTHONPATH='src'; $env:QT_QPA_PLATFORM='offscreen'; .\.venv\Scripts\python.exe -m pytest -q
```

## 7. Zmieniona dokumentacja

- [MAGNETYKA.md](MAGNETYKA.md): dublety, styl wykresów, szkielet pracy.
- [ARCHITEKTURA.md](ARCHITEKTURA.md): stan implementacji, diagram, sterowniki QCoDeS.
- [KALIBRACJA_CEWKI.md](KALIBRACJA_CEWKI.md): kampania z 23.12 i przerwy chłodzenia.
- [ETYKA_AI.md](ETYKA_AI.md): wpis o sterownikach QCoDeS.
- [WYMAGANIA_I_TESTY.md](WYMAGANIA_I_TESTY.md), [SCHEMAT_PRACY_INZYNIERSKIEJ.md](SCHEMAT_PRACY_INZYNIERSKIEJ.md), [SPOTKANIE_Z_PROMOTOREM.md](SPOTKANIE_Z_PROMOTOREM.md), [WERSJA_EXE.md](WERSJA_EXE.md): stan z 23.12.2026.
- [README.md](../README.md): opis sterowników QCoDeS.

## Do zrobienia przed wersją 1.2

1. Przetestować sterowniki oscyloskopu, HMP4040 i Pulse Streamera na stanowisku.
2. Doinstalować scipy w `.venv312`, przebudować EXE (`.\scripts\Build-EXE.ps1`) i uaktualnić [WERSJA_EXE.md](WERSJA_EXE.md).
3. Pobrać końcowy manifest kampanii log8-hires i wygenerować raport ponownie.
4. Uzupełnić w [ETYKA_AI.md](ETYKA_AI.md) przegląd kodu, decyzję o przyjęciu oraz wpisy dla wcześniejszych sesji (dublety, styl wykresów, szkielet LaTeX).
5. W pracy: wpisać kierunek i katedrę na stronie tytułowej, narysować schemat poziomów NV i schemat stanowiska, ustalić dane próbki i dodać źródła o magnetometrii kosmicznej.
