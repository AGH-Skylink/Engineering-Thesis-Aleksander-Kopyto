"""Qt worker around shared simulation/hardware acquisition engines."""
from contextlib import closing
from dataclasses import asdict, replace
from datetime import datetime, timezone
import json
import logging
from pathlib import Path
from threading import Event

from PySide6.QtCore import QObject, QThread, QTimer, Signal, Slot, Qt
from PySide6.QtWidgets import QFileDialog, QMessageBox
import pyqtgraph as pg

from nv_lab.core.odmr import CWConfig, StationConfig
from nv_lab.core.fitting import measurement_labels, measurement_series
from nv_lab.core.pulsed import FIXED_DARK_MODES, PulsedConfig, PulsedPoint, compile_pulsed
from nv_lab.experiments.pulsed import run_pulsed
from nv_lab.ui.pulse_settings import PulseSettingsDialog
from nv_lab.ui.fit_dialog import FitDialog
from nv_lab.experiments.cw_odmr import run_cw
from nv_lab.experiments.storage import RunJournal, save_csv, save_run
from nv_lab.hardware.hmp4040 import CoilSettings, MAX_COIL_CURRENT_A, resistance_limit_reached
from nv_lab.hardware.simulators import SimStation
from nv_lab.ui.live_scope import LiveScopeWorker
from nv_lab.ui.interpretation import InterpretationPanel
from nv_lab.ui.magnetics import MagneticsPanel
from nv_lab.ui.settings import SettingsPanel

logger = logging.getLogger(__name__)


class AcquisitionWorker(QThread):
    point = Signal(object)
    status = Signal(str)
    result = Signal(object)
    devices = Signal(object)
    scope_frame = Signal(int, object, str)
    failed = Signal(str)

    def __init__(self, config, station_config, simulated, output_dir, parent=None, *, monitor_channels=(), coil_snapshot=None,
                 coil_settings=None):
        super().__init__(parent)
        self.config, self.station_config = config, station_config
        self.simulated, self.output_dir = simulated, Path(output_dir)
        self.stop_requested = Event()
        self.monitor_channels = () if simulated else tuple(monitor_channels)
        self.coil_snapshot = coil_snapshot
        self.coil_settings = coil_settings

    def _read_coils(self):
        import pyvisa
        from nv_lab.hardware.hmp4040 import open_hmp
        with closing(pyvisa.ResourceManager(self.station_config.backend)) as manager:
            supply, identity = open_hmp(manager, self.coil_settings, self.station_config.timeout_s)
            with closing(supply):
                states = [supply.read_state(channel) for channel in self.coil_settings.active_channels]
        return identity, states

    def _off_coils(self, channels):
        import pyvisa
        from nv_lab.hardware.hmp4040 import open_hmp
        with closing(pyvisa.ResourceManager(self.station_config.backend)) as manager:
            supply, _ = open_hmp(manager, self.coil_settings, self.station_config.timeout_s)
            with closing(supply):
                supply.disable_coils(channels)
                return [asdict(supply.read_state(channel)) for channel in channels]

    def run(self):
        journal = None
        base = None
        coil_guard = None
        field_at_points = None
        active_coils = []
        try:
            if self.simulated:
                station = SimStation(self.station_config)
            else:
                from nv_lab.hardware.station import RealStation
                station = RealStation(self.station_config, monitor_channels=self.monitor_channels)
                settings = self.coil_settings
                if settings is not None and settings.address and settings.active_channels:
                    identity, states = self._read_coils()
                    active_coils = [state.channel for state in states if state.enabled]
                    self.coil_snapshot = {"identity":identity,"settings":asdict(settings),"channels":[asdict(state) for state in states]}
                    if any(state.enabled and (state.current_limit_a > settings.safe_current_limit_a
                                               or abs(state.current_a) > MAX_COIL_CURRENT_A
                                               or ((state.channel == 4 or settings.resistance_ohm is not None)
                                                   and resistance_limit_reached(state))) for state in states):
                        self.coil_snapshot["final"] = self._off_coils(active_coils)
                        active_coils = []
                        raise RuntimeError("Zadziałało zabezpieczenie prądu lub rezystancji. Cewka wyłączona.")
                    if len(active_coils) == 1 and settings.resistance_ohm is not None:
                        from nv_lab.hardware.coil_guard import CoilGuard
                        from nv_lab.field_campaign import FieldAtPoints
                        state = next(state for state in states if state.enabled)
                        self._off_coils(active_coils)
                        coil_guard = CoilGuard(settings,self.station_config.backend,state.channel,
                                               settings.resistance_ohm,settings.safe_current_limit_a)
                        field_at_points = FieldAtPoints(coil_guard,state.current_limit_a,self.stop_requested,
                                                        self.config,self.station_config)
                        self.coil_snapshot["points"] = field_at_points.records

            def started(run):
                nonlocal journal, base
                run.coil_snapshot = self.coil_snapshot
                stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
                mode = getattr(self.config, 'mode', 'CW')
                base = self.output_dir / f"{'SIM' if self.simulated else 'HW'}_{mode}_{stamp}_{run.run_id[:8]}"
                journal = RunJournal(base.with_suffix(".jsonl"))
                journal.write("start", run.document())

            def point(data):
                if field_at_points is not None:
                    journal.write("coil_point",field_at_points.records[-1])
                journal.write("point", asdict(data))
                self.point.emit(data)
                for channel in self.monitor_channels:
                    if self.stop_requested.is_set():
                        break
                    try:
                        trace = station.scope.read_monitor(channel, word=isinstance(self.config, PulsedConfig))
                    except ValueError as exc:
                        self.scope_frame.emit(channel, None, str(exc))
                    else:
                        self.scope_frame.emit(channel, trace, f"Punkt {data.index + 1}")

            runner = run_pulsed if isinstance(self.config, PulsedConfig) else run_cw
            def devices(ids):
                journal.write('devices',ids)
                self.devices.emit(ids)
            result = runner(station, self.config, self.stop_requested, point, self.status.emit, started,
                            on_devices=devices,point_context=field_at_points.point if field_at_points else None)
            try:
                if coil_guard is not None:
                    guard,coil_guard = coil_guard,None
                    self.coil_snapshot["final"] = guard.close()
                    active_coils = []
                elif active_coils:
                    self.coil_snapshot["final"] = self._off_coils(active_coils)
                    active_coils = []
            except Exception as exc:
                result.state = "ERROR"
                result.cleanup_errors.append(f"HMP4040 OFF: {exc}")
            if journal:
                try:
                    journal.write("end", {"state": result.state, "error": result.error,
                                           "cleanup_errors": result.cleanup_errors,
                                           "identities": result.identities})
                    journal.close()
                    journal = None
                except Exception as exc:
                    result.storage_errors.append(f"journal: {exc}")
            if base:
                # Independent attempts: a failed CSV must not prevent the raw JSON.
                for kind, writer in (("csv", save_csv), ("json", save_run)):
                    try:
                        writer(result, base.with_suffix(f".{kind}"))
                        logger.info("Zapisano %s: %s.%s", kind, base, kind)
                    except Exception as exc:
                        result.storage_errors.append(f"{kind}: {exc}")
            if result.storage_errors:
                self.failed.emit("Autozapis niepełny: " + "; ".join(result.storage_errors))
            self.result.emit(result)
        except Exception as exc:
            logger.exception("Nie udało się uruchomić pomiaru")
            self.failed.emit(str(exc))
        finally:
            try:
                if coil_guard is not None:
                    coil_guard.close()
                elif active_coils:
                    self._off_coils(active_coils)
            except Exception as exc:
                logger.error("Nie potwierdzono wyłączenia cewki: %s",exc)
                self.failed.emit(f"HMP4040 OFF: {exc}")
            if journal:
                try:
                    journal.close()
                except Exception as exc:
                    logger.error("Nie zamknięto dziennika: %s", exc)


class CWController(QObject):
    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.station_config = StationConfig()
        self.coil_settings = CoilSettings()
        self.output_dir = Path.cwd() / "runs"
        self.worker = None
        self.live_scope = None
        self.live_scope_error = False
        self.last_run = None
        self.points = []
        self.closing = False
        self.curve = None
        self.pulse_template = PulsedConfig()
        self.fixed_dark_templates = {1: PulsedConfig(mode="PULSED_ODMR"), 4: PulsedConfig(mode="RABI")}
        self.odmr_near_readout = False
        self._environment_index = 0
        self._pulsed_mode = False
        self._cw_power = window.power.value()
        self._pulsed_power = None
        self._load_settings()
        self._load_pulse_calibration()
        window.magnetics = MagneticsPanel(self.station_config, self.coil_settings, self.simulated, self.output_dir)
        window.workspace_tabs.addTab(window.magnetics, "Magnetyka")
        window.settings_panel = SettingsPanel(self.station_config, self.output_dir, self.coil_settings)
        window.workspace_tabs.addTab(window.settings_panel, "Ustawienia")
        window.interpretation = InterpretationPanel(self.output_dir)
        window.workspace_tabs.addTab(window.interpretation, "Interpretacja wyników")
        window.interpretation.magnetics_requested.connect(self.interpretation_to_magnetics)
        window.settings_button = window.settings_panel.save_button
        window.settings_panel.saved.connect(self.apply_settings)
        window.settings_panel.cancelled.connect(lambda: window.workspace_tabs.setCurrentIndex(0))
        window.magnetics.coils.settings_changed.connect(self.coil_settings_changed)
        window.magnetics.coils.busy_changed.connect(self.coil_busy_changed)
        window.field_scan_action.triggered.connect(self.open_field_scan)
        window.environment.currentIndexChanged.connect(self.environment_changed)
        window.start_button.clicked.connect(self.start)
        window.stop_button.clicked.connect(self.stop)
        window.live_scope_start.clicked.connect(lambda: self.start_live_scope())
        window.live_scope_ramp.clicked.connect(lambda: self.start_live_scope(ramp=True))
        window.live_scope_stop.clicked.connect(self.stop_live_scope)
        window.save_button.clicked.connect(self.save)
        window.fit_last_action.triggered.connect(self.fit_last_run)
        window.fit_file_action.triggered.connect(self.fit_file)
        window.pulse_settings_button.clicked.connect(self.pulse_settings)
        window.monitor_enabled.toggled.connect(self.update_scope_view)
        window.reference.setChecked(True)
        window.reference.setEnabled(False)
        for field in (window.pi_duration,window.pulsed_pi,window.initialization,window.readout,
                      window.trigger,window.delay,window.tau_start,window.tau_stop,
                      window.echo_pi,window.echo_pi2,window.echo_start,window.echo_stop,
                      window.rabi_start, window.rabi_stop, window.rabi_points, window.rabi_averages,
                      *window.odmr_ranges[1]):
            field.valueChanged.connect(window.invalidate_preview)
        window.settings_button.setToolTip("Połączenia, kanały, I/Q, katalog danych i symulowane awarie.")
        self.environment_changed()

    def monitor_channels(self):
        if self.simulated or not self.window.monitor_enabled.isChecked():
            return ()
        return tuple(channel for channel in self.window.MONITOR_LABELS
                     if channel != self.station_config.scope_channel)

    def open_field_scan(self):
        w = self.window
        if self.worker is not None or self.live_scope is not None or w.console.busy or w.magnetics.busy:
            logger.warning("Zakończ bieżący pomiar lub podgląd przed skanowaniem pola.")
            return
        from nv_lab.ui.field_scan import FieldScanDialog
        station = self.station_config
        if not self.simulated:
            station = replace(station, backend=w.console.backend.currentData(),
                              sg_address=w.console.sg_address.text().strip(), scope_address=w.console.scope_address.text().strip())
        try:
            dialog = FieldScanDialog(station, self.coil_settings, self.simulated, self.output_dir, w)
        except (OSError,ValueError,KeyError) as exc:
            QMessageBox.warning(w,"Profil cewki",str(exc))
            return
        self._lock(True)
        try:
            dialog.exec()
        finally:
            self._lock(False)
        if dialog.manifest is not None and dialog.manifest.exists():
            w.workspace_tabs.setCurrentIndex(3)
            w.interpretation.open_path(dialog.manifest)

    def update_scope_view(self, *_args):
        w = self.window
        channels = self.monitor_channels()
        for channel in w.monitor_plots:
            w.monitor_panels[channel].setVisible(channel in channels)
        w.monitor_splitter.setVisible(w.monitor_enabled.isChecked())

    @property
    def simulated(self):
        return bool(self.window.environment.currentData())

    def _load_settings(self):
        path = Path.cwd() / "local_config.json"
        if not path.exists():
            return
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            candidate = StationConfig(**data["station"])
            candidate.validate()
            directory = Path(data["output_dir"]).expanduser().resolve()
            self.station_config, self.output_dir = candidate, directory
        except Exception as exc:
            logger.warning("Nie wczytano local_config.json: %s", exc)
        else:
            try:
                self.coil_settings = CoilSettings(**data.get("magnetics", {}))
            except (TypeError, ValueError) as exc:
                logger.warning("Nie wczytano ustawień HMP4040: %s", exc)

    def _load_pulse_calibration(self):
        path = Path.cwd() / 'kalibracja_impulsowa.json'
        if not path.exists():
            return
        w = self.window
        try:
            data = json.loads(path.read_text(encoding='utf-8-sig'))
            if any(getattr(self.station_config, key) != value for key, value in data['station'].items()):
                raise ValueError('Kalibracja dotyczy innego mapowania stanowiska.')
            low, high = w.odmr_ranges[1]
            settings = ((w.frequency, 'frequency_mhz'), (w.power, 'power_dbm'),
                        (w.pulsed_pi, 'pi_ns'), (w.pi_duration, 'pi_ns'),
                        (w.echo_pi, 'pi_ns'), (w.echo_pi2, 'pi2_ns'),
                        (low, 'odmr_start_mhz'), (high, 'odmr_stop_mhz'),
                        (w.pulsed_points, 'odmr_points'), (w.pulsed_averages, 'odmr_averages'),
                        (w.rabi_start, 'rabi_start_ns'), (w.rabi_stop, 'rabi_stop_ns'),
                        (w.rabi_points, 'rabi_points'), (w.rabi_averages, 'rabi_averages'))
            optional = ((w.tau_start, 't1_start_us'), (w.tau_stop, 't1_stop_us'), (w.points, 't1_points'),
                        (w.averages, 't1_averages'), (w.echo_start, 't2_start_us'), (w.echo_stop, 't2_stop_us'),
                        (w.echo_points, 't2_points'), (w.echo_averages, 't2_averages'))
            settings += tuple((control, key) for control, key in optional if key in data)
            if any(not control.minimum() <= data[key] <= control.maximum() for control, key in settings):
                raise ValueError('Wartości kalibracji wychodzą poza zakres ustawień GUI.')
            template = self.fixed_dark_templates[1]
            start, end = data.get('odmr_readout_window_ns', (template.signal_start_ns, template.signal_stop_ns))
            template = replace(template, start=data['odmr_start_mhz']*1e6, stop=data['odmr_stop_mhz']*1e6,
                               pi_ns=data['pi_ns'], signal_start_ns=start, signal_stop_ns=end)
            near = data.get('odmr_near_readout', False)
            if type(near) is not bool:
                raise ValueError('Nieprawidłowy parametr odmr_near_readout.')
            if near:
                template = template.with_mw_near_readout()
            template.validate()
            rabi = self.fixed_dark_templates[4]
            start, end = data.get('rabi_readout_window_ns', (rabi.signal_start_ns, rabi.signal_stop_ns))
            rabi = replace(rabi, start=data['rabi_start_ns'], stop=data['rabi_stop_ns'],
                           points=data['rabi_points'], average_count=data['rabi_averages'],
                           signal_start_ns=start, signal_stop_ns=end)
            rabi.validate()
            relaxation = self.pulse_template
            start, end = data.get('relaxation_readout_window_ns', (relaxation.signal_start_ns, relaxation.signal_stop_ns))
            relaxation = replace(relaxation, signal_start_ns=start, signal_stop_ns=end)
            relaxation.validate()
            for control, key in settings:
                if control is not w.power:
                    control.setValue(data[key])
            self._pulsed_power = data['power_dbm']
            self.fixed_dark_templates[1] = template
            self.fixed_dark_templates[4] = rabi
            self.pulse_template = relaxation
            self.odmr_near_readout = near
            logger.info('Kalibracja impulsowa: %g MHz, %g dBm, π = %g ns i π/2 = %g ns.',
                        data['frequency_mhz'], data['power_dbm'], data['pi_ns'], data['pi2_ns'])
        except (OSError, ValueError, AttributeError, KeyError, TypeError) as exc:
            logger.warning('Nie wczytano kalibracji impulsowej: %s', exc)

    def _save_settings(self):
        document = {"station": asdict(self.station_config), "output_dir": str(self.output_dir),
                    "magnetics": asdict(self.coil_settings)}
        path = Path("local_config.json")
        temporary = path.with_suffix(".json.tmp")
        try:
            temporary.write_text(json.dumps(document, ensure_ascii=False, indent=2), encoding="utf-8")
            temporary.replace(path)
        except OSError as exc:
            logger.warning("Ustawienia przyjęto w pamięci, zapis nieudany: %s", exc)

    def apply_settings(self, config, directory, coils):
        w = self.window
        if self.worker is not None or self.live_scope is not None or w.console.busy or w.magnetics.busy:
            logger.warning("Zakończ bieżącą operację przed zapisaniem ustawień.")
            return
        self.station_config, self.output_dir, self.coil_settings = config, directory, coils
        self._save_settings()
        self.environment_changed()
        logger.info("Zapisano ustawienia stanowiska i cewek.")

    def coil_settings_changed(self, settings):
        self.coil_settings = settings
        self.window.settings_panel.load_coils(settings)
        self._save_settings()

    def interpretation_to_magnetics(self, record):
        spectrum = self.window.magnetics.spectrum
        if spectrum.worker is not None:
            logger.info("Trwa dopasowanie widma w zakładce Magnetyka.")
            return
        spectrum.follow_latest = False
        spectrum.set_series(record.series, record.source, record.simulated)
        self.window.workspace_tabs.setCurrentIndex(1)

    def coil_busy_changed(self, busy):
        self.window.settings_button.setEnabled(not busy and self.worker is None and self.live_scope is None)

    def environment_changed(self, *_args):
        w = self.window
        if w.console.busy or self.worker is not None or self.live_scope is not None or w.magnetics.busy:
            w.environment.blockSignals(True)
            w.environment.setCurrentIndex(self._environment_index)
            w.environment.blockSignals(False)
            logger.warning("Zakończ bieżącą operację przed zmianą środowiska.")
            return
        self._environment_index = w.environment.currentIndex()
        w.live_scope_vertical.setEnabled(not self.simulated)
        w.live_scope_ramp_panel.setEnabled(not self.simulated)
        w.setWindowTitle(f"NV Lab — {'SYMULATOR' if self.simulated else 'STANOWISKO / SPRZĘT'}")
        w.console.demo_mode = self.simulated
        w.active_high.setChecked(self.station_config.laser_active_high)
        w.console.scope_channel=self.station_config.scope_channel
        w.live_scope_channel.setCurrentIndex(w.live_scope_channel.findData(self.station_config.scope_channel))
        w.set_monitor_title(None, f"CH{self.station_config.scope_channel} · Fotodioda")
        w.photodiode_curve.setData([], [])
        w.help_panel.set_station_config(self.station_config,self.simulated)
        w.console.simulation_provider = self.simulation_diagnostic if self.simulated else None
        if self.simulated:
            w.console.sg_address.setText("SIM::SG386")
            w.console.scope_address.setText("SIM::DSOX3034A")
            w.notice.setText("SYMULATOR URZĄDZEŃ · Dane syntetyczne · CW / Pulsed ODMR / T1 / T2 · Czasy wymagają kalibracji.")
            w.notice.setStyleSheet("background:#fff2cc; color:#725012; padding:9px; font-weight:600;")
        else:
            w.console.sg_address.setText(self.station_config.sg_address)
            w.console.scope_address.setText(self.station_config.scope_address)
            w.console.backend.setCurrentIndex(0 if self.station_config.backend else 1)
            w.notice.setText("SPRZĘT · W pomiarach impulsowych wyzwalanie z Pulse Streamera.")
            w.notice.setStyleSheet("background:#e7f1ff; color:#183b6b; padding:9px;")
        w.console._set_busy(False)
        w.magnetics.configure(self.station_config, self.coil_settings, self.simulated, self.output_dir)
        w.interpretation.output_dir = self.output_dir
        self.update_scope_view()
        self.mode_changed()

    def simulation_diagnostic(self, task):
        if task=="scope-scale":
            return "SYMULACJA: porównanie WORD/ASCII wymaga rzeczywistego oscyloskopu; nie wykonano testu sprzętu."
        station = SimStation(self.station_config)
        try:
            station.open()
            if task == "list":
                return " | ".join(f"{key}: {value}" for key, value in station.identities.items())
            return str(station.identities["sg386" if task == "sg386" else "scope"])
        finally:
            station.shutdown()

    def mode_changed(self):
        if self.worker is not None:
            return
        w = self.window
        enabled = w.mode_fields.currentIndex() == 0
        pulsed = not enabled
        if self._pulsed_power is not None and pulsed != self._pulsed_mode:
            if pulsed:
                self._cw_power = w.power.value()
                w.power.setValue(self._pulsed_power)
            else:
                self._pulsed_power = w.power.value()
                w.power.setValue(self._cw_power)
        self._pulsed_mode = pulsed
        w.start_button.setEnabled(True)
        w.frequency.setEnabled(w.mode_fields.currentIndex() >= 2)
        w.stop_button.setEnabled(False)
        w.save_button.setEnabled(self.last_run is not None)
        w.clear_measurement()
        w.measurement_plot.setTitle(f"{w.MODES[w.mode_fields.currentIndex()]} — wybierz START")
        config = self.config(validate=False)
        x_axis, y_axis = measurement_labels(getattr(config, "mode", "CW_ODMR"),
                                            referenced=getattr(config, "reference", True))
        w.measurement_plot.setLabel("bottom", x_axis[0], units=x_axis[1])
        w.measurement_plot.setLabel("left", y_axis[0], units=y_axis[1])
        if isinstance(config, PulsedConfig):
            factor = 1 if config.mode == "PULSED_ODMR" else 1e-9
            start, end = config.start * factor, config.stop * factor
        else:
            start, end = config.start_hz, config.stop_hz
        if start < end:
            w.measurement_plot.setXRange(start, end, padding=.02)
        w.metrics.setText(f"{w.MODES[w.mode_fields.currentIndex()]} · Wybierz zakres pomiaru i naciśnij START.")
        w.feedback.setText("Gotowy do pomiaru na symulatorze." if self.simulated else "Gotowy do pomiaru na stanowisku.")
        w.start_button.setToolTip("Rozpocznij pomiar w wybranym środowisku.")
        w.status.setText(f"{'SYMULATOR' if self.simulated else 'SPRZĘT'} · GOTOWY DO KONFIGURACJI | "
                        f"laser D{self.station_config.laser_channel} ON="
                        f"{'HIGH' if self.station_config.laser_active_high else 'LOW'} | stan wyjść: nieodczytany")

    def _lock(self, locked):
        w = self.window
        for item in (w.mode_fields, w.power, w.frequency, w.environment, w.settings_button,
                     *w.mode_buttons, w.console.sg_button, w.console.scope_button,
                     w.console.discover_button, w.console.backend, w.console.sg_address, w.console.scope_address,
                     w.pulse_settings_button,w.console.scale_button, w.cw_scope_manual, w.scope_range_button,
                     *w.monitor_averages):
            item.setEnabled(not locked)
        if self.simulated:
            for item in (w.console.sg_address, w.console.scope_address, w.console.backend):
                item.setEnabled(False)
        w.start_button.setEnabled(not locked)
        w.settings_panel.setEnabled(not locked)
        w.settings_button.setEnabled(not locked and not w.magnetics.busy)
        w.workspace_tabs.setTabEnabled(2, not locked)
        w.magnetics.set_measurement_running(locked)
        w.scan_menu.setEnabled(not locked)
        w.analysis_menu.setEnabled(not locked)
        w.fit_last_action.setEnabled(not locked and self.last_run is not None and bool(self.last_run.points))
        for field in (w.cw_scope_scale, w.cw_scope_offset):
            field.setEnabled(not locked and w.cw_scope_manual.isChecked())
        w.live_scope_start.setEnabled(not locked)
        w.monitor_enabled.setEnabled(not locked)
        w.live_scope_channel.setEnabled(not locked)
        w.live_scope_vertical.setEnabled(not locked and not self.simulated)
        w.live_scope_ramp_panel.setEnabled(not locked and not self.simulated)
        w.frequency.setEnabled(not locked and w.mode_fields.currentIndex() >= 2)
        w.stop_button.setEnabled(locked)
        w.preview_button.setEnabled(not locked and w.mode_fields.currentIndex() >= 1)
        w.save_button.setEnabled(not locked and self.last_run is not None)

    def start_live_scope(self, *, ramp=False):
        w = self.window
        if self.worker is not None or self.live_scope is not None or w.console.busy or w.magnetics.busy:
            w.live_scope_status.setText("Zakończ bieżący pomiar lub test urządzenia.")
            return
        if ramp and self.simulated:
            return
        channel = 4 if ramp else w.live_scope_channel.currentData()
        config = replace(self.station_config, scope_channel=channel)
        if not self.simulated:
            address = w.console.scope_address.text().strip()
            if not address:
                w.live_scope_status.setText("Wpisz adres VISA oscyloskopu w konsoli.")
                return
            config = replace(config, scope_address=address, backend=w.console.backend.currentData())
        if ramp:
            sg_address = w.console.sg_address.text().strip()
            if not sg_address:
                w.live_scope_status.setText("Wpisz adres SG386 w konsoli.")
                return
            config = replace(config, sg_address=sg_address)
            if w.live_scope_ramp_rf.isChecked():
                try:
                    replace(config, scope_channel=self.station_config.scope_channel).validate(simulated=False)
                except ValueError as exc:
                    w.live_scope_status.setText(str(exc))
                    return
            w.live_scope_channel.setCurrentIndex(w.live_scope_channel.findData(4))
        self._lock(True)
        w.stop_button.setEnabled(False)
        w.live_scope_stop.setEnabled(True)
        w.live_scope_curve.setData([], [])
        w.live_scope_status.setText("Oczekiwanie na przebieg…")
        self.live_scope_error = False
        vertical = None
        if not self.simulated and w.live_scope_manual.isChecked():
            vertical = (w.live_scope_scale.value(), w.live_scope_offset.value())
        ramp_rate = w.live_scope_ramp_rate.value() if ramp else None
        ramp_power = w.power.value() if ramp and w.live_scope_ramp_rf.isChecked() else None
        self.live_scope = LiveScopeWorker(config, self.simulated, w.cw_samples.value(), self,
                                          vertical=vertical, ramp_rate=ramp_rate, ramp_power=ramp_power,
                                          average_count=w.cw_scope_averages.value() if channel == 2 else 1)
        self.live_scope.frame.connect(self._live_scope_frame)
        self.live_scope.failed.connect(self._live_scope_failed)
        self.live_scope.finished.connect(self._live_scope_finished)
        self.live_scope.start()

    @Slot(object)
    def _live_scope_frame(self, trace):
        if self.live_scope is None or self.live_scope.stop_requested.is_set():
            return
        w = self.window
        samples = trace.samples_v
        w.live_scope_curve.setData([trace.t0_s + i * trace.dt_s for i in range(len(samples))], samples)
        source = "SYMULACJA" if trace.metadata["simulated"] else "NA ŻYWO"
        if self.live_scope.ramp_rate is not None:
            power = self.live_scope.ramp_power
            rf_status = "RF OFF" if power is None else f"RF ON · {power:g} dBm"
            source = f"RAMPA SG386 · {self.live_scope.ramp_rate:g} Hz · {rf_status}"
        clipped = trace.metadata["clipped"]
        w.live_scope_curve.setPen(pg.mkPen("#bd3c4a" if clipped else "#2468d9", width=2))
        message = f"{source} · CH{trace.metadata['channel']} · min {min(samples):.4g} V · max {max(samples):.4g} V"
        if "vertical" in trace.metadata:
            scale, offset = trace.metadata["vertical"]
            message += f" · {scale:.4g} V/div · środek {offset:.4g} V"
        if clipped:
            message += " · OBCIĘCIE SYGNAŁU — zwiększ V/div lub skoryguj pozycję pionową."
        w.live_scope_status.setText(message)

    @Slot(str)
    def _live_scope_failed(self, message):
        self.live_scope_error = True
        self.window.live_scope_status.setText(f"Błąd podglądu oscyloskopu — {message}")

    def stop_live_scope(self):
        self.live_scope.stop_requested.set()
        self.window.live_scope_stop.setEnabled(False)
        self.window.live_scope_status.setText("Podgląd zatrzymany. Zamykanie połączenia…")

    @Slot()
    def _live_scope_finished(self):
        worker, self.live_scope = self.live_scope, None
        worker.deleteLater()
        self.window.live_scope_stop.setEnabled(False)
        if worker.stop_requested.is_set() and not self.live_scope_error:
            self.window.live_scope_status.setText("Podgląd zatrzymany.")
        self._lock(False)
        self.window.stop_button.setEnabled(False)
        if self.closing:
            QTimer.singleShot(0, self.window.close)

    def config(self, *, validate=True):
        w = self.window
        mode = w.mode_fields.currentIndex()
        vertical = {"scope_scale_v_div": w.cw_scope_scale.value() if w.cw_scope_manual.isChecked() else None,
                    "scope_offset_v": w.cw_scope_offset.value()}
        if mode:
            low, high = w.odmr_ranges[1]
            if mode == 1:
                config = replace(self.fixed_dark_templates[mode], start=low.value()*1e6, stop=high.value()*1e6,
                    points=w.pulsed_points.value(), average_count=w.pulsed_averages.value(),
                    pi_ns=round(w.pulsed_pi.value()), power_dbm=w.power.value(), **vertical)
                if self.odmr_near_readout and validate:
                    config = config.with_mw_near_readout()
            elif mode == 4:
                config = replace(self.fixed_dark_templates[mode], start=round(w.rabi_start.value()),
                    stop=round(w.rabi_stop.value()), points=w.rabi_points.value(),
                    average_count=w.rabi_averages.value(), frequency_hz=w.frequency.value()*1e6,
                    power_dbm=w.power.value(), **vertical)
            elif mode==3:
                config=replace(self.pulse_template,mode="T2",start=round(w.echo_start.value()*1000),
                    stop=round(w.echo_stop.value()*1000),points=w.echo_points.value(),
                    average_count=w.echo_averages.value(),pi_ns=round(w.echo_pi.value()),pi2_ns=round(w.echo_pi2.value()),
                    frequency_hz=w.frequency.value()*1e6,power_dbm=w.power.value(),
                    initialization_ns=round(w.initialization.value()*1000),readout_ns=round(w.readout.value()*1000),
                    guard_ns=round(w.delay.value()),trigger_ns=round(w.trigger.value()), **vertical)
            else:
                config = replace(self.pulse_template, mode="T1",
                    start=round(w.tau_start.value()*1000), stop=round(w.tau_stop.value()*1000),
                    points=w.points.value(), average_count=w.averages.value(),
                    pi_ns=round(w.pi_duration.value()),
                    frequency_hz=w.frequency.value()*1e6, power_dbm=w.power.value(),
                    initialization_ns=round(w.initialization.value()*1000),
                    readout_ns=round(w.readout.value()*1000),guard_ns=round(w.delay.value()),
                    trigger_ns=round(w.trigger.value()), **vertical)
        else:
            low, high = w.odmr_ranges[0]
            config = CWConfig(low.value() * 1e6, high.value() * 1e6, w.cw_points.value(),
                          w.power.value(), w.cw_averages.value(), w.cw_settling.value() / 1000,
                          w.cw_samples.value(), w.cw_reference.isChecked(),
                          scope_average_count=w.cw_scope_averages.value(), **vertical)
        if validate:
            config.validate()
        return config

    def start(self):
        w = self.window
        if self.worker is not None or self.live_scope is not None:
            return
        if w.console.busy or w.magnetics.busy:
            logger.warning("Najpierw zakończ test diagnostyczny lub odczyt zasilacza.")
            return
        try:
            config = self.config()
            if isinstance(config,PulsedConfig):
                self.station_config=replace(self.station_config,laser_active_high=w.active_high.isChecked())
                config = replace(config, timings_verified=not self.simulated)
            if not self.simulated:
                self.station_config = replace(self.station_config,
                    sg_address=w.console.sg_address.text().strip(),
                    scope_address=w.console.scope_address.text().strip(), backend=w.console.backend.currentData(),
                    wiring_verified=True)
            self.station_config.validate(self.simulated)
        except ValueError as exc:
            w.feedback.setText(str(exc))
            logger.warning("Nie uruchomiono pomiaru: %s", exc)
            return
        self.last_run, self.points = None, []
        plot = w.measurement_plot
        w.clear_measurement()
        label = "SYMULACJA" if self.simulated else "SPRZĘT"
        pulsed=isinstance(config,PulsedConfig)
        mode=getattr(config,"mode","CW_ODMR")
        plot.setTitle(f"{w.MODES[w.mode_fields.currentIndex()]} · {label}", color="#24395b")
        x_axis, y_axis = measurement_labels(mode, referenced=getattr(config, "reference", True))
        plot.setLabel("bottom", x_axis[0], units=x_axis[1])
        plot.getAxis("bottom").enableAutoSIPrefix(True)
        plot.setLabel("left", y_axis[0], units=y_axis[1])
        if pulsed:
            factor=1 if mode=="PULSED_ODMR" else 1e-9
            plot.setXRange(config.start*factor,config.stop*factor,padding=0.02)
        else:
            plot.setXRange(config.start_hz, config.stop_hz, padding=0.02)
        self.curve = plot.plot([], [], pen=pg.mkPen("#2468d9", width=2), symbol="o",
                               symbolSize=4, symbolBrush="#2468d9", symbolPen=None)
        w.tabs.setCurrentIndex(0)
        w.progress.setRange(0, config.points)
        w.progress.setValue(0)
        w.metrics.setText("Oczekiwanie na pierwszy odczyt…")
        self._lock(True)
        self._scope_frame(self.station_config.scope_channel, None, "Oczekiwanie na pierwszy odczyt")
        for channel in w.monitor_plots:
            w.monitor_curves[channel].setData([], [])
            w.set_monitor_title(channel, w.MONITOR_LABELS[channel], "Oczekiwanie na pierwszy punkt")
        self.worker = AcquisitionWorker(config, self.station_config, self.simulated, self.output_dir,
                                        self, monitor_channels=self.monitor_channels(), coil_snapshot=w.magnetics.snapshot(),
                                        coil_settings=self.coil_settings)
        self.worker.point.connect(self._point)
        self.worker.status.connect(self._status)
        self.worker.result.connect(self._result)
        self.worker.devices.connect(self._devices)
        self.worker.scope_frame.connect(self._scope_frame)
        self.worker.failed.connect(self._failed)
        self.worker.finished.connect(self._finished)
        self.worker.start()

    @Slot(int, object, str)
    def _scope_frame(self, channel, trace, status):
        w = self.window
        if channel == self.station_config.scope_channel:
            curve = w.photodiode_curve
            label = f"CH{channel} · Fotodioda"
            label_channel = None
        else:
            curve = w.monitor_curves[channel]
            label = w.MONITOR_LABELS[channel]
            label_channel = channel
        if trace is None:
            curve.setData([], [])
        else:
            samples = trace.samples_v
            curve.setData([trace.t0_s + i * trace.dt_s for i in range(len(samples))], samples)
            if trace.metadata.get("clipped"):
                status += " · obcięty przebieg"
        w.set_monitor_title(label_channel, label, status)

    def _status(self, text):
        self.window.status.setText(f"{'SYMULATOR' if self.simulated else 'SPRZĘT'} · {text}")

    @Slot(object)
    def _devices(self,identities):
        self.window.help_panel.identities(identities,self.simulated)

    def _point(self, point):
        self.points.append(point)
        w = self.window
        trace = point.signal_trace if isinstance(point, PulsedPoint) else point.rf_on[-1]
        self._scope_frame(self.station_config.scope_channel, trace, f"Punkt {point.index + 1}")
        series = measurement_series(self.worker.config, self.points)
        w.set_measurement_data(self.curve, series.x, series.y)
        if isinstance(point,PulsedPoint):
            w.progress.setValue(len(self.points))
            ref_label, signal_label = {"T2": ("180°", "0°"), "RABI": ("bez MW (referencja)", "z MW")}.get(
                self.worker.config.mode, ("bez π", "z π")
            )
            contrast = point.contrast
            measured = (f"Kontrast {100*contrast:.3f}%" if contrast is not None else "Brak poprawnej referencji") \
                if self.worker.config.mode in FIXED_DARK_MODES else f"Δ: {point.difference:.5f}"
            w.metrics.setText(f"{ref_label}: {point.reference_ratio:.5f} | {signal_label}: {point.signal_ratio:.5f} | {measured}")
            w.waveform_plot.clear()
            for name,t,color in ((ref_label,point.reference_trace,"#22a078"),(signal_label,point.signal_trace,"#2468d9")):
                w.waveform_plot.plot([t.t0_s+i*t.dt_s for i in range(len(t.samples_v))],t.samples_v,
                    name=name,pen=pg.mkPen(color,width=1))
            cfg=self.worker.config
            colors = {'baseline': (150,150,150,40), 'signal': (30,90,220,45), 'reference': (30,190,90,45)}
            for name,(a,b) in cfg.integration_windows_ns().items():
                color = colors[name]
                w.waveform_plot.addItem(pg.LinearRegionItem([a*1e-9,b*1e-9],movable=False,brush=color))
            w.feedback.setText(f"{len(self.points)}/{w.progress.maximum()} · tło / sygnał / referencja zaznaczone na przebiegu.")
            return
        w.progress.setValue(len(self.points))
        w.metrics.setText(f"{point.frequency_hz/1e6:.3f} MHz  |  RF ON {point.signal_v*1000:.3f} mV  |  "
                         + (f"RF OFF {point.reference_v*1000:.3f} mV  |  kontrast {point.contrast*100:.3f}%"
                            if point.reference_v is not None else "bez referencji"))
        w.waveform_plot.clear()
        for name, traces, color in (("RF ON", point.rf_on, "#2468d9"), ("RF OFF", point.rf_off, "#22a078")):
            if traces:
                t = traces[-1]
                w.waveform_plot.plot([t.t0_s + i*t.dt_s for i in range(len(t.samples_v))], t.samples_v,
                                     name=name, pen=pg.mkPen(color, width=1))
        w.feedback.setText(f"{len(self.points)}/{w.progress.maximum()} punktów. Surowe odczyty zapisywane w tle.")

    def _result(self, result):
        self.last_run = result
        self.window.magnetics.accept_run(result)
        self.window.interpretation.accept_run(result)
        self.window.help_panel.run_result(result)
        if result.storage_errors:
            self.window.feedback.setText("AUTOZAPIS NIEPEŁNY: " + "; ".join(result.storage_errors)
                                         + ". Dane w pamięci — użyj SAVE.")
        elif result.error:
            self.window.feedback.setText(f"BŁĄD: {result.error}. Zachowano {len(result.points)} punktów.")
        else:
            self.window.feedback.setText(f"{result.state}: {len(result.points)} punktów. "
                                         + ("Dane syntetyczne." if result.simulated else "Odczyty ze sprzętu."))

    def _failed(self, message):
        self.window.feedback.setText(f"BŁĄD: {message}")
        logger.error(message)

    def _finished(self):
        worker, self.worker = self.worker, None
        worker.deleteLater()
        self._lock(False)
        if self.closing:
            QTimer.singleShot(0, self.window.close)

    def stop(self):
        if self.worker is not None:
            self.worker.stop_requested.set()
            self.window.stop_button.setEnabled(False)
            self._status("STOP: oczekiwanie na zakończenie bieżącej operacji i wyłączenie wyjść…")

    def pulse_settings(self):
        if self.worker is not None:
            return
        try:
            config=self.config(validate=False)
        except ValueError as exc:
            self.window.feedback.setText(str(exc))
            return
        dialog=PulseSettingsDialog(config,self.window,near_readout=self.odmr_near_readout)
        if dialog.exec():
            w=self.window
            mode = w.mode_fields.currentIndex()
            if mode in self.fixed_dark_templates:
                self.fixed_dark_templates[mode] = dialog.config
                if mode == 1:
                    self.odmr_near_readout = dialog.near_readout.isChecked()
            else:
                w.initialization.setValue(dialog.config.initialization_ns/1000)
                w.readout.setValue(dialog.config.readout_ns/1000)
                w.trigger.setValue(dialog.config.trigger_ns)
                w.delay.setValue(dialog.config.guard_ns)
                self.pulse_template=dialog.config
            self.preview_pulsed()

    def preview_pulsed(self):
        w=self.window
        w.invalidate_preview()
        try:
            cfg=self.config()
            x=cfg.stop if cfg.mode=="T1" and w.preview_tau.currentIndex() else cfg.start
            sequences=tuple(compile_pulsed(cfg,x,pi,w.active_high.isChecked()) for pi in (True,False))
        except ValueError as exc:
            w.feedback.setText(f"Błąd parametrów: {exc}")
            return
        w.last_sequences=sequences
        w.sequence_autoscale_button.setEnabled(True)
        w.sequence_mw_button.setEnabled(True)
        w.sequence_readout_button.setEnabled(True)
        tracks=(("Laser TTL","laser","#27935a"),("MW","mw_gate","#297bc1"),
                ("Trigger","scope_trigger","#be7630"),("I (A0)","iq_i","#482369"))
        ticks=[]
        for index,(name,key,color) in enumerate(tracks):
            offset=(len(tracks)-index-1)*2
            scale = 2 if key == 'iq_i' else 1
            xs=[];ys=[];cursor=0
            for duration,level in sequences[0].channels[key]:
                xs.extend((cursor/1000,(cursor+duration)/1000));ys.extend((offset+scale*level,offset+scale*level))
                cursor+=duration
            w.sequence_plot.plot(xs,ys,pen=pg.mkPen(color,width=3 if key == 'iq_i' else 2))
            if key == 'iq_i':
                ticks.extend(((0, 'I (A0)  0 V'), (1, '+0,5 V')))
            else:
                ticks.append((offset+.5,name))
        if cfg.mode=="T2":
            xs=[];ys=[];cursor=0
            for duration,level in sequences[1].channels['iq_i']:
                xs.extend((cursor/1000,(cursor+duration)/1000));ys.extend((2*level,2*level));cursor+=duration
            w.sequence_plot.plot(xs,ys,pen=pg.mkPen("#e47830",width=2,style=Qt.PenStyle.DashLine))
            ticks.append((-1, '−0,5 V'))
        w.sequence_plot.getAxis("left").setTicks([ticks])
        w.autoscale_sequence()
        w.sequence_plot.setYRange(-1.65 if cfg.mode == 'T2' else -.65, 7.65, padding=0)
        w.tabs.setCurrentIndex(1)
        meaning="Echo Hahna; oś 2τ. Pomarańczowy I: referencja 180°. " if cfg.mode=="T2" else "Referencja bez π. τ: koniec π → laser ON. "
        if cfg.mode == "RABI":
            meaning = "Stała częstotliwość, skan szerokości MW. Każdy punkt: referencja bez MW i odczyt z MW. "
        elif cfg.mode == "PULSED_ODMR":
            meaning = f"Stałe π = {cfg.pi_ns:g} ns, skan częstotliwości MW. "
        seq = sequences[0]
        if cfg.mode == "PULSED_ODMR":
            meaning += f"Koniec π → odczyt {seq.metadata['tau_ns']/1000:g} µs. "
        if seq.repeat_period_ns is not None:
            meaning += f"Ciemna przerwa {cfg.dark_ns/1000:g} µs; MW po {cfg.mw_delay_ns/1000:g} µs. "
        period = (seq.repeat_period_ns or seq.duration_ns)/1000
        w.feedback.setText(f"Cykl {period:g} µs; laser ON={int(w.active_high.isChecked())}. " + meaning)

    def request_close(self):
        if self.live_scope is not None:
            self.closing = True
            self.stop_live_scope()
            return False
        if self.worker is not None:
            self.closing = True
            self.stop()
            return False
        return True

    def fit_last_run(self):
        if self.last_run is not None and self.worker is None and self.live_scope is None:
            run = self.last_run
            self.show_fit(run.config, run.points, "SYMULACJA" if run.simulated else "SPRZĘT")

    def fit_file(self):
        if self.worker is not None or self.live_scope is not None:
            return
        path, _ = QFileDialog.getOpenFileName(self.window, "Wczytaj zapisany pomiar", str(self.output_dir), "Pomiary JSON (*.json)")
        if path:
            try:
                document = json.loads(Path(path).read_text(encoding="utf-8-sig"))
                self.show_fit(document["config"], document["points"], Path(path).stem)
            except (OSError, KeyError, TypeError, ValueError) as exc:
                QMessageBox.warning(self.window, "Błąd odczytu pomiaru", str(exc))

    def show_fit(self, config, points, source):
        series = measurement_series(config, points)
        FitDialog(series, f"{series.mode} · {source}", self.window).exec()

    def save(self):
        if self.last_run is None or self.worker is not None:
            return
        prefix = "SIM" if self.last_run.simulated else "HW"
        mode=self.last_run.config.get('mode','CW_ODMR')
        path, _ = QFileDialog.getSaveFileName(self.window, "Zapis pomiaru — pełne surowe dane",
            f"{prefix}_{mode}.json", "Pełne dane JSON (*.json);;Podsumowanie CSV (*.csv)")
        if path:
            try:
                (save_csv if path.lower().endswith(".csv") else save_run)(self.last_run, path)
                logger.info("Zapisano: %s", path)
            except OSError as exc:
                self._failed(str(exc))
