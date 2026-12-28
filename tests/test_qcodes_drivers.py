"""QCoDeS drivers: parameters send the documented SCPI and reject invalid values before sending."""
import gc
import importlib.util
import json
import unittest
from unittest.mock import Mock, call, patch

AVAILABLE = all(importlib.util.find_spec(name) for name in ("qcodes", "pyvisa", "pulsestreamer"))


def scope_replies(replies=None):
    """Mock VISA resource with fixed replies to queries."""
    resource = Mock()
    resource.query.side_effect = lambda command: (replies or {}).get(command, '0,"No error"')
    return resource


@unittest.skipUnless(AVAILABLE, "Install [hardware] to test the QCoDeS drivers")
class InfiniiVisionDriverTests(unittest.TestCase):
    def scope(self, replies=None):
        from nv_lab.hardware.qcodes_drivers import KeysightInfiniiVision

        resource = scope_replies(replies)
        scope = KeysightInfiniiVision.from_resource(resource)
        self.addCleanup(scope.close)
        return scope, resource

    def test_parameters_send_the_documented_commands(self):
        scope, resource = self.scope()
        for parameter, value, command in (
                (scope.ch2.display, True, ":CHAN2:DISP 1"), (scope.ch2.coupling, "DC", ":CHAN2:COUP DC"),
                (scope.ch4.impedance, "ONEM", ":CHAN4:IMP ONEM"), (scope.ch2.scale, .02, ":CHAN2:SCAL 0.02"),
                (scope.ch2.offset, -.015, ":CHAN2:OFFS -0.015"), (scope.ch1.trigger_level, .25,
                                                                   ":TRIG:EDGE:LEV 2.5E-1,CHAN1"),
                (scope.ch1.trigger_level, -.1, ":TRIG:EDGE:LEV -1E-1,CHAN1"), (scope.time_range, .4, ":TIM:RANG 0.4"),
                (scope.time_reference, "LEFT", ":TIM:REF LEFT"), (scope.trigger_level, 0, ":TRIG:EDGE:LEV 0"),
                (scope.acquisition_type, "AVER", ":ACQ:TYPE AVER"), (scope.acquisition_count, 4096, ":ACQ:COUN 4096"),
                (scope.waveform_source, "CHAN3", ":WAV:SOUR CHAN3"), (scope.waveform_unsigned, True, ":WAV:UNS 1"),
                (scope.waveform_points, 1000, ":WAV:POIN 1000")):
            with self.subTest(parameter=parameter.full_name, value=value):
                resource.reset_mock()
                parameter(value)
                resource.write.assert_called_once_with(command)
                self.assertEqual(scope.last_command, command)

    def test_replies_are_converted(self):
        scope, _ = self.scope({":CHAN2:SCAL?": "5.00000E-02", ":CHAN2:DISP?": "0", ":WAV:COUN?": "4096",
                               ":TRIG:EDGE:LEV? CHAN1": "+2.50E-01", ":TER?": "+1"})
        self.assertEqual(scope.ch2.scale(), .05)
        self.assertIs(scope.ch2.display(), False)
        self.assertEqual(scope.waveform_count(), 4096)
        self.assertEqual(scope.ch1.trigger_level(), .25)
        self.assertTrue(scope.trigger_event())

    def test_invalid_values_are_rejected_before_sending(self):
        scope, resource = self.scope()
        for parameter, value in ((scope.ch2.scale, 0), (scope.ch2.scale, float("nan")), (scope.ch2.offset, float("inf")),
                                 (scope.acquisition_count, 1), (scope.acquisition_count, 4096.), (scope.waveform_source, "CHAN5"),
                                 (scope.waveform_points, 50), (scope.ch2.coupling, "GND")):
            with self.subTest(parameter=parameter.full_name, value=value), self.assertRaises((ValueError, TypeError)):
                parameter(value)
        with self.assertRaisesRegex(ValueError, "kanał 1…4"):
            scope.digitize(2, 5)
        resource.write.assert_not_called()

    def test_identity_digitize_and_long_completion_query(self):
        scope, resource = self.scope({"*IDN?": "AGILENT TECHNOLOGIES,DSO-X 3034A,SN,1", "*OPC?": "1"})
        self.assertEqual(scope.identify(), "AGILENT TECHNOLOGIES,DSO-X 3034A,SN,1")
        self.assertEqual(scope.model, "DSOX3034A")
        scope.digitize(2, 3)
        resource.write.assert_called_with(":DIG CHAN2,CHAN3")
        timeouts = []
        resource.query.side_effect = lambda command: timeouts.append(resource.timeout) or "1"
        self.assertTrue(scope.operation_complete(timeout_ms=60_000))
        self.assertEqual((timeouts, resource.timeout), ([60_000], 5000.))
        resource.query.side_effect = lambda command: "SRS,SG386,SN,1"
        with self.assertRaisesRegex(ValueError, "Oczekiwano DSO-X"):
            scope.identify()

    def test_waveform_is_read_from_current_source_and_decoded(self):
        scope, resource = self.scope({":WAV:PRE?": "0,0,2,1,0.001,0,0,0.001,0,128"})
        resource.query_binary_values.return_value = [130, 126]
        trace = scope.read_waveform(3)
        self.assertEqual([round(v, 6) for v in trace.samples_v], [.002, -.002])
        self.assertEqual(trace.metadata["channel"], 3)
        resource.query_binary_values.assert_called_once_with(
            ":WAV:DATA?", datatype="B", is_big_endian=False, container=list, expect_termination=True)

    def test_snapshot_uses_cache_and_is_json(self):
        scope, resource = self.scope()
        scope.ch2.scale(.05)
        resource.reset_mock()
        snapshot = scope.snapshot(update=False)
        self.assertEqual(snapshot["submodules"]["ch2"]["parameters"]["scale"]["value"], .05)
        self.assertEqual(snapshot["parameters"]["timeout"]["value"], 5.)
        json.dumps(snapshot, default=str)
        self.assertEqual(resource.method_calls, [])

    def test_wrapped_transport_closes_once_also_after_garbage_collection(self):
        from nv_lab.hardware.qcodes_drivers import KeysightInfiniiVision

        resource = scope_replies()
        scope = KeysightInfiniiVision.from_resource(resource)
        scope.close()
        scope.close()
        del scope
        gc.collect()
        resource.close.assert_called_once_with()


class SupplyReplies:
    """HMP4040 replies for the selected output; CH4 is selected at the start."""

    def __init__(self, confirm=True):
        self.selected, self.confirm, self.calls = 4, confirm, []
        self.timeout = 2000
        self.output = {channel: "0" for channel in range(1, 5)}

    def write(self, command):
        self.calls.append(command)
        if command.startswith("INST OUT"):
            self.selected = int(command[-1]) if self.confirm else self.selected
        elif command.startswith("OUTP "):
            self.output[self.selected] = command.split()[1]

    def query(self, command):
        self.calls.append(command)
        return {"INST?": f"OUTP{self.selected}", "MEAS:CURR?": "0.015", "MEAS:VOLT?": "1.5", "VOLT?": "8.000",
                "CURR?": "0.0750", "APPL?": "8.000,0.0750", "OUTP?": self.output[self.selected],
                "*IDN?": "HAMEG,HMP4040,SN,1", "SYST:ERR?": '0,"No error"'}[command]

    def close(self):
        self.calls.append("close")


@unittest.skipUnless(AVAILABLE, "Install [hardware] to test the QCoDeS drivers")
class HMP4040DriverTests(unittest.TestCase):
    def supply(self, transport=None):
        from nv_lab.hardware.qcodes_drivers import RohdeSchwarzHMP4040

        transport = transport or SupplyReplies()
        supply = RohdeSchwarzHMP4040.from_resource(transport)
        self.addCleanup(supply.close)
        return supply, transport

    def test_channel_parameter_selects_its_output_and_restores_the_previous_one(self):
        supply, transport = self.supply()
        self.assertEqual(supply.ch3.measured_current(), .015)
        self.assertEqual(transport.calls, ["INST?", "INST OUT3", "INST?", "MEAS:CURR?", "INST OUT4"])
        self.assertEqual(transport.timeout, 2000.)

    def test_one_selection_for_a_block_of_commands(self):
        supply, transport = self.supply()
        with supply.selected(2):
            supply.ch2.output(True)
            self.assertEqual(supply.ch2.read_setpoints(), (8., .075))
            self.assertIs(supply.ch2.output(), True)
        self.assertEqual(transport.calls, ["INST?", "INST OUT2", "INST?", "OUTP 1", "APPL?", "OUTP?", "INST OUT4"])
        self.assertEqual(transport.output[2], "1")

    def test_unconfirmed_selection_stops_before_the_command_and_restores(self):
        supply, transport = self.supply(SupplyReplies(confirm=False))
        with self.assertRaisesRegex(RuntimeError, "wybór CH1"):
            supply.ch1.output(True)
        self.assertNotIn("OUTP 1", transport.calls)
        self.assertEqual(transport.calls[-1], "INST OUT4")

    def test_output_reply_forms_and_rejected_values(self):
        from nv_lab.hardware.qcodes_drivers.rohde_schwarz_hmp4040 import on_off, output_number

        self.assertEqual([on_off(reply) for reply in ("1", "+1", "ON", "0", "+0", "OFF")], [True] * 3 + [False] * 3)
        self.assertEqual([output_number(reply) for reply in ("OUT2", "OUTP3", '"OUTPut1"')], [2, 3, 1])
        with self.assertRaises(ValueError):
            on_off("2")
        supply, transport = self.supply()
        for action in (lambda: supply.ch1.apply(40., 1.), lambda: supply.ch1.apply(5., 11.),
                       lambda: supply.ch1.voltage(-1), lambda: supply.channel(5), lambda: supply.ch1.output(1)):
            with self.subTest(action=action), self.assertRaises((ValueError, TypeError)):
                action()
        self.assertEqual(transport.calls, [])

    def test_apply_identity_and_ho720_timeout_in_milliseconds(self):
        supply, transport = self.supply()
        supply.ch1.apply(8., .075)
        self.assertIn("APPL 8.000,0.0750", transport.calls)
        self.assertEqual(supply.identify(), "HAMEG,HMP4040,SN,1")
        transport.query = lambda command: "Keysight,E36313A,SN,1"
        with self.assertRaisesRegex(ValueError, "Oczekiwano HMP4040"):
            supply.identify()


@unittest.skipUnless(AVAILABLE, "Install [hardware] to test the QCoDeS drivers")
class PulseStreamerDriverTests(unittest.TestCase):
    def streamer(self):
        from nv_lab.hardware.qcodes_drivers import SwabianPulseStreamer, instrument_name

        client = Mock()
        client.getSerial.return_value = "00:26:32:f0:3a:1c"
        client.getFirmwareVersion.return_value = "1.7.2"
        device = SwabianPulseStreamer(instrument_name("pulse_streamer_test"), client=client)
        self.addCleanup(device.close)
        return device, client

    def test_constant_state_is_checked_and_kept_in_the_cache(self):
        device, client = self.streamer()
        device.constant([3, 1], .5)
        client.constant.assert_called_once_with(([3, 1], .5, 0.))
        self.assertEqual(device.output.cache.get(), ([3, 1], .5, 0.))
        for state in (([8], 0, 0), ([1, 1], 0, 0), ([1], 1.5, 0), ([1], 0, float("nan"))):
            with self.subTest(state=state), self.assertRaises(ValueError):
                device.constant(*state)
        client.constant.assert_called_once()

    def test_trigger_stream_and_identity(self):
        from pulsestreamer import TriggerRearm, TriggerStart

        device, client = self.streamer()
        device.configure_trigger("rising", "manual")
        client.setTrigger.assert_called_once_with(TriggerStart.HARDWARE_RISING, TriggerRearm.MANUAL)
        self.assertEqual((device.trigger_start.cache.get(), device.trigger_rearm.cache.get()), ("rising", "manual"))
        with self.assertRaises(ValueError):
            device.configure_trigger("later")
        sequence = object()
        device.stream(sequence, 3, final=([3], 0, 0))
        client.stream.assert_called_once_with(sequence, 3, final=([3], 0., 0.))
        self.assertEqual(device.output.cache.get(), ([3], 0., 0.))
        for repeats in (0, 2.5):
            with self.subTest(repeats=repeats), self.assertRaises(ValueError):
                device.stream(sequence, repeats)
        self.assertEqual(device.get_idn(), {"vendor": "Swabian Instruments", "model": "Pulse Streamer 8/2",
                                            "serial": "00:26:32:f0:3a:1c", "firmware": "1.7.2"})
        device.disable_square_wave()
        client.setSquareWave125MHz.assert_called_once_with([])

    def test_address_opens_the_vendor_client(self):
        from nv_lab.hardware.qcodes_drivers import SwabianPulseStreamer, instrument_name

        with patch("pulsestreamer.PulseStreamer") as vendor:
            device = SwabianPulseStreamer(instrument_name("pulse_streamer_test"), " 169.254.8.2 ")
            self.addCleanup(device.close)
        vendor.assert_called_once_with("169.254.8.2")
        with self.assertRaisesRegex(ValueError, "adres IP"):
            SwabianPulseStreamer(instrument_name("pulse_streamer_test"), " ")

    def test_gate_wraps_a_vendor_client(self):
        from nv_lab.core.odmr import StationConfig
        from nv_lab.hardware.station import PulseStreamerGate

        client = Mock()
        gate = PulseStreamerGate(client, StationConfig())
        gate.constant(True, True)
        gate.close()
        self.assertEqual(client.constant.call_args_list, [call(([1], .5, 0.)), call(([3], 0., 0.))])


if __name__ == "__main__":
    unittest.main()
