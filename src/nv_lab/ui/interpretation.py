"""Interpret archived NV measurements and illustrate the Zeeman field model."""

import json
import math
from pathlib import Path

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import QSignalBlocker, QThread, QTimer, Qt, Signal
from PySide6.QtWidgets import (QComboBox, QDoubleSpinBox, QFileDialog, QGridLayout, QFrame,
                               QHBoxLayout, QLabel, QPushButton, QScrollArea, QSplitter, QVBoxLayout, QWidget)

from nv_lab.campaign_analysis import analyze_series
from nv_lab.core.fitting import measurement_series
from nv_lab.core.magnetics import GAMMA_MHZ_PER_MT, fit_zero_field_doublet
from nv_lab.core.measurement_file import MeasurementRecord, load_measurement


SPECTRAL_MODES = ("CW_ODMR", "PULSED_ODMR")
MODE_NAMES = {"CW_ODMR": "CW ODMR", "PULSED_ODMR": "Pulsed ODMR", "RABI": "Rabi", "T1": "T1", "T2": "T2 echo"}


def _plot(xlabel, ylabel):
    plot = pg.PlotWidget(background="white")
    plot.showGrid(x=True, y=True, alpha=.16)
    plot.setLabel("bottom", xlabel)
    plot.setLabel("left", ylabel)
    for side in ("left", "bottom"):
        axis = plot.getAxis(side)
        axis.enableAutoSIPrefix(False)
        axis.setPen("#65738a")
        axis.setTextPen("#405577")
    return plot


def _spin(minimum, maximum, value, step, unit):
    box = QDoubleSpinBox()
    box.setRange(minimum, maximum)
    box.setDecimals(3)
    box.setSingleStep(step)
    box.setValue(value)
    box.setSuffix(f" {unit}")
    box.setKeyboardTracking(False)
    box.setProperty("keepArrows", True)
    return box


class ZeemanModel(QWidget):
    """The symmetric two-transition model with independently adjustable parameters."""

    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        title = QLabel("Model rozszczepienia Zeemana")
        title.setStyleSheet("font-size:15px; font-weight:600; color:#24395b;")
        layout.addWidget(title)
        fields = QGridLayout()
        fields.setVerticalSpacing(3)
        self.center = _spin(2000, 3000, 2870, .1, "MHz")
        self.field = _spin(0, 5, .3, .025, "mT")
        self.strain = _spin(0, 20, 0, .1, "MHz")
        self.width = _spin(.01, 50, 10, .1, "MHz")
        for index, (label, control) in enumerate((("Środek D", self.center), ("Projekcja B", self.field),
                                                  ("Rozszczepienie E", self.strain), ("FWHM modelu", self.width))):
            row, column = divmod(index, 2)
            fields.addWidget(QLabel(label), row*2, column)
            fields.addWidget(control, row*2+1, column)
            control.setStyleSheet("min-height: 28px;")
            control.valueChanged.connect(self.update_model)
        layout.addLayout(fields)
        self.plot = _plot("Częstotliwość (MHz)", "Kontrast norm.")
        self.plot.setFixedHeight(185)
        self.curve = self.plot.plot([], [], pen=pg.mkPen("#2468ad", width=2))
        self.low_line = pg.InfiniteLine(angle=90, pen=pg.mkPen("#a7692c", width=1.5, style=Qt.PenStyle.DashLine))
        self.high_line = pg.InfiniteLine(angle=90, pen=pg.mkPen("#a7692c", width=1.5, style=Qt.PenStyle.DashLine))
        for line in (self.low_line, self.high_line):
            self.plot.addItem(line)
        layout.addWidget(self.plot)
        self.values = QLabel()
        self.values.setWordWrap(True)
        layout.addWidget(self.values)
        self.note = QLabel("Przykład modelowy dwóch przejść jednej orientacji NV. Szerokie linie mogą się zlewać przy małym rozszczepieniu.")
        self.note.setWordWrap(True)
        self.note.setStyleSheet("color:#52627a;")
        layout.addWidget(self.note)
        self.update_model()

    def set_shape(self, center, width, projection=None, strain=None):
        with QSignalBlocker(self.center), QSignalBlocker(self.width), QSignalBlocker(self.field), QSignalBlocker(self.strain):
            self.center.setValue(center)
            self.width.setValue(width)
            if projection is not None:
                self.field.setValue(projection)
            if strain is not None:
                self.strain.setValue(strain)
        self.update_model()

    def update_model(self, *_):
        center, width = self.center.value(), self.width.value()
        split = math.hypot(GAMMA_MHZ_PER_MT*self.field.value(), self.strain.value())
        low, high = center-split, center+split
        span = split + max(4*width, 5.)
        x = np.linspace(center-span, center+span, 1000)
        y = 1/(1+4*((x-low)/width)**2)+1/(1+4*((x-high)/width)**2)
        self.curve.setData(x, y/y.max())
        self.low_line.setValue(low)
        self.high_line.setValue(high)
        self.plot.setXRange(center-span, center+span, padding=0)
        self.plot.setYRange(0, 1.07, padding=0)
        self.values.setText(f"f− = {low:.3f} MHz    f+ = {high:.3f} MHz\n"
                            f"Δf = {2*split:.3f} MHz · B równ. = {self.field.value():.3f} mT")


class InterpretationWorker(QThread):
    fitted = Signal(object)
    failed = Signal(str)

    def __init__(self, series, parent=None, reference=None, field_mt=None):
        super().__init__(parent)
        self.series = series
        self.reference, self.field_mt = reference, field_mt

    def run(self):
        try:
            options = {}
            if self.reference and self.series.mode in SPECTRAL_MODES:
                try:
                    ref = fit_zero_field_doublet(load_measurement(self.reference).series)
                except (OSError, KeyError, ValueError, RuntimeError):
                    ref = None
                if ref is not None and ref.r_squared >= .5:
                    options["strain_mhz"] = ref.strain_mhz
                    if self.field_mt is not None:
                        options["max_axial_mhz"] = GAMMA_MHZ_PER_MT*(1.3*abs(self.field_mt)+.06)
            self.fitted.emit(analyze_series(self.series, detailed_rabi=True, spectrum_options=options))
        except Exception as exc:
            self.failed.emit(str(exc))


def _units(mode):
    if mode in SPECTRAL_MODES:
        return 1e-6, "Częstotliwość (MHz)"
    if mode == "RABI":
        return 1e9, "Impuls MW (ns)"
    if mode == "T1":
        return 1e3, "τ (ms)"
    return 1e6, "2τ (µs)"


def _uncertainty(parameters, value, uncertainty, scale=1., decimals=3):
    result = parameters.get(value)
    if result is None:
        return "—"
    std = parameters.get(uncertainty)
    suffix = f" ± {std*scale:.{decimals}f}" if std is not None else ""
    return f"{result*scale:.{decimals}f}{suffix}"


def _interpret(mode, fit, unit):
    """Return the physical meaning, fitted values and context for this mode."""
    p = fit.parameters
    quality = f"R² = {fit.r_squared:.4f} · ΔBIC = {fit.delta_bic:.1f} względem stałego sygnału."
    if mode in SPECTRAL_MODES and fit.field.get("model") == "spin1_doublets":
        return _interpret_doublets(fit, unit, quality)
    if mode in SPECTRAL_MODES:
        amplitude_unit = "p.p." if unit == "%" else unit
        metrics = (f"Środek f₀ = {_uncertainty(p, 'center_mhz', 'center_std_mhz', decimals=4)} MHz\n"
                   f"FWHM = {_uncertainty(p, 'fwhm_mhz', 'fwhm_std_mhz')} MHz · "
                   f"amplituda {_uncertainty(p, 'height', 'height_std')} {amplitude_unit}\n"
                   f"Liczba linii: {p['lines']} · {quality}")
        estimate = fit.field["estimate"]
        if estimate:
            projections = ", ".join(f"{v:.4f} mT" for v in estimate["projections_mt"])
            field_text = f"Rozdzielone pary dają projekcje {projections} przy E = 0 MHz. Przypisanie linii i E można skorygować w Magnetyce."
            metrics += f"\nProjekcje pola (E = 0): {projections}"
        else:
            field_text = (f"W tym widmie brak rozdzielonej pary f−/f+. Bez niej pole DC pozostaje nieokreślone. "
                          f"Skala rozdzielczości FWHM/(2γ) wynosi około {fit.field['resolution_scale_mt']:.3f} mT.")
            metrics += "\nPole DC — brak rozdzielonej pary."
        meaning = ("Sygnał optyczny zmienia się przy rezonansowej częstotliwości mikrofal. "
                   "Pole przesuwa częstotliwości przejść mₛ = 0 ↔ ±1; ich różnica mierzy projekcję na oś NV. "
                   "Dla małego pola |B równ.| = √[(Δf/2)²−E²]/γ, γ ≈ 28,025 MHz/mT. "
                   "Cztery różne projekcje dają moduł pola, a przypisane i podpisane osie pozwalają odtworzyć wektor.\n\n"
                   +field_text+"\n\nW doświadczeniu Mrózka i in. (2016, rozdz. 3) typowa szerokość ODMR była rzędu 10 MHz. "
                   "Badano zespół około 20 ppm NV przy B = 28 G; moc, naprężenia i koncentracja wpływają na porównanie.")
        return metrics, meaning, '<a href="https://doi.org/10.1103/PhysRevB.94.035204">Mrózek i in. 2016</a> · <a href="https://arxiv.org/abs/1410.0178">Chipaux i in. 2015 — rekonstrukcja pola</a>'
    if mode == "RABI":
        components = p.get("components", [])
        metrics = fit.model + "\n"
        if components:
            for index, component in enumerate(components, 1):
                uncertainty = _uncertainty(component, "frequency_mhz", "frequency_std_mhz")
                envelope = (f"T obw. = {component['decay_ns']:.1f} ns" if component["decay_ns"] is not None
                            else "zanik poza rozpoznanym oknem")
                metrics += f"f{index} = {uncertainty} MHz · {envelope}\n"
        else:
            metrics += f"fR = {_uncertainty(p, 'rabi_mhz', 'rabi_std_mhz')} MHz\n"
        metrics += f"½ okresu dominującego = {_uncertainty(p, 'pi_half_period_ns', 'pi_half_period_std_ns', decimals=1)} ns\n"
        if p["first_max_ns"] is not None:
            metrics += f"Maksimum pierwszego cyklu = {p['first_max_ns']:.1f} ns\n"
        if "envelope_exponent" in p:
            metrics += f"Wykładnik obwiedni = {p['envelope_exponent']:.2f}\n"
        comparison = p.get("comparison")
        if comparison:
            selected = next(model for model in comparison["models"] if model["kind"] == comparison["selected"])
            baseline = comparison["models"][0]
            if selected["cv_rmse"] is not None:
                error_unit = "p.p." if unit == "%" else unit
                metrics += f"RMSE walidacji = {selected['cv_rmse']:.3f} {error_unit}\n"
            if selected is not baseline:
                metrics += f"Poprawa BIC vs jedna oscylacja = {baseline['bic']-selected['bic']:.1f}\n"
        metrics += quality
        meaning = ("Przy stałej częstotliwości MW zmieniamy długość impulsu. Dla rezonansowego układu dwupoziomowego "
                   "tπ = 1/(2 fR). Maksimum kontrastu w pierwszym cyklu służy do praktycznego doboru impulsu. "
                   "W zespole NV rozkład odstrojeń, oddziaływanie nadsubtelne i różne projekcje B₁ mogą tworzyć kilka częstości. "
                   "Porównanie modeli wykorzystuje BIC oraz walidację na pominiętych blokach danych.\n\n"
                   "Wyznaczone częstości opisują obserwowaną dynamikę. Identyfikacja osi NV i przejść wymaga rozdzielonego widma "
                   "lub dodatkowych pomiarów zależności od odstrojenia. Rabi pomaga skalibrować impulsy używane w T1/T2. "
                   "Do wyznaczenia pola stałego służy rozszczepienie ODMR.")
        return metrics, meaning, ('<a href="https://doi.org/10.1103/PhysRevApplied.16.044051">Vallabhapurapu i in. 2021</a> · '
                                  '<a href="https://doi.org/10.1103/zcdm-5qq3">Childress i in. 2025</a>')
    scale, time_unit = (1000., "ms") if mode == "T1" else (1e6, "µs")
    metrics = (f"{mode} = {_uncertainty(p, 'decay_s', 'decay_std_s', scale)} {time_unit}\n"
               f"Amplituda {p['amplitude']:+.4f} · tło {p['offset']:+.4f}\n"
               f"Zakres do {p['range_in_tau']:.2f} × {mode} · {quality}")
    if mode == "T1":
        meaning = ("Po optycznej inicjalizacji wykonujemy parę odczytów bez π i z π. Zmienna τ to czas od końca impulsu do ponownego naświetlania. "
                   "Różnica zanika w przybliżeniu jako A exp(−τ/T1)+C. Po czasie T1 pozostaje 1/e amplitudy względem tła. "
                   "Opisuje to efektywną relaksację populacji spinów do równowagi.\n\n"
                   "Jarmola i in. (2012, tab. S2) uzyskali około 6 ms dla NV przy 300 K i 25 G. "
                   "Czas zależy od temperatury, koncentracji i pola. Pole DC wyznaczamy z rozszczepienia ODMR.")
        references = '<a href="https://doi.org/10.1103/PhysRevLett.108.197601">Jarmola i in. 2012</a> · <a href="https://doi.org/10.1140/epjqt/s40507-015-0035-z">Mrózek i in. 2015</a>'
    else:
        meaning = ("Echo Hahna przygotowuje superpozycję π/2, odwraca ewolucję impulsem π i odczytuje fazę końcowym π/2. "
                   "Parujemy fazy 180° i 0° oraz skanujemy całkowity czas swobodnej ewolucji t = 2τ. "
                   "Obwiednia A exp(−t/T2)+C określa efektywny czas koherencji.\n\n"
                   "Stanwix i in. (2010, rys. 2) publikują 23–631 µs zależnie od próbki i ustawienia pola. "
                   "Bauch i in. pokazują silną zależność T2 od gęstości azotu. Pole DC mierzy widmo ODMR. "
                   "Ramsey wykorzystuje dwa impulsy π/2 i prowadzi do pomiaru T2*.")
        references = '<a href="https://doi.org/10.1103/PhysRevB.82.201201">Stanwix i in. 2010</a> · <a href="https://doi.org/10.1103/PhysRevB.102.134210">Bauch i in. 2020</a>'
    if "stretched" in p:
        alt = p["stretched"]
        meaning += f"\n\nModel rozciągnięty uzyskał lepsze BIC: T = {alt['decay_s']*scale:.3g} {time_unit}, wykładnik p = {alt['exponent']:.2f}."
    return metrics, meaning, references


def _interpret_doublets(fit, unit, quality):
    """Strain-doublet spectra: D ± sqrt(E² + (γB∥ + A·m_I)²) for each NV orientation group."""
    p, field = fit.parameters, fit.field
    amplitude_unit = "p.p." if unit == "%" else unit
    gain = field["comparison"]["bic_gain_doublet"]
    name = "Δ" if field["strain_fitted"] else "E"
    metrics = (f"{fit.model}\n"
               f"D = {_uncertainty(p, 'center_mhz', 'center_std_mhz', decimals=4)} MHz · "
               f"{name} = {_uncertainty(p, 'strain_mhz', 'strain_std_mhz')} MHz\n"
               f"FWHM składowej = {_uncertainty(p, 'fwhm_mhz', 'fwhm_std_mhz')} MHz · "
               f"kontrast {_uncertainty(p, 'height', 'height_std')} {amplitude_unit}\n")
    if gain is not None:
        metrics += f"BIC niższe o {gain:.1f} niż dla {p['lorentz_lines']} linii Lorentza (FWHM {p['lorentz_fwhm_mhz']:.2f} MHz)\n"
    if field["strain_fitted"]:
        metrics += quality
        field_text = ("Widmo opisuje symetryczny dublet D ± Δ, gdzie Δ = √(E² + (γB∥)²). Przy zerowym polu Δ = E. "
                      "Pojedyncze widmo nie rozdziela E od B∥, więc pole DC pozostaje nieokreślone. "
                      "W Magnetyce wyznacz E z widma przy 0 A, a następnie dopasuj widma w polu.")
    else:
        groups = "; ".join(f"{group['projection_mt']:.4f}" + (f" ± {group['projection_std_mt']:.4f}" if group["projection_std_mt"] is not None else "") + " mT"
                           for group in field["doublets"])
        metrics += f"B∥ grup: {groups}\n{quality}"
        field_text = (f"Każdy dublet to grupa orientacji NV o projekcji B∥ = √(Δ² − E²)/γ, przy E = {p['strain_mhz']:.3f} MHz z widma zerowego pola. "
                      "Dopóki γB∥ < E, rozszczepienie rośnie jak E + (γB∥)²/(2E), więc najmniejsze pola słabo określają B∥.")
    meaning = ("Sygnał optyczny zmienia się przy rezonansowej częstotliwości mikrofal. W zespole NV naprężenia sieci i lokalne pola elektryczne "
               "rozszczepiają rezonans zeropolowy na dwie składowe odległe o 2E (Mrózek, praca doktorska, rozdz. 2.1, rys. 2.3b). "
               "Pole dodaje do E składową Zeemana: f∓ = D ∓ √(E² + (γB∥ + A∥m_I)²), gdzie A∥ = −2,16 MHz opisuje nierozdzieloną strukturę ¹⁴N. "
               "Satelity ¹³C leżą około ±60 MHz od D, zwykle poza zakresem skanu.\n\n" + field_text +
               "\n\nPojedyncza linia Lorentza obejmuje oba składniki dubletu, więc zawyża szerokość i ukrywa początek rozszczepienia.")
    return metrics, meaning, ('<a href="https://doi.org/10.1103/PhysRevB.94.035204">Mrózek i in. 2016</a> · '
                              '<a href="https://doi.org/10.1016/j.physrep.2013.02.001">Doherty i in. 2013</a>')


class InterpretationPanel(QWidget):
    magnetics_requested = Signal(object)

    def __init__(self, output_dir, parent=None):
        super().__init__(parent)
        self.output_dir = Path(output_dir)
        self.latest = None
        self.record = None
        self.fit = None
        self.worker = None
        self.campaign_context = {}
        self.follow_latest = True
        self.closing = False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        bar = QHBoxLayout()
        self.last_button = QPushButton("Ostatni pomiar")
        self.last_button.setEnabled(False)
        self.open_button = QPushButton("Wczytaj dane lub kampanię")
        self.campaign = QComboBox()
        self.campaign.hide()
        self.save_button = QPushButton("Zapisz interpretację")
        self.save_button.setEnabled(False)
        self.magnetic_button = QPushButton("Obliczenia w Magnetyce")
        self.magnetic_button.setEnabled(False)
        for button in (self.last_button, self.open_button, self.campaign, self.magnetic_button, self.save_button):
            bar.addWidget(button, 1 if button is self.campaign else 0)
        bar.addStretch()
        layout.addLayout(bar)
        self.source = QLabel("Wybierz zapis pomiaru lub manifest kampanii, aby zobaczyć dopasowanie i jego znaczenie.")
        self.source.setWordWrap(True)
        self.source.setStyleSheet("color:#405577;")
        layout.addWidget(self.source)
        splitter = QSplitter(Qt.Orientation.Horizontal)
        left = QWidget()
        plots = QVBoxLayout(left)
        plots.setContentsMargins(0, 0, 0, 0)
        self.plot = _plot("Oś pomiaru", "Sygnał")
        self.plot.addLegend(labelTextColor="#344765", labelTextSize="9pt")
        self.data_curve = self.plot.plot([], [], pen=None, symbol="o", symbolSize=4, symbolBrush="#2468ad", symbolPen=None, name="Punkty")
        self.fit_curve = self.plot.plot([], [], pen=pg.mkPen("#b56819", width=2), name="Dopasowanie")
        self.residual = _plot("Oś pomiaru", "Reszty")
        self.residual.setXLink(self.plot)
        self.residual.addItem(pg.InfiniteLine(pos=0, angle=0, pen=pg.mkPen("#9daabd")))
        self.residual_curve = self.residual.plot([], [], pen=None, symbol="o", symbolSize=3, symbolBrush="#526b8b", symbolPen=None)
        plots.addWidget(self.plot, 3)
        plots.addWidget(self.residual, 1)
        self.markers = []
        splitter.addWidget(left)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        right = QWidget()
        details = QVBoxLayout(right)
        details.setContentsMargins(8, 0, 8, 0)
        self.title = QLabel("Interpretacja wyniku")
        self.title.setStyleSheet("font-size:17px; font-weight:600; color:#24395b;")
        details.addWidget(self.title)
        self.metrics = QLabel("Parametry dopasowania pojawią się po wczytaniu danych.")
        self.metrics.setWordWrap(True)
        self.metrics.setStyleSheet("background:#e4ecf7; color:#24395b; padding:9px; font-weight:600;")
        self.metrics.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        details.addWidget(self.metrics)
        self.model = ZeemanModel()
        details.addWidget(self.model)
        self.meaning = QLabel("ODMR ujawnia rezonanse, których rozszczepienie pozwala obliczyć projekcję pola na oś NV. "
                              "Pomiary Rabiego, T1 i T2 dostarczają parametrów sterowania, relaksacji i koherencji.")
        self.meaning.setWordWrap(True)
        self.meaning.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        details.addWidget(self.meaning)
        self.references = QLabel()
        self.references.setOpenExternalLinks(True)
        self.references.setWordWrap(True)
        details.addWidget(self.references)
        details.addStretch()
        scroll.setWidget(right)
        splitter.addWidget(scroll)
        splitter.setChildrenCollapsible(False)
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 2)
        splitter.setSizes([720, 500])
        left.setMinimumWidth(420)
        scroll.setMinimumWidth(390)
        layout.addWidget(splitter, 1)
        self.last_button.clicked.connect(self.load_latest)
        self.open_button.clicked.connect(self.open_file)
        self.campaign.currentIndexChanged.connect(self._campaign_selected)
        self.save_button.clicked.connect(self.save_interpretation)
        self.magnetic_button.clicked.connect(lambda: self.magnetics_requested.emit(self.record))

    def accept_run(self, run):
        self.latest = MeasurementRecord(measurement_series(run.config, run.points), run.run_id,
                                        run.simulated, run.config, run.state)
        self.last_button.setEnabled(self.worker is None)
        if self.follow_latest and self.isVisible() and self.worker is None:
            self.load_latest()

    def load_latest(self):
        if self.latest is not None and self.worker is None:
            self.follow_latest = True
            self.campaign.hide()
            self.set_record(self.latest)

    def open_file(self):
        path, _ = QFileDialog.getOpenFileName(self, "Wczytaj pomiar lub kampanię", str(self.output_dir), "NVLab (*.json *.csv)")
        if path:
            self.open_path(path)

    def open_path(self, path):
        self.follow_latest = False
        path = Path(path)
        try:
            manifest = json.loads(path.read_text(encoding="utf-8-sig")) if path.name == "campaign.json" else None
            if manifest is not None:
                entries = [entry for entry in manifest["scans"] if entry["state"] == "COMPLETED" and entry.get("data")]
                if not entries:
                    raise ValueError("Kampania nie zawiera ukończonych skanów.")
                profile=manifest.get("coil_profile") or {}
                factor=manifest.get("field_factor_mt_per_a") or ((profile.get("calibration") or {}).get("joint_spin1") or {}).get("magnitude_mt_per_a")
                reference = next((path.parent / row["data"] for row in reversed(entries)
                                  if row.get("mode") == "CW" and row.get("current_a") == 0
                                  and (path.parent / row["data"]).is_file()), None)
                self.campaign_context.clear()
                with QSignalBlocker(self.campaign):
                    self.campaign.clear()
                    for entry in entries:
                        label=entry["name"]
                        field = None
                        if factor is not None and "current_a" in entry:
                            field=entry.get("measured_current_a",entry["current_a"])*factor*manifest.get("coil_polarity",1)
                            label=f"B cewki {field:.3f} mT · {entry.get('mode', label)} · {Path(entry['name']).name}"
                        self.campaign_context[str(path.parent / entry["data"])] = (reference if entry.get("current_a") else None, field)
                        self.campaign.addItem(label, str(path.parent / entry["data"]))
                self.campaign.show()
                self._campaign_selected(0)
            else:
                self.campaign.hide()
                self.set_record(load_measurement(path))
        except (OSError, KeyError, TypeError, ValueError) as exc:
            self.metrics.setText(str(exc))

    def _campaign_selected(self, index):
        if self.worker is not None or index < 0:
            return
        try:
            source = self.campaign.itemData(index)
            self.set_record(load_measurement(source), *self.campaign_context.get(source, (None, None)))
        except (OSError, KeyError, ValueError) as exc:
            self.metrics.setText(str(exc))

    def set_record(self, record, reference=None, field_mt=None):
        if self.worker is not None:
            return
        self.record, self.fit = record, None
        series = record.series
        scale, axis = _units(series.mode)
        origin = "SYMULACJA" if record.simulated is True else "SPRZĘT" if record.simulated is False else "IMPORT"
        if record.control:
            origin += " · KONTROLA"
        self.source.setText(f"{origin} · {Path(record.source).name} · {len(series.x)} punktów · {record.state or 'zapis'}")
        self.source.setToolTip(record.source)
        self.title.setText(MODE_NAMES[series.mode])
        self.model.setVisible(series.mode in SPECTRAL_MODES)
        self.metrics.setText("Dopasowywanie danych…")
        self.meaning.setText("")
        self.references.setText("")
        for marker in self.markers:
            self.plot.removeItem(marker)
        self.markers.clear()
        self.plot.setLabel("left", "Kontrast (%)" if series.y_unit == "%" else "Napięcie (V)" if series.y_unit == "V" else "Różnica odczytów")
        self.plot.setLabel("bottom", axis)
        self.residual.setLabel("bottom", axis)
        self.data_curve.setData(series.x*scale, series.y)
        self.fit_curve.setData([], [])
        self.residual_curve.setData([], [])
        self.plot.enableAutoRange()
        self.residual.enableAutoRange(axis="y")
        self.coil_field_mt = field_mt
        self.reference_path = reference
        self.worker = InterpretationWorker(series, self, reference, field_mt)
        self.worker.fitted.connect(self._fitted)
        self.worker.failed.connect(self._failed)
        self.worker.finished.connect(self._finished)
        for control in (self.open_button, self.last_button, self.campaign, self.save_button, self.magnetic_button):
            control.setEnabled(False)
        self.worker.start()

    def _fitted(self, fit):
        self.fit = fit
        series = self.record.series
        scale, _ = _units(series.mode)
        self.fit_curve.setData(fit.x*scale, fit.y)
        self.residual_curve.setData(series.x*scale, series.y-np.interp(series.x, fit.x, fit.y))
        if not fit.identifiable:
            self.metrics.setText(f"Słabo rozpoznawalny przebieg · R² = {fit.r_squared:.4f} · ΔBIC = {fit.delta_bic:.1f}")
            self.meaning.setText("Dopasowanie opisowe pozostaje na wykresie. Dane o R² poniżej 0,5 lub ΔBIC ≤ 6 "
                                 "względem stałego sygnału nie uzasadniają przypisania parametru fizycznego. "
                                 "Sprawdź przebiegi, poziom szumu oraz warunki eksperymentu.")
            self.save_button.setEnabled(True)
            self.plot.enableAutoRange()
            return
        metrics, meaning, references = _interpret(series.mode, fit, series.y_unit)
        if self.coil_field_mt is not None and series.mode in SPECTRAL_MODES:
            meaning += ("\n\nZnak przyrostu pola cewki wynika z podłączenia CH4. Rozszczepienie daje moduł projekcji. "
                        "Przy 0 A pole otoczenia może być niezerowe.")
        if self.record.control:
            metrics = "Kontrola — parametry opisowe\n" + metrics
            meaning = ("Pomiar kontrolny służy do sprawdzenia odpowiedzi zależnej od sekwencji przy odstrojonym "
                       "lub wyłączonym RF. Stała czasowa opisuje zaobserwowany przebieg; jej interpretacja wymaga "
                       "porównania ze skanem na rezonansie.\n\n" + meaning)
        self.metrics.setText(metrics)
        self.meaning.setText(meaning)
        self.references.setText(references)
        if series.mode in SPECTRAL_MODES:
            projections = fit.field["estimate"]
            doublets = fit.field.get("model") == "spin1_doublets"
            if doublets and fit.field["strain_fitted"]:
                # One free half-splitting: show it as E at zero projection.
                self.model.set_shape(fit.parameters["center_mhz"], fit.parameters["fwhm_mhz"], 0., fit.parameters["strain_mhz"])
            else:
                self.model.set_shape(fit.parameters["center_mhz"], fit.parameters["fwhm_mhz"],
                                     max(projections["projections_mt"]) if doublets and projections else
                                     projections["projections_mt"][0] if projections else None,
                                     fit.parameters["strain_mhz"] if doublets else None)
            positions = [(line["frequency_mhz"], f"{line['frequency_mhz']:.2f} MHz", "#a7692c") for line in fit.field["lines"]]
        elif series.mode == "RABI":
            positions = [(fit.parameters["pi_half_period_ns"], "½ okresu dominującego", "#218367")]
            if fit.parameters["first_max_ns"] is not None:
                positions.append((fit.parameters["first_max_ns"], "Maksimum", "#a7692c"))
        else:
            positions = [(fit.parameters["decay_s"]*scale, series.mode, "#a7692c")]
            level = fit.parameters["offset"]+fit.parameters["amplitude"]/math.e
            marker = pg.InfiniteLine(pos=level, angle=0, pen=pg.mkPen("#218367", width=1, style=Qt.PenStyle.DashLine),
                                     label="1/e + tło", labelOpts={"position": .85, "color": "#218367"})
            self.markers.append(marker)
            self.plot.addItem(marker)
        for i, (position, title, color) in enumerate(positions):
            height = .94 - .067*i if series.mode in SPECTRAL_MODES else .82
            marker = pg.InfiniteLine(pos=position, angle=90, pen=pg.mkPen(color, width=1, style=Qt.PenStyle.DashLine),
                                     label=title, labelOpts={"position": height, "color": color,
                                                             "fill": (255, 255, 255, 215)})
            self.markers.append(marker)
            self.plot.addItem(marker)
        self.plot.enableAutoRange()
        self.save_button.setEnabled(True)

    def _failed(self, message):
        self.metrics.setText(f"Dopasowanie: {message}")
        self.meaning.setText("Punkty pozostają widoczne na wykresie. Do wyznaczenia parametru wymagany jest rozpoznawalny przebieg.")

    def _finished(self):
        worker, self.worker = self.worker, None
        worker.deleteLater()
        self.open_button.setEnabled(True)
        self.campaign.setEnabled(True)
        self.last_button.setEnabled(self.latest is not None)
        self.magnetic_button.setEnabled(self.record.series.mode in SPECTRAL_MODES)
        if self.closing:
            QTimer.singleShot(0, self.window().close)
        elif self.follow_latest and self.isVisible() and self.latest is not None and self.latest is not self.record:
            self.load_latest()

    def save_interpretation(self):
        if self.fit is None:
            return
        path, _ = QFileDialog.getSaveFileName(self, "Zapisz interpretację", str(self.output_dir / "interpretacja.json"), "JSON (*.json)")
        if path:
            try:
                document = {"source": self.record.source, "simulated": self.record.simulated,
                            "config": self.record.config, "mode": self.record.series.mode,
                            "control": self.record.control, "fit": self.fit.summary(),
                            "coil_field_mt": self.coil_field_mt,
                            "reference_zero_current": str(self.reference_path) if self.reference_path else None,
                            "interpretation": self.meaning.text()}
                Path(path).write_text(json.dumps(document, indent=2, ensure_ascii=False, allow_nan=False), encoding="utf-8")
                self.source.setText(f"Zapisano {Path(path).name}")
            except (OSError, ValueError) as exc:
                self.metrics.setText(str(exc))

    def showEvent(self, event):
        super().showEvent(event)
        if self.follow_latest and self.latest is not None and self.latest is not self.record:
            self.load_latest()

    def request_close(self):
        if self.worker is not None:
            self.closing = True
            return False
        return True
