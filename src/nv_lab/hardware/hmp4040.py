"""HMP4040 readback and explicit independent-coil control (R&S HMP manual 04).

Every command goes through the QCoDeS driver
:class:`nv_lab.hardware.qcodes_drivers.RohdeSchwarzHMP4040`; this module adds the
error-queue check after each setting and the readback of every new state.
"""
from dataclasses import dataclass
import math


MAX_COIL_CURRENT_A = 0.300
MAX_COIL_SETPOINT_A = MAX_COIL_CURRENT_A
MAX_COIL_RESISTANCE_OHM = 0.900


def resistance_limit_reached(state):
    """Compare the live terminal voltage and current, including lead resistance."""
    return (state.enabled and abs(state.current_a) > 0 and
            abs(state.voltage_v) >= MAX_COIL_RESISTANCE_OHM * abs(state.current_a) - 1e-12)


@dataclass(frozen=True)
class CoilSettings:
    address: str = ""
    channels: tuple[int, int, int] = (1, 2, 3)
    baud_rate: int = 9600
    handshake: bool = False
    calibration_mt_per_a: tuple | None = None
    connected_channels: tuple[int, ...] | None = None
    max_current_a: float = MAX_COIL_SETPOINT_A
    resistance_ohm: float | None = None
    geometry_factor_mt_per_a: float | None = None
    max_voltage_v: float = 32.
    odmr_projection_factor_mt_per_a: float | None = None
    odmr_magnitude_factor_mt_per_a: float | None = None
    odmr_magnitude_method: str = ""

    def __post_init__(self):
        object.__setattr__(self, "channels", tuple(self.channels))
        if self.calibration_mt_per_a is not None:
            object.__setattr__(self, "calibration_mt_per_a", tuple(tuple(row) for row in self.calibration_mt_per_a))
        if self.connected_channels is not None:
            object.__setattr__(self, "connected_channels", tuple(self.connected_channels))
        self.validate()
        # Older station files allow up to 2.98 A. Never carry that into a new session.
        object.__setattr__(self, "max_current_a", self.safe_current_limit_a)

    @property
    def active_channels(self):
        return self.channels if self.connected_channels is None else self.connected_channels

    @property
    def safe_current_limit_a(self):
        return min(self.max_current_a, MAX_COIL_SETPOINT_A)

    def validate(self):
        if not isinstance(self.address, str):
            raise ValueError("Niepoprawny adres zasilacza.")
        if len(self.channels) != 3 or len(set(self.channels)) != 3 or any(type(c) is not int or c not in range(1, 5) for c in self.channels):
            raise ValueError("Przypisz trzem cewkom różne kanały HMP4040 (1–4).")
        if self.baud_rate not in (4800, 9600, 19200, 38400, 57600, 115200) or type(self.handshake) is not bool:
            raise ValueError("Niepoprawne parametry portu szeregowego HMP4040.")
        matrix = self.calibration_mt_per_a
        if matrix is not None and (len(matrix) != 3 or any(len(row) != 3 or not all(math.isfinite(x) for x in row) for row in matrix)):
            raise ValueError("Macierz kalibracji cewek musi zawierać 3×3 skończonych wartości mT/A.")
        if len(set(self.active_channels)) != len(self.active_channels) or any(type(c) is not int or c not in self.channels for c in self.active_channels):
            raise ValueError("Wskaż podłączone kanały spośród przypisanych cewek.")
        if not math.isfinite(self.max_current_a) or not 0 < self.max_current_a <= 10:
            raise ValueError("Maksymalny prąd cewek musi mieścić się w zakresie 0…10 A.")
        if not math.isfinite(self.max_voltage_v) or not 0 < self.max_voltage_v <= 32.:
            raise ValueError("Maksymalne napięcie cewek musi mieścić się w zakresie 0…32 V.")
        if not isinstance(self.odmr_magnitude_method,str):
            raise ValueError("Niepoprawny opis metody kalibracji pola.")
        for value in (self.resistance_ohm, self.geometry_factor_mt_per_a,
                      self.odmr_projection_factor_mt_per_a, self.odmr_magnitude_factor_mt_per_a):
            if value is not None and (not math.isfinite(value) or value <= 0):
                raise ValueError("Rezystancja i współczynnik pola cewki muszą być dodatnie.")


@dataclass(frozen=True)
class CoilReading:
    channel: int
    voltage_limit_v: float
    current_limit_a: float
    voltage_v: float
    current_a: float
    enabled: bool


def resource_address(address):
    address = address.strip()
    if not address:
        raise ValueError("Podaj adres VISA HMP4040.")
    if address.upper().startswith("COM") and address[3:].isdigit():
        return f"ASRL{address[3:]}::INSTR"
    return address if "::" in address else f"TCPIP0::{address}::5025::SOCKET"


def _driver(device):
    from nv_lab.hardware.qcodes_drivers.rohde_schwarz_hmp4040 import RohdeSchwarzHMP4040

    return device if isinstance(device, RohdeSchwarzHMP4040) else RohdeSchwarzHMP4040.from_resource(device)


class HMP4040Monitor:
    """Reads voltage and current of one output and restores the operator's channel selection."""

    confirm_selection = False

    def __init__(self, device):
        """``device``: an opened RohdeSchwarzHMP4040, or a VISA resource or HO720 link to wrap in one.

        A wrapped transport belongs to the driver from then on: QCoDeS closes it
        when the driver is closed or garbage-collected.
        """
        self.instrument = _driver(device)

    def identify(self):
        return self.instrument.identify()

    def selected_channel(self, channel):
        return self.instrument.selected(channel, confirm=self.confirm_selection)

    def read_channel(self, channel):
        with self.selected_channel(channel):
            output = self.instrument.channel(channel)
            voltage = output.measured_voltage()
            current = output.measured_current()
            if not math.isfinite(voltage) or not math.isfinite(current):
                raise ValueError("HMP4040: niepoprawny odczyt.")
            return {"channel": channel, "voltage_v": voltage, "current_a": current}

    def close(self):
        self.instrument.close()


class HMP4040Controller(HMP4040Monitor):
    confirm_selection = True

    def _checked(self, action, *arguments):
        action(*arguments)
        command = self.instrument.last_command
        response = self.instrument.system_error()
        if int(response.split(",", 1)[0]) != 0:
            raise RuntimeError(f"HMP4040 — {command}: {response}")

    def _read_selected(self, channel):
        output = self.instrument.channel(channel)
        voltage_limit, current_limit = output.read_setpoints()
        voltage = output.measured_voltage()
        current = output.measured_current()
        enabled = output.output()
        if not all(math.isfinite(x) for x in (voltage_limit, current_limit, voltage, current)):
            raise ValueError("HMP4040: niepoprawny odczyt nastaw lub wyjścia.")
        return CoilReading(channel, voltage_limit, current_limit, voltage, current, enabled)

    def read_state(self, channel):
        with self.selected_channel(channel):
            return self._read_selected(channel)

    def output_selected(self, channel):
        """Whether the output is marked for the common switch OUTP:GEN."""
        with self.selected_channel(channel):
            return self.instrument.channel(channel).output_selected()

    def apply(self, channel, current_a, voltage_v):
        if channel == 4 and current_a > MAX_COIL_SETPOINT_A:
            raise ValueError("CH4: maksymalna nastawa cewki to 0,300 A.")
        if not math.isfinite(current_a) or not math.isfinite(voltage_v) or not 0 <= current_a <= 10 or not 0 <= voltage_v <= 32:
            raise ValueError("HMP4040: prąd 0–10 A, napięcie 0–32 V.")
        with self.selected_channel(channel):
            self._checked(self.instrument.channel(channel).apply, voltage_v, current_a)
            state = self._read_selected(channel)
            if not math.isclose(state.current_limit_a, current_a, abs_tol=.0011) or not math.isclose(state.voltage_limit_v, voltage_v, abs_tol=.0011):
                raise RuntimeError(f"HMP4040 CH{channel}: nastawa różni się od odczytu z urządzenia.")
            return state

    def set_output(self, channel, enabled):
        if type(enabled) is not bool:
            raise ValueError("Stan wyjścia musi być logiczny.")
        with self.selected_channel(channel):
            output = self.instrument.channel(channel).output
            try:
                if enabled and channel == 4:
                    _, limit = self.instrument.channel(channel).read_setpoints()
                    if not 0 <= limit <= MAX_COIL_SETPOINT_A:
                        raise RuntimeError("CH4: przed włączeniem ustaw limit do 0,300 A.")
                self._checked(output, enabled)
                state = self._read_selected(channel)
                if state.enabled != enabled:
                    raise RuntimeError(f"HMP4040 CH{channel}: nie potwierdzono stanu wyjścia.")
                return state
            except Exception as exc:
                if enabled:
                    try:
                        self._checked(output, False)
                    except Exception as failure:
                        raise RuntimeError(f"{exc}; ponowne wyłączenie CH{channel}: {failure}") from exc
                raise

    def disable_coils(self, channels):
        errors = []
        for channel in channels:
            try:
                self.set_output(channel, False)
            except Exception as exc:
                errors.append(f"CH{channel}: {exc}")
        if errors:
            raise RuntimeError("\n".join(errors))


def open_hmp(manager, settings, timeout_s):
    address = resource_address(settings.address)
    timeout_ms = round(timeout_s*1000)
    if address.upper().startswith("FTDI::"):
        from nv_lab.hardware.hameg_usb import HamegUSBResource
        fields = address.split("::")
        if len(fields) != 3 or fields[-1].upper() != "INSTR":
            raise ValueError("Adres HO720 powinien mieć postać FTDI::numer::INSTR.")
        resource = HamegUSBResource(fields[1], timeout_ms)
    else:
        resource = manager.open_resource(address, open_timeout=timeout_ms)
    try:
        if not address.upper().startswith("FTDI::"):
            resource.timeout = timeout_ms
        if address.upper().startswith("ASRL"):
            from pyvisa.constants import ControlFlow, Parity, StopBits
            resource.baud_rate = settings.baud_rate
            resource.data_bits = 8
            resource.parity = Parity.none
            resource.stop_bits = StopBits.one
            resource.flow_control = ControlFlow.rts_cts if settings.handshake else ControlFlow(0)
        instrument = _driver(resource)
    except Exception:
        resource.close()
        raise
    try:
        controller = HMP4040Controller(instrument)
        identity = controller.identify()
        return controller, identity
    except Exception:
        instrument.close()
        raise


def discover_hmp(manager, settings, excluded=()):
    from nv_lab.hardware.hameg_usb import hameg_usb_addresses

    def normalized(address):
        return address.upper().replace("::0::INSTR", "::INSTR")

    excluded = {normalized(address) for address in excluded if address}
    found = []
    for address in (*manager.list_resources(), *hameg_usb_addresses()):
        if normalized(address) in excluded or address.upper().endswith("::INTFC"):
            continue
        try:
            candidate = CoilSettings(address, settings.channels, settings.baud_rate, settings.handshake)
            controller, identity = open_hmp(manager, candidate, 1.0)
            controller.close()
            found.append((address, identity))
        except Exception:
            continue
    return found
