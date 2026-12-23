"""Pulse semantics, acquisition failures and scope decoding; no laboratory hardware."""
from dataclasses import replace
from threading import Event
import unittest
from unittest.mock import Mock, call

from nv_lab.core.odmr import StationConfig
from nv_lab.core.ports import PulsedAcquisitionIncomplete
from nv_lab.core.pulsed import PulsedConfig, compile_pulsed, window_means
from nv_lab.experiments.pulsed import run_pulsed
from nv_lab.hardware.simulators import SimStation
from nv_lab.hardware.dsox2014a import DSOX2014A, decode_waveform


class PulseTests(unittest.TestCase):
    def test_log_relaxation_axis_is_dense_and_unique_at_short_times(self):
        cfg=PulsedConfig(mode="T2",start=2200,stop=250000,points=101,axis_spacing="log")
        axis=cfg.axis()
        self.assertEqual((axis[0],axis[-1],len(axis)),(2200,250000,101))
        self.assertTrue(all(a<b and a%2==0 for a,b in zip(axis,axis[1:])))
        self.assertGreater(sum(x<20000 for x in axis),40)

    def test_echo_has_equal_free_intervals_and_reference_changes_only_final_i_phase(self):
        cfg=replace(PulsedConfig(),mode='T2',start=5000,stop=200000)
        signal=compile_pulsed(cfg,12346,True)
        reference=compile_pulsed(cfg,12346,False)
        intervals=signal.metadata['mw_intervals_ns']
        self.assertEqual(intervals[1][0]-intervals[0][1],6173)
        self.assertEqual(intervals[2][0]-intervals[1][1],6173)
        self.assertEqual([b-a for a,b in intervals],[50,100,50])
        for key in ('laser','mw_gate','scope_trigger','iq_q'):
            self.assertEqual(signal.channels[key],reference.channels[key])
        self.assertNotEqual(signal.channels['iq_i'],reference.channels['iq_i'])
        self.assertIn(-.5,[level for _,level in reference.channels['iq_i']])
        for seq in (signal,reference):
            self.assertEqual(seq.duration_ns%8,0)
            for pattern in seq.channels.values():
                self.assertEqual(sum(dt for dt,_ in pattern),seq.duration_ns)
            for dt,_ in seq.channels['iq_i']:
                self.assertEqual(dt%8,0)

    def test_echo_phase_cycle_simulation_and_iq_requirement(self):
        cfg=replace(PulsedConfig(),mode='T2',start=5000,stop=200000,points=5,settling_s=0)
        result=run_pulsed(SimStation(StationConfig(simulation_noise_v=0)),cfg)
        self.assertEqual(result.state,'COMPLETED',result.error)
        self.assertGreater(result.points[0].difference,10*result.points[-1].difference)
        self.assertEqual(result.document()['units']['x'],'ns')
        self.assertEqual(result.points[0].sequences['phase_180']['metadata']['final_phase_deg'],180)
        with self.assertRaisesRegex(ValueError,'I/Q'):
            run_pulsed(SimStation(StationConfig(sg_iq=False)),cfg)

    def test_reference_reserves_pi_and_all_channels_have_same_duration(self):
        cfg=PulsedConfig()
        signal=compile_pulsed(cfg,123456,True)
        reference=compile_pulsed(cfg,123456,False)
        self.assertEqual(signal.duration_ns,reference.duration_ns)
        self.assertEqual(signal.duration_ns%8,0)
        self.assertEqual(signal.channels['laser'],reference.channels['laser'])
        self.assertEqual(signal.channels['scope_trigger'],reference.channels['scope_trigger'])
        self.assertEqual(signal.metadata['readout_start_ns']-signal.metadata['pi_end_ns'],123456)
        self.assertEqual(signal.channels['laser'][0][1],0)  # active low
        for pattern in signal.channels.values():
            self.assertEqual(sum(dt for dt,_ in pattern),signal.duration_ns)
        for dt,_ in signal.channels['iq_i']:
            self.assertEqual(dt%8,0)

    def test_t1_simulation_decays_and_retains_raw_and_sequences(self):
        station=SimStation(StationConfig(simulation_noise_v=0))
        result=run_pulsed(station,replace(PulsedConfig(),points=5,settling_s=0))
        self.assertEqual(result.state,'COMPLETED',result.error)
        self.assertGreater(result.points[0].difference,5*result.points[-1].difference)
        self.assertEqual(len(result.points[0].signal_trace.samples_v),1000)
        self.assertFalse(result.points[0].sequences['reference']['metadata']['with_pi'])
        self.assertIn('SYNTHETIC',result.document()['provenance'])
        self.assertFalse(station.rf.enabled)
        self.assertFalse(station.pulse.laser_on)

    def test_pulsed_odmr_resonance_and_fault_partial_save(self):
        cfg=PulsedConfig(mode='PULSED_ODMR',start=2.85e9,stop=2.878e9,points=15,settling_s=0)
        result=run_pulsed(SimStation(StationConfig(simulation_noise_v=0)),cfg)
        self.assertEqual(result.state,'COMPLETED',result.error)
        self.assertGreater(result.points[7].difference,5*result.points[0].difference)
        self.assertEqual({point.frequency_hz for point in result.points}, set(cfg.axis()))
        for point in result.points:
            sequence = point.sequences['pi']
            self.assertEqual(sequence['metadata']['readout_start_ns'], 3_003_000)
            self.assertEqual(sequence['metadata']['pi_start_ns'], 3_001_000)
            self.assertEqual(sequence['metadata']['pi_end_ns'], 3_002_000)
            self.assertEqual(sequence['metadata']['trigger_start_ns'], 2_999_600)
            area = point.signal_windows['signal_area_v_s']
            self.assertAlmostEqual(area, (point.signal_windows['signal_v'] - point.signal_windows['baseline_v']) * 350e-9)
        station=SimStation(StationConfig(simulation_fail_after=4))
        result=run_pulsed(station,cfg)
        self.assertEqual(result.state,'ERROR')
        self.assertEqual(len(result.points),1)
        self.assertFalse(station.rf.enabled)
        self.assertFalse(station.pulse.laser_on)

    def test_late_pi_preserves_dark_baseline_and_guard_for_short_and_long_dark(self):
        for dark in (3000, 3_000_000):
            cfg = PulsedConfig(mode="PULSED_ODMR", start=2.86e9, stop=2.89e9, pi_ns=150, dark_ns=dark)
            near = cfg.with_mw_near_readout()
            signal = compile_pulsed(near, 2.87e9, True)
            reference = compile_pulsed(near, 2.87e9, False)
            baseline = signal.metadata["trigger_start_ns"] + near.baseline_start_ns
            cursor = 0
            end_of_iq = 0
            for duration, level in signal.channels["iq_i"]:
                cursor += duration
                if level:
                    end_of_iq = cursor
            self.assertLessEqual(end_of_iq, baseline)
            self.assertLess(signal.metadata["tau_ns"], 1000)
            self.assertEqual(signal.channels["laser"], reference.channels["laser"])

    def test_stop_and_unverified_hardware_never_opens(self):
        stop=Event()
        station=SimStation(StationConfig())
        result=run_pulsed(station,replace(PulsedConfig(),points=5,settling_s=0),stop,
                          on_point=lambda p: stop.set())
        self.assertEqual(result.state,'STOPPED')
        self.assertEqual(len(result.points),1)
        station.simulated=False
        station.config=replace(station.config,scope_address='unused',wiring_verified=True)
        station.open=Mock()
        with self.assertRaisesRegex(ValueError,'kalibrację'):
            run_pulsed(station,PulsedConfig())
        station.open.assert_not_called()

    def test_incomplete_triggered_average_retries_only_the_failed_phase(self):
        station = SimStation(StationConfig(simulation_noise_v=0))
        acquire = station.scope.read_pulsed
        notifications = Mock()
        def capture():
            notifications()
            if notifications.call_count == 1:
                raise PulsedAcquisitionIncomplete('1/16')
            return acquire()
        station.scope.read_pulsed = capture
        messages = []
        cfg = replace(PulsedConfig(), points=2, settling_s=0)
        run = run_pulsed(station, cfg, on_status=messages.append)
        self.assertEqual(run.state, 'COMPLETED', run.error)
        self.assertEqual(len(run.points), 2)
        self.assertEqual(notifications.call_count, 5)
        self.assertEqual(sum('Ponawiam' in message for message in messages), 1)
        self.assertFalse(station.rf.enabled)

    def test_inverted_optical_step_requires_matching_detector_polarity(self):
        station = SimStation(StationConfig(simulation_noise_v=0))
        acquire = station.scope.read_pulsed
        def inverted():
            trace = acquire()
            return replace(trace, samples_v=[-v for v in trace.samples_v])
        station.scope.read_pulsed = inverted
        cfg = replace(PulsedConfig(), points=2, settling_s=0)
        bad = run_pulsed(station, cfg)
        self.assertEqual(bad.state, 'ERROR')
        self.assertIn('polaryzację AOM na D3', bad.error)
        self.assertEqual(bad.points, [])
        good = run_pulsed(SimStation(StationConfig(photodiode_inverted=True)), cfg)
        self.assertEqual(good.state, 'COMPLETED', good.error)

    def test_windows_reject_missing_baseline_and_zero_reference(self):
        from nv_lab.core.odmr import Waveform
        with self.assertRaisesRegex(ValueError,'próbek'):
            window_means(Waveform([.07]*1000,1e-6),PulsedConfig())
        with self.assertRaisesRegex(ValueError,'zeru'):
            window_means(Waveform([.07]*1000,20e-9),PulsedConfig())


class ScopePulseTests(unittest.TestCase):
    def test_pulsed_setup_attributes_range_error_to_the_rejected_command(self):
        scope, resource = self.make_scope()
        resource.query.side_effect = lambda _: (
            '-222,"Data out of range"' if resource.write.call_args == call(":TIM:RANG 2e-05")
            else '0,"OK"'
        )
        with self.assertRaisesRegex(RuntimeError, r":TIM:RANG 2e-05.*-222"):
            scope.configure_pulsed(PulsedConfig(), StationConfig())
        self.assertIn(call(":CHAN1:DISP 1"), resource.write.call_args_list)
        self.assertNotIn(call(":RUN"), resource.write.call_args_list)

    def test_rabi_scans_pulse_width_with_matching_readout_timing(self):
        config = PulsedConfig(mode="RABI", start=20, stop=220, points=5, settling_s=0)
        run = run_pulsed(SimStation(StationConfig(simulation_noise_v=0)), config)
        self.assertEqual(run.state, "COMPLETED", run.error)
        self.assertEqual([point.x for point in run.points], [20, 70, 120, 170, 220])
        self.assertEqual({point.frequency_hz for point in run.points}, {config.frequency_hz})
        self.assertEqual(config.signal_start_ns, 700)
        for point in run.points:
            signal = point.sequences["mw_pulse"]
            ref = point.sequences["reference"]
            self.assertEqual(sum(dt for dt, level in signal["channels"]["mw_gate"] if level), point.x)
            self.assertFalse(any(level for _, level in ref["channels"]["mw_gate"]))
            self.assertEqual(signal["channels"]["scope_trigger"], ref["channels"]["scope_trigger"])
            self.assertEqual(signal['metadata']['readout_start_ns'], 3_005_000)
            self.assertEqual(signal['metadata']['pi_start_ns'], 3_001_000)

    def test_matching_trigger_level_is_read_without_rewriting(self):
        scope, resource = self.make_scope()
        resource.query.side_effect = lambda command: (
            '+2.50000E-01' if command == ':TRIG:EDGE:LEV? CHAN1' else '0,"OK"')
        scope.configure_pulsed(PulsedConfig(), StationConfig())
        resource.query.assert_any_call(':TRIG:EDGE:LEV? CHAN1')
        self.assertFalse(any(args[0].startswith(':TRIG:EDGE:LEV ') for args, _ in resource.write.call_args_list))

    def make_scope(self):
        resource=Mock()
        resource.query.side_effect=lambda cmd:{':TER?':'1',':AER?':'0',':WAV:COUN?':'16',
            ':WAV:PRE?':'1,2,4,16,2e-8,0,0,0.00001,0.001,32768',':SYST:ERR?':'0,"OK"'}[cmd]
        resource.query_binary_values.return_value=[32768,33768,39768,40768]
        scope=DSOX2014A(resource,2)
        scope.pulsed=PulsedConfig()
        return scope,resource

    def test_unsigned_word_uses_actual_preamble(self):
        scope,resource=self.make_scope()
        trace=scope.read_pulsed()
        self.assertAlmostEqual(trace.samples_v[2],.071)
        self.assertTrue(trace.metadata['trigger_verified'])
        self.assertEqual(resource.query_binary_values.call_args.kwargs['datatype'],'H')
        self.assertFalse(resource.query_binary_values.call_args.kwargs['is_big_endian'])

    def test_pulse_transfer_reduces_points_only_for_scope_range_error(self):
        scope, resource = self.make_scope()

        def response(command):
            if command == ":SYST:ERR?":
                return '-222,"Data out of range"' if resource.write.call_args == call(":WAV:POIN 1000") else '0,"OK"'
            return {":TER?": "+1", ":WAV:COUN?": "+16",
                    ":WAV:PRE?": "1,2,4,16,2e-8,0,0,0.00001,0,32768"}[command]

        resource.query.side_effect = response
        trace = scope.read_pulsed()
        self.assertEqual(resource.write.call_args_list, [call(":STOP"), call(":WAV:POIN 1000"),
                                                         call(":WAV:POIN 500")])
        self.assertEqual(trace.metadata["waveform_points_requested"], 1000)
        self.assertEqual(trace.metadata["waveform_points_transferred"], 4)

    def test_stale_trigger_and_incomplete_average_rejected(self):
        scope,resource=self.make_scope()
        resource.query.side_effect=lambda cmd:'0'
        with self.assertRaisesRegex(RuntimeError,'świeżego triggera'):
            scope.read_pulsed()
        resource.query.side_effect=lambda cmd:'1' if cmd==':TER?' else '8'
        with self.assertRaisesRegex(RuntimeError,'uśrednianie'):
            scope.read_pulsed()
        resource.query_binary_values.assert_not_called()

    def test_word_ascii_comparison_and_mismatch(self):
        scope,resource=self.make_scope()
        resource.query_ascii_values.return_value=[.001,.011,.071,.081]
        self.assertLess(scope.verify_word_ascii()['max_difference_v'],1e-12)
        resource.query_ascii_values.return_value=[.01]*4
        with self.assertRaisesRegex(ValueError,'skalowanie'):
            scope.verify_word_ascii()
        self.assertEqual(resource.write.call_args.args[0],':WAV:FORM WORD')

    def test_holes_and_clipping_are_detected(self):
        preamble='1,2,3,16,2e-8,0,0,0.00001,0,32768'
        with self.assertRaisesRegex(ValueError,'dziury'):
            decode_waveform(preamble,[32768,0,33768],word=True,averaged=True)
        trace=decode_waveform(preamble,[32768,65280,33768],word=True,averaged=True)
        self.assertTrue(trace.metadata['clipped'])

    def test_arm_starts_run_without_an_aer_event_and_can_stop(self):
        scope,resource=self.make_scope()
        scope.arm_pulsed(Event(),.1)
        writes=[c.args[0] for c in resource.write.call_args_list]
        self.assertLess(writes.index(':ACQ:TYPE NORM'),writes.index(':RUN'))
        self.assertNotIn(call(':AER?'), resource.query.call_args_list)
        stop=Event();stop.set()
        from nv_lab.experiments.cw_odmr import Cancelled
        with self.assertRaises(Cancelled):scope.arm_pulsed(stop,.1)
