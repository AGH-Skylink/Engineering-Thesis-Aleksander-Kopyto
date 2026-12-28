"""InfiniiVision DSO-X 2014A/3034A acquisition procedures.

Every command goes through the QCoDeS driver
:class:`nv_lab.hardware.qcodes_drivers.KeysightInfiniiVision`. This module
decides the order of commands for CW, pulsed and monitor captures and checks
each result: the instrument error queue, a fresh trigger, a complete average
and clipped records. Keysight 2000 X-Series Programmer's Guide: pp. 177, 737,
744–745, 755.
"""
import math
import logging
import time
from nv_lab.core.odmr import CW_AVERAGED_TIME_RANGE_S
from nv_lab.core.ports import PulsedAcquisitionIncomplete
from nv_lab.hardware.infiniivision_format import SUPPORTED_MODELS, decode_waveform, error_code, scope_model

__all__ = ["SUPPORTED_MODELS", "DSOX2014A", "InfiniiVisionScope", "decode_waveform", "recoverable_visa_error",
           "scope_model"]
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


def _driver(device):
    from nv_lab.hardware.qcodes_drivers.keysight_infiniivision import KeysightInfiniiVision

    return device if isinstance(device, KeysightInfiniiVision) else KeysightInfiniiVision.from_resource(device)


class InfiniiVisionScope:
    def __init__(self, device, channel=1, *, monitor_channels=()):
        """``device``: an opened KeysightInfiniiVision, or a VISA resource to wrap in one.

        A wrapped resource belongs to the driver from then on: QCoDeS closes it
        when the driver is closed or garbage-collected.
        """
        self.instrument = _driver(device)
        self.channel = channel
        self.monitor_channels = tuple(monitor_channels)
        self.cw_average_count = 1
        self.setup = {}
        self.identified = False
        self.model = None

    @property
    def _input(self):
        return self.instrument.channel(self.channel)

    def _check(self, message):
        error = self.instrument.system_error()
        if error_code(error) != 0:
            raise RuntimeError(f"{message}: {error}")

    def identify(self):
        try:
            identity = self.instrument.identify()
        except Exception as exc:
            if not recoverable_visa_error(exc):
                raise
            logger.warning("Oscyloskop: błąd transportu VISA podczas identyfikacji, oczyszczam sesję i ponawiam.")
            self.instrument.device_clear()
            time.sleep(.25)
            identity = self.instrument.identify()
        self.model = self.instrument.model
        self.identified = True
        return identity

    def recover_transport(self):
        """Clear the interrupted USBTMC transfer before starting a fresh acquisition."""
        self.instrument.device_clear()
        self.instrument.stop()
        time.sleep(.25)
        self.identify()

    def set_vertical_scale(self, volts_per_div, offset_v):
        if not math.isfinite(volts_per_div) or volts_per_div <= 0 or not math.isfinite(offset_v):
            raise ValueError("Skala musi być dodatnia, a pozycja pionowa skończona.")
        source = self._input
        source.scale(volts_per_div)
        source.offset(offset_v)
        self._check("Oscyloskop zgłasza błąd ustawień pionowych")

    def configure(self, points, *, vertical=None, average_count=1):
        scope, source = self.instrument, self._input
        # Preserve probe and time range and use the operator's optional vertical settings.
        settings = [(source.display, True), (source.coupling, "DC"), (scope.time_mode, "MAIN"),
                    (scope.trigger_sweep, "AUTO"), (scope.acquisition_type, "NORM"),
                    (scope.waveform_source, f"CHAN{self.channel}"), (scope.waveform_format, "BYTE"),
                    (scope.waveform_unsigned, True), (scope.waveform_points_mode, "NORM"),
                    (scope.waveform_points, points)]
        settings += [(scope.channel(channel).display, True) for channel in self.monitor_channels]
        if average_count > 1:
            settings += [(scope.acquisition_type, "AVER"), (scope.acquisition_count, average_count),
                         (scope.waveform_format, "WORD"), (scope.waveform_byte_order, "LSBF"),
                         (scope.time_range, CW_AVERAGED_TIME_RANGE_S)]
        for attempt in range(2):
            for parameter, value in settings:
                parameter(value)
            error = scope.system_error()
            code = error_code(error)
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
        self.setup = self.instrument.read_setup(self.channel)

    def capture(self):
        scope = self.instrument
        scope.digitize(self.channel, *self.monitor_channels)
        if self.cw_average_count > 16:
            complete = scope.operation_complete(self.cw_completion_timeout_ms)
        else:
            complete = scope.operation_complete()
        if not complete:
            raise RuntimeError("Oscyloskop nie potwierdził zakończenia świeżej akwizycji.")
        trace = self.read_waveform()
        if self.cw_average_count > 1:
            count = scope.waveform_count()
            if count < self.cw_average_count:
                raise RuntimeError(f"Oscyloskop: niepełne uśrednianie CW, {count}/{self.cw_average_count}.")
            trace.metadata["waveform_count"] = count
        trace.metadata["setup"] = dict(self.setup)
        trace.metadata['scope_model']=self.model
        return trace

    @property
    def cw_completion_timeout_ms(self):
        normal_timeout = self.instrument.timeout() * 1000
        if self.cw_average_count <= 16:
            return normal_timeout
        old_count = min(self.cw_average_count, 512)
        acquisition_ms = 2_000 * float(self.setup["time_range_s"]) * self.cw_average_count
        return math.ceil(max(normal_timeout * old_count / 16, normal_timeout + acquisition_ms))

    def configure_ramp_preview(self, points, rate_hz):
        scope = self.instrument
        self._input.impedance("ONEM")
        self.configure(points, vertical=(0.5, 0))
        for parameter, value in ((scope.trigger_mode, "EDGE"), (scope.trigger_source, f"CHAN{self.channel}"),
                                 (scope.trigger_slope, "POS"), (scope.trigger_level, 0),
                                 (scope.time_reference, "CENT"), (scope.time_delay, 0),
                                 (scope.time_range, 2 / rate_hz)):
            parameter(value)
        self._check("Oscyloskop: błąd konfiguracji podglądu rampy")

    def read_waveform(self):
        averaged = self.cw_average_count > 1
        return self.instrument.read_waveform(self.channel, word=averaged, averaged=averaged)

    def read_monitor(self, channel, *, word=False):
        """Read the monitor channel from the stopped acquisition."""
        if channel not in self.monitor_channels:
            raise ValueError(f"Nie skonfigurowano podglądu CH{channel}.")
        scope = self.instrument
        scope.waveform_source(f"CHAN{channel}")
        try:
            averaged = self.pulsed.average_count > 1 if word else self.cw_average_count > 1
            return scope.read_waveform(channel, word=word or averaged, averaged=averaged)
        finally:
            scope.waveform_source(f"CHAN{self.channel}")

    def close(self):
        try:
            if self.identified:
                self.instrument.stop()
        finally:
            self.instrument.close()

    def configure_pulsed(self, config, station_config):
        self.pulsed=config
        trigger = station_config.scope_trigger_channel
        scope, source, trigger_input = self.instrument, self._input, self.instrument.channel(trigger)
        # Clear and report pre-existing errors before attributing one to a command below.
        for _ in range(32):
            stale = scope.system_error()
            if error_code(stale) == 0:
                break
            logger.warning("Oscyloskop: wcześniejszy błąd przed konfiguracją impulsową: %s", stale)
        else:
            raise RuntimeError("Oscyloskop: kolejka wcześniejszych błędów nie opróżnia się.")
        steps = [(scope.stop,), (trigger_input.display, True), (source.display, True), (source.coupling, "DC"),
                 (scope.time_mode, "MAIN"), (scope.trigger_mode, "EDGE"), (scope.trigger_sweep, "NORM"),
                 (scope.trigger_source, f"CHAN{trigger}"), (scope.trigger_slope, "POS"),
                 (scope.time_reference, "LEFT"), (scope.time_delay, 0), (scope.time_range, config.capture_ns*1e-9),
                 (scope.acquisition_type, "NORM"), (scope.waveform_source, f"CHAN{self.channel}"),
                 (scope.waveform_format, "WORD"), (scope.waveform_byte_order, "LSBF"),
                 (scope.waveform_unsigned, True), (scope.waveform_points_mode, "NORM")]
        if config.average_count>1:
            steps += [(scope.acquisition_type, "AVER"), (scope.acquisition_count, config.average_count)]
        steps += [(scope.channel(channel).display, True) for channel in self.monitor_channels if channel != trigger]
        for action, *arguments in steps:
            action(*arguments)
            self._check(f"Oscyloskop: błąd konfiguracji impulsowej przy {scope.last_command}")
        if not math.isclose(trigger_input.trigger_level(), 0.25, abs_tol=0.001):
            trigger_input.trigger_level(0.25)
            self._check(f"Oscyloskop: błąd konfiguracji impulsowej przy {scope.last_command}")
            actual = trigger_input.trigger_level()
            if not math.isclose(actual, 0.25, abs_tol=0.001):
                raise RuntimeError(f"Oscyloskop: trigger CH{trigger} ma {actual:g} V zamiast 0,25 V.")
        if config.scope_scale_v_div is not None:
            self.set_vertical_scale(config.scope_scale_v_div, config.scope_offset_v)
        self._read_setup()

    def arm_pulsed(self, stop, timeout_s):
        from nv_lab.experiments.cw_odmr import Cancelled

        if stop.is_set():
            raise Cancelled()
        scope = self.instrument
        scope.stop()
        # Switching acquisition type discards the previous average before every phase.
        scope.acquisition_type("NORM")
        if self.pulsed.average_count>1:
            scope.acquisition_type("AVER")
            scope.acquisition_count(self.pulsed.average_count)
        scope.trigger_event()
        scope.run()
        # AER is a read-to-clear event, and the 3034A may report zero while
        # waiting for D0. Start the sequence after RUN and a short settling
        # interval; read_pulsed verifies the actual fresh trigger and average.
        self._check("Oscyloskop: błąd rozpoczęcia akwizycji")
        if stop.wait(min(0.02, timeout_s)):
            raise Cancelled()

    def read_pulsed(self):
        scope = self.instrument
        scope.stop()
        if not scope.trigger_event():
            raise PulsedAcquisitionIncomplete("Brak świeżego triggera — nie używam starego przebiegu.")
        count=scope.waveform_count()
        if count<self.pulsed.average_count:
            raise PulsedAcquisitionIncomplete(f"Niepełne uśrednianie: {count}/{self.pulsed.average_count}.")
        requested = self.pulsed.waveform_points
        # The DSO may still expose the previous record during setup. Only choose
        # a transfer length after a fresh trigger and a complete acquisition.
        for points in (1000, 500, 250, 100):
            if points > requested:
                continue
            scope.waveform_points(points)
            error = scope.system_error()
            code = error_code(error)
            if code == 0:
                break
            if code != -222:
                raise RuntimeError(f"Oscyloskop: błąd transferu impulsowego przy {scope.last_command}: {error}")
        else:
            raise RuntimeError("Oscyloskop: świeży przebieg nie pozwala przesłać nawet 100 próbek.")
        trace=scope.read_waveform(self.channel,word=True,averaged=self.pulsed.average_count>1)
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
        scope = self.instrument
        scope.stop()
        for parameter, value in ((scope.waveform_source, f"CHAN{self.channel}"), (scope.waveform_format, "WORD"),
                                 (scope.waveform_byte_order, "LSBF"), (scope.waveform_unsigned, True),
                                 (scope.waveform_points_mode, "NORM"), (scope.waveform_points, 1000)):
            parameter(value)
        trace=scope.read_waveform(self.channel,word=True,averaged=True)
        if trace.metadata['clipped']:
            raise ValueError("WORD/ASCII: obcięty przebieg; popraw skalę oscyloskopu.")
        try:
            scope.waveform_format("ASC")
            ascii_values=scope.read_ascii_waveform()
        finally:
            scope.waveform_format("WORD")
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
