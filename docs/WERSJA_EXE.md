# Wersja Windows EXE

Uruchom **`dist/NVLab.exe`** dwuklikiem. Python nie musi być zainstalowany.
Program startuje w trybie symulatora; sam nie łączy się z aparaturą.
Wersja z 29.12.2026 udostępnia pięć trybów pomiarowych i cztery zakładki główne
Pomiary, Magnetyka, Ustawienia oraz Interpretacja wyników. Odczytuje dane CSV/JSON,
fit, reszty i model Zeemana, obsługuje AVER do 4096 oraz trzy cewki HMP4040.
Domyślna moc RF wynosi −10 dBm. Lokalny `kalibracja_impulsowa.json` zawiera
profil stanowiska i sprawdzone okno 0,7–4,5 µs.
W Interpretacji wyników oraz w oknie dopasowania Rabi program porównuje modele
jednej oscylacji, rozciągniętej obwiedni, trendu i dwóch składowych. Dobór
uwzględnia BIC oraz walidację na pominiętych blokach danych. Z pomiaru 640
punktów uzyskano częstości 2,082 oraz 2,823 MHz i maksimum pierwszego cyklu
158,2 ns. Szczegóły oraz pomiar Pulsed ODMR z 968 punktami znajdują się w
`dist/raport_pomiarowy/wysoka_rozdzielczosc_20261221/`.
Flaga CLI `nv_lab.campaign --high-resolution` wybiera 640/968 punktów i AVER
2048 w tych dwóch trybach. Ponowny pomiar na stanowisku można uruchomić z
ustaloną kalibracją 2870,1 MHz, π 160 ns oraz mocą −10 dBm.

HMP4040 jest obsługiwany także przez natywny interfejs USB HAMEG HO720
(`FTDI::014862160::INSTR`, systemowy sterownik FTDI D2XX). W aktualnym profilu
CH4 zasila cewkę kwadratową o 100 zwojach, z granicą zmierzonego prądu 3 A
i maksymalną nastawą 2,98 A. Menu **Skanowanie →
Pole magnetyczne · kampania HMP4040** uruchamia pomiary w funkcji prądu z
osobnym procesem nadzorującym zasilacz oraz zapisem odczytów i potwierdzenia OFF.
Można ustawić oddzielne uśrednianie T1 i T2, liczbę punktów każdego trybu,
krok częstotliwości CW i logarytmiczną oś czasu relaksacji. Zapisany profil
stanowiska zawiera współczynniki z przeprowadzonej kalibracji ODMR, w tym
efektywną projekcję 0,4454 mT/A oraz moduł 0,5527 mT/A z modelu spin-1.
Domyślna kampania pola korzysta z ośmiu dodatnich wartości rozmieszczonych
logarytmicznie w mT, dodatkowego widma CW przy 0 A oraz gęstych osi pomiarowych.
CLI obsługuje `--log-fields B_MIN_MT B_MAX_MT COUNT`. Raporty pola korzystają
z kalibracji ODMR w mT i logarytmicznej osi dla dodatnich pól.
Przy kolejnych oknach zasilania cewki przerwy chłodzące zależą od prądu
i zmierzonego wzrostu rezystancji. Progi 5% i 8% oraz limit nastawy 2,98 A
pozostają bez zmian. Przy 256 uśrednieniach CW okno zasilania uwzględnia
rzeczywisty czas akwizycji oscyloskopu. Błąd transportu VISA powoduje próbę
ponownego pobrania kompletnej pary RF OFF/ON w świeżym oknie pola.
Geometria, pomiar rezystancji i składnia CLI są opisane w [KALIBRACJA_CEWKI.md](KALIBRACJA_CEWKI.md).
Aktualizacja 2026-11-17: obsługiwane są DSO-X 3034A (zgłoszony na stanowisku)
oraz 2014A. Stara wersja odrzucała IDN 3034A. Przed podmianą EXE zamknij
poprzednią uruchomioną wersję; pip nie aktualizuje zawartości gotowego EXE.
W zakładce sekwencji jest **Autoscale**, a **Help · sprzęt** pokazuje schemat
z zielonymi/czerwonymi kontrolkami ostatniego testu oraz osobnym oznaczeniem SIM.
Pełną procedurę sprzętową opisuje [URUCHOMIENIE_ODMR.md](URUCHOMIENIE_ODMR.md).

Możesz skopiować pojedynczy EXE do własnego zapisywalnego katalogu, np.
`Dokumenty/NVLab`. Dane powstają w `runs/` obok EXE; ustawienia w
`local_config.json`. Katalog pomiarów można zmienić w Ustawieniach.
Do komunikacji USB ze sprzętem nadal potrzebna jest biblioteka NI-VISA lub
Keysight VISA zainstalowana w Windows (wybierz backend systemowy), albo zgodny
sterownik urządzenia dla PyUSB/libusb (backend @py). Aktualne pakowanie dołącza
PyUSB i DLL libusb; nie instaluje ani nie zmienia sterownika USB w Windows.

Adresy historyczne ze starego kodu v6 są już wpisane w ustawieniach:

- SG386: `TCPIP0::192.168.0.6::inst0::INSTR`.
- Oscyloskop: `USB0::0x0957::0x17A4::MY53160630::INSTR`.
- Pulse Streamer: `192.168.0.5`.

Adres oscyloskopu zawiera numer seryjny; porównaj go z urządzeniem na stanowisku.
Własna zapisana konfiguracja ma pierwszeństwo przed wartościami domyślnymi.

## Ponowne zbudowanie po zmianach kodu

W PowerShell, w folderze projektu:

```powershell
.\scripts\Build-EXE.ps1 -Install
```

Kolejne budowanie bez instalacji zależności:

```powershell
.\scripts\Build-EXE.ps1
```

Pakowanie używa PyInstaller 6.22.3, Pythona 3.12 i `NVLab.spec`.
Biblioteki Qt, QCoDeS, PyVISA/PyVISA-py i Pulse Streamera są w EXE.
Sterowniki USB/VISA systemu nie są dołączane. Sam projekt źródłowy, prace
promotora, lokalna konfiguracja i wyniki pomiarów nie są pakowane.

Wersja bez konsoli uruchamia diagnostykę jako proces tego samego EXE,
z osobnym raportem tymczasowym odczytywanym do konsoli GUI. Nie wymaga
uruchamiania `python.exe` na komputerze docelowym.
Decyzje dotyczące `sys.executable`, trybu windowed i `freeze_support` sprawdzono
w [dokumentacji PyInstaller](https://pyinstaller.org/en/stable/common-issues-and-pitfalls.html).

Wewnętrzne `NVLab.exe --smoke-test <nowy-katalog>` wykonuje pięć krótkich serii
wyłącznie w symulatorze i sprawdza zakładki magnetyczne, import i fit pola,
symulację cewek, zapis surowych danych i wygląd okna.
Test ten nie jest kalibracją ani walidacją aparatury.

Pełna kontrola EXE przez lokalne serwery testowe (wymaga źródeł i środowiska
deweloperskiego, nie jest potrzebna do zwykłego uruchamiania programu):

```powershell
.\.venv312\Scripts\python.exe scripts/check_exe.py
```

Test usuwa Pythona z PATH procesu EXE, wykonuje pięć serii symulacyjnych,
sprawdza zapis plików i diagnostykę oscyloskopu z GUI w osobnym procesie oraz
sterownik SG386 na localhost. Raport i SHA-256 trafiają do `build/exe-check-…`.
Nie otwiera żadnej sesji z fizyczną aparaturą laboratoryjną.

Wersja z 29.12.2026 po sprawdzeniu znajduje się w `dist/NVLab.exe`.
Przeszły 172 testy źródeł. Test gotowego EXE obejmuje pięć trybów i cztery
zakładki (`build/limit0300-smoke/report.json`). Limit prądu wynosi 0,300 A,
a próg wyłączenia na podstawie U/I wynosi 0,900 Ω. W symulacji CW przy
0 i 0,300 A potwierdzono wyłączenie po zakończeniu kampanii.
Przed zmianą limitów w symulacji z Pythona wykonano 31 skanów i 9721 punktów. Oś CW i Pulsed ODMR miała
krok 50 kHz w oknach rezonansu i 200 kHz w tle.
[Opis i ograniczenia skanu](SKAN_ODWROCONEJ_CEWKI.md) wyjaśniają,
jak opisać rzeczywiste podłączenie cewki i porównać obie polaryzacje.
SHA-256 pliku EXE to
`49FCBB62DB9CA7404D25D627ED48FFAE93116BA74E39B9DB858375F6B538F101`.

Raport bezsprzętowy z usuniętym Pythonem z PATH jest w
`build/exe-check-dec20-uncertainty/report.json`. Dodatkowy rzeczywisty test
gotowego EXE przez CLI wykonał 13/13 punktów CW przy AVER 64, bez przesterowania,
z poprawnym zapisem CSV/JSON i potwierdzonym wyłączeniem wyjść. Zapis testu jest w
`dist/campaign-20261220-gui-verification/packaged-cw-aver64/validation.json`.
