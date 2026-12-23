# Architektura referencyjna

## Stan implementacji — 23.12.2026

`ui/main_window.py` i `ui/acquisition.py` obsługują interfejs oraz wątek Qt.
Silniki `experiments/cw_odmr.py` i `experiments/pulsed.py` uruchamiają pomiary
przez adaptery urządzeń albo `hardware/simulators.py`. Konfiguracje i rekordy
zawierają `core/odmr.py` oraz `core/pulsed.py`. `experiments/storage.py` zapisuje
dziennik JSONL, surowe przebiegi JSON i podsumowanie CSV. Połączenia i pomiary
są uruchamiane wyłącznie na żądanie operatora lub przez CLI.

CW używa lasera ciągłego, parowanych RF OFF/ON oraz AUTO trigger oscyloskopu.
QCoDeS obsługuje generator SG386, a dane są zapisywane w jawnym formacie
JSON/CSV/JSONL. `core/magnetics.py` oblicza projekcje pola z rezonansów,
`core/field_calibration.py` dopasowuje wspólny model spin-1 do widm w funkcji
prądu cewki. Interpretacja wyników wykorzystuje również `core/rabi.py`
i `campaign_analysis.py`.

Procedury `finally` wyłączają RF i bramki lasera/MW oraz zamykają sesje.
`hardware/coil_guard.py` jest niezależnym procesem nadzorującym HMP4040.
Kontroluje prąd, ograniczone okna zasilania oraz rezystancję uzwojenia,
wyłącza cewkę i potwierdza odczyt OFF. Kampania z 22.12.2026 potwierdziła
działanie wszystkich pięciu trybów, maksymalny odczyt 2,98 A i końcowy OFF.

Pulsed ODMR, Rabi, T1 i T2 echo używają `experiments/pulsed.py` i wspólnego
`core/pulsed.py` do konfiguracji, kompilowania oraz okien integracji.
Ten sam silnik wywołuje symulatory albo adaptery. GUI renderuje wynik tego
samego kompilatora; starsze `core/sequences.py` pozostaje edukacyjnym wariantem
używanym przez stare `--demo`, z odmienną historyczną definicją τ.
T2 przełącza fazę ostatniego π/2 poprzez znak I; T1/Pulsed ODMR rezerwują
stały slot π w referencji. Oscyloskop jest uruchamiany przez RUN, po którym
Pulse Streamer wysyła serię z triggerem D0. Świeży trigger TER, liczba
uśrednień COUN i preambuła WORD/LSBF są sprawdzane przed przyjęciem punktu.
Szczegóły i ograniczenia: [CZASY_I_WALIDACJA.md](CZASY_I_WALIDACJA.md).

### Diagram implementacji

```mermaid
flowchart TD
    GUI[PySide6 GUI] --> Worker[AcquisitionWorker / Qt]
    CLI[CLI measurement / field_campaign] --> Engine[Silnik pomiarowy CW lub impulsowy]
    Worker --> Engine
    GUI --> Campaign[FieldScanDialog / proces kampanii]
    Campaign --> CLI
    Engine --> Compiler[Konfiguracja i kompilator sekwencji]
    Engine --> Ports[Porty urządzeń]
    Ports --> SG[SG386 / QCoDeS i VISA]
    Ports --> Scope[DSO-X3034A / VISA]
    Ports --> PS[Pulse Streamer / JSON-RPC]
    Ports --> SIM[Symulatory]
    CLI --> Guard[Niezależny CoilGuard]
    Guard --> PSU[HMP4040 / HO720 D2XX]
    Engine --> Storage[JSON / CSV / JSONL]
    Guard --> Storage
    Storage --> Analysis[Fit i kalibracja pola]
    Analysis --> GUI
    Analysis --> Report[Raport PDF i CSV]
```

**Dlaczego**: eksperymenty i GUI nie powinny znać komend SCPI; sterowniki nie powinny znać semantyki T1. Kompilator sekwencji musi dać się testować bez aparatury.

## Kontrakty warstw
- `ExperimentConfig` — walidowane, jawne jednostki nanosekund i megaherców.
- `PulsePattern` — lista `(czas_ns, poziom)` oraz globalny czas trwania; osobne znaczenie poziomu logicznego i fizycznego lasera.
- `PulseBackend` — `upload(sequence)`, `start(repetitions)`, `status()`, `safe_stop()` po weryfikacji API.
- `MicrowaveSource` — `frequency_hz`, `power_dbm`, `output_enabled`, bez sekwencji operacji wpisanych na stałe w GUI.
- `Acquirer` — `arm()`, `fetch_waveform()` zwraca próbki, krok czasowy i kalibrację napięcia.
- `DatasetWriter` — zapis surowych danych, metadanych, parametry analizy.

## Schemat T1 i pomiar różnicowy
A: laser initialization → bez π → zmienne τ → readout.
B: laser initialization → π → zmienne τ → readout.
Po każdym punkcie zapisz A i B osobno, dopiero potem ich różnicę. Trzeba uzgodnić z promotorem definicję t=0 i pozycję π wobec τ; przykładowy kompilator umieszcza π na początku τ, a bez-π używa identycznego okna czasowego.

## Zatrzymanie
Zatrzymanie sprzętu nie może być wyłącznie flagą GUI. Projekt wymaga stanu bezpiecznego potwierdzonego dla laserowego TTL i mikrofal, a także `finally` przy przerwaniu / błędzie.
