"""QCoDeS driver for the Swabian Instruments Pulse Streamer 8/2.

Wraps the vendor client ``pulsestreamer`` 2.x, which talks JSON-RPC over
Ethernet (Pulse Streamer 8/2 User Manual 2.1,
literatura/Swabian_PulseStreamer_2_1_User_Manual.pdf). The device has eight
digital outputs D0–D7 and two analog outputs A0/A1 in the range ±1 V. It
cannot report its constant output state, so ``output`` returns the state last
set through this driver.
"""
import math

from qcodes.instrument import Instrument

DIGITAL_CHANNELS = tuple(range(8))
ANALOG_LIMIT_V = 1.0
REPEAT_INFINITELY = -1
TRIGGER_STARTS = {"immediate": "IMMEDIATE", "software": "SOFTWARE", "rising": "HARDWARE_RISING",
                  "falling": "HARDWARE_FALLING", "both": "HARDWARE_RISING_AND_FALLING"}
TRIGGER_REARMS = {"auto": "AUTO", "manual": "MANUAL"}


def output_state(digital_high=(), analog0=0.0, analog1=0.0):
    """Checked (high digital channels, A0 V, A1 V) in the form the vendor client accepts."""
    channels = list(digital_high)
    if len(set(channels)) != len(channels) or any(
            type(channel) is not int or channel not in DIGITAL_CHANNELS for channel in channels):
        raise ValueError("Pulse Streamer: kanały cyfrowe 0–7, każdy najwyżej raz.")
    analog = (float(analog0), float(analog1))
    if not all(math.isfinite(value) and abs(value) <= ANALOG_LIMIT_V for value in analog):
        raise ValueError("Pulse Streamer: napięcie A0 i A1 w zakresie ±1 V.")
    return channels, *analog


class SwabianPulseStreamer(Instrument):
    """Pulse Streamer 8/2: constant outputs, sequence streaming, trigger setup."""

    def __init__(self, name, address=None, *, client=None, **kwargs):
        if client is None:
            if not address or not address.strip():
                raise ValueError("Podaj adres IP Pulse Streamera.")
            import pulsestreamer

            # Vendor 2.1 client has a fixed 10 s HTTP timeout; no timeout constructor argument.
            client = pulsestreamer.PulseStreamer(address.strip())
        super().__init__(name, **kwargs)
        self.client = client
        self.address = address
        self.serial = self.add_parameter(
            "serial", label="Serial number", get_cmd=client.getSerial, set_cmd=False)
        self.firmware_version = self.add_parameter(
            "firmware_version", label="Firmware version", get_cmd=client.getFirmwareVersion, set_cmd=False)
        self.output = self.add_parameter(
            "output", label="Constant output state", get_cmd=False, set_cmd=self._set_output,
            docstring="(high digital channels, A0 V, A1 V). The device has no readback; "
                      "the value is the last state set here or the final state of the last stream.")
        self.trigger_start = self.add_parameter(
            "trigger_start", label="Stream start", get_cmd=False, set_cmd=False,
            docstring="Set together with trigger_rearm by configure_trigger().")
        self.trigger_rearm = self.add_parameter(
            "trigger_rearm", label="Trigger rearm", get_cmd=False, set_cmd=False,
            docstring="Set together with trigger_start by configure_trigger().")

    def get_idn(self):
        return {"vendor": "Swabian Instruments", "model": "Pulse Streamer 8/2",
                "serial": self.serial(), "firmware": self.firmware_version()}

    def _set_output(self, state):
        self.client.constant(output_state(*state))

    def constant(self, digital_high=(), analog0=0.0, analog1=0.0):
        """Hold the outputs at a constant state; any running stream stops."""
        self.output(output_state(digital_high, analog0, analog1))

    def create_sequence(self):
        return self.client.createSequence()

    def configure_trigger(self, start="immediate", rearm="auto"):
        """When a stream starts: immediate, software, rising, falling or both; rearm auto or manual."""
        if start not in TRIGGER_STARTS or rearm not in TRIGGER_REARMS:
            raise ValueError(f"Pulse Streamer: start {sorted(TRIGGER_STARTS)}, rearm {sorted(TRIGGER_REARMS)}.")
        from pulsestreamer import TriggerRearm, TriggerStart

        self.client.setTrigger(TriggerStart[TRIGGER_STARTS[start]], TriggerRearm[TRIGGER_REARMS[rearm]])
        self.trigger_start.cache.set(start)
        self.trigger_rearm.cache.set(rearm)

    def stream(self, sequence, n_runs, final=((), 0.0, 0.0)):
        """Stream ``sequence`` ``n_runs`` times (-1: endlessly), then hold ``final``."""
        if type(n_runs) is not int or not (n_runs >= 1 or n_runs == REPEAT_INFINITELY):
            raise ValueError("Pulse Streamer: liczba powtórzeń ≥ 1 albo -1 (bez końca).")
        final = output_state(*final)
        self.client.stream(sequence, n_runs, final=final)
        self.output.cache.set(final)

    def has_finished(self):
        return bool(self.client.hasFinished())

    def is_streaming(self):
        return bool(self.client.isStreaming())

    def disable_square_wave(self):
        """Switch off the 125 MHz square wave on all digital outputs."""
        self.client.setSquareWave125MHz([])
