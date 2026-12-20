"""Editable, explicitly uncalibrated pulse and integration timing."""
from dataclasses import replace
from PySide6.QtCore import QSignalBlocker
from PySide6.QtWidgets import (QCheckBox,QComboBox,QDialog,QDialogButtonBox,QDoubleSpinBox,
                              QFormLayout,QLabel,QMessageBox,QScrollArea,QVBoxLayout,QAbstractSpinBox,QWidget)
from nv_lab.core.pulsed import FIXED_DARK_MODES


class PulseSettingsDialog(QDialog):
    def __init__(self,config,parent=None,*,near_readout=False):
        super().__init__(parent)
        self.config=config
        self.setWindowTitle("Czasy i okna — wartości robocze, nie kalibracja")
        self.resize(620,650)
        layout=QVBoxLayout(self)
        fixed_dark = config.mode in FIXED_DARK_MODES
        note=QLabel("Czasy lasera, impulsu MW i okien fotodiody. Okno tła przypada w ciemności. "
                    "Sygnał jest liczony od ponownego włączenia lasera." if fixed_dark else
                    "Okna wymagają kontroli na przebiegu. W T1 τ liczymy od końca π do włączenia lasera odczytu.")
        note.setWordWrap(True);layout.addWidget(note)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        fields = QWidget()
        form = QFormLayout(fields)
        scroll.setWidget(fields)
        layout.addWidget(scroll, 1)
        self.fields={}
        self.near_readout = None
        self.timing_summary = QLabel()
        self.timing_summary.setWordWrap(True)
        layout.addWidget(self.timing_summary)
        self.reference_origin = QComboBox()
        if fixed_dark:
            self.reference_origin.addItem("Koniec pompowania · względem laser OFF", "laser_off")
        self.reference_origin.addItem("Późny odczyt · względem laser ON", "readout")
        self.reference_origin.setCurrentIndex(self.reference_origin.findData(config.reference_origin))
        if fixed_dark:
            form.addRow("Punkt odniesienia referencji", self.reference_origin)
        laser_fields = (("initialization_ns", "Laser ON (inicjalizacja i odczyt)"),
                        ("dark_ns", "Ciemna przerwa (laser OFF)")) if fixed_dark else (
                        ("initialization_ns", "Inicjalizacja lasera"), ("readout_ns", "Laser odczytu"))
        for name,label in (*laser_fields, ("mw_delay_ns", "Początek MW od laser OFF"),
            ("guard_ns","Guard I/Q przed/po π"),
            ("trigger_lead_ns","Trigger przed laserem ON"),
            ("trigger_ns","Szerokość triggera"),("capture_ns","Zakres czasu oscyloskopu"),
            ("baseline_start_ns","Tło: początek od triggera"),("baseline_stop_ns","Tło: koniec od triggera"),
            ("signal_start_ns","Sygnał: początek od laser ON"),("signal_stop_ns","Sygnał: koniec od laser ON"),
            ("reference_start_ns","Referencja: początek"),("reference_stop_ns","Referencja: koniec")):
            box=QDoubleSpinBox();box.setDecimals(3)
            box.setRange(-1e6 if name.startswith('reference_') and fixed_dark else 0, 1e6)
            box.setSuffix(" µs");box.setValue(getattr(config,name)/1000)
            box.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)
            self.fields[name]=box;form.addRow(label,box)
            if name == "mw_delay_ns" and config.mode == "PULSED_ODMR":
                self.near_readout = QCheckBox("Automatycznie umieść π przed oknem tła")
                self.near_readout.setChecked(near_readout)
                self.near_readout.setToolTip("Zachowuje czas ochronny I/Q, okno tła i wyprzedzenie triggera.")
                form.addRow(self.near_readout)
        self.reference_origin.currentIndexChanged.connect(self.reference_changed)
        for field in self.fields.values():
            field.valueChanged.connect(self.update_timing_summary)
        if self.near_readout is not None:
            self.near_readout.toggled.connect(self.update_timing_summary)
        self.update_timing_summary()
        buttons=QDialogButtonBox(QDialogButtonBox.StandardButton.Save|QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Save).setText("Zapisz")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("Anuluj")
        buttons.accepted.connect(self.accept);buttons.rejected.connect(self.reject);layout.addWidget(buttons)

    def reference_changed(self):
        start, end = (-1.4, -.6) if self.reference_origin.currentData() == "laser_off" else (5, 10)
        self.fields['reference_start_ns'].setValue(start)
        self.fields['reference_stop_ns'].setValue(end)

    def candidate(self):
        cfg = replace(self.config, reference_origin=self.reference_origin.currentData(),
                      **{key:round(box.value()*1000) for key,box in self.fields.items()})
        if self.near_readout is not None and self.near_readout.isChecked():
            return cfg.with_mw_near_readout()
        return cfg

    def update_timing_summary(self, *_):
        automatic = self.near_readout is not None and self.near_readout.isChecked()
        self.fields['mw_delay_ns'].setEnabled(not automatic)
        try:
            cfg = self.candidate()
        except ValueError as exc:
            self.timing_summary.setText(str(exc))
            return
        if automatic:
            with QSignalBlocker(self.fields['mw_delay_ns']):
                self.fields['mw_delay_ns'].setValue(cfg.mw_delay_ns / 1000)
        if cfg.mode in FIXED_DARK_MODES:
            pulse = cfg.stop if cfg.mode == "RABI" else cfg.pi_ns
            to_readout = cfg.dark_ns - cfg.mw_delay_ns - pulse
            suffix = " (najdłuższy impuls)" if cfg.mode == "RABI" else ""
            self.timing_summary.setText(f"Laser ON {cfg.initialization_ns/1000:g} µs · laser OFF {cfg.dark_ns/1000:g} µs\n"
                                        f"Koniec MW → odczyt {to_readout/1000:g} µs{suffix}")
        else:
            self.timing_summary.setText(f"Inicjalizacja {cfg.initialization_ns/1000:g} µs · odczyt {cfg.readout_ns/1000:g} µs")

    def accept(self):
        try:
            candidate = self.candidate()
            candidate.validate()
        except ValueError as exc:
            QMessageBox.warning(self,"Niepoprawne okna",str(exc));return
        self.config=candidate
        super().accept()
