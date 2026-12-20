import unittest
from unittest.mock import Mock, call, patch

from nv_lab.core.odmr import StationConfig
from nv_lab.hardware.dsox2014a import InfiniiVisionScope, decode_waveform
from nv_lab.ui.live_scope import LiveScopeWorker


class ScopeRangingTests(unittest.TestCase):
    def test_configuration_retries_query_interrupted_once(self):
        for second in ('0,"No error"', '-410,"Query INTERRUPTED"', '-222,"Data out of range"'):
            with self.subTest(second=second):
                resource = Mock()
                resource.query.side_effect = ['-410,"Query INTERRUPTED"', second, "1", "0.8", "0.1", "0", "1"]
                scope = InfiniiVisionScope(resource, 2)
                if second.startswith("0"):
                    scope.configure(1000)
                    self.assertEqual(scope.setup["range_v"], "0.8")
                else:
                    with self.assertRaisesRegex(RuntimeError, second.split(",")[0]):
                        scope.configure(1000)
                self.assertEqual(resource.write.call_args_list.count(call(":WAV:POIN 1000")), 2)

    def test_sets_scale_before_offset_on_selected_channel(self):
        resource = Mock()
        resource.query.return_value = '0,"No error"'
        InfiniiVisionScope(resource, 2).set_vertical_scale(0.02, -0.015)
        self.assertEqual(resource.method_calls, [
            call.write(":CHAN2:SCAL 0.02"),
            call.write(":CHAN2:OFFS -0.015"),
            call.query(":SYST:ERR?"),
        ])

    def test_rejects_invalid_values_before_sending_commands(self):
        for scale, offset in ((0, 0), (-0.1, 0), (float("nan"), 0), (0.1, float("inf"))):
            with self.subTest(scale=scale, offset=offset):
                resource = Mock()
                with self.assertRaises(ValueError):
                    InfiniiVisionScope(resource, 2).set_vertical_scale(scale, offset)
                resource.write.assert_not_called()

    def test_instrument_error_is_reported(self):
        resource = Mock()
        resource.query.return_value = '-222,"Data out of range"'
        with self.assertRaisesRegex(RuntimeError, "-222"):
            InfiniiVisionScope(resource, 2).set_vertical_scale(0.02, 0.015)

    def test_live_worker_applies_optional_scale_and_reports_actual_values(self):
        for vertical in (None, (0.02, 0.015)):
            with self.subTest(vertical=vertical), patch("pyvisa.ResourceManager") as factory:
                manager = factory.return_value
                resource = manager.open_resource.return_value
                resource.query.side_effect = {
                    "*IDN?": "Agilent,DSO-X 3034A,serial,1",
                    ":SYST:ERR?": '0,"No error"',
                    ":CHAN2:PROB?": "1",
                    ":CHAN2:RANG?": "0.2",
                    ":CHAN2:SCAL?": "0.025",
                    ":CHAN2:OFFS?": "0.012",
                    ":TIM:RANG?": "0.002",
                    ":WAV:PRE?": "0,0,2,1,0.001,0,0,0.001,0,128",
                }.__getitem__
                resource.query_binary_values.return_value = [120, 255]
                worker = LiveScopeWorker(StationConfig(), False, 1000, vertical=vertical)
                frames, errors = [], []

                def receive(trace):
                    frames.append(trace)
                    worker.stop_requested.set()

                worker.frame.connect(receive)
                worker.failed.connect(errors.append)
                worker.run()
                self.assertEqual(errors, [])
                self.assertEqual(len(frames), 1)
                self.assertEqual(frames[0].metadata["vertical"], (0.025, 0.012))
                self.assertTrue(frames[0].metadata["clipped"])
                self.assertEqual(
                    call(":CHAN2:SCAL 0.02") in resource.write.call_args_list, vertical is not None
                )
                resource.close.assert_called_once()
                manager.close.assert_called_once()

    def test_both_byte_clip_codes_are_flagged(self):
        preamble = "0,0,2,1,0.001,0,0,0.001,0,128"
        for codes, clipped in (([120, 135], False), ([1, 135], True), ([120, 255], True)):
            with self.subTest(codes=codes):
                self.assertEqual(decode_waveform(preamble, codes).metadata["clipped"], clipped)
