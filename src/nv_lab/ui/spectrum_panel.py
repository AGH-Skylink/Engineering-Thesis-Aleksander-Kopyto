"""ODMR spectra, resonance pairs and field estimates in the magnetics workspace."""

from dataclasses import asdict
import json
from pathlib import Path

import pyqtgraph as pg
from PySide6.QtCore import QSignalBlocker, QThread, QTimer, Signal
from PySide6.QtWidgets import (QComboBox, QDoubleSpinBox, QFileDialog, QHeaderView, QHBoxLayout,
                               QLabel, QPushButton, QTableWidget, QVBoxLayout, QWidget)

from nv_lab.campaign_analysis import analyze_spectrum
from nv_lab.core.fitting import measurement_series
from nv_lab.core.magnetics import GAMMA_MHZ_PER_MT, NV_AXIS_LABELS, ZeemanPair, estimate_field, fit_zero_field_doublet
from nv_lab.core.measurement_file import load_measurement


LINE_MODELS = (("Automatyczny (BIC)", "auto"), ("Dublety spinu 1", "doublet"), ("Suma Lorentza", "lorentz"))


def load_odmr_file(path):
    record = load_measurement(path)
    if record.series.mode not in ("CW_ODMR", "PULSED_ODMR"):
        raise ValueError("Wybierz widmo CW ODMR lub Pulsed ODMR.")
    return record.series, record.simulated


def spectrum_options(line_model, strain_mhz, max_field_mt):
    """analyze_spectrum options: E > 0 fixes the doublet splitting, B max bounds γB∥."""
    options = {"line_model": line_model}
    if line_model != "lorentz" and strain_mhz > 0:
        options["strain_mhz"] = strain_mhz
        if max_field_mt > 0:
            options["max_axial_mhz"] = GAMMA_MHZ_PER_MT*max_field_mt
    return options


class SpectrumWorker(QThread):
    fitted = Signal(object)
    strain_found = Signal(object)
    failed = Signal(str)

    def __init__(self, series, options, parent=None, *, zero_field=False):
        super().__init__(parent)
        self.series = series
        self.options = options
        self.zero_field = zero_field

    def run(self):
        try:
            if self.zero_field:
                reference = fit_zero_field_doublet(self.series)
                self.strain_found.emit(reference)
                self.options = {**self.options, "strain_mhz": reference.strain_mhz}
            self.fitted.emit(analyze_spectrum(self.series, **self.options))
        except Exception as exc:
            self.failed.emit(str(exc))


class SpectrumPanel(QWidget):
    def __init__(self, output_dir, parent=None):
        super().__init__(parent)
        self.output_dir = Path(output_dir)
        self.series = None
        self.source = None
        self.simulated_source = None
        self.latest = None
        self.follow_latest = True
        self.fit = None
        self.worker = None
        self.estimate = None
        self.estimation_pairs = ()
        self.suggestions = ()
        self.closing = False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        header = QHBoxLayout()
        title = QLabel("Pole z widma ODMR")
        title.setStyleSheet("font-size:15px; font-weight:600; color:#24395b;")
        header.addWidget(title, 1)
        self.latest_button = QPushButton("Ostatni ODMR")
        self.load_button = QPushButton("Wczytaj widmo")
        self.latest_button.setEnabled(False)
        header.addWidget(self.latest_button)
        header.addWidget(self.load_button)
        layout.addLayout(header)
        self.source_label = QLabel("Wybierz zapisane widmo lub wykonaj pomiar ODMR.")
        self.source_label.setWordWrap(True)
        self.source_label.setStyleSheet("color:#405577;")
        layout.addWidget(self.source_label)
        self.plot = pg.PlotWidget(background="white")
        self.plot.showGrid(x=True, y=True, alpha=.15)
        self.plot.setLabel("bottom", "Częstotliwość", units="MHz")
        for side in ("left", "bottom"):
            self.plot.getAxis(side).setPen("#65738a")
            self.plot.getAxis(side).setTextPen("#405577")
        self.plot.getAxis("bottom").enableAutoSIPrefix(False)
        self.plot.setLabel("left", "Kontrast", units="%")
        self.plot.getAxis("left").enableAutoSIPrefix(False)
        self.plot.setMinimumHeight(135)
        self.plot.addLegend(labelTextColor="#344765", labelTextSize="9pt")
        self.measured_curve = self.plot.plot([], [], pen=pg.mkPen("#2468d9", width=1.5),
                                             symbol="o", symbolSize=4, symbolBrush="#2468d9",
                                             symbolPen=None, name="Pomiar")
        self.fit_curve = self.plot.plot([], [], pen=pg.mkPen("#bd7724", width=2), name="Dopasowanie")
        layout.addWidget(self.plot, 1)
        self.fit_label = QLabel("Dopasowane częstotliwości rezonansów pojawią się po wczytaniu widma.")
        self.fit_label.setWordWrap(True)
        layout.addWidget(self.fit_label)

        model_row = QHBoxLayout()
        model_row.addWidget(QLabel("Model linii"))
        self.line_model = QComboBox()
        for label, key in LINE_MODELS:
            self.line_model.addItem(label, key)
        self.line_model.setToolTip("Dublety: f∓ = D ∓ √(E² + (γB∥ + A∥m_I)²) ze strukturą ¹⁴N. Automatyczny wybiera model o niższym BIC.")
        model_row.addWidget(self.line_model, 1)
        model_row.addWidget(QLabel("B maks."))
        self.max_field = QDoubleSpinBox()
        self.max_field.setRange(0, 50)
        self.max_field.setDecimals(3)
        self.max_field.setSingleStep(.05)
        self.max_field.setSuffix(" mT")
        self.max_field.setSpecialValueText("bez granicy")
        self.max_field.setKeyboardTracking(False)
        self.max_field.setToolTip("Górna granica |B∥| dubletów, np. pole cewki z zapasem. Chroni przed dopasowaniem falowania tła jako dodatkowych grup NV.")
        model_row.addWidget(self.max_field)
        self.refit_button = QPushButton("Dopasuj")
        self.refit_button.setToolTip("Dopasuj widmo ponownie z wybranym modelem, E i granicą pola.")
        model_row.addWidget(self.refit_button)
        layout.addLayout(model_row)
        inputs = QHBoxLayout()
        inputs.addWidget(QLabel("E (ZFS)"))
        self.strain = QDoubleSpinBox()
        self.strain.setRange(0, 100)
        self.strain.setDecimals(4)
        self.strain.setSuffix(" MHz")
        self.strain.setKeyboardTracking(False)
        self.strain.setToolTip("E z widma przy zerowym polu. 0 oznacza model bez rozszczepienia od naprężeń; dublety mają wtedy swobodne Δ i nie dają B∥.")
        inputs.addWidget(self.strain)
        self.zero_field_button = QPushButton("E z tego widma (B = 0)")
        self.zero_field_button.setToolTip("Dopasuj bieżące widmo zerowego pola dubletem D ± E i przyjmij E do kolejnych widm.")
        inputs.addWidget(self.zero_field_button)
        inputs.addStretch()
        self.calculate_button = QPushButton("Oblicz pole")
        inputs.addWidget(self.calculate_button)
        layout.addLayout(inputs)
        self.pair_table = QTableWidget(4, 5)
        self.pair_table.setHorizontalHeaderLabels(["f− (MHz)", "f+ (MHz)", "Oś NV", "Znak", "B równ. (mT)"])
        header = self.pair_table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.Fixed)
        header.resizeSection(3, 66)
        self.pair_table.verticalHeader().setDefaultSectionSize(30)
        self.pair_table.setFixedHeight(145)
        self.pair_table.setStyleSheet("QDoubleSpinBox {min-height: 25px;} QComboBox {min-height: 20px; padding: 2px;}")
        self.pair_fields = []
        for row in range(4):
            fields = []
            for col in (0, 1):
                box = QDoubleSpinBox()
                box.setRange(0, 4000)
                box.setDecimals(4)
                box.setSpecialValueText("—")
                box.setSingleStep(.1)
                box.setKeyboardTracking(False)
                self.pair_table.setCellWidget(row, col, box)
                fields.append(box)
            axis = QComboBox()
            axis.addItem("—", None)
            for index, name in enumerate(NV_AXIS_LABELS):
                axis.addItem(name, index)
            sign = QComboBox()
            sign.addItem("?", None)
            sign.addItem("+", 1)
            sign.addItem("−", -1)
            projection = QLabel("—")
            projection.setMargin(4)
            self.pair_table.setCellWidget(row, 2, axis)
            self.pair_table.setCellWidget(row, 3, sign)
            self.pair_table.setCellWidget(row, 4, projection)
            self.pair_fields.append((*fields, axis, sign, projection))
        layout.addWidget(self.pair_table)
        self.field_label = QLabel("Pole z widma —")
        self.field_label.setWordWrap(True)
        self.field_label.setStyleSheet("font-size:18px; font-weight:600; color:#183b6b;")
        layout.addWidget(self.field_label)
        self.detail_label = QLabel("Para linii daje projekcję |B∥|. Cztery pary z różnych orientacji NV dają |B|.")
        self.detail_label.setWordWrap(True)
        layout.addWidget(self.detail_label)
        result_controls = QHBoxLayout()
        result_controls.addStretch()
        self.save_button = QPushButton("Zapisz wynik pola")
        self.save_button.setEnabled(False)
        result_controls.addWidget(self.save_button)
        layout.addLayout(result_controls)
        self.load_button.clicked.connect(self.open_file)
        self.latest_button.clicked.connect(self.load_latest)
        self.calculate_button.clicked.connect(self.calculate)
        self.refit_button.clicked.connect(self.refit)
        self.zero_field_button.clicked.connect(self.fit_zero_field)
        self.line_model.currentIndexChanged.connect(self.refit)
        self.save_button.clicked.connect(self.save_field)
        self.strain.valueChanged.connect(self.calculate)
        for low, high, axis, sign, _ in self.pair_fields:
            low.valueChanged.connect(self.calculate)
            high.valueChanged.connect(self.calculate)
            axis.currentIndexChanged.connect(self.calculate)
            sign.currentIndexChanged.connect(self.calculate)

    def accept_run(self, run):
        mode = run.config.get("mode", "CW_ODMR")
        if mode not in ("CW_ODMR", "PULSED_ODMR") or len(run.points) < 12:
            return
        self.latest = (measurement_series(run.config, run.points), run.run_id, run.simulated)
        self.latest_button.setEnabled(self.worker is None)
        if self.follow_latest and self.isVisible() and self.worker is None:
            self.load_latest()

    def load_latest(self):
        if self.latest is not None and self.worker is None:
            self.follow_latest = True
            self.set_series(*self.latest)

    def open_file(self):
        path, _ = QFileDialog.getOpenFileName(self, "Wczytaj widmo ODMR", str(self.output_dir),
                                              "Dane NVLab (*.json *.csv)")
        if not path:
            return
        try:
            series, simulated = load_odmr_file(path)
            self.follow_latest = False
            self.set_series(series, path, simulated)
        except (OSError, KeyError, TypeError, ValueError) as exc:
            self.fit_label.setText(str(exc))

    def set_series(self, series, source, simulated=False):
        if self.worker is not None:
            return
        if series.mode not in ("CW_ODMR", "PULSED_ODMR"):
            raise ValueError("Wybierz widmo CW ODMR lub Pulsed ODMR.")
        self.series, self.source, self.simulated_source = series, str(source), simulated
        provenance = "SYMULACJA" if simulated is True else "SPRZĘT" if simulated is False else "IMPORT"
        self.source_label.setText(f"{provenance} · {Path(str(source)).name} · {len(series.x)} punktów")
        self.source_label.setToolTip(str(source))
        self.plot.setLabel("left", "Napięcie" if series.y_unit == "V" else "Kontrast", units=series.y_unit)
        self.measured_curve.setData(series.x / 1e6, series.y)
        self.fit_curve.setData([], [])
        self.plot.enableAutoRange()
        self._start_fit()

    def options(self):
        return spectrum_options(self.line_model.currentData(), self.strain.value(), self.max_field.value())

    def refit(self, *_):
        if self.series is not None and self.worker is None:
            self._start_fit()

    def fit_zero_field(self):
        if self.series is not None and self.worker is None:
            self._start_fit(zero_field=True)

    def _start_fit(self, zero_field=False):
        self.fit = None
        self.fit_curve.setData([], [])
        self._fill_pairs(())
        self.fit_label.setText("Dopasowywanie dubletu zeropolowego…" if zero_field else "Dopasowywanie rezonansów…")
        options = self.options()
        if zero_field and options["line_model"] == "lorentz":
            options["line_model"] = "auto"
        self.worker = SpectrumWorker(self.series, options, self, zero_field=zero_field)
        self.worker.fitted.connect(self._fitted)
        self.worker.strain_found.connect(self._strain_found)
        self.worker.failed.connect(self._fit_failed)
        self.worker.finished.connect(self._fit_finished)
        for control in (self.pair_table, self.load_button, self.latest_button, self.calculate_button,
                        self.refit_button, self.zero_field_button, self.line_model):
            control.setEnabled(False)
        self.worker.start()

    def _strain_found(self, reference):
        with QSignalBlocker(self.strain):
            self.strain.setValue(round(reference.strain_mhz, 4))

    def _fill_pairs(self, pairs):
        self.suggestions = tuple(pairs)
        for index, (low, high, axis, sign, label) in enumerate(self.pair_fields):
            pair = pairs[index] if index < len(pairs) else None
            with QSignalBlocker(low), QSignalBlocker(high), QSignalBlocker(axis), QSignalBlocker(sign):
                low.setValue(pair.low_mhz if pair else 0)
                high.setValue(pair.high_mhz if pair else 0)
                axis.setCurrentIndex(0)
                sign.setCurrentIndex(0)
            label.setText("—")
        self.calculate()

    def _fitted(self, fit):
        self.fit = fit
        self.fit_curve.setData(fit.x/1e6, fit.y)
        field = fit.field
        pairs = tuple(ZeemanPair(**pair) for pair in field["pairs"])
        gain = field["comparison"]["bic_gain_doublet"]
        comparison = f" · ΔBIC dublety−Lorentz {gain:+.0f}" if gain is not None else ""
        if field["model"] == "spin1_doublets":
            p = fit.parameters
            text = (f"{fit.model} · D = {p['center_mhz']:.3f} MHz · FWHM {p['fwhm_mhz']:.2f} MHz · R² {fit.r_squared:.4f}{comparison}. ")
            if field["strain_fitted"]:
                text += ("Półrozszczepienie Δ = √(E² + (γB∥)²). Przy B = 0 równe E; użyj „E z tego widma”, "
                         "a potem wczytaj widma w polu.")
            else:
                text += "Dublety: " + " / ".join(f"{group['low_mhz']:.3f}–{group['high_mhz']:.3f} MHz" for group in field["doublets"])
        else:
            frequencies = " / ".join(f"{line['frequency_mhz']:.4f}" for line in field["lines"])
            text = (f"Linie (MHz) {frequencies} · R² {fit.r_squared:.3f}{comparison}. " +
                    ("Sprawdź przypisanie par Zeemana." if pairs else "Brak automatycznie rozdzielonych par Zeemana."))
        self.fit_label.setText(text)
        self._fill_pairs(pairs)

    def _fit_failed(self, message):
        self.fit_label.setText(message)

    def _fit_finished(self):
        worker, self.worker = self.worker, None
        worker.deleteLater()
        for control in (self.pair_table, self.load_button, self.calculate_button, self.refit_button,
                        self.zero_field_button, self.line_model):
            control.setEnabled(True)
        self.latest_button.setEnabled(self.latest is not None)
        if self.closing:
            QTimer.singleShot(0, self.window().close)
        elif self.follow_latest and self.isVisible() and self.latest is not None and self.latest[1] != self.source:
            self.load_latest()

    def calculate(self):
        self.estimate = None
        self.save_button.setEnabled(False)
        pairs, indices = [], []
        for index, (low, high, axis, sign, result) in enumerate(self.pair_fields):
            result.setText("—")
            if not (low.value() or high.value()):
                continue
            suggestion = self.suggestions[index] if index < len(self.suggestions) else None
            matched = suggestion is not None and abs(low.value()-suggestion.low_mhz) < .00006 and abs(high.value()-suggestion.high_mhz) < .00006
            pairs.append(ZeemanPair(low.value(), high.value(), suggestion.low_std_mhz if matched else None,
                                    suggestion.high_std_mhz if matched else None, axis.currentData(), sign.currentData()))
            indices.append(index)
        if not pairs:
            self.field_label.setText("Pole z widma —")
            self.detail_label.setText("Wprowadź zmierzone częstotliwości pary f− i f+. Jedna para wyznacza projekcję na oś NV.")
            return
        try:
            estimate = estimate_field(pairs, self.strain.value())
        except ValueError as exc:
            self.field_label.setText("Pole z widma —")
            self.detail_label.setText(str(exc))
            return
        self.estimate, self.estimation_pairs = estimate, tuple(pairs)
        for index, projection, std in zip(indices, estimate.projections_mt, estimate.projection_std_mt):
            text = f"{projection:.4f}" if std is None else f"{projection:.4f} ± {std:.4f}"
            self.pair_fields[index][-1].setText(text)
        if estimate.magnitude_mt is not None:
            uncertainty = f" ± {estimate.magnitude_std_mt:.4f}" if estimate.magnitude_std_mt is not None else ""
            self.field_label.setText(f"|B| = {estimate.magnitude_mt:.4f}{uncertainty} mT")
        elif len(pairs) == 1:
            value = estimate.projections_mt[0]
            uncertainty = estimate.projection_std_mt[0]
            formatted = f"{value:.4f}" if uncertainty is None else f"{value:.4f} ± {uncertainty:.4f}"
            self.field_label.setText(f"B równ. = {formatted} mT")
        else:
            self.field_label.setText("Projekcje pola na osie NV")
        model = "dublety spinu 1" if self.fit is not None and self.fit.field["model"] == "spin1_doublets" else "model osiowy"
        detail = f"{model[0].upper()+model[1:]} · E = {self.strain.value():g} MHz · γ = 28,02495 MHz/mT. Linie muszą tworzyć pary Zeemana."
        if estimate.vector_mt is not None:
            detail += "\nUkład krystaliczny [100]/[010]/[001]: " + " · ".join(f"B{a} {b:+.4f} mT" for a,b in zip("xyz", estimate.vector_mt))
            detail += f" · reszta {estimate.vector_residual_mt:.4f} mT."
        elif len(pairs) == 4:
            detail += "\n|B| przy założeniu czterech różnych orientacji NV. Wektor wymaga przypisania osi i znaków."
        else:
            detail += "\nDo |B| potrzebne są cztery projekcje albo trzy przypisane i podpisane osie."
        self.detail_label.setText(detail)
        self.save_button.setEnabled(True)

    def save_field(self):
        if self.estimate is None:
            return
        path, _ = QFileDialog.getSaveFileName(self, "Zapis obliczenia pola", str(self.output_dir / "pole_magnetyczne.json"),
                                              "Wynik JSON (*.json)")
        if not path:
            return
        try:
            line_fit = None
            if self.fit is not None:
                line_fit = {"model": self.fit.model, "parameters": self.fit.parameters, "r_squared": self.fit.r_squared,
                            "doublets": self.fit.field.get("doublets"), "comparison": self.fit.field["comparison"]}
            document = {"source": self.source, "simulated": self.simulated_source, "model": "axial_NV_Zeeman",
                        "strain_mhz": self.strain.value(), "pairs": [asdict(pair) for pair in self.estimation_pairs],
                        "field": asdict(self.estimate), "line_fit": line_fit}
            Path(path).write_text(json.dumps(document, indent=2, ensure_ascii=False, allow_nan=False), encoding="utf-8")
            self.detail_label.setText(f"Zapisano {Path(path).name}")
        except OSError as exc:
            self.detail_label.setText(str(exc))

    def request_close(self):
        if self.worker is not None:
            self.closing = True
            return False
        return True

    def showEvent(self, event):
        super().showEvent(event)
        if self.follow_latest and self.latest is not None and self.latest[1] != self.source:
            self.load_latest()
