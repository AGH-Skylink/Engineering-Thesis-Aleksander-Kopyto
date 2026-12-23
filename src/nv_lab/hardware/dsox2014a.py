"""InfiniiVision DSO-X 2014A/3034A captures and preamble calibration.

Keysight 2000 X-Series Programmer's Guide: pp. 177, 737, 744–745, 755.
"""
import math
import logging
import time
from nv_lab.core.odmr import CW_AVERAGED_TIME_RANGE_S, Waveform
from nv_lab.core.ports import PulsedAcquisitionIncomplete

SUPPORTED_MODELS={'DSOX2014A':'DSO-X 2014A','DSOX3034':'DSO-X3034','DSOX3034A':'DSO-X 3034A'}
logger = logging.getLogger(__name__)


def recoverable_visa_error(error):
    try:
        from pyvisa.constants import StatusCode
        from pyvisa.errors import VisaIOError
    except ImportError:
        return False
    return isinstance(error,VisaIOError) and error.error_code in (
        StatusCode.error_timeout,StatusCode.error_input_protocol_violation,
        StatusCode.error_output_protocol_violation,StatusCode.error_raw_read_protocol_violation,
        StatusCode.error_raw_write_protocol_violation)


def scope_model(identity):
    fields=identity.strip().split(',')
    model=fields[1].replace(' ','').replace('-','').upper() if len(fields)>1 else ''
    if model not in SUPPORTED_MODELS:
        raise ValueError('Urządzenie nie identyfikuje się jako obsługiwany oscyloskop. '
            f'Oczekiwano DSO-X3034, DSO-X 3034A lub DSO-X 2014A, otrzymano: {identity}')
    return model


def decode_waveform(preamble: str, codes, channel=1, word=False, averaged=False):
    fields = [float(v) for v in preamble.strip().split(",")]
    if len(fields) != 10 or not all(math.isfinite(v) for v in fields):
        raise ValueError("Oscyloskop: niepoprawna preambuła (oczekiwano 10 liczb).")
    form, kind, count, avg, dx, x0, xr, dy, y0, yr = fields
    if form != int(word) or kind not in ((0,2,3) if averaged else (0,)):
        raise ValueError("Oscyloskop: format/typ preambuły nie odpowiada żądanej akwizycji.")
    if len(codes) != int(count) or not codes or not 0 < dx or not 0 < dy:
        raise ValueError("Oscyloskop: niezgodna liczba próbek lub skala.")
    if any(type(v) is not int or not 0 <= v <= (65535 if word else 255) for v in codes):
        raise ValueError("Niepoprawne próbki unsigned BYTE/WORD.")
    # Per manual, 0 is a hole, 1 clipped low, 255 clipped high. Never average holes.
    if 0 in codes:
        raise ValueError("Oscyloskop zwrócił dziury (kod 0). Sprawdź akwizycję i konfigurację czasu.")
    low, high = (256, 65280) if word else (1, 255)
    clipped_low, clipped_high = low in codes, high in codes
    trace = Waveform([(v - yr) * dy + y0 for v in codes], dx, x0 - xr * dx,
                     {"preamble": fields, "channel": channel,
                      "clipped": clipped_low or clipped_high,
                      "clipped_low": clipped_low, "clipped_high": clipped_high,
                      "simulated": False})
    trace.validate()
    return trace


class InfiniiVisionScope:
    def __init__(self, resource, channel=1, *, monitor_channels=()):
        self.resource, self.channel = resource, channel
        self.monitor_channels = tuple(monitor_channels)
        self.cw_average_count = 1
        self.setup = {}
        self.identified = False
        self.model = None
        resource.read_termination = "\n"
        resource.write_termination = "\n"
        resource.chunk_size = 1024 * 1024

    def identify(self):
        try:
            identity = self.resource.query("*IDN?").strip()
        except Exception as exc:
            if not recoverable_visa_error(exc):
                raise
            logger.warning("Oscyloskop: błąd transportu VISA podczas identyfikacji, oczyszczam sesję i ponawiam.")
            self.resource.clear()
            time.sleep(.25)
            identity = self.resource.query("*IDN?").strip()
        self.model=scope_model(identity)
        self.identified = True
        return identity

    def recover_transport(self):
        """Clear the interrupted USBTMC transfer before starting a fresh acquisition."""
        self.resource.clear()
        self.resource.write(":STOP")
        time.sleep(.25)
        self.identify()

    def set_vertical_scale(self, volts_per_div, offset_v):
        if not math.isfinite(volts_per_div) or volts_per_div <= 0 or not math.isfinite(offset_v):
            raise ValueError("Skala musi być dodatnia, a pozycja pionowa skończona.")
        if self.channel not in (1, 2, 3, 4):
            raise ValueError("Oscyloskop: kanał 1…4.")
        channel = f":CHAN{self.channel}"
        self.resource.write(f"{channel}:SCAL {volts_per_div:.12g}")
        self.resource.write(f"{channel}:OFFS {offset_v:.12g}")
        error = self.resource.query(":SYST:ERR?").strip()
        if int(error.split(",")[0]) != 0:
            raise RuntimeError(f"Oscyloskop zgłasza błąd ustawień pionowych: {error}")

    def configure(self, points, *, vertical=None, average_count=1):
        if self.channel not in (1, 2, 3, 4):
            raise ValueError("Oscyloskop: kanał 1…4.")
        # Preserve probe and time range and use the operator's optional vertical settings.
        commands = (f":CHAN{self.channel}:DISP 1", f":CHAN{self.channel}:COUP DC",
                        ":TIM:MODE MAIN", ":TRIG:SWE AUTO", ":ACQ:TYPE NORM",
                        f":WAV:SOUR CHAN{self.channel}", ":WAV:FORM BYTE", ":WAV:UNS 1",
                        ":WAV:POIN:MODE NORM", f":WAV:POIN {points}")
        commands += tuple(f":CHAN{channel}:DISP 1" for channel in self.monitor_channels)
        if average_count > 1:
            commands += (":ACQ:TYPE AVER", f":ACQ:COUN {average_count}",
                         ":WAV:FORM WORD", ":WAV:BYT LSBF", f":TIM:RANG {CW_AVERAGED_TIME_RANGE_S:.12g}")
        for attempt in range(2):
            for command in commands:
                self.resource.write(command)
            error = self.resource.query(":SYST:ERR?").strip()
            code = int(error.split(",")[0])
            if code == 0:
                break
            if code == -410 and attempt == 0:
                continue
            raise RuntimeError(f"Oscyloskop zgłasza błąd konfiguracji: {error}")
        if vertical is not None:
            self.set_vertical_scale(*vertical)
        self.cw_average_count = average_count
        self._read_setup()

    def _read_setup(self):
        self.setup = {key: self.resource.query(command).strip() for key, command in (
            ("probe", f":CHAN{self.channel}:PROB?"), ("range_v", f":CHAN{self.channel}:RANG?"),
            ("scale_v_div", f":CHAN{self.channel}:SCAL?"), ("offset_v", f":CHAN{self.channel}:OFFS?"),
            ("time_range_s", ":TIM:RANG?"))}

    def capture(self):
        sources = ",".join(f"CHAN{channel}" for channel in (self.channel, *self.monitor_channels))
        self.resource.write(f":DIG {sources}")
        if self.cw_average_count > 16:
            normal_timeout = self.resource.timeout
            try:
                self.resource.timeout = self.cw_completion_timeout_ms
                complete = self.resource.query("*OPC?")
            finally:
                self.resource.timeout = normal_timeout
        else:
            complete = self.resource.query("*OPC?")
        if complete.strip() != "1":
            raise RuntimeError("Oscyloskop nie potwierdził zakończenia świeżej akwizycji.")
        trace = self.read_waveform()
        if self.cw_average_count > 1:
            count = int(self.resource.query(":WAV:COUN?"))
            if count < self.cw_average_count:
                raise RuntimeError(f"Oscyloskop: niepełne uśrednianie CW, {count}/{self.cw_average_count}.")
            trace.metadata["waveform_count"] = count
        trace.metadata["setup"] = dict(self.setup)
        trace.metadata['scope_model']=self.model
        return trace

    @property
    def cw_completion_timeout_ms(self):
        normal_timeout = self.resource.timeout
        if self.cw_average_count <= 16:
            return normal_timeout
        old_count = min(self.cw_average_count, 512)
        acquisition_ms = 2_000 * float(self.setup["time_range_s"]) * self.cw_average_count
        return math.ceil(max(normal_timeout * old_count / 16, normal_timeout + acquisition_ms))

    def configure_ramp_preview(self, points, rate_hz):
        self.resource.write(f":CHAN{self.channel}:IMP ONEM")
        self.configure(points, vertical=(0.5, 0))
        for command in (":TRIG:MODE EDGE", f":TRIG:EDGE:SOUR CHAN{self.channel}",
                        ":TRIG:EDGE:SLOP POS", ":TRIG:EDGE:LEV 0",
                        ":TIM:REF CENT", ":TIM:DEL 0", f":TIM:RANG {2 / rate_hz:.12g}"):
            self.resource.write(command)
        error = self.resource.query(":SYST:ERR?").strip()
        if int(error.split(",")[0]):
            raise RuntimeError(f"Oscyloskop: błąd konfiguracji podglądu rampy: {error}")

    def read_waveform(self):
        preamble = self.resource.query(":WAV:PRE?")
        averaged = self.cw_average_count > 1
        codes = self.resource.query_binary_values(":WAV:DATA?", datatype="H" if averaged else "B",
                                                  is_big_endian=False, container=list, expect_termination=True)
        return decode_waveform(preamble, codes, self.channel, word=averaged, averaged=averaged)

    def read_monitor(self, channel, *, word=False):
        """Read the monitor channel from the stopped acquisition."""
        if channel not in self.monitor_channels:
            raise ValueError(f"Nie skonfigurowano podglądu CH{channel}.")
        self.resource.write(f":WAV:SOUR CHAN{channel}")
        try:
            preamble = self.resource.query(":WAV:PRE?")
            averaged = self.pulsed.average_count > 1 if word else self.cw_average_count > 1
            use_word = word or averaged
            codes = self.resource.query_binary_values(
                ":WAV:DATA?", datatype="H" if use_word else "B",
                is_big_endian=False, container=list, expect_termination=True,
            )
        finally:
            self.resource.write(f":WAV:SOUR CHAN{self.channel}")
        return decode_waveform(preamble, codes, channel, word=use_word, averaged=averaged)

    def close(self):
        try:
            if self.identified:
                self.resource.write(":STOP")
        finally:
            self.resource.close()

    def configure_pulsed(self, config, station_config):
        self.pulsed=config
        trigger = station_config.scope_trigger_channel
        # Clear and report pre-existing errors before attributing one to a command below.
        for _ in range(32):
            stale = self.resource.query(":SYST:ERR?").strip()
            if int(stale.split(",")[0]) == 0:
                break
            logger.warning("Oscyloskop: wcześniejszy błąd przed konfiguracją impulsową: %s", stale)
        else:
            raise RuntimeError("Oscyloskop: kolejka wcześniejszych błędów nie opróżnia się.")
        commands = (":STOP",f":CHAN{trigger}:DISP 1", f":CHAN{self.channel}:DISP 1",
                        f":CHAN{self.channel}:COUP DC",
                        ":TIM:MODE MAIN",":TRIG:MODE EDGE", ":TRIG:SWE NORM",
                        f":TRIG:EDGE:SOUR CHAN{trigger}",
                        ":TRIG:EDGE:SLOP POS",":TIM:REF LEFT",
                        ":TIM:DEL 0",f":TIM:RANG {config.capture_ns*1e-9:.12g}",
                        ":ACQ:TYPE NORM",f":WAV:SOUR CHAN{self.channel}",":WAV:FORM WORD",
                        ":WAV:BYT LSBF",":WAV:UNS 1",":WAV:POIN:MODE NORM")
        if config.average_count>1:
            commands += (":ACQ:TYPE AVER", f":ACQ:COUN {config.average_count}")
        commands += tuple(f":CHAN{channel}:DISP 1" for channel in self.monitor_channels if channel != trigger)
        for command in commands:
            self.resource.write(command)
            error = self.resource.query(":SYST:ERR?").strip()
            if int(error.split(",")[0]):
                raise RuntimeError(f"Oscyloskop: błąd konfiguracji impulsowej przy {command}: {error}")
        level_query = f":TRIG:EDGE:LEV? CHAN{trigger}"
        if not math.isclose(float(self.resource.query(level_query)), 0.25, abs_tol=0.001):
            command = f":TRIG:EDGE:LEV 2.5E-1,CHAN{trigger}"
            self.resource.write(command)
            error = self.resource.query(":SYST:ERR?").strip()
            if int(error.split(",")[0]):
                raise RuntimeError(f"Oscyloskop: błąd konfiguracji impulsowej przy {command}: {error}")
            actual = float(self.resource.query(level_query))
            if not math.isclose(actual, 0.25, abs_tol=0.001):
                raise RuntimeError(f"Oscyloskop: trigger CH{trigger} ma {actual:g} V zamiast 0,25 V.")
        if config.scope_scale_v_div is not None:
            self.set_vertical_scale(config.scope_scale_v_div, config.scope_offset_v)
        self._read_setup()

    def arm_pulsed(self, stop, timeout_s):
        from nv_lab.experiments.cw_odmr import Cancelled

        if stop.is_set():
            raise Cancelled()
        self.resource.write(":STOP")
        # Switching acquisition type discards the previous average before every phase.
        self.resource.write(":ACQ:TYPE NORM")
        if self.pulsed.average_count>1:
            self.resource.write(":ACQ:TYPE AVER")
            self.resource.write(f":ACQ:COUN {self.pulsed.average_count}")
        self.resource.query(":TER?")
        self.resource.write(":RUN")
        # AER is a read-to-clear event, and the 3034A may report zero while
        # waiting for D0. Start the sequence after RUN and a short settling
        # interval; read_pulsed verifies the actual fresh trigger and average.
        error = self.resource.query(":SYST:ERR?").strip()
        if int(error.split(",")[0]):
            raise RuntimeError(f"Oscyloskop: błąd rozpoczęcia akwizycji: {error}")
        if stop.wait(min(0.02, timeout_s)):
            raise Cancelled()

    def read_pulsed(self):
        self.resource.write(":STOP")
        if int(self.resource.query(":TER?")) != 1:
            raise PulsedAcquisitionIncomplete("Brak świeżego triggera — nie używam starego przebiegu.")
        count=int(self.resource.query(":WAV:COUN?").strip())
        if count<self.pulsed.average_count:
            raise PulsedAcquisitionIncomplete(f"Niepełne uśrednianie: {count}/{self.pulsed.average_count}.")
        requested = self.pulsed.waveform_points
        # The DSO may still expose the previous record during setup. Only choose
        # a transfer length after a fresh trigger and a complete acquisition.
        for points in (1000, 500, 250, 100):
            if points > requested:
                continue
            command = f":WAV:POIN {points}"
            self.resource.write(command)
            error = self.resource.query(":SYST:ERR?").strip()
            code = int(error.split(",")[0])
            if code == 0:
                break
            if code != -222:
                raise RuntimeError(f"Oscyloskop: błąd transferu impulsowego przy {command}: {error}")
        else:
            raise RuntimeError("Oscyloskop: świeży przebieg nie pozwala przesłać nawet 100 próbek.")
        preamble=self.resource.query(":WAV:PRE?")
        codes=self.resource.query_binary_values(":WAV:DATA?",datatype="H",is_big_endian=False,container=list,
                                               expect_termination=True)
        trace=decode_waveform(preamble,codes,self.channel,word=True,averaged=self.pulsed.average_count>1)
        if trace.metadata["clipped"]:
            raise ValueError(f"CH{self.channel}: obcięty przebieg WORD — zwiększ skalę V/div "
                             f"w panelu pomiaru lub popraw pozycję pionową.")
        trace.metadata.update({"profile":"legacy-trigger-WORD-LSBF-preamble","trigger_verified":True,
                               "waveform_count":count,"scope_model":self.model,
                               "waveform_points_requested":requested,
                               "waveform_points_transferred":len(trace.samples_v), "setup":dict(self.setup)})
        return trace

    def verify_word_ascii(self):
        """Compare two encodings of the same stopped record; no fabricated voltage scale."""
        self.resource.write(":STOP")
        for command in (f":WAV:SOUR CHAN{self.channel}",":WAV:FORM WORD",":WAV:BYT LSBF",":WAV:UNS 1",
                        ":WAV:POIN:MODE NORM",":WAV:POIN 1000"):
            self.resource.write(command)
        preamble=self.resource.query(":WAV:PRE?")
        codes=self.resource.query_binary_values(":WAV:DATA?",datatype="H",is_big_endian=False,
                                               container=list,expect_termination=True)
        trace=decode_waveform(preamble,codes,self.channel,word=True,averaged=True)
        if trace.metadata['clipped']:
            raise ValueError("WORD/ASCII: obcięty przebieg; popraw skalę oscyloskopu.")
        try:
            self.resource.write(":WAV:FORM ASC")
            ascii_values=self.resource.query_ascii_values(":WAV:DATA?",container=list)
        finally:
            self.resource.write(":WAV:FORM WORD")
        if len(ascii_values)!=len(trace.samples_v):
            raise ValueError("WORD/ASCII: różne liczby próbek.")
        if not all(math.isfinite(v) for v in ascii_values):
            raise ValueError("WORD/ASCII: niepoprawne wartości ASCII.")
        error=max(abs(a-b) for a,b in zip(ascii_values,trace.samples_v))
        tolerance=abs(trace.metadata["preamble"][7])*2+1e-7
        if not math.isfinite(error) or error>tolerance:
            raise ValueError(f"WORD/ASCII: niezgodne skalowanie ({error:g} V > {tolerance:g} V).")
        return {"max_difference_v":error,"tolerance_v":tolerance,"samples":len(ascii_values)}


# Preserve imports used by older scripts; both models use the verified shared profile.
DSOX2014A=InfiniiVisionScope
