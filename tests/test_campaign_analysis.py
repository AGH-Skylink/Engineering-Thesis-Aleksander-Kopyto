"""Fits and CSV interpretation used by the scientific report and new workspace."""

import csv
from pathlib import Path
import tempfile
import unittest

import numpy as np

from nv_lab.campaign_analysis import analyze_series
from nv_lab.core.fitting import MeasurementSeries
from nv_lab.core.measurement_file import load_measurement


class ScientificAnalysisTests(unittest.TestCase):
    def test_exponential_fit_preserves_time_units(self):
        for mode, tau in (("T1", .006), ("T2", 60e-6)):
            x = np.linspace(.01*tau, 5*tau, 61)
            y = .003 + .07*np.exp(-x/tau)
            fit = analyze_series(MeasurementSeries(mode, x, y, ""))
            self.assertAlmostEqual(fit.parameters["decay_s"]/tau, 1, places=4)
            self.assertGreater(fit.r_squared, .99999)
            self.assertGreater(fit.delta_bic, 6.)
            self.assertTrue(fit.identifiable)

    def test_flat_noisy_trace_does_not_identify_a_relaxation_time(self):
        x = np.linspace(2.2e-6, 250e-6, 101)
        y = .001*np.cos(np.arange(len(x))*np.pi) + .002*np.exp(-x/60e-6)
        fit = analyze_series(MeasurementSeries("T2", x, y, ""))
        self.assertFalse(fit.identifiable)
        self.assertFalse(fit.summary()["identifiable"])

    def test_rabi_first_maximum_and_half_period_are_distinct(self):
        x = np.linspace(15e-9, 1e-6, 121)
        y = 4-4*np.exp(-x/250e-9)*np.cos(2*np.pi*2.5e6*x)
        fit = analyze_series(MeasurementSeries("RABI", x, y, "%"))
        self.assertAlmostEqual(fit.parameters["rabi_mhz"], 2.5, places=3)
        self.assertAlmostEqual(fit.parameters["pi_half_period_ns"], 200, places=1)
        self.assertLess(fit.parameters["first_max_ns"], 200)
        self.assertGreater(fit.r_squared, .9999)

    def test_rabi_comparison_keeps_single_model_for_single_frequency(self):
        x = np.linspace(15e-9, 1e-6, 121)
        y = 4-4*np.exp(-x/250e-9)*np.cos(2*np.pi*2.5e6*x)
        fit = analyze_series(MeasurementSeries("RABI", x, y, "%"), detailed_rabi=True)
        self.assertEqual(fit.parameters["comparison"]["selected"], "single")
        self.assertAlmostEqual(fit.parameters["rabi_mhz"], 2.5, places=3)
        self.assertEqual(len(fit.parameters["components"]), 1)

    def test_rabi_comparison_recovers_two_supported_frequencies(self):
        x = np.round(np.linspace(15, 1500, 400))*1e-9
        rng = np.random.default_rng(42)
        y = 4 - np.exp(-x/600e-9)*(2.2*np.cos(2*np.pi*1.9e6*x) + 1.6*np.cos(2*np.pi*3.2e6*x))
        y += rng.normal(0, .04, len(x))
        fit = analyze_series(MeasurementSeries("RABI", x, y, "%"), detailed_rabi=True)
        comparison = fit.parameters["comparison"]
        self.assertEqual(comparison["selected"], "two_shared")
        frequencies = sorted(part["frequency_mhz"] for part in fit.parameters["components"])
        np.testing.assert_allclose(frequencies, [1.9, 3.2], atol=.05)
        selected = next(model for model in comparison["models"] if model["kind"] == comparison["selected"])
        self.assertLess(selected["cv_rmse"], comparison["models"][0]["cv_rmse"])
        self.assertGreater(fit.r_squared, .99)

    def test_rabi_comparison_preserves_unresolved_secondary_decay(self):
        x = np.round(np.linspace(15, 900, 640))*1e-9
        rng = np.random.default_rng(42)
        y = 4 - 4.3*np.exp(-x/220e-9)*np.cos(2*np.pi*2.08e6*x + .45)
        y += .3*np.cos(2*np.pi*2.82e6*x - .5) + rng.normal(0, .04, len(x))
        fit = analyze_series(MeasurementSeries("RABI", x, y, "%"), detailed_rabi=True)
        self.assertEqual(fit.parameters["comparison"]["selected"], "two_persistent")
        first, second = fit.parameters["components"]
        self.assertAlmostEqual(first["frequency_mhz"], 2.08, delta=.05)
        self.assertAlmostEqual(second["frequency_mhz"], 2.82, delta=.08)
        self.assertIsNone(second["decay_ns"])

    def test_time_scan_csv_uses_correct_units_and_provenance(self):
        with tempfile.TemporaryDirectory() as folder:
            directory = Path(folder)/"control-off-resonance"
            directory.mkdir()
            path = directory/"HW_T2_example.csv"
            with path.open("w", encoding="utf-8", newline="") as stream:
                writer = csv.writer(stream)
                writer.writerow(["run_id", "simulated", "state", "time_ns", "difference"])
                writer.writerow(["id", "False", "COMPLETED", "2000", "0.03"])
                writer.writerow(["id", "False", "COMPLETED", "4000", "0.01"])
            result = load_measurement(path)
            self.assertEqual(result.series.mode, "T2")
            self.assertFalse(result.simulated)
            self.assertTrue(result.control)
            np.testing.assert_allclose(result.series.x, [2e-6, 4e-6])
            np.testing.assert_allclose(result.series.y, [.03, .01])
