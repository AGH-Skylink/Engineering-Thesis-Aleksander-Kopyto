# Schemat połączeń stanowiska NV — instrukcja do Figmy

Utwórz edytowalny schemat blokowy stanowiska do pomiarów CW ODMR, impulsowego ODMR, T1 i T2 echo. Wszystkie napisy mają być po polsku. Użyj poniższych urządzeń i połączeń. Schemat przedstawia domyślne mapowanie kanałów aplikacji NV Lab; nie oznaczaj go jako zweryfikowanego okablowania fizycznego.

## Wygląd i układ

- Plansza pozioma 1600 × 1000 px, białe tło, czytelny styl techniczny.
- Tytuł: „Schemat połączeń stanowiska do pomiarów centrów NV”.
- Podtytuł: „Sterowanie, synchronizacja, tor optyczny i tor mikrofalowy”.
- Górny rząd: komputer PC, Pulse Streamer 8/2, generator SRS SG386.
- Środkowy rząd: laser z modulatorem, próbka diamentu NV, tor mikrofalowy z bramką i anteną.
- Dolny rząd: zasilacz HMP4040, fotodetektor, oscyloskop DSO-X3034.
- Każde urządzenie jako osobny blok z nazwą i opisem portów. Wewnątrz bloku toru MW pokaż bramkę/modulator oraz antenę jako dwa podbloki.
- Strzałki prowadź pod kątem prostym, ogranicz przecięcia i umieść opisy przy odpowiednich przewodach.
- Połączenia komputerowe: szare linie przerywane. TTL i synchronizacja: pomarańczowe. I/Q: fioletowe. Mikrofale RF: niebieskie. Światło i fluorescencja: zielone. Analogowy sygnał detektora: turkusowe.
- Dodaj legendę kolorów. Nie używaj zielonych kontrolek sugerujących sprawdzoną łączność.

## Bloki i dokładne etykiety

### Komputer PC — NV Lab

GUI, konfiguracja eksperymentu, przesyłanie sekwencji, odczyt i zapis danych.

### Pulse Streamer 8/2

- LAN: `192.168.0.5`.
- D0: wyzwalanie oscyloskopu.
- D1: bramka mikrofal MW.
- D3: bramka lasera, aktywna stanem niskim.
- A0: sygnał I.
- A1: sygnał Q.

### Generator mikrofal — SRS SG386

- LAN/VISA: `TCPIP0::192.168.0.6::inst0::INSTR`.
- Wyjście RF: do toru mikrofalowego.
- Wejścia zewnętrznego I/Q: I oraz Q, przy włączonym trybie zewnętrznego I/Q.

### Laser + modulator / bramka optyczna

- Sterowanie TTL z D3.
- Laser ON = 0, laser OFF = 1.
- Wyjście optyczne: wzbudzenie próbki NV.
- Nie przypisuj konkretnego modelu lasera ani modulatora — model aktualnego urządzenia nie jest potwierdzony w konfiguracji.

### Próbka diamentu z centrami NV

Wzbudzenie optyczne + mikrofale → fluorescencja.

### Tor mikrofalowy — bramka / modulator + antena

- Wejście RF z SRS SG386.
- Sterowanie bramką MW z D1, aktywne stanem wysokim.
- Wyjście RF do anteny przy próbce NV.
- Przy wejściu D1 dodaj adnotację „Punkt wpięcia według rzeczywistego toru MW”. Nie rysuj D1 jako potwierdzonego wejścia konkretnego portu SG386.

### Fotodetektor

- Wejście optyczne: fluorescencja próbki.
- Wyjście analogowe: do CH2 oscyloskopu.
- Nie przypisuj konkretnego modelu detektora; aktualna konfiguracja go nie określa.

### Oscyloskop — DSO-X3034

- Numer seryjny: `MY53160630`.
- USB/VISA: `USB0::0x0957::0x17A4::MY53160630::INSTR`.
- CH1: trigger z D0 Pulse Streamera.
- CH2: analogowy sygnał fotodetektora.
- Podkreśl wizualnie rozdzielenie wejścia synchronizacji i wejścia pomiarowego.

### Zasilacz — R&S HMP4040

Blok pomocniczy z opisem „Poza bieżącą pętlą pomiarową; odbiorniki i kanały zasilania do uzupełnienia”. Nie dodawaj przewodów zasilających do wybranych urządzeń, bo ich przypisanie nie wynika z konfiguracji.

## Lista połączeń do narysowania

| Nr | Źródło | Cel | Opis strzałki |
| --- | --- | --- | --- |
| 1 | PC | Pulse Streamer 8/2 | LAN — konfiguracja i sekwencje |
| 2 | PC | SRS SG386 | LAN / VISA — częstotliwość, moc, RF |
| 3 | PC | DSO-X3034 | USB / VISA — sterowanie |
| 4 | DSO-X3034 | PC | USB / VISA — przebiegi i identyfikacja |
| 5 | Pulse Streamer D3 | Bramka lasera / modulatora | TTL — laser ON = 0 |
| 6 | Laser + modulator | Próbka NV | Światło wzbudzające |
| 7 | SRS SG386 RF OUT | Tor MW: bramka / modulator | RF — mikrofale |
| 8 | Pulse Streamer D1 | Tor MW: bramka / modulator | TTL — MW ON = 1 |
| 9 | Pulse Streamer A0 | SRS SG386: wejście I | I — modulacja zewnętrzna |
| 10 | Pulse Streamer A1 | SRS SG386: wejście Q | Q — modulacja zewnętrzna |
| 11 | Tor MW: bramka / modulator | Antena przy próbce | RF |
| 12 | Antena | Próbka NV | Oddziaływanie mikrofalowe |
| 13 | Próbka NV | Fotodetektor | Fluorescencja |
| 14 | Fotodetektor: wyjście analogowe | DSO-X3034 CH2 | Sygnał pomiarowy |
| 15 | Pulse Streamer D0 | DSO-X3034 CH1 | Trigger — zbocze dodatnie |

Połączenie USB między komputerem a oscyloskopem można narysować jako jedną linię dwukierunkową z opisem „USB / VISA — sterowanie i dane”.

## Uwagi pod schematem

- „Mapowanie domyślne aplikacji NV Lab. Rzeczywiste połączenia i porty wymagają potwierdzenia na stanowisku”.
- „Tryby impulsowe: Pulse Streamer synchronizuje akwizycję sygnałem D0 → CH1. CW ODMR: oscyloskop pracuje z wyzwalaniem AUTO”.
- „CH1 jest kanałem wyzwalania; nie zastępuj go wejściem EXT TRIG w tym schemacie”.
- „I/Q dotyczy konfiguracji z włączonym zewnętrznym I/Q. Połączenie D1 zależy od fizycznej realizacji bramkowania toru MW”.

## Źródło mapowania

Konfiguracja projektu: `src/nv_lab/core/odmr.py`, klasa `StationConfig`. Układ bloków odpowiada widokowi stanowiska w `src/nv_lab/ui/help_panel.py`. Oznaczenie oscyloskopu: DSO-X3034, MY53160630, zgodnie z aktualną informacją użytkownika.
