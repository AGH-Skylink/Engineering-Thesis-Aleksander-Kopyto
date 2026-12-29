"""Numerical field recovery and channel-specific HMP4040 commands."""

import math
import time
import unittest
from dataclasses import replace

import numpy as np

from nv_lab.core.fitting import MeasurementSeries
from nv_lab.core.magnetics import (GAMMA_MHZ_PER_MT, N14_AXIAL_HYPERFINE_MHZ, NV_AXES, ZeemanPair, coil_field_mt,
                                    doublet_pairs, doublet_transitions, estimate_field, fit_spectrum,
                                    fit_spin1_doublets, fit_zero_field_doublet, magnitude_from_pair, suggest_pairs)
from nv_lab.hardware.hmp4040 import CoilSettings, HMP4040Controller, resource_address
from nv_lab.core.coil import MU0, SquareCoil
from nv_lab.core.field_calibration import FieldSpectrum, fit_field_model, spin1_transitions
from nv_lab.hardware.coil_guard import _CurrentWindow
from nv_lab.hardware.simulators import SimHMP4040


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

    def test_outer_pair_is_resolved_despite_a_central_group(self):
        x=np.linspace(2810,2930,241)
        y=sum(height/(1+4*((x-center)/width)**2) for center,height,width in ((2833.,2.,11.),(2871.,2.8,12.),(2908.,1.9,10.)))
        model=fit_spectrum(MeasurementSeries("CW_ODMR",x*1e6,y,"%"))
        self.assertEqual(len(model.resonances),3)
        pairs=suggest_pairs(model)
        self.assertEqual(len(pairs),1)
        self.assertAlmostEqual(estimate_field(pairs).projections_mt[0],75/(2*GAMMA_MHZ_PER_MT),places=3)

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

    def test_spin_one_magnitude_from_off_axis_pair(self):
        D,E=2870.,1.5
        field=np.array([2.4,.7,1.3])
        sx=np.array([[0,1,0],[1,0,1],[0,1,0]])/math.sqrt(2)
        sy=np.array([[0,-1j,0],[1j,0,-1j],[0,1j,0]])/math.sqrt(2)
        sz=np.diag([1,0,-1])
        hamiltonian=D*(sz@sz)+E*(sx@sx-sy@sy)+GAMMA_MHZ_PER_MT*(field[0]*sx+field[1]*sy+field[2]*sz)
        energy=np.linalg.eigvalsh(hamiltonian)
        pair=ZeemanPair(float(energy[1]-energy[0]),float(energy[2]-energy[0]),.02,.02)
        magnitude,uncertainty=magnitude_from_pair(pair,D,.01,E)
        self.assertAlmostEqual(magnitude,np.linalg.norm(field),places=9)
        self.assertGreater(uncertainty,0.)

    def test_joint_field_fit_recovers_magnitude_with_overlapping_orientations(self):
        currents=np.array([0.,1.,2.,2.98])
        expected=.55
        projections=np.array([0.,math.sqrt(2/3)])
        frequencies=spin1_transitions(currents,expected,projections,np.full(len(currents),2870.))
        x=np.linspace(2800,2940,181)
        rng=np.random.default_rng(42)
        scans=[]
        for current,lines in zip(currents,frequencies):
            y=.1+3*np.sum(np.array([.4,.6])[:,None]*np.sum(1/(1+4*((x[None,None,:]-lines[:,:,None])/10.)**2),axis=1),axis=0)
            scans.append(FieldSpectrum(current,x,y+rng.normal(0,.04,len(x))))
        model=fit_field_model(scans,2870.,.5,"110")
        self.assertAlmostEqual(model.magnitude_mt_per_a,expected,places=2)
        self.assertGreater(min(model.scan_r_squared),.99)

    @staticmethod
    def _strain_doublets(x, center, strain, axial_values, amplitudes, width):
        y = np.zeros_like(x)
        for axial, amplitude in zip(axial_values, amplitudes):
            for state in (-1, 0, 1):
                half = math.hypot(strain, axial + N14_AXIAL_HYPERFINE_MHZ*state)
                y += amplitude/3*sum(1/(1+4*((x-f)/width)**2) for f in (center-half, center+half))
        return y

    def test_zero_field_doublet_recovers_strain_hidden_in_one_maximum(self):
        x = np.linspace(2840, 2900, 401)
        y = .3 + self._strain_doublets(x, 2870., 1.7, [0.], [4.], 7.2)
        series = MeasurementSeries("CW_ODMR", x*1e6, y + np.random.default_rng(7).normal(0, .03, len(x)), "%")
        lorentz = fit_spectrum(series)
        self.assertEqual(len(lorentz.resonances), 1)
        fit = fit_zero_field_doublet(series)
        self.assertAlmostEqual(fit.center_mhz, 2870., delta=.05)
        self.assertAlmostEqual(fit.strain_mhz, 1.7, delta=.15)
        self.assertAlmostEqual(fit.fwhm_mhz, 7.2, delta=.3)
        self.assertGreater(fit.strain_std_mhz, 0)
        self.assertLess(fit.bic, lorentz.bic - 10)

    def test_spin1_doublets_recover_projections_above_strain(self):
        x = np.linspace(2830, 2910, 541)
        fields = (.06, .33)
        y = .2 + self._strain_doublets(x, 2870.1, 1.7, [GAMMA_MHZ_PER_MT*b for b in fields], [2., 2.5], 6.8)
        series = MeasurementSeries("PULSED_ODMR", x*1e6, y + np.random.default_rng(3).normal(0, .02, len(x)), "%")
        fit = fit_spin1_doublets(series, 1.7, max_axial_mhz=GAMMA_MHZ_PER_MT*.5)
        self.assertEqual(len(fit.doublets), 2)
        for doublet, field in zip(fit.doublets, fields):
            self.assertAlmostEqual(doublet.projection_mt, field, delta=.01)
            self.assertGreater(doublet.projection_std_mt, 0)
        self.assertGreater(fit.r_squared, .99)
        with self.assertRaises(ValueError):
            fit_spin1_doublets(series, -1.)

    def test_doublet_pairs_reproduce_projection_and_uncertainty(self):
        x = np.linspace(2830, 2910, 541)
        y = .2 + self._strain_doublets(x, 2870., 1.6, [0., GAMMA_MHZ_PER_MT*.3], [2., 2.5], 7.)
        series = MeasurementSeries("CW_ODMR", x*1e6, y + np.random.default_rng(5).normal(0, .02, len(x)), "%")
        fit = fit_spin1_doublets(series, 1.6, max_axial_mhz=GAMMA_MHZ_PER_MT*.5)
        estimate = estimate_field(doublet_pairs(fit), fit.strain_mhz)
        for doublet, projection, std in zip(fit.doublets, estimate.projections_mt, estimate.projection_std_mt):
            self.assertAlmostEqual(projection, doublet.projection_mt, places=6)
            if doublet.axial_mhz > 1e-6:
                self.assertAlmostEqual(std, doublet.projection_std_mt, places=9)
        self.assertAlmostEqual(estimate.projections_mt[0], 0., delta=.02)
        lines = doublet_transitions(fit)
        self.assertEqual(len(lines), 4)
        self.assertEqual([line.frequency_mhz for line in lines], sorted(line.frequency_mhz for line in lines))

    def test_joint_field_fit_recovers_common_strain_at_low_field(self):
        currents = np.array([0., .1, .26, .43, .7])
        expected, strain = .55, 1.7
        projections = np.array([0., math.sqrt(2/3)])
        frequencies = spin1_transitions(currents, expected, projections, np.full(len(currents), 2870.), strain, True)
        self.assertEqual(frequencies.shape, (len(currents), 2, 6))
        np.testing.assert_allclose(frequencies[0, 0, 2:4], [2870.-strain, 2870.+strain], atol=1e-9)
        x = np.linspace(2835, 2905, 351)
        rng = np.random.default_rng(11)
        scans = []
        for current, lines in zip(currents, frequencies):
            y = .1+3*np.sum(np.array([.4, .6])[:, None]*np.sum(1/(1+4*((x[None, None, :]-lines[:, :, None])/7.)**2), axis=1), axis=0)/3
            scans.append(FieldSpectrum(current, x, y+rng.normal(0, .03, len(x))))
        fitted = fit_field_model(scans, 2870., .5, "110", strain_mhz=1., fit_strain=True, hyperfine=True, shared_width=True)
        without = fit_field_model(scans, 2870., .5, "110")
        self.assertAlmostEqual(fitted.strain_mhz, strain, delta=.1)
        self.assertAlmostEqual(fitted.magnitude_mt_per_a, expected, delta=.02)
        self.assertGreater(fitted.strain_std_mhz, 0)
        self.assertTrue(fitted.summary()["strain_fitted"])
        self.assertLess(fitted.bic, without.bic - 10)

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

    def test_square_coil_field_and_wire_estimate(self):
        thin = SquareCoil(100,.084999,.085001,.000002)
        expected = 2*math.sqrt(2)*MU0*100/(math.pi*.085)*1000
        self.assertAlmostEqual(thin.field_factor_mt_per_a(),expected,places=6)
        coil = SquareCoil()
        self.assertAlmostEqual(coil.field_factor_mt_per_a(),1.30271665,places=6)
        self.assertLess(coil.field_factor_mt_per_a(.02),coil.field_factor_mt_per_a())
        self.assertAlmostEqual(coil.wire_estimate(.84)["wire_length_m"],34.)
        self.assertAlmostEqual(coil.wire_estimate(.84)["copper_diameter_mm"],.943,places=2)


class SupplyFixture:
    """Stateful SCPI replies with a fourth channel already enabled."""
    def __init__(self):
        self.selected = 4
        self.settings = {i: (3., .15) for i in range(1, 5)}
        self.enabled = {i: i == 4 for i in range(1, 5)}
        self.writes = []
        self.error = '0,"No error"'
        self.fail_enable = False
        self.closed = False

    def close(self):
        self.closed = True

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
        self.assertEqual(resource_address("FTDI::014862160::INSTR"), "FTDI::014862160::INSTR")

    def test_hameg_legacy_outp_channel_reply(self):
        resource = SupplyFixture()
        query = resource.query
        resource.query = lambda command: f"OUTP{resource.selected}" if command=="INST?" else query(command)
        supply = HMP4040Controller(resource)
        self.assertEqual(supply.read_state(1).channel,1)
        self.assertEqual(resource.selected,4)
        supply.set_output(4,False)
        self.assertFalse(resource.enabled[4])

    def test_connected_channel_and_limit(self):
        settings=CoilSettings(channels=(4,1,2),connected_channels=(4,),max_current_a=3.,resistance_ohm=.84)
        self.assertEqual(settings.active_channels,(4,))
        self.assertEqual(settings.safe_current_limit_a,.300)
        self.assertEqual(settings.max_current_a,.300)
        with self.assertRaises(ValueError):
            CoilSettings(channels=(4,1,2),connected_channels=(3,))

    def test_coil_window_times_out_and_disables_only_owned_channel(self):
        supply=SimHMP4040(.84)
        supply.set_output(2,True)
        window=_CurrentWindow(supply,4,.84,3.)
        with self.assertRaises(ValueError): window.enable(4.,10.)
        state=window.enable(.25,10.)
        self.assertAlmostEqual(state["current_a"],.25)
        window.expires=time.monotonic()-1
        with self.assertRaisesRegex(RuntimeError,"czas okna"):
            window.status()
        self.assertFalse(supply.read_state(4).enabled)
        self.assertTrue(supply.read_state(2).enabled)

    def test_coil_window_stops_on_resistance_rise(self):
        supply=SimHMP4040(.84)
        window=_CurrentWindow(supply,4,.84,3.)
        window.enable(.25,10.)
        supply.resistance_ohm=.9
        with self.assertRaisesRegex(RuntimeError,"Rezystancja"):
            window.status()
        self.assertFalse(supply.read_state(4).enabled)
        self.assertTrue(window.limit_fault)

    def test_resistance_limit_on_first_readback_is_absolute_and_latched(self):
        supply = SimHMP4040(.8709)
        window = _CurrentWindow(supply,4,.808838,.3)
        self.assertFalse(window.enable(.3,3.)["warm"])
        supply.resistance_ohm = .8999
        self.assertTrue(window.status()["enabled"])
        window.disable()
        supply.resistance_ohm = .9000
        with self.assertRaisesRegex(RuntimeError, "Rezystancja"):
            window.enable(.2,3.)
        self.assertFalse(supply.read_state(4).enabled)
        supply.resistance_ohm = .84
        with self.assertRaisesRegex(RuntimeError, "Rezystancja"):
            window.enable(.2,3.)

    def test_ch4_rejects_high_setpoint_before_applying_or_enabling(self):
        resource = SupplyFixture()
        resource.enabled[4] = False
        resource.settings[4] = (5.,2.98)
        supply = HMP4040Controller(resource)
        with self.assertRaises(ValueError):
            supply.apply(4,.3001,5.)
        with self.assertRaisesRegex(RuntimeError, "0,300"):
            supply.set_output(4,True)
        self.assertNotIn("OUTP 1",resource.writes)
        self.assertFalse(resource.enabled[4])

    def test_coil_window_latches_absolute_current_limit_fault(self):
        supply=SimHMP4040(.84)
        window=_CurrentWindow(supply,4,.84,3.)
        with self.assertRaises(ValueError):
            window.enable(.3001,10.)
        window.enable(.300,10.)
        original_read=supply.read_state
        def excessive_read(channel):
            state=original_read(channel)
            return replace(state,current_a=.3001) if state.enabled else state
        supply.read_state=excessive_read
        with self.assertRaisesRegex(RuntimeError,"przekroczony"):
            window.status()
        self.assertFalse(supply.read_state(4).enabled)
        self.assertTrue(window.limit_fault)
        with self.assertRaisesRegex(RuntimeError,"przekroczony"):
            window.enable(1.,10.)
        self.assertFalse(supply.read_state(4).enabled)
