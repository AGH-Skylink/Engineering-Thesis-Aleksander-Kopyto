"""QCoDeS driver for Keysight (Agilent) InfiniiVision 2000/3000 X oscilloscopes.

Used with the DSO-X 3034A of the station; the DSO-X 2014A shares the command
set. Command forms and ranges follow the InfiniiVision 3000 X-Series
Programmer's Guide (literatura/Keysight_3000X_Programming_Guide.pdf):
channels pp. 282–294, acquisition pp. 244–253, timebase pp. 903–906,
trigger pp. 922–941, waveform transfer pp. 1005–1006. The waveform preamble
is decoded by :func:`nv_lab.hardware.infiniivision_format.decode_waveform`.

The driver sends commands and converts replies. The order of commands and
the checks of a measurement belong to
:class:`nv_lab.hardware.dsox2014a.InfiniiVisionScope`.
"""
from qcodes import validators as vals
from qcodes.instrument import ChannelTuple, InstrumentChannel, VisaInstrument
from qcodes.parameters import create_on_off_val_mapping

from nv_lab.hardware.infiniivision_format import decode_waveform, scope_model, scpi_exponent
from nv_lab.hardware.qcodes_drivers._transport import instrument_name, transport_timeout_s, visa_resource

ANALOG_CHANNELS = (1, 2, 3, 4)
SOURCES = tuple(f"CHAN{channel}" for channel in ANALOG_CHANNELS)
ON_OFF = create_on_off_val_mapping(on_val=1, off_val=0)


class InfiniiVisionChannel(InstrumentChannel):
    """One analog input, CH1–CH4."""

    def __init__(self, parent, name, channel, **kwargs):
        super().__init__(parent, name, **kwargs)
        self.channel = channel
        prefix = f":CHAN{channel}"
        self.display = self.add_parameter(
            "display", label=f"CH{channel} display", get_cmd=f"{prefix}:DISP?",
            set_cmd=f"{prefix}:DISP {{}}", val_mapping=ON_OFF)
        self.coupling = self.add_parameter(
            "coupling", label=f"CH{channel} coupling", get_cmd=f"{prefix}:COUP?",
            set_cmd=f"{prefix}:COUP {{}}", vals=vals.Enum("AC", "DC"))
        self.impedance = self.add_parameter(
            "impedance", label=f"CH{channel} input impedance", get_cmd=f"{prefix}:IMP?",
            set_cmd=f"{prefix}:IMP {{}}", vals=vals.Enum("ONEM", "FIFT"),
            docstring="ONEM = 1 MΩ, FIFT = 50 Ω.")
        self.scale = self.add_parameter(
            "scale", label=f"CH{channel} scale", unit="V/div", get_cmd=f"{prefix}:SCAL?",
            get_parser=float, set_cmd=f"{prefix}:SCAL {{:.12g}}", vals=vals.Numbers(1e-6, 1e4))
        self.offset = self.add_parameter(
            "offset", label=f"CH{channel} offset", unit="V", get_cmd=f"{prefix}:OFFS?",
            get_parser=float, set_cmd=f"{prefix}:OFFS {{:.12g}}", vals=vals.Numbers(-1e4, 1e4),
            docstring="Voltage at the centre of the screen.")
        self.vertical_range = self.add_parameter(
            "vertical_range", label=f"CH{channel} range", unit="V", get_cmd=f"{prefix}:RANG?",
            get_parser=float, set_cmd=f"{prefix}:RANG {{:.12g}}", vals=vals.Numbers(1e-6, 1e5),
            docstring="Full vertical range, eight divisions.")
        self.probe = self.add_parameter(
            "probe", label=f"CH{channel} probe attenuation", get_cmd=f"{prefix}:PROB?",
            get_parser=float, set_cmd=f"{prefix}:PROB {{:.12g}}", vals=vals.Numbers(1e-3, 1e4))
        self.trigger_level = self.add_parameter(
            "trigger_level", label=f"CH{channel} trigger level", unit="V",
            get_cmd=f":TRIG:EDGE:LEV? CHAN{channel}", get_parser=float,
            set_cmd=self._set_trigger_level, vals=vals.Numbers(-1e3, 1e3),
            docstring="Edge trigger level of this channel, also when it is not the trigger source.")

    def _set_trigger_level(self, value):
        self.write(f":TRIG:EDGE:LEV {scpi_exponent(value)},CHAN{self.channel}")


class KeysightInfiniiVision(VisaInstrument):
    """InfiniiVision X oscilloscope: four analog channels, timebase, edge trigger, waveform transfer."""

    default_terminator = "\n"

    def __init__(self, name, address=None, **kwargs):
        kwargs.setdefault("terminator", "\n")
        # No device clear on connect, as in the acquisition procedures so far.
        kwargs.setdefault("device_clear", False)
        super().__init__(name, address, **kwargs)
        self.visa_handle.chunk_size = 1024 * 1024
        self.model = None
        self.last_command = None

        channels = [InfiniiVisionChannel(self, f"ch{channel}", channel) for channel in ANALOG_CHANNELS]
        for channel in channels:
            self.add_submodule(channel.short_name, channel)
        self.channels = self.add_submodule(
            "channels", ChannelTuple(self, "channels", InfiniiVisionChannel, channels))

        self.time_mode = self.add_parameter(
            "time_mode", label="Timebase mode", get_cmd=":TIM:MODE?", set_cmd=":TIM:MODE {}",
            vals=vals.Enum("MAIN", "WIND", "XY", "ROLL"))
        self.time_range = self.add_parameter(
            "time_range", label="Time range", unit="s", get_cmd=":TIM:RANG?", get_parser=float,
            set_cmd=":TIM:RANG {:.12g}", vals=vals.Numbers(1e-12, 1e4),
            docstring="Full horizontal range, ten divisions.")
        self.time_reference = self.add_parameter(
            "time_reference", label="Time reference", get_cmd=":TIM:REF?", set_cmd=":TIM:REF {}",
            vals=vals.Enum("LEFT", "CENT", "RIGH"))
        self.time_delay = self.add_parameter(
            "time_delay", label="Trigger delay", unit="s", get_cmd=":TIM:DEL?", get_parser=float,
            set_cmd=":TIM:DEL {:.12g}", vals=vals.Numbers(-1e3, 1e3))

        self.trigger_mode = self.add_parameter(
            "trigger_mode", label="Trigger mode", get_cmd=":TRIG:MODE?", set_cmd=":TRIG:MODE {}",
            vals=vals.Enum("EDGE", "GLIT", "PATT", "TV"))
        self.trigger_sweep = self.add_parameter(
            "trigger_sweep", label="Trigger sweep", get_cmd=":TRIG:SWE?", set_cmd=":TRIG:SWE {}",
            vals=vals.Enum("AUTO", "NORM"),
            docstring="AUTO also captures without a trigger; NORM waits for a trigger.")
        self.trigger_source = self.add_parameter(
            "trigger_source", label="Edge trigger source", get_cmd=":TRIG:EDGE:SOUR?",
            set_cmd=":TRIG:EDGE:SOUR {}", vals=vals.Enum(*SOURCES, "EXT", "LINE"))
        self.trigger_slope = self.add_parameter(
            "trigger_slope", label="Edge trigger slope", get_cmd=":TRIG:EDGE:SLOP?",
            set_cmd=":TRIG:EDGE:SLOP {}", vals=vals.Enum("POS", "NEG", "EITH", "ALT"))
        self.trigger_level = self.add_parameter(
            "trigger_level", label="Edge trigger level", unit="V", get_cmd=":TRIG:EDGE:LEV?",
            get_parser=float, set_cmd=":TRIG:EDGE:LEV {:.12g}", vals=vals.Numbers(-1e3, 1e3),
            docstring="Level of the current trigger source; each channel also has its own trigger_level.")

        self.acquisition_type = self.add_parameter(
            "acquisition_type", label="Acquisition type", get_cmd=":ACQ:TYPE?", set_cmd=":ACQ:TYPE {}",
            vals=vals.Enum("NORM", "AVER", "HRES", "PEAK"))
        self.acquisition_count = self.add_parameter(
            "acquisition_count", label="Averages", get_cmd=":ACQ:COUN?", get_parser=int,
            set_cmd=":ACQ:COUN {:d}", vals=vals.Ints(2, 65536))

        self.waveform_source = self.add_parameter(
            "waveform_source", label="Waveform source", get_cmd=":WAV:SOUR?", set_cmd=":WAV:SOUR {}",
            vals=vals.Enum(*SOURCES))
        self.waveform_format = self.add_parameter(
            "waveform_format", label="Waveform format", get_cmd=":WAV:FORM?", set_cmd=":WAV:FORM {}",
            vals=vals.Enum("BYTE", "WORD", "ASC"))
        self.waveform_byte_order = self.add_parameter(
            "waveform_byte_order", label="WORD byte order", get_cmd=":WAV:BYT?", set_cmd=":WAV:BYT {}",
            vals=vals.Enum("LSBF", "MSBF"))
        self.waveform_unsigned = self.add_parameter(
            "waveform_unsigned", label="Unsigned codes", get_cmd=":WAV:UNS?", set_cmd=":WAV:UNS {}",
            val_mapping=ON_OFF)
        self.waveform_points_mode = self.add_parameter(
            "waveform_points_mode", label="Points mode", get_cmd=":WAV:POIN:MODE?",
            set_cmd=":WAV:POIN:MODE {}", vals=vals.Enum("NORM", "MAX", "RAW"))
        self.waveform_points = self.add_parameter(
            "waveform_points", label="Points to transfer", get_cmd=":WAV:POIN?", get_parser=int,
            set_cmd=":WAV:POIN {:d}", vals=vals.Ints(100, 8_000_000),
            docstring="The manual lists 100, 250, 500 and 1000 for NORM; MAX and RAW go up to 8 000 000.")
        self.waveform_count = self.add_parameter(
            "waveform_count", label="Acquisitions in the record", get_cmd=":WAV:COUN?", get_parser=int,
            set_cmd=False)

    @classmethod
    def from_resource(cls, resource, *, timeout=None, name=None):
        """Wrap an opened VISA resource or another transport with write/query/close."""
        return cls(name or instrument_name("infiniivision"), resource=visa_resource(resource),
                   timeout=transport_timeout_s(resource) if timeout is None else timeout)

    def write_raw(self, cmd):
        self.last_command = cmd
        super().write_raw(cmd)

    def channel(self, number) -> InfiniiVisionChannel:
        if number not in ANALOG_CHANNELS:
            raise ValueError("Oscyloskop: kanał 1…4.")
        return self.submodules[f"ch{number}"]

    def identify(self):
        """``*IDN?``; raises ValueError for a model other than DSO-X 3034(A) or 2014A."""
        identity = self.ask("*IDN?").strip()
        self.model = scope_model(identity)
        return identity

    def system_error(self):
        """The oldest entry of the error queue, e.g. ``0,"No error"``."""
        return self.ask(":SYST:ERR?").strip()

    def run(self):
        self.write(":RUN")

    def stop(self):
        self.write(":STOP")

    def digitize(self, *channels):
        """One fresh acquisition of the given channels; the scope stops afterwards."""
        self.write(":DIG " + ",".join(f"CHAN{self.channel(number).channel}" for number in channels))

    def operation_complete(self, timeout_ms=None):
        """``*OPC?``; a longer timeout for this query only, e.g. for a long average."""
        if timeout_ms is None:
            return self.ask("*OPC?").strip() == "1"
        normal = self.visa_handle.timeout
        try:
            self.visa_handle.timeout = timeout_ms
            return self.ask("*OPC?").strip() == "1"
        finally:
            self.visa_handle.timeout = normal

    def trigger_event(self):
        """``:TER?``: whether a trigger occurred since the last query; reading clears it."""
        return int(self.ask(":TER?")) == 1

    def read_setup(self, channel):
        """Vertical and horizontal settings as replied, kept as text for the data files."""
        prefix = f":CHAN{self.channel(channel).channel}"
        return {key: self.ask(command).strip() for key, command in (
            ("probe", f"{prefix}:PROB?"), ("range_v", f"{prefix}:RANG?"),
            ("scale_v_div", f"{prefix}:SCAL?"), ("offset_v", f"{prefix}:OFFS?"),
            ("time_range_s", ":TIM:RANG?"))}

    def read_waveform(self, channel, *, word=False, averaged=False):
        """Preamble and BYTE or WORD codes of the current waveform source, decoded to volts.

        ``channel`` only labels the result: the source is set by ``waveform_source``.
        """
        preamble = self.ask(":WAV:PRE?")
        self.visa_log.debug("Querying binary: :WAV:DATA?")
        codes = self.visa_handle.query_binary_values(
            ":WAV:DATA?", datatype="H" if word else "B", is_big_endian=False,
            container=list, expect_termination=True)
        return decode_waveform(preamble, codes, channel, word=word, averaged=averaged)

    def read_ascii_waveform(self):
        """Volts of the current source in ASCii format, for comparing with the WORD scaling."""
        self.visa_log.debug("Querying ASCII values: :WAV:DATA?")
        return self.visa_handle.query_ascii_values(":WAV:DATA?", container=list)


def open_infiniivision(manager, address, timeout_s):
    """Open the scope through a shared PyVISA resource manager; nothing is sent yet."""
    resource = manager.open_resource(address.strip(), open_timeout=round(timeout_s * 1000))
    try:
        return KeysightInfiniiVision.from_resource(resource, timeout=timeout_s)
    except Exception:
        resource.close()
        raise
