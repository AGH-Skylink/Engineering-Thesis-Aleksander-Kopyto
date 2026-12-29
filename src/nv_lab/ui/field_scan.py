"""Dialog for the guarded, command-line field-dependent measurement campaign."""

from dataclasses import asdict, replace
from datetime import datetime
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

from PySide6.QtCore import QProcess, QProcessEnvironment, QTimer
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDoubleSpinBox, QFormLayout,
                               QHBoxLayout, QLabel, QPushButton, QPlainTextEdit, QSpinBox, QVBoxLayout)

from nv_lab.core.odmr import SCOPE_AVERAGES
from nv_lab.core.coil import logarithmic_field_currents
from nv_lab.hardware.hmp4040 import MAX_COIL_RESISTANCE_OHM


class FieldScanDialog(QDialog):
    def __init__(self, station, coils, simulated, output_dir, parent=None):
        super().__init__(parent)
        self.station, self.coils, self.simulated = station, coils, simulated
        self.output_dir = Path(output_dir)
        self.manifest = None
        self.temp = None
        self.closing = False
        self.log_offset = 0
        self.setWindowTitle("Skan pola magnetycznego · HMP4040")
        self.resize(880, 785)
        layout = QVBoxLayout(self)
        self.profile_path = Path.cwd()/"kalibracja_cewki.json"
        if not self.profile_path.exists():
            self.profile_path = Path.cwd()/"dist/kalibracja_cewki.json"
        self.profile = json.loads(self.profile_path.read_text(encoding="utf-8-sig"))
        limit = min(coils.safe_current_limit_a, self.profile["max_current_a"])
        self.current_limit = limit
        calibrated=(self.profile.get("calibration") or {}).get("joint_spin1",{}).get("magnitude_mt_per_a")
        self.field_factor=calibrated or self.profile["field_factor_geometry_mt_per_a"]
        resistance=self.profile.get("guard_resistance_ohm",self.profile["resistance_ohm"])
        header = QLabel(f"{'SYMULACJA' if simulated else 'SPRZĘT'} · CH{self.profile['channel']} · "
                        f"R odn. {resistance:.3f} Ω · odcięcie {MAX_COIL_RESISTANCE_OHM:.3f} Ω · "
                        f"{'ODMR' if calibrated else 'geometria'} {self.field_factor:.4f} mT/A")
        header.setStyleSheet("font-weight:600; color:#24395b; padding:6px;")
        layout.addWidget(header)
        form = self.form = QFormLayout()
        self.polarity = QComboBox()
        self.polarity.addItem("Zgodnie z kalibracją (+B)", 1)
        self.polarity.addItem("Potwierdzam fizyczne odwrócenie przewodów (−B)", -1)
        self.polarity.setToolTip("Opis podłączenia. HMP4040 nie przełącza biegunowości.")
        form.addRow("Podłączenie cewki CH4", self.polarity)
        self.field_spacing=QComboBox()
        self.field_spacing.addItem("Logarytmicznie w polu magnetycznym","log")
        self.field_spacing.addItem("Liniowo w prądzie zasilacza","linear")
        self.field_spacing.addItem("6 pól · 0,100–0,300 A", "paired")
        form.addRow("Rozmieszczenie pól",self.field_spacing)
        self.field_start=self._field(min(.1,limit/2)*self.field_factor,limit*self.field_factor)
        self.field_stop=self._field(limit*self.field_factor,limit*self.field_factor)
        self.field_count=QSpinBox();self.field_count.setRange(2,32);self.field_count.setValue(8)
        form.addRow("Początkowe |B|",self.field_start)
        form.addRow("Końcowe |B|",self.field_stop)
        form.addRow("Liczba pól poza zerem",self.field_count)
        self.field_preview=QLabel();self.field_preview.setWordWrap(True)
        form.addRow(self.field_preview)
        self.start_a, self.stop_a, self.step_a = self._current(0.,limit), self._current(limit,limit), self._current(.5,limit,.01)
        self.pulse_step = self._current(1.,limit,.01)
        form.addRow("Prąd początkowy", self.start_a)
        form.addRow("Prąd końcowy", self.stop_a)
        form.addRow("Krok prądu CW ODMR", self.step_a)
        form.addRow("Krok prądu pomiarów impulsowych", self.pulse_step)
        self.modes = {}
        row = QHBoxLayout()
        for mode, name in (("CW","CW ODMR"),("RABI","Rabi"),("PULSED_ODMR","Pulsed ODMR"),("T1","T1"),("T2","T2 echo")):
            checkbox = QCheckBox(name)
            checkbox.setChecked(True)
            checkbox.setEnabled(mode != "CW")
            self.modes[mode] = checkbox
            row.addWidget(checkbox)
        form.addRow("Tryby", row)
        self.cw_averages = self._averages(256)
        self.pulse_averages = self._averages(512)
        self.t1_averages = self._averages(512)
        self.t2_averages = self._averages(1024)
        form.addRow("AVER CW", self.cw_averages)
        form.addRow("AVER Rabi / Pulsed", self.pulse_averages)
        form.addRow("AVER T1", self.t1_averages)
        form.addRow("AVER T2 echo", self.t2_averages)
        self.frequency_step=QDoubleSpinBox()
        self.frequency_step.setRange(.05,5.)
        self.frequency_step.setDecimals(2)
        self.frequency_step.setSingleStep(.05)
        self.frequency_step.setSuffix(" MHz")
        self.frequency_step.setValue(.15)
        form.addRow("Krok częstotliwości CW",self.frequency_step)
        self.focus = QCheckBox("4× gęściej wokół przejść NV · CW i Pulsed ODMR")
        self.focus.setEnabled(bool(calibrated))
        form.addRow("Siatka częstotliwości", self.focus)
        self.point_fields={}
        row=QHBoxLayout()
        for mode,label,value in (("RABI","Rabi",561),("PULSED_ODMR","Pulsed",709),("T1","T1",241),("T2","T2",401)):
            box=QSpinBox();box.setRange(12,1001);box.setValue(value)
            self.point_fields[mode]=box
            row.addWidget(QLabel(label));row.addWidget(box)
        form.addRow("Liczba punktów",row)
        self.relaxation_spacing=QComboBox()
        self.relaxation_spacing.addItem("Liniowa","linear")
        self.relaxation_spacing.addItem("Logarytmiczna (gęściej przy krótkich czasach)","log")
        self.relaxation_spacing.setCurrentIndex(1)
        form.addRow("Oś czasu T1 / T2",self.relaxation_spacing)
        self.duration_hours=QSpinBox();self.duration_hours.setRange(1,120);self.duration_hours.setValue(60);self.duration_hours.setSuffix(" h")
        form.addRow("Maksymalny czas kampanii",self.duration_hours)
        layout.addLayout(form)
        self.status = QLabel(f"Moc RF −10 dBm · limit zadany {limit:g} A. Prąd i wyłączenie cewki są weryfikowane podczas kampanii.")
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMaximumBlockCount(400)
        layout.addWidget(self.log, 1)
        buttons = QHBoxLayout()
        self.start_button = QPushButton("START kampanii")
        self.start_button.setObjectName("start")
        self.stop_button = QPushButton("STOP / wyłącz cewkę")
        self.stop_button.setObjectName("stop")
        self.stop_button.setEnabled(False)
        self.close_button = QPushButton("Zamknij")
        for button in (self.start_button,self.stop_button,self.close_button):
            buttons.addWidget(button)
        layout.addLayout(buttons)
        self.process = QProcess(self)
        self.process.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        self.process.readyReadStandardOutput.connect(self._stdout)
        self.process.finished.connect(self._finished)
        self.process.errorOccurred.connect(self._process_error)
        self.poll = QTimer(self)
        self.poll.setInterval(500)
        self.poll.timeout.connect(self._read_log)
        self.start_button.clicked.connect(self.start)
        self.stop_button.clicked.connect(self.stop)
        self.close_button.clicked.connect(self.close)
        self.field_spacing.currentIndexChanged.connect(self._spacing_changed)
        self.polarity.currentIndexChanged.connect(self._preview_fields)
        self.focus.toggled.connect(self._focus_changed)
        self.frequency_step.valueChanged.connect(self._focus_changed)
        for control in (self.field_start,self.field_stop,self.field_count):
            control.valueChanged.connect(self._preview_fields)
        self._spacing_changed()

    @staticmethod
    def _field(value,maximum):
        box=QDoubleSpinBox()
        box.setDecimals(5)
        box.setRange(.00001,maximum)
        box.setSingleStep(.01)
        box.setSuffix(" mT")
        box.setValue(value)
        return box

    def _spacing_changed(self):
        logarithmic=self.field_spacing.currentData()=="log"
        paired = self.field_spacing.currentData() == "paired"
        for control in (self.field_start,self.field_stop,self.field_count):
            self.form.setRowVisible(control,logarithmic)
        self.form.setRowVisible(self.field_preview, logarithmic or paired)
        for control in (self.start_a,self.stop_a,self.step_a,self.pulse_step):
            self.form.setRowVisible(control,not logarithmic and not paired)
        if paired:
            self.frequency_step.setValue(.2)
            self.focus.setChecked(self.focus.isEnabled())
        self._preview_fields()

    def _preview_fields(self):
        if self.field_spacing.currentData()=="linear":
            return
        try:
            _,values=self._currents()
            self.field_preview.setText("CW przy 0 A jako odniesienie · "+" · ".join(f"{self.polarity.currentData()*value*self.field_factor:.3f} mT" for value in values))
        except ValueError as exc:
            self.field_preview.setText(str(exc))

    def _focus_changed(self):
        focused = self.focus.isChecked()
        self.point_fields["PULSED_ODMR"].setEnabled(not focused)
        self.form.labelForField(self.frequency_step).setText("Krok tła" if focused else "Krok częstotliwości CW")
        self.focus.setText(f"CW i Pulsed · krok przy rezonansach {self.frequency_step.value()/4:g} MHz (4×)"
                           if focused else "4× gęściej wokół przejść NV · CW i Pulsed ODMR")

    @staticmethod
    def _current(value, maximum, minimum=0.):
        box = QDoubleSpinBox()
        box.setRange(minimum,maximum)
        box.setDecimals(3)
        box.setSingleStep(.1)
        box.setSuffix(" A")
        box.setValue(value)
        return box

    @staticmethod
    def _averages(default):
        box = QComboBox()
        for count in SCOPE_AVERAGES:
            box.addItem(f"{count}×", count)
        box.setCurrentIndex(box.findData(default))
        return box

    def _currents(self):
        if self.field_spacing.currentData() == "paired":
            currents = [.100, .127, .162, .207, .264, .300]
            if max(currents) > self.current_limit:
                raise ValueError("Sześć pól przekracza limit profilu cewki.")
            return [0., *currents], currents
        if self.field_spacing.currentData()=="log":
            currents=logarithmic_field_currents(self.field_start.value(),self.field_stop.value(),
                                                self.field_count.value(),self.field_factor,self.current_limit)
            return [0.,*currents],currents
        lo, hi, step = self.start_a.value(), self.stop_a.value(), self.step_a.value()
        if lo > hi:
            raise ValueError("Prąd początkowy nie może przekraczać końcowego.")
        count = int((hi-lo)/step+1e-8)
        currents = [round(lo+i*step,3) for i in range(count+1)]
        if currents[-1] < hi-1e-6:
            currents.append(hi)
        pulse = [currents[0]]
        for value in currents[1:]:
            if value-pulse[-1]+1e-8 >= self.pulse_step.value() or value == currents[-1]:
                pulse.append(value)
        return currents, pulse

    def start(self):
        try:
            currents, pulse = self._currents()
            if self.focus.isChecked():
                from nv_lab.core.resonance_grid import resonance_grid
                for value in currents:
                    grid = resonance_grid(self.profile, value, self.frequency_step.value())
                    cap = 1001 if value in pulse and self.modes["PULSED_ODMR"].isChecked() else 5000
                    if len(grid) > cap:
                        raise ValueError(f"Siatka ma {len(grid)} punktów (limit {cap}). Zwiększ krok tła.")
            if not self.simulated and (self.profile["channel"] not in self.coils.active_channels
                    or self.profile["address"] != self.coils.address):
                raise ValueError("Profil cewki różni się od ustawień podłączonego HMP4040.")
            self.temp = TemporaryDirectory(prefix="NVLab-field-")
            temp = Path(self.temp.name)
            config = temp/"station.json"
            config.write_text(json.dumps({"station":asdict(replace(self.station,wiring_verified=True))},indent=2),encoding="utf-8")
            self.stop_file = temp/"stop"
            self.report_file = temp/"process.log"
            folder = self.output_dir.parent if self.output_dir.name.lower()=="runs" else self.output_dir
            root = folder/f"field-campaign-{datetime.now():%Y%m%d-%H%M%S}"
            self.manifest = root/"campaign.json"
            modes = [name for name,box in self.modes.items() if box.isChecked()]
            args = ["--station-config",str(config),"--coil-profile",str(self.profile_path.resolve()),"--output-dir",str(root.resolve()),
                    "--currents",*(str(value) for value in currents),"--pulse-currents",*(str(value) for value in pulse),
                    "--modes",*modes,"--cw-averages",str(self.cw_averages.currentData()),
                    "--pulse-averages",str(self.pulse_averages.currentData()),"--t1-averages",str(self.t1_averages.currentData()),
                    "--t2-averages",str(self.t2_averages.currentData()),"--cw-step-mhz",str(self.frequency_step.value()),
                    "--rabi-points",str(self.point_fields["RABI"].value()),"--odmr-points",str(self.point_fields["PULSED_ODMR"].value()),
                    "--t1-points",str(self.point_fields["T1"].value()),"--t2-points",str(self.point_fields["T2"].value()),
                    "--relaxation-spacing",self.relaxation_spacing.currentData(),
                    "--minutes",str(60*self.duration_hours.value()),
                    "--stop-file",str(self.stop_file)]
            if self.focus.isChecked():
                args.append("--focus-resonances")
            if self.polarity.currentData() == -1:
                args.append("--reversed-coil")
            if not self.simulated:
                args.append("--hardware")
            if getattr(sys,"frozen",False):
                args = ["--field-campaign","--report",str(self.report_file),*args]
            else:
                args = ["-u","-m","nv_lab.field_campaign",*args]
            environment = QProcessEnvironment.systemEnvironment()
            environment.insert("PYTHONIOENCODING","utf-8")
            environment.insert("PYTHONUNBUFFERED","1")
            self.process.setProcessEnvironment(environment)
            self.log.clear()
            self.log_offset = 0
            self.start_button.setEnabled(False)
            self.stop_button.setEnabled(True)
            self.status.setText(f"Kampania w toku · {len(currents)} nastaw prądu · {len(pulse)} nastaw impulsowych")
            self.process.start(sys.executable,args)
            self.poll.start()
        except (ValueError,OSError) as exc:
            self.status.setText(str(exc))

    def _stdout(self):
        data = bytes(self.process.readAllStandardOutput()).decode("utf-8",errors="replace")
        if data:
            self.log.appendPlainText(data.rstrip())

    def _read_log(self):
        if self.temp is not None and self.report_file.exists():
            with self.report_file.open("rb") as stream:
                stream.seek(self.log_offset)
                data = stream.read()
                self.log_offset = stream.tell()
            if data:
                self.log.appendPlainText(data.decode("utf-8",errors="replace").rstrip())

    def stop(self):
        if self.temp is not None:
            self.stop_file.touch()
        self.stop_button.setEnabled(False)
        self.status.setText("Zatrzymywanie pomiaru i potwierdzanie OFF cewki…")

    def _finished(self, code, _status):
        self.poll.stop()
        self._stdout()
        self._read_log()
        if self.manifest is not None and self.manifest.exists():
            try:
                data = json.loads(self.manifest.read_text(encoding="utf-8"))
                count = sum(row["state"]=="COMPLETED" for row in data["scans"])
                off = data.get("coil_final",{}).get("enabled") is False
                self.status.setText(f"{data['state']} · {count} ukończonych skanów · {'cewka OFF' if off else 'sprawdź stan cewki'}")
            except (OSError,ValueError,KeyError):
                self.status.setText(f"Kampania zakończona z kodem {code}. Sprawdź manifest.")
        else:
            self.status.setText(f"Kampania zakończona z kodem {code}.")
        self.stop_button.setEnabled(False)
        self.start_button.setEnabled(True)
        if self.temp is not None:
            self.temp.cleanup()
            self.temp = None
        if self.closing:
            self.accept()

    def _process_error(self, _error):
        if self.process.state() == QProcess.ProcessState.NotRunning:
            self._finished(1,None)

    def closeEvent(self, event):
        if self.process.state() != QProcess.ProcessState.NotRunning:
            self.closing = True
            self.stop()
            event.ignore()
            return
        super().closeEvent(event)
