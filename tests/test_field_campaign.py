"""The field must be verified before an optical point is accepted."""

from contextlib import contextmanager
from threading import Event
from types import SimpleNamespace
import unittest

from nv_lab.core.odmr import CWConfig, StationConfig
from nv_lab.core.coil import logarithmic_field_currents
from nv_lab.core.pulsed import PulsedConfig
from nv_lab.experiments.cw_odmr import run_cw
from nv_lab.experiments.pulsed import run_pulsed
from nv_lab.hardware.simulators import SimStation
from nv_lab.field_campaign import FieldAtPoints, doublet_model, point_budget
from nv_lab.field_campaign import cw_configuration, pulse_configuration, main
from nv_lab.core.resonance_grid import resonance_grid
from nv_lab.experiments.cw_odmr import Cancelled


class FocusedScanTests(unittest.TestCase):
    profile = {"calibration": {"joint_spin1": {
        "magnitude_mt_per_a": .553, "D_mhz": [2870.],
        "projection_factors_mt_per_a": [.48,.02,.04,.42]}}}

    def test_grid_is_four_times_denser_in_union_of_windows(self):
        x = resonance_grid(self.profile, .696, .2)
        self.assertEqual(set(b-a for a,b in zip(x,x[1:])), {50000,200000})
        self.assertEqual(x[1]-x[0],200000)
        for f in (2861e6,2870e6,2879e6):
            i = min(range(len(x)), key=lambda j: abs(x[j]-f))
            self.assertEqual(x[i+1]-x[i],50000)
        self.assertLess(len(x),1001)
        with self.assertRaises(ValueError):
            resonance_grid({}, .5, .2)

    def test_cw_and_pulsed_preserve_grid_in_json(self):
        import json
        from dataclasses import asdict, replace
        cw = cw_configuration(.5, None, .2, 256, focus_profile=self.profile)
        args = SimpleNamespace(pulse_averages=512)
        pulse = pulse_configuration("PULSED_ODMR", 2870., 160, args, cw)
        for cfg in (cw,pulse):
            loaded = type(cfg)(**json.loads(json.dumps(asdict(cfg))))
            self.assertEqual(cw.frequencies(), loaded.axis() if cfg is pulse else loaded.frequencies())
            with self.assertRaises(ValueError):
                replace(loaded, frequency_grid_hz=[loaded.frequency_grid_hz[0]]*loaded.points).validate()
        with self.assertRaises(ValueError):
            PulsedConfig(mode="T1",frequency_grid_hz=cw.frequency_grid_hz).validate()

    def test_three_warm_probes_stop_and_disable_without_retry(self):
        calls = []
        def request(op, *args):
            calls.append(op)
            return {"enabled":False,"warm":True,"resistance_ohm":.87}
        guard = SimpleNamespace(simulated=True, request=request)
        stop = Event()
        field = FieldAtPoints(guard,.5,stop,CWConfig(),StationConfig())
        with self.assertRaisesRegex(Cancelled,"Trzy kontrole"):
            field._ready(5.)
        self.assertTrue(stop.is_set())
        self.assertEqual(calls, ["status", "enable", "enable", "enable", "off"])

    def test_resume_cannot_change_polarity(self):
        import json, tempfile
        from pathlib import Path
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as folder:
            p = Path(folder)
            (p/"campaign.json").write_text(json.dumps({"coil_polarity":-1}))
            (p/"profile.json").write_text(json.dumps({"max_current_a":2.98}))
            with patch("nv_lab.field_campaign.CoilGuard") as guard, self.assertRaises(SystemExit):
                main(["--resume","--output-dir",folder,"--coil-profile",str(p/"profile.json")])
            guard.assert_not_called()


class FieldPointTests(unittest.TestCase):
    def test_calibration_records_strain_doublet(self):
        import math
        import numpy as np
        from nv_lab.core.fitting import MeasurementSeries
        from nv_lab.core.magnetics import GAMMA_MHZ_PER_MT
        x = np.linspace(2840, 2900, 401)
        def spectrum(axial):
            y = .4 + sum(4/3*sum(1/(1+4*((x-f)/7.)**2) for f in (2870-h, 2870+h))
                         for h in (math.hypot(1.6, axial-2.16*state) for state in (-1, 0, 1)))
            return MeasurementSeries("CW_ODMR", x*1e6, y+np.random.default_rng(4).normal(0, .03, len(x)), "%")
        zero = doublet_model(spectrum(0.))
        self.assertTrue(zero["strain_fitted"])
        self.assertAlmostEqual(zero["strain_mhz"], 1.6, delta=.2)
        field = doublet_model(spectrum(GAMMA_MHZ_PER_MT*.1), .2, zero["strain_mhz"])
        self.assertAlmostEqual(field["doublets"][-1]["projection_mt"], .1, delta=.015)
        self.assertIsNone(doublet_model(spectrum(0.), .2))
        flat = MeasurementSeries("CW_ODMR", x*1e6, np.random.default_rng(1).normal(0, .03, len(x)), "%")
        self.assertIn("error", doublet_model(flat))

    def test_field_cooling_increases_before_warm_limit(self):
        guard=SimpleNamespace(simulated=False,resistance_ohm=.81)
        field=FieldAtPoints(guard,2.98,Event(),CWConfig(averages=1,scope_average_count=256),StationConfig())
        self.assertGreaterEqual(field._cooling_rest({"resistance_ohm":.81}),40.)
        self.assertGreaterEqual(field._cooling_rest({"resistance_ohm":.81*1.04}),120.)

    def test_cw_retries_interrupted_pair_with_new_field_window(self):
        from pyvisa.constants import StatusCode
        from pyvisa.errors import VisaIOError

        station=SimStation(StationConfig(wiring_verified=True))
        station.simulated=False
        capture=station.scope.capture
        calls=[]
        recovered=[]
        entered=[]

        def capture_with_failure():
            calls.append(True)
            if len(calls)==2:
                raise VisaIOError(StatusCode.error_input_protocol_violation)
            return capture()

        @contextmanager
        def field(index,_x):
            entered.append(index)
            yield

        station.scope.capture=capture_with_failure
        station.scope.recover_transport=lambda:recovered.append(True)
        result=run_cw(station,CWConfig(points=2,averages=1,settling_s=0),point_context=field)
        self.assertEqual(result.state,"COMPLETED")
        self.assertEqual([point.index for point in result.points],[0,1])
        self.assertEqual(entered,[0,0,1])
        self.assertEqual(recovered,[True])
        self.assertFalse(station.rf.enabled)

    def test_cw_field_window_includes_hardware_averaging(self):
        budget=point_budget(CWConfig(averages=1,scope_average_count=256),StationConfig())
        self.assertGreater(budget,2*256*.02+5.)
        self.assertLess(budget+5.,60.)

    def test_logarithmic_field_grid_respects_coil_limit(self):
        factor=.5527286215939534
        values=logarithmic_field_currents(.1*factor,2.98*factor,8,factor,2.98)
        self.assertEqual(values,[.1,.162,.264,.428,.696,1.13,1.835,2.98])
        with self.assertRaises(ValueError):
            logarithmic_field_currents(.1,2.5,8,factor,2.98)
        with self.assertRaises(ValueError):
            logarithmic_field_currents(.001,.0011,8,factor,2.98)

    def test_a_point_with_lost_coil_current_is_not_recorded(self):
        experiments = ((run_cw,CWConfig(points=3,averages=1,settling_s=0)),
                       (run_pulsed,PulsedConfig(mode="RABI",start=15,stop=300,points=3,settling_s=0)))
        for runner, config in experiments:
            with self.subTest(runner=runner.__name__):
                station = SimStation(StationConfig())
                entered, exited = [], []

                @contextmanager
                def field(index, _x):
                    entered.append(index)
                    try:
                        yield
                        if index == 1:
                            raise RuntimeError("Prąd cewki zmienił się")
                    finally:
                        exited.append(index)

                result = runner(station,config,point_context=field)
                self.assertEqual(result.state,"ERROR")
                self.assertEqual(len(result.points),1)
                self.assertEqual(entered,[0,1])
                self.assertEqual(exited,[0,1])
                self.assertFalse(station.rf.enabled)
                self.assertFalse(station.pulse.laser_on)
