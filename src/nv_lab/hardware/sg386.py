from contextlib import contextmanager
import math
from uuid import uuid4

from qcodes.instrument import VisaInstrument
from qcodes.validators import Numbers, Ints, Enum


def open_sg386(manager, address, timeout_s):
    address = address.strip()
    if "::" not in address:
        address = f"TCPIP0::{address}::5025::SOCKET"
    resource = manager.open_resource(address, open_timeout=round(timeout_s * 1000))
    try:
        resource.read_termination = resource.write_termination = "\n"
        resource.timeout = round(timeout_s * 1000)
        identity = resource.query("*IDN?").strip()
        if len(identity.split(",")) < 2 or identity.split(",")[1].strip().upper() != "SG386":
            raise ValueError(f"To nie jest SG386: {identity}")
        return SG386(f"sg386_{uuid4().hex}", resource=resource, timeout=timeout_s, device_clear=False), identity
    except Exception:
        resource.close()
        raise


class SG386(VisaInstrument):
    """ Sterownik do generatora SG386, po sieci lokalnej"""

    def __init__(self, name: str, address: str | None = None, **kwargs):
        super().__init__(name=name, address=address, terminator="\n", **kwargs)

        #czestotliwosc
        self.add_parameter(
            "freq",
            label="Frequency",
            unit="Hz",
            get_cmd="FREQ?",
            set_cmd="FREQ {:.3f}",
            get_parser=float,
            vals=Numbers(2e9, 3e9) #ograniczamy zakres do mozliwosci toru pomiarowego
        )

        self.add_parameter(
            "power",
            label="Power",
            unit="dBm",
            get_cmd="AMPR?",
            set_cmd="AMPR {:.1f}",
            get_parser=float,
            vals=Numbers(-50, -10) #ograniczamy zakres do mozliwosci toru pomiarowego
        )

    def identify(self):
        identity = self.ask("*IDN?").strip()
        fields = identity.split(",")
        if len(fields) < 2 or fields[1].strip().upper() != "SG386":
            raise ValueError(f"Oczekiwano SG386, otrzymano: {identity}")
        return identity

    def configure(self, frequency_hz, power_dbm):
        self.freq.validate(frequency_hz)
        self.power.validate(power_dbm)
        iq = bool(getattr(self, "cw_iq_mode", False))
        if iq:
            self.write("TYPE 6")
            self.write("QFNC 5")
        self.write(f"MODL {int(iq)}")
        self.freq.set(frequency_hz)
        self.power.set(power_dbm)
        if abs(self.freq.get() - frequency_hz) > 1:
            raise RuntimeError("SG386: odczyt częstotliwości nie zgadza się z żądaniem.")
        if abs(self.power.get() - power_dbm) > 0.11:
            raise RuntimeError("SG386: odczyt mocy nie zgadza się z żądaniem.")
        if self.ask("MODL?").strip() != str(int(iq)):
            raise RuntimeError("SG386: nie potwierdzono ustawienia modulacji.")
        if iq and (self.ask("TYPE?").strip() != "6" or self.ask("QFNC?").strip() != "5"):
            raise RuntimeError("SG386: nie potwierdzono zewnętrznego I/Q.")

    def set_output(self, enabled):
        expected = int(bool(enabled))
        self.write(f"ENBR {expected}")
        if int(self.ask("ENBR?").strip()) != expected:
            raise RuntimeError("SG386: nie potwierdzono stanu wyjścia RF.")

    def disable_output(self):
        self.set_output(False)

    @contextmanager
    def modulation_ramp(self, rate_hz):
        """Drive MODULATION OUT with the internal ramp while the RF output is off."""
        if not math.isfinite(rate_hz) or not 1 <= rate_hz <= 120:
            raise ValueError("Tempo rampy SG386 musi mieścić się w zakresie 1–120 Hz.")
        self.disable_output()
        mode = int(self.ask("TYPE?"))
        enabled = int(self.ask("MODL?"))
        sweep_commands = {"SFNC": 1, "SRAT": rate_hz, "SDEV": 1e6}
        original = {command: float(self.ask(f"{command}?")) for command in sweep_commands}
        try:
            self.write("MODL 0")
            self.write("TYPE 3")
            for command, value in sweep_commands.items():
                self.write(f"{command} {value:.12g}")
            self.write("MODL 1")
            requested = {"TYPE": 3, **sweep_commands, "MODL": 1, "ENBR": 0}
            for command, value in requested.items():
                if not math.isclose(float(self.ask(f"{command}?")), value, rel_tol=1e-6, abs_tol=1e-6):
                    raise RuntimeError(f"SG386: nie potwierdzono ustawienia {command} dla rampy.")
            yield
        finally:
            self.write("MODL 0")
            for command, value in original.items():
                self.write(f"{command} {value:.12g}")
            self.write(f"TYPE {mode}")
            self.write(f"MODL {enabled}")
