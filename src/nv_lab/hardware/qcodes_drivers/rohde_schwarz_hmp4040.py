"""QCoDeS driver for the Rohde & Schwarz (HAMEG) HMP4040 power supply.

The HMP sends every channel command to the output chosen with ``INST OUTn``.
Each channel parameter therefore selects its output first and restores the
previous selection afterwards; inside ``selected(n)`` the selection is sent
once for the whole block. R&S HMP Series User Manual
(literatura/Rohde_Schwarz_HMP_Series_User_Manual.pdf): selection p. 88,
VOLT/CURR pp. 90–93, APPL p. 93, OUTP pp. 94–95, MEAS p. 101, SYST:ERR p. 105.

Works over VISA (TCPIP, ASRL, USB) and over the HO720 FTDI link from
:mod:`nv_lab.hardware.hameg_usb`.
"""
from contextlib import contextmanager
import math

from qcodes import validators as vals
from qcodes.instrument import ChannelTuple, InstrumentChannel, VisaInstrument

from nv_lab.hardware.qcodes_drivers._transport import instrument_name, transport_timeout_s, visa_resource

OUTPUTS = (1, 2, 3, 4)
MAX_VOLTAGE_V = 32.05
MAX_CURRENT_A = 10.01


def output_number(reply):
    """Output number from an ``INST?`` reply: ``OUT2``, ``OUTP2`` or ``"OUTPut2"``."""
    value = reply.strip().strip('"').upper().replace("OUTPUT", "OUT").replace("OUTP", "OUT")
    if value not in ("OUT1", "OUT2", "OUT3", "OUT4"):
        raise ValueError("HMP4040: nie rozpoznano aktualnie wybranego kanału.")
    return int(value[-1])


def on_off(reply):
    value = reply.strip().upper()
    if value in ("1", "+1", "ON"):
        return True
    if value in ("0", "+0", "OFF"):
        return False
    raise ValueError(f"HMP4040: niepoprawny stan wyjścia {reply.strip()!r}.")


def setpoint_pair(reply):
    """``APPL?`` reply ``6.000,2.000`` as (voltage V, current A)."""
    values = tuple(float(value) for value in reply.strip().split(","))
    if len(values) != 2 or not all(math.isfinite(value) for value in values):
        raise ValueError("HMP4040: niepoprawny odczyt nastaw.")
    return values


class HMP4040Channel(InstrumentChannel):
    """One output, CH1–CH4."""

    def __init__(self, parent, name, channel, **kwargs):
        super().__init__(parent, name, **kwargs)
        self.channel = channel
        self.voltage = self.add_parameter(
            "voltage", label=f"CH{channel} voltage setpoint", unit="V", get_cmd="VOLT?",
            get_parser=float, set_cmd="VOLT {:.3f}", vals=vals.Numbers(0, MAX_VOLTAGE_V))
        self.current = self.add_parameter(
            "current", label=f"CH{channel} current limit", unit="A", get_cmd="CURR?",
            get_parser=float, set_cmd="CURR {:.4f}", vals=vals.Numbers(0, MAX_CURRENT_A))
        self.measured_voltage = self.add_parameter(
            "measured_voltage", label=f"CH{channel} voltage", unit="V", get_cmd="MEAS:VOLT?",
            get_parser=float, set_cmd=False)
        self.measured_current = self.add_parameter(
            "measured_current", label=f"CH{channel} current", unit="A", get_cmd="MEAS:CURR?",
            get_parser=float, set_cmd=False)
        self.output = self.add_parameter(
            "output", label=f"CH{channel} output", get_cmd="OUTP?", get_parser=on_off,
            set_cmd="OUTP {}", set_parser=int, vals=vals.Bool(),
            docstring="Switches this output on or off (OUTP[:STATe]).")
        self.output_selected = self.add_parameter(
            "output_selected", label=f"CH{channel} marked for OUTP:GEN", get_cmd="OUTP:SEL?",
            get_parser=on_off, set_cmd="OUTP:SEL {}", set_parser=int, vals=vals.Bool(),
            docstring="Marks the output for OUTP:GEN, which switches all marked outputs together.")

    # InstrumentChannel passes write/ask straight to the parent; select this output first.
    def write(self, cmd):
        with self.parent.selected(self.channel):
            self.parent.write(cmd)

    def ask(self, cmd):
        with self.parent.selected(self.channel):
            return self.parent.ask(cmd)

    def write_raw(self, cmd):
        with self.parent.selected(self.channel):
            self.parent.write_raw(cmd)

    def ask_raw(self, cmd):
        with self.parent.selected(self.channel):
            return self.parent.ask_raw(cmd)

    def apply(self, voltage, current):
        """Set voltage and current limit in one command (APPL, about 100 ms on the device)."""
        self.voltage.validate(voltage)
        self.current.validate(current)
        self.write(f"APPL {voltage:.3f},{current:.4f}")

    def read_setpoints(self):
        """(voltage setpoint V, current limit A) from one ``APPL?`` query."""
        return setpoint_pair(self.ask("APPL?"))


class RohdeSchwarzHMP4040(VisaInstrument):
    """HMP4040 with four independent outputs; the master switch OUTP:GEN is left out on purpose."""

    default_terminator = "\n"

    def __init__(self, name, address=None, **kwargs):
        kwargs.setdefault("terminator", "\n")
        kwargs.setdefault("device_clear", False)
        super().__init__(name, address, **kwargs)
        self.last_command = None
        self._selection = None
        channels = [HMP4040Channel(self, f"ch{channel}", channel) for channel in OUTPUTS]
        for channel in channels:
            self.add_submodule(channel.short_name, channel)
        self.channels = self.add_submodule(
            "channels", ChannelTuple(self, "channels", HMP4040Channel, channels))

    @classmethod
    def from_resource(cls, resource, *, timeout=None, name=None):
        """Wrap an opened VISA resource or the HO720 link from ``hameg_usb``."""
        return cls(name or instrument_name("hmp4040"), resource=visa_resource(resource),
                   timeout=transport_timeout_s(resource) if timeout is None else timeout)

    def write_raw(self, cmd):
        self.last_command = cmd
        super().write_raw(cmd)

    def channel(self, number) -> HMP4040Channel:
        if type(number) is not int or number not in OUTPUTS:
            raise ValueError("HMP4040: kanał 1…4.")
        return self.submodules[f"ch{number}"]

    def identify(self):
        """``*IDN?``; raises ValueError for any device other than an HMP4040."""
        identity = self.ask("*IDN?").strip()
        fields = identity.split(",")
        if len(fields) < 2 or "HMP4040" not in fields[1].upper():
            raise ValueError(f"Oczekiwano HMP4040, otrzymano: {identity}")
        return identity

    def system_error(self):
        return self.ask("SYST:ERR?").strip()

    def selected_output(self):
        return output_number(self.ask("INST?"))

    @contextmanager
    def selected(self, channel, *, confirm=True):
        """Select one output for the block and restore the previous selection afterwards.

        With ``confirm`` the selection is read back before the block runs. A
        nested block for the output already selected sends nothing.
        """
        self.channel(channel)
        if self._selection == channel:
            yield
            return
        previous = self.selected_output()
        outer = self._selection
        try:
            self.write(f"INST OUT{channel}")
            self._selection = channel
            if confirm and self.selected_output() != channel:
                raise RuntimeError(f"HMP4040: wybór CH{channel} nie został potwierdzony.")
            yield
        finally:
            self._selection = outer
            self.write(f"INST OUT{previous}")
