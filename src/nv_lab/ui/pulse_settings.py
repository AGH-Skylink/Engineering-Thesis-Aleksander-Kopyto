"""Editable, explicitly uncalibrated pulse and integration timing."""
from dataclasses import replace
from PySide6.QtWidgets import (QCheckBox,QDialog,QDialogButtonBox,QDoubleSpinBox,
                              QFormLayout,QLabel,QMessageBox,QScrollArea,QVBoxLayout,QAbstractSpinBox,QWidget)
from nv_lab.core.pulsed import FIXED_DARK_MODES


class PulseSettingsDialog(QDialog):
    def __init__(self,config,parent=None):
        super().__init__(parent)
        self.config=config
        self.setWindowTitle("Czasy i okna — wartości robocze, nie kalibracja")
        self.resize(620,650)
        layout=QVBoxLayout(self)
        fixed_dark = config.mode in FIXED_DARK_MODES
        note=QLabel("MW liczony od wyłączenia lasera. Odczyt inicjalizuje następny cykl. "
                    "Okna sygnału odnoszą się do ponownego włączenia lasera." if fixed_dark else
                    "Okna wymagają kontroli na przebiegu. W T1 τ liczymy od końca π do włączenia lasera odczytu.")
        note.setWordWrap(True);layout.addWidget(note)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        fields = QWidget()
        form = QFormLayout(fields)
        scroll.setWidget(fields)
        layout.addWidget(scroll, 1)
        self.fields={}
        laser_fields = (("initialization_ns", "Laser ON (inicjalizacja i odczyt)"),
                        ("dark_ns", "Ciemna przerwa (laser OFF)"),
                        ("mw_delay_ns", "Początek MW od laser OFF")) if fixed_dark else (
                        ("initialization_ns", "Inicjalizacja lasera"), ("readout_ns", "Laser odczytu"))
        for name,label in (*laser_fields, ("guard_ns","Guard I/Q przed/po π"),
            ("trigger_lead_ns","Trigger przed laserem ON"),
            ("trigger_ns","Szerokość triggera"),("capture_ns","Zakres czasu oscyloskopu"),
            ("baseline_start_ns","Tło: początek od triggera"),("baseline_stop_ns","Tło: koniec od triggera"),
            ("signal_start_ns","Sygnał: początek od laser ON"),("signal_stop_ns","Sygnał: koniec od laser ON"),
            ("reference_start_ns","Referencja: początek od laser ON"),("reference_stop_ns","Referencja: koniec od laser ON")):
            box=QDoubleSpinBox();box.setDecimals(3);box.setRange(0,1000000)
            box.setSuffix(" µs");box.setValue(getattr(config,name)/1000)
            box.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)
            self.fields[name]=box;form.addRow(label,box)
        self.verified=QCheckBox("Czasy i okna sprawdzone")
        self.verified.setToolTip("Potwierdzenie operatora dla bieżącego trybu i mocy. Testy symulatora nie zastępują kalibracji.")
        self.verified.setChecked(config.timings_verified)
        for box in self.fields.values():
            box.valueChanged.connect(lambda *_:self.verified.setChecked(False))
        layout.addWidget(self.verified)
        buttons=QDialogButtonBox(QDialogButtonBox.StandardButton.Save|QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept);buttons.rejected.connect(self.reject);layout.addWidget(buttons)

    def accept(self):
        candidate=replace(self.config,**{key:round(box.value()*1000) for key,box in self.fields.items()},
                          timings_verified=self.verified.isChecked())
        try:candidate.validate()
        except ValueError as exc:
            QMessageBox.warning(self,"Niepoprawne okna",str(exc));return
        self.config=candidate
        super().accept()
