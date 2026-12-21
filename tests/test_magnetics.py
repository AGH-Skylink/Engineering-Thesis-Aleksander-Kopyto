"""Numerical field recovery and channel-specific HMP4040 commands."""

import math
import unittest

import numpy as np

from nv_lab.core.fitting import MeasurementSeries
from nv_lab.core.magnetics import (GAMMA_MHZ_PER_MT, NV_AXES, ZeemanPair, coil_field_mt,
                                    estimate_field, fit_spectrum, suggest_pairs)
from nv_lab.hardware.hmp4040 import CoilSettings, HMP4040Controller, resource_address


class MagnetometryTests(unittest.TestCase):
    def test_resolved_doublet_recovers_axial_field(self):
        field = .42
        x = np.linspace(2840, 2900, 241)
        separation = GAMMA_MHZ_PER_MT * field
        y = .2 + sum(4 / (1 + ((x - center) / 2.2)**2)
                     for center in (2870-separation, 2870+separation))
        y += np.random.default_rng(42).normal(0, .025, len(x))
        fit = fit_spectrum(MeasurementSeries("CW_ODMR", x*1e6, y, "%"))
        self.assertEqual(len(fit.resonances), 2)
        self.assertGreater(fit.r_squared, .99)
        for line in fit.resonances:
            self.assertGreater(line.fwhm_std_mhz, 0)
            self.assertGreater(line.amplitude_std, 0)
        pairs = suggest_pairs(fit)
        self.assertEqual(len(pairs), 1)
        result = estimate_field(pairs)
        self.assertAlmostEqual(result.projections_mt[0], field, places=3)
        self.assertIsNotNone(result.projection_std_mt[0])
        self.assertIsNone(result.magnitude_mt)

    def test_single_line_is_not_zero_field_estimate(self):
        x = np.linspace(2840, 2900, 121)
        y = .03 - .002 / (1 + ((x-2870)/4)**2)
        fit = fit_spectrum(MeasurementSeries("CW_ODMR", x*1e6, y, "V"))
        self.assertEqual(len(fit.resonances), 1)
        self.assertEqual(suggest_pairs(fit), ())
        self.assertLess(fit.resonances[0].amplitude, 0)

    def test_four_axes_recover_vector_and_magnitude(self):
        expected = np.array([1.2, -.8, .3])
        strain = 2.0
        pairs = []
        for axis, projection in enumerate(NV_AXES @ expected):
            split = math.hypot(GAMMA_MHZ_PER_MT*projection, strain)
            pairs.append(ZeemanPair(2870-split, 2870+split, .02, .02,
                                    axis, 1 if projection > 0 else -1))
        estimate = estimate_field(pairs, strain)
        np.testing.assert_allclose(estimate.vector_mt, expected, atol=1e-10)
        self.assertAlmostEqual(estimate.magnitude_mt, np.linalg.norm(expected))
        self.assertLess(estimate.vector_residual_mt, 1e-10)
        self.assertGreater(estimate.magnitude_std_mt, 0)
        np.testing.assert_allclose(estimate_field(pairs[:3], strain).vector_mt, expected, atol=1e-10)
        with self.assertRaises(ValueError):
            estimate_field([ZeemanPair(2869, 2871)], strain)
        with self.assertRaises(ValueError):
            estimate_field([pairs[0], pairs[0]], strain)

    def test_eight_distinct_lines_give_four_projections(self):
        expected = np.array([1.2, -.8, .3])
        projections = np.abs(NV_AXES@expected)
        split = GAMMA_MHZ_PER_MT * projections
        x = np.linspace(2825, 2915, 721)
        y = sum(3/(1+((x-center)/.55)**2) for center in np.r_[2870-split, 2870+split])
        y += np.random.default_rng(42).normal(0, .01, len(x))
        fit = fit_spectrum(MeasurementSeries("PULSED_ODMR", x*1e6, y, "%"))
        pairs = suggest_pairs(fit)
        self.assertEqual(len(fit.resonances), 8)
        self.assertEqual(len(pairs), 4)
        self.assertAlmostEqual(estimate_field(pairs).magnitude_mt, np.linalg.norm(expected), places=3)

    def test_calibration_matrix_uses_actual_currents(self):
        self.assertEqual(coil_field_mt(((2, .5, 0), (0, -4, 0), (0, 0, 1)), (.5, .2, 0)),
                         (1.1, -.8, 0.))
        with self.assertRaises(ValueError):
            CoilSettings(channels=(1, 1, 2))
        with self.assertRaises(ValueError):
            CoilSettings(calibration_mt_per_a=((1, 0, 0),))


class SupplyFixture:
    """Stateful SCPI replies with a fourth channel already enabled."""
    def __init__(self):
        self.selected = 4
        self.settings = {i: (3., .15) for i in range(1, 5)}
        self.enabled = {i: i == 4 for i in range(1, 5)}
        self.writes = []
        self.error = '0,"No error"'
        self.fail_enable = False

    def write(self, command):
        self.writes.append(command)
        if command.startswith("INST OUT"):
            self.selected = int(command[-1])
        elif command.startswith("APPL "):
            self.settings[self.selected] = tuple(map(float, command[5:].split(",")))
        elif command in ("OUTP 0", "OUTP 1"):
            self.enabled[self.selected] = command[-1] == "1"
            if self.fail_enable and command == "OUTP 1":
                self.error = '-222,"Data out of range"'
        else:
            raise AssertionError(command)

    def query(self, command):
        if command == "*IDN?":
            return "Rohde & Schwarz,HMP4040,SIM,1"
        if command == "INST?":
            return f'"OUT{self.selected}"'
        if command == "APPL?":
            return ",".join(map(str, self.settings[self.selected]))
        if command == "OUTP?":
            return str(int(self.enabled[self.selected]))
        if command == "MEAS:VOLT?":
            return "1.5" if self.enabled[self.selected] else "0"
        if command == "MEAS:CURR?":
            return "0.015" if self.enabled[self.selected] else "0"
        if command == "SYST:ERR?":
            response, self.error = self.error, '0,"No error"'
            return response
        raise AssertionError(command)


class CoilControlTests(unittest.TestCase):
    def test_independent_channels_and_readback(self):
        resource = SupplyFixture()
        supply = HMP4040Controller(resource)
        supply.identify()
        state = supply.apply(2, .075, 8.)
        self.assertAlmostEqual(state.current_limit_a, .075)
        self.assertEqual(state.voltage_limit_v, 8.)
        self.assertFalse(state.enabled)
        self.assertEqual(resource.selected, 4)
        state = supply.set_output(2, True)
        self.assertAlmostEqual(state.current_a, .015)
        self.assertTrue(state.enabled)
        supply.disable_coils((1, 2, 3))
        self.assertEqual(resource.enabled, {1: False, 2: False, 3: False, 4: True})
        self.assertEqual(resource.settings[4], (3., .15))
        self.assertEqual(resource.selected, 4)
        self.assertNotIn("OUTP:GEN 0", resource.writes)

    def test_enable_failure_turns_affected_output_back_off(self):
        resource = SupplyFixture()
        resource.fail_enable = True
        supply = HMP4040Controller(resource)
        with self.assertRaisesRegex(RuntimeError, "Data out of range"):
            supply.set_output(1, True)
        self.assertFalse(resource.enabled[1])
        self.assertTrue(resource.enabled[4])

    def test_address_forms(self):
        self.assertEqual(resource_address("192.168.0.10"), "TCPIP0::192.168.0.10::5025::SOCKET")
        self.assertEqual(resource_address("COM3"), "ASRL3::INSTR")
        self.assertEqual(resource_address("USB0::1::2::SN::INSTR"), "USB0::1::2::SN::INSTR")
