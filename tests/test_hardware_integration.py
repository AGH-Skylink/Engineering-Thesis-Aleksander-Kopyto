"""Exercise actual PyVISA/QCoDeS adapters against local SCPI servers, never lab devices."""
from contextlib import contextmanager
import importlib.util
import socketserver
import threading
import struct
import unittest
from unittest.mock import patch

from nv_lab.core.odmr import CWConfig, StationConfig
from nv_lab.experiments.cw_odmr import run_cw
from nv_lab.hardware.station import RealStation

AVAILABLE = all(importlib.util.find_spec(name) for name in ("pyvisa_py", "qcodes", "pulsestreamer"))


@contextmanager
def scpi_station(bad_scope=False, pulsed=False, scope_model='DSO-X3034A', *, arm_delay_polls=0, trigger_level=.25):
    state = {"frequency": 2.87e9, "power": -30.0, "rf": 0, "modulation": 0,
             "type": 0, "qfnc": 0, "sfnc": 2, "srat": 10.0, "sdev": 2e6,
             "sg_commands": [], "scope_commands": [], "pulse_states": [], "rf_during_read": [],
             "scope_average": 1, "scope_format": "BYTE", "trigger_level": trigger_level}
    state['stream_records']=[]
    state["armed_when_streamed"] = []

    class RFHandler(socketserver.StreamRequestHandler):
        def handle(self):
            for line in self.rfile:
                command = line.decode().strip()
                state["sg_commands"].append(command)
                upper = command.upper()
                key = {"FREQ": "frequency", "AMPR": "power", "ENBR": "rf",
                       "MODL": "modulation", "TYPE": "type", "QFNC": "qfnc", "SFNC": "sfnc",
                       "SRAT": "srat", "SDEV": "sdev"}.get(upper.split()[0].rstrip("?"))
                if upper == "*IDN?":
                    reply = "Stanford Research Systems,SG386,LOCALTEST,1.0"
                elif upper.endswith("?"):
                    reply = str(state[key]) if key else "0"
                else:
                    if key:
                        value = float(command.split()[1])
                        state[key] = value if key in ("frequency", "power", "srat", "sdev") else int(value)
                    continue
                self.wfile.write(reply.encode() + b"\n")

    class ScopeHandler(socketserver.StreamRequestHandler):
        def handle(self):
            arm_polls = 0
            running = False
            for line in self.rfile:
                command = line.decode().strip().upper()
                state["scope_commands"].append(command)
                if command == "*IDN?":
                    reply = "UNKNOWN,WRONGMODEL,SN,1" if bad_scope else f"AGILENT TECHNOLOGIES,{scope_model},LOCALTEST,1"
                elif command == ":AER?":
                    if running:
                        arm_polls += 1
                    armed = running and arm_delay_polls is not None and arm_polls > arm_delay_polls
                    state["scope_arm_seen"] = armed
                    reply = f"+{int(armed)}"
                elif command == ":TER?":
                    reply = "+1"
                elif command == ":TRIG:EDGE:LEV? CHAN1":
                    reply = str(state["trigger_level"])
                elif command == ":WAV:PRE?":
                    if pulsed:
                        reply = f"1,2,1000,{state['scope_average']},2e-8,0,0,0.00001,0,32768"
                    elif state["scope_format"] == "WORD":
                        reply = f"1,2,100,{state['scope_average']},1e-6,0,0,0.00001,0,32768"
                    else:
                        reply = "0,0,100,1,1e-6,0,0,0.001,0,128"
                elif command == ":WAV:COUN?":
                    reply = str(state["scope_average"])
                elif command == ":WAV:DATA?":
                    state["rf_during_read"].append(state["rf"])
                    # 70 mV OFF, 68 mV ON. IEEE block header and newline are real bytes.
                    data = bytes([196 if state["rf"] else 198]) * 100
                    if pulsed:
                        has_pi=any(level for _,level in state['sequence'].getDigital()[1][0])
                        values=[200 if i<25 else (6500 if has_pi and i<85 else 7200) for i in range(1000)]
                        data=struct.pack('<1000H',*[32768+v for v in values])
                    elif state["scope_format"] == "WORD":
                        data = struct.pack("<H", 32768 + (6800 if state["rf"] else 7000)) * 100
                    length = str(len(data)).encode()
                    self.wfile.write(b"#" + str(len(length)).encode() + length + data + b"\n")
                    continue
                elif command == ":SYST:ERR?":
                    reply = '0,"No error"'
                elif command.endswith("?"):
                    reply = "1"
                else:
                    if command in (":RUN", ":STOP"):
                        running = command == ":RUN"
                        arm_polls = 0
                    if command.startswith(":ACQ:COUN "):
                        state["scope_average"] = int(command.split()[1])
                    if command.startswith(":WAV:FORM "):
                        state["scope_format"] = command.split()[1]
                    if command.startswith(":TRIG:EDGE:LEV "):
                        state["trigger_level"] = float(command.split()[1].split(",")[0])
                    continue
                self.wfile.write(reply.encode() + b"\n")

    class Server(socketserver.ThreadingTCPServer):
        daemon_threads = True

    class FakePulse:
        def __init__(self, address):
            pass
        def constant(self, outputs):
            state["pulse_states"].append(outputs)
        def getSerial(self):
            return "LOCALTEST"
        def getFirmwareVersion(self):
            return "2.1"
        def setSquareWave125MHz(self, channels):
            assert channels == []
        def createSequence(self):
            from pulsestreamer import Sequence
            return Sequence()
        def setTrigger(self,start,rearm):
            state['trigger']=(start,rearm)
        def stream(self,sequence,repeats,final):
            state['stream_records'].append(sequence)
            state["armed_when_streamed"].append(state.get("scope_arm_seen", False))
            state['sequence']=sequence
            state['repeats']=repeats
            state['final']=final
        def hasFinished(self):
            return True

    with Server(("127.0.0.1", 0), RFHandler) as rf, Server(("127.0.0.1", 0), ScopeHandler) as scope:
        threads = [threading.Thread(target=lambda s=s: s.serve_forever(poll_interval=0.01), daemon=True)
                   for s in (rf, scope)]
        for thread in threads:
            thread.start()
        config = StationConfig(sg_address=f"TCPIP0::127.0.0.1::{rf.server_address[1]}::SOCKET",
                               scope_address=f"TCPIP0::127.0.0.1::{scope.server_address[1]}::SOCKET",
                               pulse_address="local-test-no-network", wiring_verified=True)
        try:
            yield config, state, FakePulse
        finally:
            rf.shutdown(); scope.shutdown()
            for thread in threads:
                thread.join(2)


@unittest.skipUnless(AVAILABLE, "Install [hardware] to test real adapters against local servers")
class AdapterIntegrationTests(unittest.TestCase):
    def test_2014a_remains_supported_with_shared_capture_profile(self):
        with scpi_station(scope_model='DSO-X 2014A') as (config,state,pulse):
            with patch('pulsestreamer.PulseStreamer',pulse):
                result=run_cw(RealStation(config),CWConfig(points=2,averages=1,waveform_points=100,settling_s=0))
            self.assertEqual(result.state,'COMPLETED',result.error)
            self.assertEqual(result.points[0].rf_on[0].metadata['scope_model'],'DSOX2014A')
    def test_echo_real_adapters_send_opposite_i_phases_with_identical_digital_timing(self):
        from nv_lab.core.pulsed import PulsedConfig
        from nv_lab.experiments.pulsed import run_pulsed
        from dataclasses import replace
        with scpi_station(pulsed=True) as (config,state,pulse):
            with patch('pulsestreamer.PulseStreamer',pulse):
                result=run_pulsed(RealStation(config),replace(PulsedConfig(),mode='T2',start=5000,
                    stop=200000,points=2,settling_s=0,timings_verified=True))
            self.assertEqual(result.state,'COMPLETED',(result.error,result.cleanup_errors))
            reference,signal=state['stream_records'][:2]
            self.assertTrue(any(level<0 for _,level in reference.getAnalog()[0][0]))
            self.assertFalse(any(level<0 for _,level in signal.getAnalog()[0][0]))
            self.assertEqual(reference.getDigital()[1][0],signal.getDigital()[1][0])
            self.assertEqual(state['rf'],0)

    def test_actual_word_visa_and_vendor_sequence_for_pulsed_engine(self):
        from nv_lab.core.pulsed import PulsedConfig
        from nv_lab.experiments.pulsed import run_pulsed
        from dataclasses import replace
        with scpi_station(pulsed=True) as (config,state,pulse):
            with patch('pulsestreamer.PulseStreamer',pulse):
                result=run_pulsed(RealStation(config),replace(PulsedConfig(),points=2,
                    settling_s=0,timings_verified=True,average_count=4096))
            self.assertEqual(result.state,'COMPLETED',(result.error,result.cleanup_errors))
            self.assertEqual(len(result.points),2)
            self.assertGreater(result.points[0].difference,.05)
            self.assertEqual(state['repeats'],4098)
            self.assertEqual(result.points[0].signal_trace.metadata["waveform_count"], 4096)
            self.assertEqual(state['final'],([3],0,0))
            self.assertIn(':WAV:FORM WORD',state['scope_commands'])
            self.assertIn(':WAV:UNS 1',state['scope_commands'])
            self.assertEqual(state['scope_commands'].count(':RUN'),4)
            self.assertEqual(state['rf'],0)
            self.assertEqual(state['pulse_states'][-1],([3],0,0))

    def test_rabi_stream_keeps_laser_three_ms_on_and_off_even_between_repeats(self):
        from nv_lab.core.pulsed import PulsedConfig
        from nv_lab.experiments.pulsed import run_pulsed

        with scpi_station(pulsed=True, trigger_level=.4) as (config, state, pulse):
            settings = PulsedConfig(mode="RABI", start=500, stop=1500, points=2,
                                    average_count=4096, settling_s=0, timings_verified=True)
            with patch('pulsestreamer.PulseStreamer', pulse):
                result = run_pulsed(RealStation(config), settings)
            self.assertEqual(result.state, 'COMPLETED', (result.error, result.cleanup_errors))
            self.assertIn(':TRIG:EDGE:LEV 2.5E-1,CHAN1', state['scope_commands'])
            self.assertEqual(state['trigger_level'], .25)
            self.assertEqual(state['repeats'], 1)
            signal = state['stream_records'][1].getDigital()
            self.assertEqual(signal[3][0], [(3_000_000, 0), (3_000_000, 1)] * 4098 + [(3_000_000, 0)])
            self.assertEqual([dt for dt, level in signal[1][0] if level], [500] * 4098)
            elapsed = 0
            trigger_edges = []
            for duration, level in signal[0][0]:
                if level:
                    trigger_edges.append((elapsed, duration))
                elapsed += duration
            self.assertEqual(trigger_edges, [(5_999_500 + i*6_000_000, 300) for i in range(4098)])
            self.assertEqual(state['rf'], 0)

    def test_actual_visa_driver_sweep_and_iq_cleanup(self):
        with scpi_station() as (config, state, pulse):
            with patch("pulsestreamer.PulseStreamer", pulse):
                result = run_cw(RealStation(config), CWConfig(points=3, averages=1,
                                      waveform_points=100, settling_s=0,
                                      scope_scale_v_div=0.1, scope_offset_v=0.02))
            self.assertEqual(result.state, "COMPLETED", (result.error, result.cleanup_errors))
            self.assertEqual(len(result.points), 3)
            self.assertEqual(result.points[0].rf_on[0].metadata['scope_model'],'DSOX3034A')
            self.assertAlmostEqual(result.points[0].signal_v, 0.068)
            self.assertAlmostEqual(result.points[0].reference_v, 0.070)
            self.assertAlmostEqual(result.points[0].contrast, 2/70)
            self.assertIn("TYPE 6", state["sg_commands"])
            self.assertIn("QFNC 5", state["sg_commands"])
            self.assertIn("MODL 1", state["sg_commands"])
            self.assertEqual(state["rf"], 0)
            self.assertEqual(state["pulse_states"][-1], ([3], 0, 0))
            self.assertNotIn("*RST", state["sg_commands"] + state["scope_commands"])
            self.assertEqual(state["scope_commands"].count(":DIG CHAN2"), 6)
            commands = state["scope_commands"]
            self.assertLess(commands.index(":CHAN2:SCAL 0.1"), commands.index(":CHAN2:OFFS 0.02"))
            self.assertLess(commands.index(":CHAN2:OFFS 0.02"), commands.index(":DIG CHAN2"))

    def test_wrong_scope_model_stops_before_acquisition_and_blanks_outputs(self):
        with scpi_station(bad_scope=True) as (config, state, pulse):
            with patch("pulsestreamer.PulseStreamer", pulse):
                result = run_cw(RealStation(config), CWConfig(points=3, averages=1,
                                       waveform_points=100, settling_s=0))
            self.assertEqual(result.state, "ERROR")
            self.assertIn("Oczekiwano DSO-X", result.error)
            self.assertEqual(state["rf"], 0)
            self.assertEqual(state["pulse_states"][-1], ([3], 0, 0))
            self.assertEqual(state["scope_commands"], ["*IDN?"])

    def test_monitor_channels_read_stopped_record_and_restore_photodiode_source(self):
        from dataclasses import replace
        from nv_lab.core.pulsed import PulsedConfig
        from nv_lab.experiments.pulsed import run_pulsed

        for pulsed in (False, True):
            with self.subTest(pulsed=pulsed), scpi_station(pulsed=pulsed) as (config, state, pulse):
                station = RealStation(config, monitor_channels=(3, 4))
                frames = []

                def read_monitors(_):
                    for channel in (3, 4):
                        frames.append(station.scope.read_monitor(channel, word=pulsed))

                with patch("pulsestreamer.PulseStreamer", pulse):
                    if pulsed:
                        result = run_pulsed(
                            station, replace(PulsedConfig(), points=2, timings_verified=True),
                            on_point=read_monitors,
                        )
                    else:
                        result = run_cw(
                            station, CWConfig(points=2, averages=1, waveform_points=100, settling_s=0),
                            on_point=read_monitors,
                        )
                self.assertEqual(result.state, "COMPLETED", result.error)
                self.assertEqual([frame.metadata["channel"] for frame in frames], [3, 4, 3, 4])
                commands = state["scope_commands"]
                self.assertIn(":CHAN3:DISP 1", commands)
                self.assertIn(":CHAN4:DISP 1", commands)
                self.assertEqual(commands.count(":DIG CHAN2,CHAN3,CHAN4"), 0 if pulsed else 4)
                for index, command in enumerate(commands):
                    if command in (":WAV:SOUR CHAN3", ":WAV:SOUR CHAN4"):
                        self.assertEqual(commands[index + 1:index + 4],
                                         [":WAV:PRE?", ":WAV:DATA?", ":WAV:SOUR CHAN2"])

    def test_pulsed_d0_waits_for_scope_arm_and_never_starts_after_timeout(self):
        from dataclasses import replace
        from nv_lab.core.pulsed import PulsedConfig
        from nv_lab.experiments.pulsed import run_pulsed

        for delay in (2, None):
            with self.subTest(arm_delay_polls=delay), scpi_station(
                pulsed=True, arm_delay_polls=delay,
            ) as (config, state, pulse):
                with patch("pulsestreamer.PulseStreamer", pulse):
                    result = run_pulsed(
                        RealStation(replace(config, timeout_s=0.5)),
                        replace(PulsedConfig(), points=2, timings_verified=True, settling_s=0),
                    )
                self.assertIn(":TRIG:SWE NORM", state["scope_commands"])
                self.assertIn(":TRIG:EDGE:SOUR CHAN1", state["scope_commands"])
                self.assertIn(":TRIG:EDGE:SLOP POS", state["scope_commands"])
                self.assertIn(":TRIG:EDGE:LEV? CHAN1", state["scope_commands"])
                if delay is None:
                    self.assertEqual(result.state, "ERROR")
                    self.assertIn("nie potwierdził uzbrojenia", result.error)
                    self.assertEqual(result.points, [])
                    self.assertEqual(state["stream_records"], [])
                    self.assertNotIn("ENBR 1", state["sg_commands"])
                    self.assertNotIn(":WAV:DATA?", state["scope_commands"])
                else:
                    self.assertEqual(result.state, "COMPLETED", result.error)
                    self.assertEqual(len(result.points), 2)
                    self.assertEqual(state["armed_when_streamed"], [True] * 4)
                self.assertEqual(state["rf"], 0)
                self.assertEqual(state["pulse_states"][-1], ([3], 0, 0))

    def test_sg386_ramp_and_ch4_setup_without_rf_or_pulse_streamer(self):
        from contextlib import closing
        import pyvisa
        from nv_lab.hardware.dsox2014a import InfiniiVisionScope
        from nv_lab.hardware.sg386 import open_sg386

        with scpi_station() as (config, state, _):
            state.update(type=6, qfnc=5, modulation=1)
            with closing(pyvisa.ResourceManager(config.backend)) as manager:
                rf, _ = open_sg386(manager, config.sg_address, config.timeout_s)
                with closing(rf), closing(manager.open_resource(config.scope_address)) as resource:
                    scope = InfiniiVisionScope(resource, 4)
                    scope.identify()
                    with rf.modulation_ramp(5):
                        scope.configure_ramp_preview(100, 5)
                        self.assertEqual((state["type"], state["sfnc"], state["srat"]), (3, 1, 5))
                        self.assertEqual((state["modulation"], state["rf"]), (1, 0))
                    self.assertEqual(rf.ask("MODL?").strip(), "1")
                    self.assertEqual((state["type"], state["modulation"], state["qfnc"]), (6, 1, 5))
                    self.assertEqual((state["sfnc"], state["srat"], state["sdev"]), (2, 10.0, 2e6))
            self.assertNotIn("ENBR 1", state["sg_commands"])
            self.assertEqual(state["pulse_states"], [])
            for command in (":CHAN4:IMP ONEM", ":TRIG:EDGE:SOUR CHAN4", ":TIM:RANG 0.4"):
                self.assertIn(command, state["scope_commands"])

    def test_cw_averages_off_and_on_separately_and_enables_rf_for_on(self):
        with scpi_station() as (config, state, pulse):
            with patch("pulsestreamer.PulseStreamer", pulse):
                result = run_cw(RealStation(config), CWConfig(points=2, averages=1,
                    waveform_points=100, settling_s=0, scope_average_count=4096))
            self.assertEqual(result.state, "COMPLETED", result.error)
            self.assertEqual(state["rf_during_read"], [0, 1, 0, 1])
            self.assertEqual(state["rf"], 0)
            self.assertEqual(result.points[0].rf_off[0].metadata["waveform_count"], 4096)
            self.assertEqual(result.points[0].rf_on[0].metadata["waveform_count"], 4096)
            self.assertIn(":ACQ:TYPE AVER", state["scope_commands"])
            self.assertIn(":ACQ:COUN 4096", state["scope_commands"])

    @unittest.skipUnless(importlib.util.find_spec("PySide6"), "Requires PySide6")
    def test_live_ramp_can_enable_type_n_and_returns_d1_to_termination(self):
        from dataclasses import replace
        from nv_lab.ui.live_scope import LiveScopeWorker

        with scpi_station() as (config, state, pulse):
            worker = LiveScopeWorker(replace(config, scope_channel=4), False, 100,
                                     ramp_rate=5, ramp_power=-26)
            errors, frames, output_states = [], [], []

            def receive(trace):
                frames.append(trace)
                output_states.append((state["rf"], state["pulse_states"][-1]))
                worker.stop_requested.set()

            worker.frame.connect(receive)
            worker.failed.connect(errors.append)
            with patch("pulsestreamer.PulseStreamer", pulse):
                worker.run()
            self.assertEqual(errors, [])
            self.assertEqual(len(frames), 1)
            self.assertEqual(frames[0].metadata["channel"], 4)
            self.assertEqual(output_states, [(1, ([3, 1], 0.0, 0.0))])
            self.assertEqual(state["rf"], 0)
            self.assertNotIn(1, state["pulse_states"][-1][0])
            self.assertIn("AMPR -26.0", state["sg_commands"])
