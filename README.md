# NV Lab Automation — pakiet roboczy inżynierki

**Aktualny stan 20.12.2026.** Pięć trybów pomiarowych CW ODMR, Pulsed ODMR, Rabi, T1 i T2 echo przeszło kampanie sprzętowe na DSO-X3034A. Program udostępnia także obliczanie pola z widma, obsługę trzech cewek HMP4040 i zakładkę Interpretacja wyników. Zakończono 31 skanów sprzętowych (2981 punktów i 6014 surowych przebiegów), w tym kontrole poza rezonansem, zależność Rabiego od mocy, pomiar z GUI z AVER 4096 i sprzętowy test zainstalowanego EXE przez CLI. Wszystkie skany przeszły audyt akwizycji. Zbiorczy [raport pomiarowy](dist/raport_pomiarowy/README.md) zawiera fity, tabele, rysunki, porównanie literatury oraz końcowy odczyt aparatury.

- [Wersja 1.1](docs/WERSJA_1.1.md) — zmiany od wersji 1.0 (23–29.12.2026) i lista rzeczy do zrobienia.
- [NVLab.exe](dist/NVLab.exe) — aktualna wersja, domyślnie −10 dBm.
- [Schemat pracy inżynierskiej PDF](docs/SCHEMAT_PRACY_INZYNIERSKIEJ.pdf) i [wersja edytowalna](docs/SCHEMAT_PRACY_INZYNIERSKIEJ.md).
- [Biblioteka materiałów](literatura/README.md) — 19 pobranych artykułów i cztery instrukcje aparatury.
- [Raport pomiarowy PDF](dist/raport_pomiarowy/raport_pomiarowy.pdf) i [atlas fitów](dist/raport_pomiarowy/fity_wszystkich_skanow.pdf).

Kontrole odstrojoną częstotliwością 2820 MHz potwierdziły zależność sygnałów T1 i T2 od rezonansu. Wysokie AVER dało T1 = 5,78 ± 0,29 ms oraz T2 echo = 66,3 ± 5,3 µs dla modelu wykładniczego; przy T2 preferowany model rozciągnięty daje 70,7 ± 2,5 µs. Widma CW i Pulsed ODMR pozostają bez rozdzielonych par Zeemana. HMP4040 nie został wykryty w końcowym odczycie VISA. Zainstalowana wersja przeszła 122 testy automatyczne oraz testy EXE z symulatorem i rzeczywistym sprzętem.
Program, testy i dokumentację przygotowano przy wsparciu AI. Schemat pracy inżynierskiej i mapę materiałów opisuje [SCHEMAT_PRACY_INZYNIERSKIEJ.md](docs/SCHEMAT_PRACY_INZYNIERSKIEJ.md).

Aktualizacja 2026-11-17: po zgłoszeniu rzeczywistego IDN dodano **DSO-X 3034A**
(2014A pozostaje obsługiwany). Zależności sprzętowe i pakowanie EXE obejmują
PyUSB oraz libusb na Windows; zgodny sterownik urządzenia lub systemowy VISA
nadal jest wymagany. Łączność IDN zgłosił użytkownik; akwizycja wymaga testu.

Aktualne stanowisko (2026-11-24): **DSO-X3034**, numer seryjny **MY53160630**.
Domyślny adres VISA: `USB0::0x0957::0x17A4::MY53160630::INSTR`.
Sterownik akceptuje również identyfikację DSO-X3034 bez końcowego „A”.

## Uruchomienie na jutro

Wersja Windows bez instalacji Pythona: **`dist/NVLab.exe`** po zbudowaniu
przez `scripts/Build-EXE.ps1 -Install`. Uruchom EXE dwuklikiem; domyślnie
wybrany jest symulator. Dane i ustawienia zapisywane są obok EXE.
Do USB nadal potrzebna jest zainstalowana biblioteka NI/Keysight VISA.

```powershell
py -3.12 -m venv .venv312
.\.venv312\Scripts\python.exe -m pip install --upgrade pip
.\.venv312\Scripts\python.exe -m pip install --only-binary=h5py -e ".[gui,hardware]"
.\.venv312\Scripts\python.exe -m nv_lab.ui
```

Domyślnie wybierany jest **Symulator urządzeń / CW ODMR**. Kliknij START.
Ustawienia sprzętu, kanałów, I/Q, symulowanych awarii i zapisu są w zakładce
**Ustawienia**. Zmiana na **Stanowisko — sprzęt** jest jawna i nie otwiera sama połączeń.

Dostępne są również **Pulsed ODMR**, **Rabi**, **T1** oraz **T2 echo**. Wybierz tryb i START
w symulatorze. **Podgląd sekwencji** pokazuje harmonogram, a **Czasy / okna / kalibracja π**
pozwala ustawić jawne okna odczytu. W sprzęcie wymagane są sprawdzone czasy i okablowanie.
Pochodzenie czasów i test oscyloskopu: [CZASY_I_WALIDACJA.md](docs/CZASY_I_WALIDACJA.md).

Pełna procedura: [URUCHOMIENIE_ODMR.md](docs/URUCHOMIENIE_ODMR.md).
Źródła i założenia: [SPRZET_I_ZRODLA.md](docs/SPRZET_I_ZRODLA.md).
Obliczenia pola, HMP4040 i kampanie: [MAGNETYKA.md](docs/MAGNETYKA.md).
Publikacje i instrukcje pobrane do pracy: [literatura/README.md](literatura/README.md).

![CW ODMR — rzeczywisty zrzut GUI z danymi syntetycznymi](docs/images/cw-odmr-simulator.png)

## Cel
Budowa modułowego programu do automatyzacji eksperymentów NV: CW ODMR, pulsed ODMR i T1, z QCoDeS, Pulse Streamer 8/2, SRS SG386, oscyloskopem oraz GUI PySide6.

## Co działa w tym pakiecie
- Bezsprzętowy generator harmonogramu **ideowej** sekwencji T1 i kontrola nieujemnych czasów.
- Eksport sekwencji do reprezentacji wzorców kanałów (bez przesyłania do sprzętu).
- Testy jednostkowe standardowym `unittest`.
- CLI pomiarowe i wielokrotne kampanie z jawnym wyborem symulacji lub rzeczywistej aparatury.
- GUI PySide6 z podglądem sekwencji, konsolą i testami komunikacji na żądanie.
- CW ODMR: sweep częstotliwości, odczyty RF OFF/ON, uśrednianie programowe,
  kontrast, surowe przebiegi, STOP, automatyczny zapis JSON/CSV i dziennik częściowy.
- Stanowe symulatory SG386, Pulse Streamera, oscyloskopu, bramki lasera i HMP4040.
- Sterowniki QCoDeS wszystkich przyrządów: SG386, DSO-X3034A, HMP4040 i Pulse Streamer
  (`src/nv_lab/hardware/qcodes_drivers/`); procedury pomiaru korzystają wyłącznie z nich.
- Silnik impulsowy: T1 z parą bez π / z π, Pulsed ODMR ze sweepem częstotliwości,
  T2 echo Hahna z końcowym π/2 o fazie 0°/180°, zewnętrzny trigger i uśrednianie
  oscyloskopu. Zapis obu surowych przebiegów, sekwencji i okien integracji.
- Diagnostyka skali oscyloskopu WORD/ASCII na zatrzymanym rekordzie.
- Osobny tryb `python -m nv_lab.ui --demo`: animowane wykresy i logi z jawnie
  oznaczonymi danymi syntetycznymi; bez dostępu do aparatury.

## Zakres kalibracji stanowiska
- Zrealizowano pomiary rzeczywiste, dopasowanie krzywych, ocenę powtarzalności i okien odczytu.
- Wektor pola z ODMR wymaga rozdzielonych par rezonansów i kalibracji osi NV. Obsługa HMP4040 została sprawdzona z symulatorem i odpowiedziami SCPI; po podłączeniu zasilacza potrzebne są odczyty sprzętowe i pomiar macierzy cewek.

## Pierwsze kroki
```bash
python -m unittest discover -s tests -v
PYTHONPATH=src python -m nv_lab.demo
```
W Windows PowerShell: `$env:PYTHONPATH='src'; python -m nv_lab.demo`.

Demonstracja interfejsu (po przygotowaniu `.venv`):

```powershell
.\.venv\Scripts\python.exe -m pip install -e ".[gui]"
.\.venv\Scripts\python.exe -m nv_lab.ui --demo
```

Wybierz tryb i kliknij START. Instrukcja: [docs/UI_IMPLEMENTACJA.md](docs/UI_IMPLEMENTACJA.md).

## Zasady bezpieczeństwa
Uruchomienie w trybie sprzętowym wymaga zatwierdzonych limitów, weryfikacji okablowania i polaryzacji wejść oraz zgody opiekuna stanowiska. W projekcie **nie ma żadnego automatycznego połączenia z aparaturą**.

## Geneza
Materiały źródłowe: dwa pliki `NV-Mariusz*.py` udostępnione przez użytkownika; przeglądane jako kod referencyjny. Nie są dołączone do paczki z uwagi na potencjalne prawa i poufność; wykorzystanie lub publikację kodu historycznego uzgodnij z promotorem.

Spis plików: `docs/PRACA_INZYNIERSKA.md`, `docs/ARCHITEKTURA.md`, `docs/WYMAGANIA_I_TESTY.md`, `docs/LITERATURA.md`, `docs/ETYKA_AI.md`, `docs/GUI_SPEC.md`, `docs/SPOTKANIE_Z_PROMOTOREM.md`.
