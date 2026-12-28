"""Fits and CSV interpretation used by the scientific report and new workspace."""

import csv
import math
from pathlib import Path
import tempfile
import unittest

import numpy as np

from nv_lab.campaign_analysis import analyze_series, analyze_spectrum
from nv_lab.core.fitting import MeasurementSeries
from nv_lab.core.magnetics import GAMMA_MHZ_PER_MT, N14_AXIAL_HYPERFINE_MHZ
from nv_lab.core.measurement_file import load_measurement


class ScientificAnalysisTests(unittest.TestCase):
    @staticmethod
    def _doublet_spectrum(axial_values, amplitudes, strain=1.6, width=7.4, seed=1):
        x = np.linspace(2840, 2900, 401)
        y = np.full_like(x, .4)
        for axial, amplitude in zip(axial_values, amplitudes):
            for state in (-1, 0, 1):
                half = math.hypot(strain, axial + N14_AXIAL_HYPERFINE_MHZ*state)
                y += amplitude/3*sum(1/(1+4*((x-f)/width)**2) for f in (2870.-half, 2870.+half))
        return MeasurementSeries("CW_ODMR", x*1e6, y + np.random.default_rng(seed).normal(0, .03, len(x)), "%")

    def test_spectrum_model_selects_strain_doublet_by_bic(self):
        series = self._doublet_spectrum([0.], [4.])
        fit = analyze_spectrum(series)
        self.assertEqual(fit.parameters["line_model"], "doublet")
        self.assertTrue(fit.field["strain_fitted"])
        self.assertAlmostEqual(fit.parameters["strain_mhz"], 1.6, delta=.2)
        self.assertLess(fit.parameters["fwhm_mhz"], fit.parameters["lorentz_fwhm_mhz"])
        self.assertGreater(fit.field["comparison"]["bic_gain_doublet"], 10)
        self.assertIsNone(fit.field["estimate"])
        self.assertTrue(fit.identifiable)
        lorentz = analyze_spectrum(series, line_model="lorentz")
        self.assertEqual(lorentz.parameters["line_model"], "lorentz")
        self.assertEqual(analyze_series(series, spectrum_options={"line_model": "lorentz"}).model, lorentz.model)
        with self.assertRaises(ValueError):
            analyze_spectrum(series, line_model="gauss")

    def test_spectrum_doublets_with_known_strain_give_projection(self):
        series = self._doublet_spectrum([GAMMA_MHZ_PER_MT*.12], [4.], seed=2)
        fit = analyze_spectrum(series, strain_mhz=1.6, max_axial_mhz=GAMMA_MHZ_PER_MT*.3)
        self.assertEqual(fit.parameters["line_model"], "doublet")
        self.assertEqual(fit.parameters["doublets"], 1)
        self.assertAlmostEqual(fit.field["estimate"]["projections_mt"][0], .12, delta=.01)
        self.assertAlmostEqual(fit.parameters["projections_mt"][0], .12, delta=.01)
        self.assertEqual(len(fit.field["lines"]), 2)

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
