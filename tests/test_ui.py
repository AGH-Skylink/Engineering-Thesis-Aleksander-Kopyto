"""GUI checks run headlessly; skipped when optional GUI dependencies are absent."""

import importlib.util
from contextlib import contextmanager
import logging
import json
import os
import socketserver
import threading
import time
import tempfile
from pathlib import Path
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
GUI_AVAILABLE = all(importlib.util.find_spec(name) for name in ("PySide6", "pyqtgraph"))
HARDWARE_AVAILABLE = all(importlib.util.find_spec(name) for name in ("qcodes", "pyvisa", "pyvisa_py"))


@contextmanager
def instrument_server(replies):
    """Local TCP test instrument; no actual lab equipment is contacted."""
    commands = []

    class Handler(socketserver.StreamRequestHandler):
        def handle(self):
            self.request.settimeout(10)
            try:
                for line in self.rfile:
                    command = line.strip()
                    commands.append(command)
                    reply = replies.get(command)
                    if reply is not None:
                        self.wfile.write(reply + b"\n")
            except (OSError, TimeoutError):
                pass

    class Server(socketserver.ThreadingTCPServer):
        daemon_threads = True

    with Server(("127.0.0.1", 0), Handler) as server:
        worker = threading.Thread(target=lambda: server.serve_forever(poll_interval=0.01), daemon=True)
        worker.start()
        try:
            yield f"TCPIP0::127.0.0.1::{server.server_address[1]}::SOCKET", commands
        finally:
            server.shutdown()
            worker.join(2)


@unittest.skipUnless(GUI_AVAILABLE, "Install the optional [gui] dependencies")
class OfflineWindowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        from nv_lab.ui.main_window import MainWindow
        self.window = MainWindow()
        # Exercise hardware input validation with a missing scope address.
        self.window.environment.setCurrentIndex(1)
        self.window.set_mode(2)
        self.window.console.scope_address.clear()
        self.addCleanup(self.dispose_window)

    def dispose_window(self):
        from shiboken6 import delete
        from PySide6.QtTest import QTest
        deadline = time.monotonic() + 30
        # A close request may be deferred until a measurement or fit worker
        # confirms shutdown. Process those signals before deleting the widget.
        while not self.window.close():
            QTest.qWait(20)
            if time.monotonic() >= deadline:
                self.fail("Window did not close after worker shutdown")
        self.app.processEvents()
        delete(self.window)

    @classmethod
    def tearDownClass(cls):
        from shiboken6 import delete
        delete(cls.app)
        cls.app = None

    def test_offline_actions_and_empty_measurement_plot(self):
        self.assertTrue(self.window.start_button.isEnabled())
        with patch("nv_lab.hardware.station.RealStation.open") as hardware_open:
            self.window.start_button.click()
            hardware_open.assert_not_called()
        self.assertIn("Uzupełnij adresy", self.window.feedback.text())
        for button in (self.window.stop_button, self.window.save_button):
            self.assertFalse(button.isEnabled())
        self.assertEqual(self.window.measurement_plot.listDataItems(), [])

    def test_numeric_values_have_visible_edit_area_at_minimum_window_size(self):
        from PySide6.QtWidgets import QAbstractSpinBox
        self.window.resize(1000,700);self.window.show()
        self.app.processEvents()
        for mode in range(4):
            self.window.set_mode(mode);self.app.processEvents()
            for spin in self.window.findChildren(QAbstractSpinBox):
                if spin.isVisible():
                    self.assertGreater(spin.lineEdit().width(),50,spin.lineEdit().text())

    def test_sequence_autoscale_restores_full_timing_after_zoom(self):
        self.window.show();self.app.processEvents()
        self.window.show_preview()
        self.assertTrue(self.window.sequence_autoscale_button.isEnabled())
        self.window.sequence_plot.setXRange(2000,2010,padding=0)
        self.window.sequence_autoscale_button.click();self.app.processEvents()
        low,high=self.window.sequence_plot.viewRange()[0]
        self.assertLessEqual(low,0)
        self.assertGreaterEqual(high,self.window.last_sequences[0].duration_ns/1000)

    def test_help_indicators_distinguish_failed_confirmed_and_unmonitored_devices(self):
        panel=self.window.help_panel
        self.assertEqual(len(panel.nodes),9)
        self.window._update_test_status('scope','test nieudany')
        self.assertEqual(panel.nodes['scope'][0].brush().color().name(),'#c13e49')
        self.window._update_test_status('scope','test OK (sesja zamknięta)')
        self.assertEqual(panel.nodes['scope'][0].brush().color().name(),'#158451')
        self.assertEqual(panel.nodes['laser'][0].brush().color().name(),'#8b98ac')
        self.window.environment.setCurrentIndex(0)
        panel.identities({'sg386':'SIM SG386','laser':'SIM laser'},True)
        self.assertIn('SIM',panel.nodes['sg386'][1].text())

    def test_large_help_dialog_closes_and_shared_diagram_remains_usable(self):
        from PySide6.QtCore import QTimer
        self.window.show();self.window.tabs.setCurrentIndex(3);self.app.processEvents()
        QTimer.singleShot(30,lambda:self.app.activeModalWidget().accept())
        self.window.help_panel.expand_diagram()
        self.app.processEvents()
        self.window.environment.setCurrentIndex(0)
        self.assertIs(self.window.help_panel.view.scene(),self.window.help_panel.scene)
        self.assertEqual(len(self.window.help_panel.nodes),9)

    def test_preview_uses_compiler_and_preserves_reference_timing(self):
        self.window.show_preview()
        signal, reference = self.window.last_sequences
        self.assertEqual(signal.duration_ns, reference.duration_ns)
        self.assertEqual(signal.channels["laser"], reference.channels["laser"])
        self.assertEqual(signal.channels["scope_trigger"], reference.channels["scope_trigger"])
        self.assertNotEqual(signal.channels["mw_gate"], reference.channels["mw_gate"])
        self.window.tau_stop.setValue(250)
        self.assertEqual(self.window.last_sequences, ())
        self.assertEqual(self.window.sequence_plot.listDataItems(), [])
        self.window.preview_tau.setCurrentIndex(1)
        self.window.show_preview()
        self.assertEqual(self.window.last_sequences[0].metadata["tau_ns"], 250000)

    def test_invalid_sweep_and_trigger_leave_no_stale_preview(self):
        self.window.show_preview()
        self.window.tau_start.setValue(2000)
        self.window.show_preview()
        self.assertEqual(self.window.last_sequences, ())
        self.assertIn("Start", self.window.feedback.text())
        self.window.tau_start.setValue(100)
        self.window.trigger.setValue(3000000)
        self.window.show_preview()
        self.assertEqual(self.window.last_sequences, ())
        self.assertIn("Trigger", self.window.feedback.text())

    def test_mode_switch_preserves_fields_and_disables_t1_preview(self):
        self.window.tau_start.setValue(250)
        self.window.mode_buttons[0].click()
        self.assertEqual(self.window.mode_fields.currentIndex(), 0)
        self.assertFalse(self.window.preview_button.isEnabled())
        self.assertFalse(self.window.tabs.isTabEnabled(1))
        self.window.mode_buttons[2].click()
        self.assertEqual(self.window.tau_start.value(), 250)
        self.assertTrue(self.window.preview_button.isEnabled())

    def wait_until(self, condition, timeout=30):
        from PySide6.QtTest import QTest
        deadline = time.monotonic() + timeout
        while not condition() and time.monotonic() < deadline:
            QTest.qWait(10)
            # qWait keeps the GIL; sleeping lets Python worker threads (fits) progress.
            time.sleep(.01)
        self.assertTrue(condition(), "Asynchronous diagnostic did not finish in time")

    def test_magnetic_workspace_connects_simulated_coils_and_calculates_field(self):
        import numpy as np
        from nv_lab.core.fitting import MeasurementSeries
        from nv_lab.core.magnetics import GAMMA_MHZ_PER_MT
        w = self.window
        self.assertEqual([w.workspace_tabs.tabText(i) for i in range(w.workspace_tabs.count())],
                         ["Pomiary", "Magnetyka", "Ustawienia", "Interpretacja wyników"])
        self.assertEqual(w.power.value(), -10.)
        w.environment.setCurrentIndex(0)
        w.workspace_tabs.setCurrentIndex(1)
        w.show()
        self.app.processEvents()
        coils = w.magnetics.coils
        coils.connect_button.click()
        self.wait_until(lambda: not coils.busy)
        self.assertTrue(coils.connected)
        coils.current_fields[1].setValue(.02)
        coils.voltage_fields[1].setValue(5.)
        coils.output_buttons[1].click()
        self.wait_until(lambda: not coils.busy)
        self.assertTrue(coils.readings[1].enabled)
        self.assertAlmostEqual(coils.snapshot()["channels"][1]["current_a"], .02)
        coils.all_off_button.click()
        self.wait_until(lambda: not coils.busy)
        self.assertFalse(any(state.enabled for state in coils.readings))
        x = np.linspace(2840., 2900., 121)
        split = GAMMA_MHZ_PER_MT*.4
        y = sum(3/(1+((x-center)/2)**2) for center in (2870-split, 2870+split))
        spectrum = w.magnetics.spectrum
        spectrum.set_series(MeasurementSeries("CW_ODMR", x*1e6, y, "%"), "simulation", True)
        self.wait_until(lambda: spectrum.worker is None)
        self.assertAlmostEqual(spectrum.estimate.projections_mt[0], .4, places=4)
        self.assertTrue(spectrum.save_button.isEnabled())
        spectrum.strain.setValue(20.)
        self.assertFalse(spectrum.save_button.isEnabled())

    def test_spectrum_panel_uses_zero_field_strain_for_doublets(self):
        import math
        import numpy as np
        from nv_lab.core.fitting import MeasurementSeries
        from nv_lab.core.magnetics import GAMMA_MHZ_PER_MT, N14_AXIAL_HYPERFINE_MHZ
        w = self.window
        w.environment.setCurrentIndex(0)
        w.workspace_tabs.setCurrentIndex(1)
        w.show()
        x = np.linspace(2840., 2900., 401)

        def spectrum(axial, seed):
            y = .4 + sum(4/3*sum(1/(1+4*((x-f)/7.2)**2) for f in (2870-h, 2870+h))
                         for h in (math.hypot(1.6, axial+N14_AXIAL_HYPERFINE_MHZ*m) for m in (-1, 0, 1)))
            return MeasurementSeries("CW_ODMR", x*1e6, y+np.random.default_rng(seed).normal(0, .03, len(x)), "%")

        panel = w.magnetics.spectrum
        panel.set_series(spectrum(0., 1), "zero.json", True)
        self.wait_until(lambda: panel.worker is None, 90)
        self.assertEqual(panel.fit.parameters["line_model"], "doublet")
        panel.zero_field_button.click()
        self.wait_until(lambda: panel.worker is None, 90)
        self.assertAlmostEqual(panel.strain.value(), 1.6, delta=.2)
        panel.max_field.setValue(.3)
        panel.set_series(spectrum(GAMMA_MHZ_PER_MT*.12, 2), "field.json", True)
        self.wait_until(lambda: panel.worker is None, 90)
        self.assertEqual(panel.fit.field["model"], "spin1_doublets")
        self.assertAlmostEqual(panel.estimate.projections_mt[0], .12, delta=.01)
        self.assertTrue(panel.save_button.isEnabled())
        panel.line_model.setCurrentIndex(2)
        self.wait_until(lambda: panel.worker is None, 90)
        self.assertEqual(panel.fit.parameters["line_model"], "lorentz")

    def test_coil_mapping_and_calibration_saved_in_station_settings(self):
        w = self.window
        panel = w.settings_panel
        with tempfile.TemporaryDirectory() as folder:
            previous = Path.cwd()
            os.chdir(folder)
            try:
                panel.hmp_address.setText("192.168.0.21")
                panel.coil_channels[2].setValue(4)
                panel.use_coil_calibration.setChecked(True)
                panel.coil_matrix[1][1].setValue(2.5)
                panel.save_button.click()
                saved = json.loads(Path("local_config.json").read_text(encoding="utf-8"))
                self.assertEqual(saved["magnetics"]["channels"], [1, 2, 4])
                self.assertEqual(saved["magnetics"]["calibration_mt_per_a"][1][1], 2.5)
                self.assertEqual(w.magnetics.coils.settings.address, "192.168.0.21")
            finally:
                os.chdir(previous)

    def test_interpretation_loads_campaign_and_opens_magnetics(self):
        import numpy as np
        from nv_lab.core.magnetics import GAMMA_MHZ_PER_MT
        w = self.window
        w.environment.setCurrentIndex(0)
        w.workspace_tabs.setCurrentIndex(3)
        w.show()
        self.app.processEvents()
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)
            x = np.linspace(2840, 2900, 121)
            split = GAMMA_MHZ_PER_MT*.4
            y = sum(3/(1+((x-center)/2)**2) for center in (2870-split, 2870+split))
            data = {"config": {"reference": True}, "simulated": True, "state": "COMPLETED",
                    "points": [{"frequency_hz": float(f*1e6), "contrast": float(v/100)} for f, v in zip(x, y)]}
            (path/"odmr.json").write_text(json.dumps(data), encoding="utf-8")
            (path/"campaign.json").write_text(json.dumps({"scans": [{"name": "CW", "state": "COMPLETED", "data": "odmr.json"}]}), encoding="utf-8")
            interpretation = w.interpretation
            interpretation.open_path(path/"campaign.json")
            self.wait_until(lambda: interpretation.worker is None)
            self.assertTrue(interpretation.campaign.isVisible())
            self.assertAlmostEqual(interpretation.fit.field["estimate"]["projections_mt"][0], .4, places=4)
            self.assertTrue(interpretation.magnetic_button.isEnabled())
            self.assertTrue(interpretation.save_button.isEnabled())
            self.assertAlmostEqual(interpretation.model.field.value(), .4, places=3)
            interpretation.magnetic_button.click()
            self.wait_until(lambda: w.magnetics.spectrum.worker is None)
            self.assertEqual(w.workspace_tabs.currentIndex(), 1)
            self.assertAlmostEqual(w.magnetics.spectrum.estimate.projections_mt[0], .4, places=4)

    def test_interpretation_marks_weak_control_without_time_markers(self):
        import numpy as np
        from nv_lab.core.fitting import MeasurementSeries
        from nv_lab.core.measurement_file import MeasurementRecord
        window = self.window
        window.environment.setCurrentIndex(0)
        window.workspace_tabs.setCurrentIndex(3)
        window.show()
        x = np.linspace(2.2e-6, 250e-6, 101)
        y = .001*np.cos(np.arange(len(x))*np.pi) + .002*np.exp(-x/60e-6)
        panel = window.interpretation
        panel.set_record(MeasurementRecord(MeasurementSeries("T2", x, y, ""), "kontrola", False,
                                           state="COMPLETED", control=True))
        self.wait_until(lambda: panel.worker is None)
        self.assertIn("KONTROLA", panel.source.text())
        self.assertIn("Słabo rozpoznawalny", panel.metrics.text())
        self.assertEqual(panel.markers, [])
        self.assertTrue(panel.save_button.isEnabled())

    def make_demo(self):
        self.dispose_window()
        from nv_lab.ui.main_window import MainWindow
        self.window = MainWindow(demo_mode=True)
        self.window.points.setValue(5)
        return self.window.demo

    def setup_cw(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.window.environment.setCurrentIndex(0)
        self.window.set_mode(0)
        self.window.acquisition.output_dir = Path(folder.name)
        self.window.cw_points.setValue(9)
        self.window.cw_averages.setValue(1)
        self.window.cw_samples.setValue(100)
        self.window.cw_settling.setValue(0)
        return self.window.acquisition

    def test_cw_gui_uses_engine_autosaves_and_populates_waveforms(self):
        controller = self.setup_cw()
        with patch("nv_lab.hardware.station.RealStation.open") as hardware_open:
            self.window.start_button.click()
            self.assertIsNotNone(controller.worker)
            self.assertFalse(self.window.settings_button.isEnabled())
            self.wait_until(lambda: controller.worker is None)
            hardware_open.assert_not_called()
        self.assertEqual(controller.last_run.state, "COMPLETED")
        self.assertEqual(len(controller.last_run.points), 9)
        self.assertEqual(self.window.progress.value(), 9)
        self.assertEqual(len(self.window.waveform_plot.listDataItems()), 2)
        self.assertEqual(list(self.window.photodiode_curve.getData()[1]),
                         controller.last_run.points[-1].rf_on[-1].samples_v)
        files = list(controller.output_dir.glob("SIM_*.json"))
        self.assertEqual(len(files), 1)
        doc = json.loads(files[0].read_text(encoding="utf-8"))
        self.assertTrue(doc["simulated"])
        self.assertEqual(len(doc["points"]), 9)
        journal=list(controller.output_dir.glob("*.jsonl"))[0]
        events=[json.loads(line) for line in journal.read_text(encoding="utf-8").splitlines()]
        self.assertEqual(events[1]["event"], "devices")
        self.assertIn("sg386",events[1]["data"])
        self.assertTrue(self.window.save_button.isEnabled())

    def test_pulsed_start_uses_station_settings_without_confirmation(self):
        w = self.window
        controller = w.acquisition
        w.environment.setCurrentIndex(1)
        w.set_mode(1)
        w.console.scope_address.setText(controller.station_config.scope_address)
        self.assertFalse(hasattr(w, 'pulse_verified'))
        with patch('nv_lab.ui.acquisition.AcquisitionWorker') as worker:
            try:
                w.start_button.click()
                worker.return_value.start.assert_called_once()
                config, station, simulated, *_ = worker.call_args.args
                self.assertFalse(simulated)
                self.assertTrue(config.timings_verified)
                self.assertTrue(station.wiring_verified)
                self.assertEqual((config.signal_start_ns, config.signal_stop_ns), (700, 1050))
            finally:
                controller.worker = None
                controller._lock(False)

    def test_sequence_zoom_reveals_i_and_scope_trigger(self):
        w = self.window
        w.set_mode(1)
        w.show_preview()
        w.sequence_mw_button.click()
        start, stop = w.sequence_plot.viewRange()[0]
        self.assertLess(start, 3000.496)
        self.assertGreater(stop, 3002.504)
        self.assertLess(stop - start, 10)
        w.sequence_readout_button.click()
        start, stop = w.sequence_plot.viewRange()[0]
        self.assertLess(start, 2999.6)
        self.assertGreater(stop, 3003)
        self.assertLess(stop - start, 10)

    def test_measurement_places_three_scope_channels_in_one_row(self):
        from PySide6.QtCore import Qt
        from nv_lab.core.odmr import Waveform

        w = self.window
        self.assertEqual(w.monitor_splitter.orientation(), Qt.Orientation.Horizontal)
        self.assertEqual(w.monitor_splitter.count(), 3)
        self.assertIs(w.monitor_splitter.widget(0), w.photodiode_plot.parentWidget())
        self.assertIs(w.monitor_splitter.widget(1), w.monitor_plots[3].parentWidget())
        self.assertIs(w.monitor_splitter.widget(2), w.monitor_plots[4].parentWidget())
        self.assertFalse(any(w.monitor_splitter.widget(i).isHidden() for i in range(3)))
        self.assertEqual(w.acquisition.monitor_channels(), (3, 4))
        w.acquisition._scope_frame(4, Waveform([0.0, 0.1], 1e-6, metadata={"clipped": False}), "Punkt 1")
        self.assertEqual(list(w.monitor_curves[4].getData()[1]), [0.0, 0.1])
        w.monitor_enabled.setChecked(False)
        self.assertTrue(w.monitor_splitter.isHidden())

    def test_scope_average_arrows_select_hardware_counts_across_modes_and_channels(self):
        from PySide6.QtWidgets import QAbstractSpinBox

        w = self.window
        w.cw_scope_scale.setValue(.05)
        w.cw_scope_offset.setValue(.01)
        for mode, field in enumerate(w.scope_averages_by_mode):
            with self.subTest(mode=w.MODES[mode]):
                w.set_mode(mode)
                field.setValue(2048)
                self.assertEqual([box.value() for box in w.monitor_averages], [2048] * 3)
                arrow_box = w.monitor_averages[mode % 3]
                self.assertEqual(arrow_box.buttonSymbols(), QAbstractSpinBox.ButtonSymbols.UpDownArrows)
                arrow_box.stepUp()
                arrow_box.stepUp()
                self.assertEqual([box.value() for box in w.monitor_averages], [4096] * 3)
                config = w.acquisition.config()
                self.assertEqual(config.average_count if mode else config.scope_average_count, 4096)
                self.assertEqual(config.scope_scale_v_div, .05)
                self.assertEqual(config.scope_offset_v, .01)
                arrow_box.stepDown()
                self.assertEqual(field.value(), 2048)
        w.set_mode(0)
        w.cw_scope_averages.lineEdit().setText("61×")
        w.cw_scope_averages.interpretText()
        self.assertEqual(w.cw_scope_averages.value(), 2048)

    def test_analysis_dialog_fits_measurements_and_window_icon_is_available(self):
        import numpy as np
        from nv_lab.core.fitting import MeasurementSeries
        from nv_lab.ui.fit_dialog import FitDialog

        self.assertFalse(self.window.windowIcon().isNull())
        x = np.linspace(2.85e9, 2.89e9, 31)
        y = 2 / (1 + ((x - 2.87e9) / 3e6) ** 2)
        dialog = FitDialog(MeasurementSeries("CW_ODMR", x, y, "%"), "Test", self.window)
        self.assertIsNotNone(dialog.fit)
        self.assertGreater(dialog.fit.r_squared, .99)
        dialog.close()

    def test_secondary_y_axis_tracks_current_peak_and_signed_values(self):
        w = self.window
        curve = w.measurement_plot.plot()

        def normalized(value):
            low, high = w.measurement_plot.viewRange()[1]
            start, end = w.normalized_axis.range
            return start + (value - low) * (end - start) / (high - low)

        w.set_measurement_data(curve, [1, 2], [0.02, 0.04])
        self.assertAlmostEqual(normalized(0.02), 0.5)
        self.assertAlmostEqual(normalized(0.04), 1.0)
        w.set_measurement_data(curve, [1, 2, 3], [0.02, 0.04, 0.08])
        self.assertAlmostEqual(normalized(0.04), 0.5)
        self.assertAlmostEqual(normalized(0.08), 1.0)

        signed = [-0.03, 0.01, 0.05]
        w.set_measurement_data(curve, [1, 2, 3], signed)
        self.assertEqual(list(curve.getData()[1]), signed)
        self.assertAlmostEqual(normalized(-0.03), 0.0)
        self.assertAlmostEqual(normalized(0.05), 1.0)
        w.measurement_plot.setYRange(-0.03, 0.01, padding=0)
        self.assertAlmostEqual(w.normalized_axis.range[1], 0.5)
        w.set_measurement_data(curve, [1, 2, 3, 4], [*signed, 0.09])
        self.assertAlmostEqual(w.measurement_plot.viewRange()[1][1], 0.03)
        self.assertAlmostEqual(w.normalized_axis.range[1], 0.5)

        w.set_measurement_data(curve, [1], [0])
        self.assertAlmostEqual(normalized(0), 0.0)
        w.set_mode(0)
        self.assertEqual(w.measurement_plot.listDataItems(), [])
        self.assertAlmostEqual(normalized(1), 1.0)

    def test_t1_and_pulsed_gui_acquire_raw_export_and_edit_windows(self):
        from dataclasses import replace
        controller=self.setup_cw()
        for mode in (1,2,3):
            self.window.set_mode(mode)
            self.window.pulsed_points.setValue(5)
            self.window.points.setValue(5)
            self.window.echo_points.setValue(5)
            self.window.show_preview()
            self.assertEqual(len(self.window.last_sequences),2)
            with patch('nv_lab.hardware.station.RealStation.open') as hardware_open:
                self.window.start_button.click()
                self.assertIsNotNone(controller.worker)
                self.wait_until(lambda: controller.worker is None)
                hardware_open.assert_not_called()
            self.assertEqual(controller.last_run.state,'COMPLETED',controller.last_run.error)
            self.assertEqual(len(controller.last_run.points),5)
            self.assertEqual(len(self.window.waveform_plot.listDataItems()),2)
            self.assertEqual(list(self.window.photodiode_curve.getData()[1]),
                             controller.last_run.points[-1].signal_trace.samples_v)
            files=list(controller.output_dir.glob('SIM_*.json'))
            self.assertEqual(len(files),mode)
            self.assertTrue(controller.last_run.document()['simulated'])
        from nv_lab.ui.pulse_settings import PulseSettingsDialog
        dialog=PulseSettingsDialog(controller.config(),self.window)
        self.assertFalse(hasattr(dialog, 'verified'))
        dialog.fields['signal_start_ns'].setValue(.3)
        dialog.accept()
        self.assertEqual(dialog.config.signal_start_ns, 300)
        dialog.close()

    def test_cw_gui_fault_injection_and_restart(self):
        from dataclasses import replace
        controller = self.setup_cw()
        controller.station_config = replace(controller.station_config, simulation_fail_after=4)
        self.window.start_button.click()
        self.wait_until(lambda: controller.worker is None)
        self.assertEqual(controller.last_run.state, "ERROR")
        self.assertEqual(len(controller.last_run.points), 1)
        self.assertIn("TimeoutError", self.window.feedback.text())
        controller.station_config = replace(controller.station_config, simulation_fail_after=0)
        self.window.start_button.click()
        self.wait_until(lambda: controller.worker is None)
        self.assertEqual(controller.last_run.state, "COMPLETED")
        self.assertEqual(len(list(controller.output_dir.glob("SIM_*.json"))), 2)

    def test_csv_write_failure_does_not_lose_raw_json_or_hide_error(self):
        controller = self.setup_cw()
        with patch("nv_lab.ui.acquisition.save_csv", side_effect=OSError("test disk error")):
            self.window.start_button.click()
            self.wait_until(lambda: controller.worker is None)
        self.assertEqual(controller.last_run.state, "COMPLETED")
        self.assertTrue(controller.last_run.storage_errors)
        self.assertIn("AUTOZAPIS NIEPEŁNY", self.window.feedback.text())
        files=list(controller.output_dir.glob("*.json"))
        self.assertEqual(len(files),1)
        self.assertTrue(json.loads(files[0].read_text(encoding="utf-8"))["storage_errors"])

    def test_cw_gui_stop_and_close_wait_for_cleanup(self):
        controller = self.setup_cw()
        self.window.cw_points.setValue(101)
        self.window.cw_settling.setValue(30)
        self.window.start_button.click()
        self.wait_until(lambda: bool(controller.points))
        self.window.stop_button.click()
        self.wait_until(lambda: controller.worker is None)
        self.assertEqual(controller.last_run.state, "STOPPED")
        self.assertLess(len(controller.last_run.points), 101)
        self.window.start_button.click()
        self.window.close()
        self.wait_until(lambda: controller.worker is None)
        self.assertEqual(controller.last_run.state, "STOPPED")
        self.assertFalse(controller.last_run.cleanup_errors)

    def test_hardware_start_requires_mapping_and_does_not_fall_back_to_simulation(self):
        self.window.set_mode(0)
        with patch("nv_lab.hardware.station.RealStation.open") as open_hardware:
            self.window.start_button.click()
            self.assertIsNone(self.window.acquisition.worker)
            open_hardware.assert_not_called()
        self.assertIn("Uzupełnij adresy", self.window.feedback.text())

    def test_environment_cannot_change_during_diagnostic(self):
        self.window.environment.setCurrentIndex(0)
        self.window.console.discover_button.click()
        self.window.environment.setCurrentIndex(1)
        self.assertEqual(self.window.environment.currentIndex(), 0)
        self.wait_until(lambda: not self.window.console.busy)

    def test_bad_saved_settings_do_not_replace_valid_defaults(self):
        from dataclasses import asdict
        from nv_lab.core.odmr import StationConfig
        controller = self.window.acquisition
        before = controller.station_config
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)
            data = asdict(StationConfig())
            data["laser_channel"] = 99
            (path/"local_config.json").write_text(json.dumps({"station":data,"output_dir":folder}))
            with patch("nv_lab.ui.acquisition.Path.cwd", return_value=path):
                controller._load_settings()
            self.assertEqual(controller.station_config, before)
            data = asdict(StationConfig(wiring_verified=True))
            (path/"local_config.json").write_text(json.dumps({"station":data,"output_dir":folder}))
            with patch("nv_lab.ui.acquisition.Path.cwd", return_value=path):
                controller._load_settings()
            self.assertTrue(controller.station_config.wiring_verified)

    def test_station_pulse_calibration_keeps_cw_power_separate(self):
        w = self.window
        controller = w.acquisition
        w.set_mode(0)
        w.power.setValue(-25)
        calibration = {'station': {'laser_active_high': False}, 'frequency_mhz': 2870,
                       'power_dbm': -10, 'pi_ns': 150, 'pi2_ns': 75,
                       'odmr_start_mhz': 2858, 'odmr_stop_mhz': 2884,
                       'odmr_points': 27, 'odmr_averages': 128, 'odmr_readout_window_ns': [700, 2000],
                       'odmr_near_readout': True,
                       'rabi_start_ns': 15, 'rabi_stop_ns': 600, 'rabi_points': 40, 'rabi_averages': 128}
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)
            (path/'kalibracja_impulsowa.json').write_text(json.dumps(calibration), encoding='utf-8')
            with patch('nv_lab.ui.acquisition.Path.cwd', return_value=path):
                controller._load_pulse_calibration()
        self.assertEqual(controller.config().power_dbm, -25)
        w.set_mode(1)
        self.assertEqual(controller.config().signal_stop_ns, 2000)
        self.assertEqual(controller.config().mw_delay_ns, 1950)
        w.pulsed_pi.setValue(180)
        self.assertEqual(controller.config().mw_delay_ns, 1920)
        w.pulsed_pi.setValue(150)
        w.set_mode(4)
        self.assertEqual(controller.config().power_dbm, -10)
        self.assertEqual(controller.config().stop, 600)
        w.set_mode(3)
        self.assertEqual((controller.config().pi_ns, controller.config().pi2_ns), (150, 75))
        w.set_mode(0)
        self.assertEqual(controller.config().power_dbm, -25)

    def test_demo_sweep_export_is_labelled_and_never_launches_visa(self):
        demo = self.make_demo()
        with patch("nv_lab.ui.console.QProcess.start") as start_process:
            self.window.start_button.click()
            self.assertTrue(demo.running)
            self.assertFalse(self.window.mode_fields.isEnabled())
            for _ in range(5):
                demo.tick()
            self.assertFalse(demo.running)
            self.assertEqual(len(demo.rows), 5)
            self.assertTrue(demo.metadata["completed"])
            self.assertTrue(self.window.save_button.isEnabled())
            self.assertIn("DEMO", self.window.status.text())
            self.assertEqual(demo.rows[0]["x"], 100)
            self.assertEqual(demo.rows[-1]["x"], 1000)
            with tempfile.TemporaryDirectory() as folder:
                path = Path(folder) / "DEMO.json"
                demo.export(path)
                document = json.loads(path.read_text(encoding="utf-8"))
                self.assertTrue(document["metadata"]["simulated"])
                self.assertIn("NOT AN EXPERIMENT", document["metadata"]["label"])
                self.assertEqual(len(document["samples"]), 5)
            for button in (self.window.console.sg_button, self.window.console.scope_button,
                           self.window.console.discover_button):
                button.click()
                self.wait_until(lambda: not self.window.console.busy)
            start_process.assert_not_called()

    def test_demo_stop_restart_mode_switch_and_close(self):
        demo = self.make_demo()
        self.window.start_button.click()
        demo.tick()
        self.window.stop_button.click()
        self.assertFalse(demo.running)
        self.assertFalse(demo.metadata["completed"])
        self.assertEqual(len(demo.rows), 1)
        self.assertTrue(self.window.start_button.isEnabled())
        for mode in (0, 1):
            self.window.mode_buttons[mode].click()
            self.assertEqual(demo.rows, [])
            self.window.start_button.click()
            for _ in range(5):
                demo.tick()
            self.assertTrue(demo.metadata["completed"])
            self.assertEqual(demo.metadata["mode"], self.window.MODES[mode])
            self.assertEqual(demo.rows[0]["x"], self.window.odmr_ranges[mode][0].value())
            self.assertEqual(demo.rows[-1]["x"], self.window.odmr_ranges[mode][1].value())
        self.window.start_button.click()
        self.window.close()
        self.assertFalse(demo.timer.isActive())
        self.assertFalse(demo.running)

    def test_demo_rejects_invalid_t1_range_before_generating_samples(self):
        demo = self.make_demo()
        self.window.tau_start.setValue(2000)
        self.window.start_button.click()
        self.assertFalse(demo.running)
        self.assertEqual(demo.rows, [])
        self.assertIn("Błąd parametrów", self.window.feedback.text())

    def test_console_shows_program_logs_and_validates_missing_address(self):
        console = self.window.console
        logging.getLogger("nv_lab.test").warning("sample program message")
        self.assertIn("sample program message", console.output.toPlainText())
        console.scope_button.click()
        self.assertFalse(console.busy)
        self.assertIn("Wpisz adres VISA", console.output.toPlainText())

    def test_failed_process_start_restores_controls(self):
        console = self.window.console
        with patch("nv_lab.ui.console.sys.executable", "nv_lab_nonexistent_python_executable"):
            console.discover_button.click()
            self.wait_until(lambda: not console.busy)
        self.assertTrue(console.discover_button.isEnabled())
        self.assertIn("Nie można uruchomić testu", console.output.toPlainText())

    @unittest.skipUnless(HARDWARE_AVAILABLE, "Install [hardware] for subprocess integration checks")
    def test_scope_identification_runs_asynchronously_and_rejects_wrong_model(self):
        console = self.window.console
        with instrument_server({b"*IDN?": b"KEYSIGHT TECHNOLOGIES,DSO-X 2014A,SNTEST,1.0"}) as (address, commands):
            console.scope_address.setText(address)
            console.scope_button.click()
            self.assertTrue(console.busy)
            # Other UI controls continue processing events during the check.
            self.window.mode_buttons[0].click()
            self.assertEqual(self.window.mode_fields.currentIndex(), 0)
            self.wait_until(lambda: not console.busy)
            self.assertEqual(commands, [b"*IDN?"])
            self.assertIn("test OK (sesja zamknięta)", self.window.status.text())
        with instrument_server({b"*IDN?": b"SRS,SG386,SNTEST,1.0"}) as (address, commands):
            console.scope_address.setText(address)
            console.scope_button.click()
            self.wait_until(lambda: not console.busy)
            self.assertEqual(commands, [b"*IDN?"])
            self.assertIn("test nieudany", self.window.status.text())
            self.assertIn("nie identyfikuje", console.output.toPlainText())

    @unittest.skipUnless(HARDWARE_AVAILABLE, "Install [hardware] for subprocess integration checks")
    def test_sg386_uses_driver_queries_without_changing_settings(self):
        console = self.window.console
        replies = {b"*IDN?": b"Stanford Research Systems,SG386,SNTEST,1.0",
                   b"FREQ?": b"2870000000", b"AMPR?": b"-30"}
        with instrument_server(replies) as (address, commands):
            console.sg_address.setText(address)
            console.sg_button.click()
            self.wait_until(lambda: not console.busy)
            self.assertEqual(commands, [b"*IDN?", b"FREQ?", b"AMPR?"])
            self.assertIn("SG386: test OK (sesja zamknięta)", self.window.status.text())
            self.assertIn("2870000000", console.output.toPlainText())

    @unittest.skipUnless(HARDWARE_AVAILABLE, "Install [hardware] for subprocess integration checks")
    def test_timeout_and_cancel_release_worker_and_restore_buttons(self):
        console = self.window.console
        with instrument_server({}) as (address, commands):
            console.scope_address.setText(address)
            console.scope_button.click()
            self.wait_until(lambda: bool(commands))
            # Exercise the watchdog without making the test wait 30 seconds.
            console.deadline.setInterval(50)
            self.wait_until(lambda: not console.busy)
            self.assertIn("Przekroczono limit", console.output.toPlainText())
            self.assertIn("test nieudany", self.window.status.text())
            self.assertTrue(console.scope_button.isEnabled())
            self.assertFalse(console.cancel_button.isEnabled())
            console.deadline.setInterval(30000)
            console.scope_button.click()
            self.wait_until(lambda: len(commands) == 2)
            console.cancel_button.click()
            self.wait_until(lambda: not console.busy)
            self.assertIn("przerwano", console.output.toPlainText())
            console.scope_button.click()
            self.wait_until(lambda: len(commands) == 3)
            self.window.close()
            self.assertFalse(console.busy)
            self.assertNotIn(console.handler, logging.getLogger("nv_lab").handlers)
