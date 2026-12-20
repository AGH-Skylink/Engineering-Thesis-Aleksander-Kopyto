"""Check fit parameter recovery and the interpretation of saved pulsed contrast."""

import importlib.util
import unittest


@unittest.skipUnless(importlib.util.find_spec("numpy"), "Install the GUI dependencies")
class FittingTests(unittest.TestCase):
    def test_single_resonance_recovers_center_and_linewidth_in_hz(self):
        import numpy as np
        from nv_lab.core.fitting import MeasurementSeries, fit_curve

        x = np.linspace(2.84e9, 2.90e9, 81)
        y = 0.3 + 5.2 / (1 + ((x - 2.871e9) / 4e6) ** 2)
        fit = fit_curve(MeasurementSeries("PULSED_ODMR", x, y, "%"))
        self.assertAlmostEqual(fit.parameters["center_hz"] / 1e6, 2871, delta=.04)
        self.assertAlmostEqual(fit.parameters["fwhm_hz"] / 1e6, 8, delta=.1)
        self.assertGreater(fit.r_squared, .999)

    def test_rabi_frequency_and_half_period(self):
        import numpy as np
        from nv_lab.core.fitting import MeasurementSeries, fit_curve

        x = np.linspace(15e-9, 1.5e-6, 121)
        y = 4 - 3 * np.exp(-x / 4e-7) * np.cos(2*np.pi*3e6*x + .1)
        fit = fit_curve(MeasurementSeries("RABI", x, y, "%"))
        self.assertAlmostEqual(fit.parameters["rabi_hz"] / 1e6, 3, delta=.02)
        self.assertAlmostEqual(fit.parameters["pi_s"] * 1e9, 1e3/6, delta=2)
        self.assertAlmostEqual(fit.parameters["decay_s"] * 1e9, 400, delta=10)

    def test_relaxation_in_seconds_and_flat_signal_rejected(self):
        import numpy as np
        from nv_lab.core.fitting import MeasurementSeries, fit_curve

        for mode, decay in (("T1", 1e-3), ("T2", 100e-6)):
            x = np.linspace(0, 5*decay, 51)
            fit = fit_curve(MeasurementSeries(mode, x, .01 + .2*np.exp(-x/decay), ""))
            self.assertAlmostEqual(fit.parameters["decay_s"]/decay, 1, delta=.01)
            with self.assertRaisesRegex(ValueError, "stały"):
                fit_curve(MeasurementSeries(mode, x, np.ones_like(x), ""))

    def test_old_pulsed_json_uses_percentage_of_no_mw_reference(self):
        from nv_lab.core.fitting import measurement_series

        series = measurement_series({"mode": "RABI"}, [
            {"x": 150, "reference_ratio": .8, "signal_ratio": .76, "difference": .04},
            {"x": 200, "reference_ratio": 0., "signal_ratio": 0., "difference": 0.},
        ])
        self.assertAlmostEqual(series.x[0], 150e-9)
        self.assertAlmostEqual(series.y[0], 5.)
        self.assertTrue(series.y[1] != series.y[1])
