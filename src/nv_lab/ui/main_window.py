"""Operator UI based on the author's Figma exports in ui/.

Implementation prepared with AI assistance; see docs/ETYKA_AI.md.
Simulation and hardware share engines; diagnostics run in a subprocess.
"""

from bisect import bisect_left, bisect_right
import logging
from math import isfinite
from pathlib import Path
import sys
import pyqtgraph as pg
from PySide6.QtCore import QSignalBlocker, Qt
from PySide6.QtGui import QColor, QIcon, QPalette, QValidator
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDoubleSpinBox, QFormLayout, QFrame, QHBoxLayout,
    QLabel, QMainWindow, QPushButton, QScrollArea, QSpinBox, QStackedWidget,
    QTabWidget, QVBoxLayout, QWidget, QSizePolicy, QSplitter, QProgressBar, QAbstractSpinBox,
)

from nv_lab.core.odmr import SCOPE_AVERAGES
from nv_lab.core.sequences import T1Settings, compile_t1
from nv_lab.ui.console import DiagnosticsConsole
from nv_lab.ui.help_panel import HelpPanel

logger = logging.getLogger(__name__)


STYLE = """
QMainWindow, QWidget#root { background: #f4f7fc; color: #17253d; }
QWidget { background: #f4f7fc; color: #17253d; font-family: 'Segoe UI'; font-size: 13px; }
QLabel#status { background: #152743; color: #e4edf9; padding: 14px; }
QWidget#header { background: #152743; }
QPushButton#settings { background: #294162; color: white; padding: 10px 18px; }
QPushButton#settings:hover { background: #3c567a; }
QLabel#section { background: #e4ecf7; color: #294162; font-weight: bold; padding: 9px; }
QLabel#notice { color: #51515c; padding: 6px; }
QLabel#feedback { color: #454555; padding: 6px; }
QComboBox {
    background: #f2f2f7; color: #151515; border: 1px solid #c6c6cf;
    border-radius: 0px; padding: 6px; min-height: 22px;
}
/* Qt 6.12 + NoButtons: custom border/padding collapses the embedded edit to 1px.
   Keep native spinbox geometry; only colour and minimum height are styled. */
QDoubleSpinBox, QSpinBox { background:#f2f2f7; color:#151515; min-height:34px; }
QPushButton { background: #e2eaf5; color: #24395b; border: 0; border-radius: 5px; padding: 10px; }
QPushButton:hover { background: #d1dff2; }
QPushButton:checked { background: #2468d9; color: white; font-weight: bold; }
QPushButton:disabled { background: #e5e5e9; color: #85858e; }
QPushButton#preview { background: #d8e8ff; font-weight: bold; }
QPushButton#start:enabled { background: #148358; color: white; font-weight: bold; }
QPushButton#stop:enabled { background: #bd3c4a; color: white; font-weight: bold; }
QPushButton#save:enabled { background: #2468d9; color: white; font-weight: bold; }
QTabWidget::pane { border: 1px solid #d9d9df; }
QTabBar::tab { background: #ededf1; color: #151515; padding: 9px 16px; }
QTabBar::tab:selected { background: #d8e8ff; }
QTabBar#workspaceNavigation::tab { background: #e4ecf7; color: #24395b; padding: 11px 26px; font-size: 14px; }
QTabBar#workspaceNavigation::tab:selected { background: #2468d9; color: white; font-weight: bold; }
QCheckBox { color: #151515; padding: 5px; }
QProgressBar { border: 0; background: #e0e8f4; border-radius: 4px; text-align: center; min-height: 18px; }
QProgressBar::chunk { background: #58b99b; border-radius: 4px; }
QLineEdit { background: white; color: #17253d; padding: 5px; border: 1px solid #cbd7e8; border-radius: 4px; }
"""


def number(minimum: float, maximum: float, value: float, unit: str,
           decimals: int = 3) -> QDoubleSpinBox:
    box = QDoubleSpinBox()
    box.setDecimals(decimals)
    box.setRange(minimum, maximum)
    box.setValue(value)
    box.setSuffix(f" {unit}")
    box.setKeyboardTracking(False)
    box.setMinimumWidth(100)
    box.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
    return box


def section(text: str) -> QLabel:
    label = QLabel(text)
    label.setObjectName("section")
    label.setAlignment(Qt.AlignmentFlag.AlignCenter)
    return label


class ScopeAverageSpinBox(QSpinBox):
    def __init__(self):
        super().__init__()
        self.setRange(SCOPE_AVERAGES[0], SCOPE_AVERAGES[-1])
        self.setValue(16)
        self.setSuffix("×")
        self.setKeyboardTracking(False)
        self.setToolTip("Uśrednianie sprzętowe wspólne dla aktywnych kanałów. Strzałki wybierają 1, 2, 4… 4096.")

    def stepBy(self, steps: int) -> None:
        count = self.value()
        index = bisect_right(SCOPE_AVERAGES, count) - 1 if steps > 0 else bisect_left(SCOPE_AVERAGES, count)
        self.setValue(SCOPE_AVERAGES[max(0, min(index + steps, len(SCOPE_AVERAGES) - 1))])

    def validate(self, text: str, pos: int):
        state, text, pos = super().validate(text, pos)
        if state == QValidator.State.Acceptable and self.valueFromText(text) not in SCOPE_AVERAGES:
            state = QValidator.State.Intermediate
        return state, text, pos


class NormalizedSignalAxis(pg.AxisItem):
    """Show a second scale for the same measurement curve."""

    def __init__(self):
        self.baseline, self.span = 0.0, 1.0
        super().__init__("right")
        self.setLabel("Sygnał norm.")
        self.enableAutoSIPrefix(False)
        self.setPen("#686874")
        self.setTextPen("#454550")
        self.setToolTip("S / max(S) dla danych nieujemnych. Przy wartościach ujemnych minimum odpowiada 0, a maksimum 1.")

    def linkedViewChanged(self, view, newRange=None):
        low, high = view.viewRange()[1] if newRange is None else newRange
        if view.yInverted():
            low, high = high, low
        self.setRange((low - self.baseline) / self.span, (high - self.baseline) / self.span)

    def set_signal_range(self, minimum, maximum, *, reset_view=False):
        low, high = (0.0, 1.0) if reset_view else self.range
        self.baseline = min(0.0, minimum)
        self.span = (maximum - self.baseline) or 1.0
        view = self.linkedView()
        view.setYRange(self.baseline + low * self.span, self.baseline + high * self.span,
                       padding=0.025 if reset_view else 0)
        self.linkedViewChanged(view)


class MainWindow(QMainWindow):
    """Operator configuration, sequence preview, raw records and acquisition."""

    MODES = ("CW ODMR", "Pulsed ODMR", "T1", "T2 echo", "Rabi")
    MONITOR_LABELS = {3: "CH3 · Antena", 4: "CH4 · MODULATION OUT"}

    def __init__(self, demo_mode: bool = False) -> None:
        super().__init__()
        resource_root = Path(sys._MEIPASS) if getattr(sys, "frozen", False) else Path(__file__).resolve().parents[3]
        self.setWindowIcon(QIcon(str(resource_root / "ui" / "icon.jpg")))
        # Keep native spinbox arrows and dialogs readable even on a dark Windows desktop.
        palette = self.palette()
        for role in (QPalette.ColorRole.Text, QPalette.ColorRole.WindowText, QPalette.ColorRole.ButtonText):
            palette.setColor(role, QColor("#17253d"))
        palette.setColor(QPalette.ColorRole.Base, QColor("#ffffff"))
        palette.setColor(QPalette.ColorRole.Button, QColor("#e2eaf5"))
        self.setPalette(palette)
        self.demo = None
        self.acquisition = None
        self.magnetics = None
        self.interpretation = None
        self.workspace_tabs = None
        self.setWindowTitle("NV Lab — stanowisko magnetometru | OFFLINE")
        self.resize(1360, 900)
        self.setMinimumSize(1000, 700)
        self.setStyleSheet(STYLE)
        self.last_sequences = ()

        root = QWidget()
        root.setObjectName("root")
        self.setCentralWidget(root)
        layout = QVBoxLayout(root)
        layout.setContentsMargins(0, 0, 0, 12)
        self.status = QLabel(
            "○ SYSTEM: OFFLINE  │  ○ Pulse Streamer: niepołączony  │  "
            "○ SG386: niepołączony  │  ○ Oscyloskop: niepołączony"
        )
        self.status.setObjectName("status")
        self.status.setWordWrap(True)
        header = QWidget()
        header.setObjectName("header")
        header_layout = QHBoxLayout(header)
        header_layout.setContentsMargins(0, 0, 16, 0)
        header_layout.addWidget(self.status, 1)
        self.environment = QComboBox()
        self.environment.addItem("Symulator urządzeń", True)
        self.environment.addItem("Stanowisko — sprzęt", False)
        self.environment.setToolTip("Wybór sprzętu nie otwiera połączeń. Połączenie dopiero po START lub teście.")
        header_layout.addWidget(self.environment)
        if demo_mode:
            self.settings_button = QPushButton("Ustawienia")
            self.settings_button.setObjectName("settings")
            header_layout.addWidget(self.settings_button)
        layout.addWidget(header)
        splitter = QSplitter(Qt.Orientation.Vertical)
        body_widget = QWidget()
        body = QHBoxLayout(body_widget)
        body.setContentsMargins(20, 12, 20, 4)
        body.setSpacing(20)
        splitter.addWidget(body_widget)
        self.console = DiagnosticsConsole(self)
        self.console.demo_mode = demo_mode
        splitter.addWidget(self.console)
        splitter.setChildrenCollapsible(False)
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 1)
        splitter.setSizes([670, 180])
        if demo_mode:
            layout.addWidget(splitter, 1)
        else:
            self.workspace_tabs = QTabWidget()
            self.workspace_tabs.tabBar().setObjectName("workspaceNavigation")
            self.workspace_tabs.addTab(splitter, "Pomiary")
            layout.addWidget(self.workspace_tabs, 1)
        self.device_test_status = {"sg386": "nietestowany", "scope": "nietestowany"}
        self.console.test_status.connect(self._update_test_status)

        left = QVBoxLayout()
        body.addLayout(left, 3)
        self.tabs = QTabWidget()
        self.measurement_plot = self._plot("Brak danych pomiarowych", "Częstotliwość", "MHz")
        self.measurement_plot.setLabel("left", "Sygnał", units="V")
        self.normalized_axis = NormalizedSignalAxis()
        self.measurement_plot.getPlotItem().setAxisItems({"right": self.normalized_axis})
        self.measurement_plot.showAxis("right")
        if demo_mode:
            self.tabs.addTab(self.measurement_plot, "Pomiar")
        else:
            measurement_splitter = QSplitter(Qt.Orientation.Vertical)
            measurement_splitter.addWidget(self.measurement_plot)
            self.monitor_splitter = QSplitter(Qt.Orientation.Horizontal)
            self.photodiode_plot = self._plot("CH2 · Fotodioda", "Czas", "s")
            self.photodiode_curve = self.photodiode_plot.plot(pen=pg.mkPen("#218367", width=2))
            self.monitor_plots = {}
            self.monitor_curves = {}
            self.monitor_panels = {}
            self.monitor_titles = {}
            self.monitor_averages = []
            for channel, color in ((3, "#2468ad"), (4, "#ad4078")):
                plot = self._plot(self.MONITOR_LABELS[channel], "Czas", "s")
                self.monitor_plots[channel] = plot
                self.monitor_curves[channel] = plot.plot(pen=pg.mkPen(color, width=2))
            for index, (channel, plot) in enumerate(((None, self.photodiode_plot), *self.monitor_plots.items())):
                plot.setLabel("left", "Napięcie", units="V")
                plot.getAxis("bottom").enableAutoSIPrefix(True)
                plot.setTitle("")
                panel = QWidget()
                panel_layout = QVBoxLayout(panel)
                panel_layout.setContentsMargins(0, 0, 0, 0)
                panel_layout.setSpacing(0)
                toolbar = QHBoxLayout()
                toolbar.setContentsMargins(0, 0, 6, 0)
                monitor_title = QLabel("CH2 · Fotodioda" if channel is None else self.MONITOR_LABELS[channel])
                monitor_title.setStyleSheet("font-weight:600; color:#405577; padding-left:5px;")
                monitor_title.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
                self.monitor_titles[channel] = monitor_title
                toolbar.addWidget(monitor_title, 1)
                toolbar.addWidget(QLabel("AVER"))
                averages = ScopeAverageSpinBox()
                averages.setFixedWidth(86)
                averages.setStyleSheet("min-height: 24px;")
                toolbar.addWidget(averages)
                panel_layout.addLayout(toolbar)
                panel_layout.addWidget(plot, 1)
                self.monitor_panels[channel] = panel
                self.monitor_averages.append(averages)
                self.monitor_splitter.addWidget(panel)
                self.monitor_splitter.setStretchFactor(index, 1)
            self.monitor_splitter.setChildrenCollapsible(False)
            self.monitor_splitter.setSizes([200, 200, 200])
            measurement_splitter.addWidget(self.monitor_splitter)
            measurement_splitter.setStretchFactor(0, 3)
            measurement_splitter.setStretchFactor(1, 2)
            measurement_splitter.setChildrenCollapsible(False)
            measurement_splitter.setSizes([230, 190])
            self.tabs.addTab(measurement_splitter, "Pomiar")
        self.sequence_plot = self._plot("Harmonogram wyjść Pulse Streamera", "Czas", "µs")
        self.sequence_plot.setMouseEnabled(x=True, y=False)
        if not demo_mode:
            sequence_axis = self.sequence_plot.getAxis('left')
            sequence_axis.setWidth(104)
            sequence_axis.setStyle(textFillLimits=[(0, 1.0)])
        sequence_page=QWidget()
        sequence_layout=QVBoxLayout(sequence_page);sequence_layout.setContentsMargins(0,0,0,0)
        sequence_toolbar=QHBoxLayout();sequence_toolbar.addStretch()
        self.sequence_mw_button = QPushButton('Zbliż MW / I')
        self.sequence_mw_button.clicked.connect(lambda: self.zoom_sequence('mw'))
        self.sequence_readout_button = QPushButton('Zbliż trigger i odczyt')
        self.sequence_readout_button.clicked.connect(lambda: self.zoom_sequence('readout'))
        for button in (self.sequence_mw_button, self.sequence_readout_button):
            button.setEnabled(False)
            button.setVisible(not demo_mode)
            sequence_toolbar.addWidget(button)
        self.sequence_autoscale_button=QPushButton('Cała sekwencja')
        self.sequence_autoscale_button.setToolTip('Pokaż cały harmonogram i wszystkie kanały po przybliżeniu wykresu.')
        self.sequence_autoscale_button.clicked.connect(self.autoscale_sequence)
        sequence_toolbar.addWidget(self.sequence_autoscale_button)
        sequence_layout.addLayout(sequence_toolbar);sequence_layout.addWidget(self.sequence_plot,1)
        self.tabs.addTab(sequence_page, "Sekwencja")
        self.waveform_plot = self._plot("Ostatnie surowe odczyty obu faz", "Czas", "s")
        self.waveform_plot.setLabel("left", "Fotodetektor", units="V")
        self.waveform_plot.getAxis("bottom").enableAutoSIPrefix(True)
        self.waveform_plot.addLegend()
        waveform_page = QWidget()
        waveform_layout = QVBoxLayout(waveform_page)
        waveform_layout.setContentsMargins(0, 0, 0, 0)
        waveform_controls = QHBoxLayout()
        self.signal_scale = number(0.001, 10000, 100, "mV", 3)
        self.signal_scale.setToolTip("Zakres osi Y surowego wykresu w aplikacji.")
        waveform_controls.addWidget(QLabel("Zakres podglądu ±"))
        waveform_controls.addWidget(self.signal_scale)
        waveform_controls.addStretch()
        waveform_layout.addLayout(waveform_controls)
        waveform_layout.addWidget(self.waveform_plot, 1)
        self.tabs.addTab(waveform_page, "Surowe dane")
        if not demo_mode:
            live_page = QWidget()
            live_layout = QVBoxLayout(live_page)
            live_controls = QHBoxLayout()
            self.live_scope_start = QPushButton("Włącz podgląd")
            self.live_scope_stop = QPushButton("Zatrzymaj podgląd")
            self.live_scope_stop.setEnabled(False)
            live_controls.addWidget(self.live_scope_start)
            live_controls.addWidget(self.live_scope_stop)
            live_controls.addStretch()
            live_layout.addLayout(live_controls)
            self.live_scope_channel = QComboBox()
            for channel, label in enumerate(("CH1 · Trigger (4 V/div)", "CH2 · Fotodioda (50 mV/div)",
                                             "CH3 · Antena (50 mV/div)", "CH4 · MODULATION OUT (200 mV/div)"), 1):
                self.live_scope_channel.addItem(label, channel)
            live_controls.insertWidget(0, self.live_scope_channel)
            self.live_scope_vertical = QWidget()
            vertical_layout = QFormLayout(self.live_scope_vertical)
            vertical_layout.setContentsMargins(0, 0, 0, 0)
            self.live_scope_manual = QCheckBox("Ustaw ręcznie przy włączeniu podglądu")
            self.live_scope_scale = number(0.001, 1000, 0.050, "V/div", 3)
            self.live_scope_channel.currentIndexChanged.connect(
                lambda index: self.live_scope_scale.setValue((4, 0.050, 0.050, 0.200)[index])
            )
            self.live_scope_offset = number(-1000, 1000, 0, "V", 3)
            self.live_scope_offset.setToolTip("Napięcie na środku ekranu oscyloskopu.")
            vertical_layout.addRow(self.live_scope_manual)
            for label, field in (("Skala pionowa", self.live_scope_scale),
                                 ("Środek ekranu", self.live_scope_offset)):
                vertical_layout.addRow(label, field)
                field.setEnabled(False)
                self.live_scope_manual.toggled.connect(field.setEnabled)
            live_layout.addWidget(self.live_scope_vertical)
            self.live_scope_ramp_panel = QWidget()
            ramp_layout = QHBoxLayout(self.live_scope_ramp_panel)
            ramp_layout.setContentsMargins(0, 0, 0, 0)
            self.live_scope_ramp = QPushButton("Rampa SG386 na CH4")
            self.live_scope_ramp_rate = number(1, 120, 5, "Hz", 2)
            self.live_scope_ramp_rf = QCheckBox("Włącz RF typu N")
            self.live_scope_ramp_rf.setToolTip("Używa mocy RF ustawionej w panelu pomiaru i kieruje RF na antenę przez D1.")
            ramp_layout.addWidget(self.live_scope_ramp)
            ramp_layout.addWidget(self.live_scope_ramp_rate)
            ramp_layout.addWidget(self.live_scope_ramp_rf)
            ramp_layout.addStretch()
            live_layout.addWidget(self.live_scope_ramp_panel)
            self.live_scope_status = QLabel("Włącz podgląd, aby sprawdzić sygnał i zakres.")
            self.live_scope_status.setWordWrap(True)
            live_layout.addWidget(self.live_scope_status)
            self.live_scope_plot = self._plot("", "Czas", "s")
            self.live_scope_plot.getAxis("bottom").enableAutoSIPrefix(True)
            self.live_scope_plot.setLabel("left", "Napięcie", units="V")
            self.live_scope_curve = self.live_scope_plot.plot(pen=pg.mkPen("#2468d9", width=2))
            live_layout.addWidget(self.live_scope_plot, 1)
            self.tabs.addTab(live_page, "Oscyloskop na żywo")
        self.help_panel=HelpPanel(self)
        self.tabs.addTab(self.help_panel,'Sprzęt')
        left.addWidget(self.tabs, 1)
        self.notice = QLabel("Pomiar OFFLINE · Testy komunikacji dostępne w konsoli poniżej.")
        self.notice.setObjectName("notice")
        self.notice.setWordWrap(True)
        left.addWidget(self.notice)
        self.progress = QProgressBar()
        self.progress.setRange(0, 100)
        self.progress.setValue(0)
        left.addWidget(self.progress)
        self.metrics = QLabel("NV LAB · CW ODMR · Wybierz zakres częstotliwości i uruchom pomiar.")
        self.metrics.setWordWrap(True)
        self.metrics.setStyleSheet("color:#405577; padding:6px; font-weight:600;")
        left.addWidget(self.metrics)
        modes = QHBoxLayout()
        self.mode_buttons = []
        for index, title in enumerate(self.MODES):
            button = QPushButton(title)
            button.setCheckable(True)
            button.clicked.connect(lambda checked=False, i=index: self.set_mode(i))
            self.mode_buttons.append(button)
            modes.addWidget(button)
        left.addLayout(modes)

        panel = QWidget()
        panel.setMinimumWidth(310)
        right = QVBoxLayout(panel)
        right.setContentsMargins(0, 0, 8, 0)
        common = QFormLayout()
        self.common_form = common
        self.power = number(-50, -10, -10, "dBm", 1)
        self.frequency = number(2000, 3000, 2870, "MHz", 6)
        common.addRow("Moc RF", self.power)
        common.addRow("Częstotliwość RF", self.frequency)
        right.addLayout(common)
        self.scope_range_button = QPushButton()
        self.scope_range_button.setCheckable(True)
        right.addWidget(self.scope_range_button)
        self.scope_range_controls = QWidget()
        scope_form = QFormLayout(self.scope_range_controls)
        scope_form.setContentsMargins(0, 0, 0, 0)
        self.cw_scope_manual = QCheckBox("Ustaw zakres fotodiody przy START")
        self.cw_scope_manual.setChecked(True)
        self.cw_scope_scale = number(0.001, 1000, 0.050, "V/div", 3)
        self.cw_scope_offset = number(-1000, 1000, 0, "V", 3)
        scope_form.addRow(self.cw_scope_manual)
        scope_form.addRow("Skala CH2", self.cw_scope_scale)
        scope_form.addRow("Pozycja CH2", self.cw_scope_offset)
        for field in (self.cw_scope_scale, self.cw_scope_offset):
            self.cw_scope_manual.toggled.connect(field.setEnabled)
            field.valueChanged.connect(self._update_scope_range_summary)
        self.cw_scope_manual.toggled.connect(self._update_scope_range_summary)
        self.scope_range_button.toggled.connect(self.scope_range_controls.setVisible)
        self._update_scope_range_summary()
        right.addWidget(self.scope_range_controls)
        self.scope_range_controls.hide()
        self.mode_fields = QStackedWidget()
        right.addWidget(self.mode_fields)
        self.odmr_ranges = []
        for index in range(2):
            page = QWidget()
            fields = QVBoxLayout(page)
            fields.setContentsMargins(0, 0, 0, 0)
            fields.addWidget(section(self.MODES[index]))
            form = QFormLayout()
            low = number(2000, 3000, 2800, "MHz", 6)
            high = number(2000, 3000, 2940, "MHz", 6)
            self.odmr_ranges.append((low, high))
            form.addRow("Częstotliwość od", low)
            form.addRow("Częstotliwość do", high)
            if index == 0:
                low.setValue(2820)
                high.setValue(2920)
                self.cw_points = QSpinBox()
                self.cw_points.setRange(2, 10001)
                self.cw_points.setValue(101)
                self.cw_averages = QSpinBox()
                self.cw_averages.setRange(1, 1000)
                self.cw_averages.setValue(1)
                self.cw_scope_averages = ScopeAverageSpinBox()
                self.cw_settling = number(0, 10000, 20, "ms", 1)
                self.cw_samples = QSpinBox()
                self.cw_samples.setRange(100, 1000)
                self.cw_samples.setValue(1000)
                form.addRow("Punkty sweepu", self.cw_points)
                form.addRow("Odczyty na punkt", self.cw_averages)
                form.addRow("Uśrednianie oscyloskopu", self.cw_scope_averages)
                form.addRow("Czas ustalania", self.cw_settling)
                form.addRow("Próbki / przebieg", self.cw_samples)
                self.cw_reference = QCheckBox("Referencja RF OFF / ON")
                self.cw_reference.setChecked(True)
                form.addRow(self.cw_reference)
            fields.addLayout(form)
            if index == 1:
                pulse = QFormLayout()
                self.pulsed_pi=number(3,1e6,1000,"ns",0)
                self.pulsed_points=QSpinBox();self.pulsed_points.setRange(2,1001);self.pulsed_points.setValue(61)
                self.pulsed_averages = ScopeAverageSpinBox()
                pulse.addRow("π (do kalibracji)",self.pulsed_pi)
                pulse.addRow("Punkty",self.pulsed_points)
                pulse.addRow("Uśrednianie oscyloskopu", self.pulsed_averages)
                fields.addLayout(pulse)
            note = QLabel("CW: laser ciągły, zmiana częstotliwości, świeży odczyt RF OFF/ON. "
                          "Kontrast = (OFF − ON) / OFF. STOP wyłącza RF i bramki." if index == 0 else
                          "Impulsowe ODMR: sweep częstotliwości, cykle bez/z π, trigger D0 → CH1. "
                          "Ustaw czasy i okna; π wymaga kalibracji.")
            note.setWordWrap(True)
            fields.addWidget(note)
            fields.addStretch()
            self.mode_fields.addWidget(page)

        t1_page = QWidget()
        t1 = QVBoxLayout(t1_page)
        t1.setContentsMargins(0, 0, 0, 0)
        t1.addWidget(section("T1"))
        form = QFormLayout()
        self.pi_duration = number(0, 1e6, 100, "ns", 0)
        self.tau_start = number(0, 1e6, 100, "µs")
        self.tau_stop = number(0, 1e6, 1000, "µs")
        form.addRow("π pulse duration", self.pi_duration)
        form.addRow("Start τ", self.tau_start)
        form.addRow("Stop τ", self.tau_stop)
        t1.addLayout(form)
        t1.addWidget(section("Pomiar"))
        form = QFormLayout()
        self.points = QSpinBox()
        self.points.setRange(2, 1001)
        self.points.setValue(50)
        self.averages = ScopeAverageSpinBox()
        form.addRow("Punkty", self.points)
        form.addRow("Uśrednianie oscyloskopu", self.averages)
        t1.addLayout(form)
        self.reference = QCheckBox("Ref. subtraction")
        self.reference.setChecked(True)
        self.reference.setToolTip("Silnik impulsowy mierzy obie fazy i odejmuje znormalizowane odczyty.")
        t1.addWidget(self.reference)
        self.reference.setVisible(demo_mode)
        t1.addWidget(section("Podgląd pojedynczego punktu"))
        form = QFormLayout()
        self.preview_tau = QComboBox()
        self.preview_tau.addItems(("Start τ", "Stop τ"))
        form.addRow("Punkt", self.preview_tau)
        t1.addLayout(form)
        self.advanced_button = QPushButton("Pokaż czasy i polaryzację TTL ▾")
        self.advanced_button.setCheckable(True)
        t1.addWidget(self.advanced_button)
        advanced = QWidget()
        advanced_layout = QVBoxLayout(advanced)
        advanced_layout.setContentsMargins(0, 0, 0, 0)
        form = QFormLayout()
        self.initialization = number(0.001, 1e6, 2000, "µs")
        self.readout = number(0.001, 1e6, 2000, "µs")
        self.trigger = number(1, 1e9, 300, "ns", 0)
        self.delay = number(0, 1e9, 500, "ns", 0)
        form.addRow("Inicjalizacja", self.initialization)
        form.addRow("Odczyt", self.readout)
        form.addRow("Trigger", self.trigger)
        form.addRow("Guard I/Q", self.delay)
        advanced_layout.addLayout(form)
        self.active_high = QCheckBox("Laser aktywny stanem wysokim")
        self.active_high.setToolTip("Robocza polaryzacja TTL do podglądu; wymaga sprawdzenia w laboratorium.")
        advanced_layout.addWidget(self.active_high)
        t1.addWidget(advanced)
        advanced.hide()
        self.advanced_button.toggled.connect(advanced.setVisible)
        self.advanced_button.setVisible(demo_mode)
        self.mode_fields.addWidget(t1_page)
        echo_page=QWidget()
        echo_layout=QVBoxLayout(echo_page)
        echo_layout.addWidget(section("T2 · echo Hahna"))
        echo_form=QFormLayout();echo_layout.addLayout(echo_form)
        self.echo_pi=number(3,1e6,100,"ns",0)
        self.echo_pi2=number(3,1e6,50,"ns",0)
        self.echo_start=number(0,1e6,5,"µs")
        self.echo_stop=number(0,1e6,200,"µs")
        self.echo_points=QSpinBox();self.echo_points.setRange(2,1001);self.echo_points.setValue(41)
        self.echo_averages = ScopeAverageSpinBox()
        for label,field in (("π (kalibracja)",self.echo_pi),("π/2 (kalibracja)",self.echo_pi2),
            ("Start t = 2τ",self.echo_start),("Stop t = 2τ",self.echo_stop),
            ("Punkty",self.echo_points),("Uśrednianie oscyloskopu",self.echo_averages)):
            echo_form.addRow(label,field)
            field.valueChanged.connect(self.invalidate_preview)
        echo_note=QLabel("π/2 — τ — π — τ — ±π/2. Oś: łączny czas swobodnej ewolucji 2τ, bez impulsów. "
                        "Referencja zmienia fazę ostatniego π/2 o 180°. Wymaga zewnętrznego I/Q i kalibracji obu impulsów.")
        echo_note.setWordWrap(True);echo_layout.addWidget(echo_note);echo_layout.addStretch()
        self.mode_fields.addWidget(echo_page)
        rabi_page = QWidget()
        rabi_form = QFormLayout(rabi_page)
        self.rabi_start = number(3, 1e6, 8, "ns", 0)
        self.rabi_stop = number(3, 1e6, 3000, "ns", 0)
        self.rabi_points = QSpinBox()
        self.rabi_points.setRange(2, 1001)
        self.rabi_points.setValue(51)
        self.rabi_averages = ScopeAverageSpinBox()
        for label, field in (("Impuls MW od", self.rabi_start), ("Impuls MW do", self.rabi_stop),
                             ("Punkty", self.rabi_points), ("Uśrednianie oscyloskopu", self.rabi_averages)):
            rabi_form.addRow(label, field)
        self.mode_fields.addWidget(rabi_page)
        self.scope_averages_by_mode = (self.cw_scope_averages, self.pulsed_averages, self.averages,
                                       self.echo_averages, self.rabi_averages)
        if not demo_mode:
            self.mode_fields.currentChanged.connect(self._sync_monitor_averages)
            for field in self.scope_averages_by_mode:
                field.valueChanged.connect(self._sync_monitor_averages)
            for field in self.monitor_averages:
                field.valueChanged.connect(self._set_monitor_averages)
            self.scan_menu = self.menuBar().addMenu("Skanowanie")
            for index, label in enumerate(("Częstotliwość · CW ODMR", "Częstotliwość · Pulsed ODMR",
                                           "Czas relaksacji τ · T1", "Czas 2τ · echo Hahna",
                                           "Szerokość impulsu MW · Rabi")):
                action = self.scan_menu.addAction(label)
                action.triggered.connect(lambda checked=False, i=index: self.set_mode(i))
            self.scan_menu.addSeparator()
            self.field_scan_action = self.scan_menu.addAction("Pole magnetyczne · kampania HMP4040…")
            self.analysis_menu = self.menuBar().addMenu("Analiza")
            self.fit_last_action = self.analysis_menu.addAction("Dopasuj ostatni pomiar")
            self.fit_last_action.setEnabled(False)
            self.fit_file_action = self.analysis_menu.addAction("Dopasuj z pliku JSON…")

        self.preview_button = QPushButton("PODGLĄD SEKWENCJI")
        self.preview_button.setObjectName("preview")
        self.preview_button.clicked.connect(self.show_preview)
        self.feedback = QLabel("Ustaw parametry i wybierz PODGLĄD T1.")
        self.feedback.setObjectName("feedback")
        self.feedback.setWordWrap(True)
        actions = QHBoxLayout()
        self.start_button = QPushButton("START")
        self.stop_button = QPushButton("STOP")
        self.save_button = QPushButton("SAVE")
        self.start_button.setObjectName("start")
        self.stop_button.setObjectName("stop")
        self.save_button.setObjectName("save")
        for button in (self.start_button, self.stop_button, self.save_button):
            button.setEnabled(False)
            button.setToolTip("Niedostępne w wersji offline: brak akwizycji i danych pomiarowych.")
            actions.addWidget(button)
        right.addStretch()
        scroll = QScrollArea()
        scroll.setMinimumWidth(340)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidget(panel)
        sidebar = QVBoxLayout()
        sidebar.addWidget(scroll, 1)
        sidebar.addWidget(self.preview_button)
        self.pulse_settings_button=QPushButton("Czasy / okna / kalibracja π")
        sidebar.addWidget(self.pulse_settings_button)
        if not demo_mode:
            self.monitor_enabled = QCheckBox("Pokaż przebiegi w pomiarze")
            self.monitor_enabled.setChecked(True)
            sidebar.addWidget(self.monitor_enabled)
        sidebar.addWidget(self.feedback)
        sidebar.addLayout(actions)
        body.addLayout(sidebar, 1)

        self.signal_scale.valueChanged.connect(self._set_signal_scale)
        for box in (self.pi_duration, self.tau_start, self.tau_stop, self.initialization,
                    self.readout, self.trigger, self.delay, self.points, self.averages):
            box.valueChanged.connect(self.invalidate_preview)
        self.preview_tau.currentIndexChanged.connect(self.invalidate_preview)
        self.active_high.toggled.connect(self.invalidate_preview)
        self.reference.toggled.connect(self.invalidate_preview)
        self._set_signal_scale()
        self.set_mode(2)
        logger.info("Interfejs gotowy. Urządzenia łączone tylko na żądanie; bez automatycznego START.")
        if demo_mode:
            from nv_lab.ui.demo import DemoController
            self.demo = DemoController(self)
            self.environment.setEnabled(False)
            self.pulse_settings_button.hide()
            self.mode_buttons[3].hide()
            self.mode_buttons[4].hide()
        else:
            from nv_lab.ui.acquisition import CWController
            self.acquisition = CWController(self)
            self.set_mode(0)
        for spin in self.findChildren(QAbstractSpinBox):
            if not isinstance(spin, ScopeAverageSpinBox) and not spin.property("keepArrows"):
                spin.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)

    def _sync_monitor_averages(self, *_args):
        count = self.scope_averages_by_mode[self.mode_fields.currentIndex()].value()
        for field in self.monitor_averages:
            with QSignalBlocker(field):
                field.setValue(count)

    def set_monitor_title(self, channel, title, status=""):
        label = self.monitor_titles[channel]
        clipped = "obcięty" in status.lower()
        failure = bool(status) and not status.startswith(("Punkt", "Oczekiwanie"))
        label.setText(title + (" · obcięty" if clipped else " · brak danych" if failure else ""))
        label.setToolTip(f"{title} — {status}" if status else title)
        color = "#bd3c4a" if clipped or failure else "#405577"
        label.setStyleSheet(f"font-weight:600; color:{color}; padding-left:5px;")

    def _set_monitor_averages(self, count):
        self.scope_averages_by_mode[self.mode_fields.currentIndex()].setValue(count)

    def _update_scope_range_summary(self, *_args):
        if self.cw_scope_manual.isChecked():
            scale = self.cw_scope_scale.value() * 1000
            offset = self.cw_scope_offset.value() * 1000
            self.scope_range_button.setText(f"Zakres CH2 · {scale:g} mV/div · {offset:g} mV")
        else:
            self.scope_range_button.setText("Zakres CH2 z oscyloskopu")

    def _update_test_status(self, device: str, state: str):
        self.help_panel.diagnostic(device,state,self.demo is not None or bool(self.environment.currentData()))
        if self.demo is not None:
            self.demo.update_status(f"{device}: {state}")
            return
        if self.acquisition is not None:
            self.acquisition._status(f"{'SG386' if device == 'sg386' else 'Oscyloskop'}: {state}")
            return
        self.device_test_status[device] = state
        self.status.setText(
            "○ SYSTEM: POMIAR OFFLINE  │  ○ Pulse Streamer: niepołączony  │  "
            f"SG386: {self.device_test_status['sg386']}  │  "
            f"Oscyloskop: {self.device_test_status['scope']}"
        )

    def closeEvent(self, event):
        if self.acquisition is not None and not self.acquisition.request_close():
            event.ignore()
            return
        magnetics_ready = self.magnetics is None or self.magnetics.request_close()
        interpretation_ready = self.interpretation is None or self.interpretation.request_close()
        if not magnetics_ready or not interpretation_ready:
            event.ignore()
            return
        if self.demo is not None:
            self.demo.stop()
        self.console.shutdown()
        super().closeEvent(event)

    @staticmethod
    def _plot(title: str, x_label: str, unit: str) -> pg.PlotWidget:
        plot = pg.PlotWidget(background="#ffffff")
        plot.setTitle(title, color="#555563", size="12pt")
        plot.setLabel("bottom", x_label, units=unit)
        plot.getAxis("bottom").enableAutoSIPrefix(False)
        plot.showGrid(x=True, y=True, alpha=0.15)
        for name in ("left", "bottom"):
            plot.getAxis(name).setPen("#686874")
            plot.getAxis(name).setTextPen("#454550")
        return plot

    def _set_signal_scale(self) -> None:
        scale_v = self.signal_scale.value() / 1000
        self.waveform_plot.setYRange(-scale_v, scale_v, padding=0)

    def clear_measurement(self):
        self.measurement_plot.clear()
        self.normalized_axis.set_signal_range(0.0, 1.0, reset_view=True)

    def set_measurement_data(self, curve, x_values, signal_values):
        curve.setData(x_values, signal_values)
        finite = [value for value in signal_values if isfinite(value)]
        if finite:
            self.normalized_axis.set_signal_range(min(finite), max(finite))

    def set_mode(self, index: int) -> None:
        if self.workspace_tabs is not None:
            self.workspace_tabs.setCurrentIndex(0)
        self.mode_fields.setCurrentIndex(index)
        self.common_form.setRowVisible(self.frequency, index >= 2 or self.demo is not None)
        for i, button in enumerate(self.mode_buttons):
            button.setChecked(i == index)
        pulsed=index>=1 if self.demo is None else index==2
        self.preview_button.setEnabled(pulsed)
        self.preview_button.setVisible(pulsed)
        self.pulse_settings_button.setVisible(index>=1 and self.demo is None)
        if index != 2:
            self.tabs.setCurrentIndex(0)
        self.tabs.setTabEnabled(1, pulsed)
        self.measurement_plot.setLabel(
            "bottom", "Czas ewolucji" if index >= 2 else "Częstotliwość",
            units="s" if index >= 2 else "Hz",
        )
        self.measurement_plot.getAxis("bottom").enableAutoSIPrefix(True)
        self.invalidate_preview()
        logger.info("Wybrano tryb %s.", self.MODES[index])
        if self.demo is not None:
            self.demo.mode_changed()
        if self.acquisition is not None:
            self.acquisition.mode_changed()

    def invalidate_preview(self, *_args) -> None:
        self.last_sequences = ()
        self.sequence_autoscale_button.setEnabled(False)
        self.sequence_mw_button.setEnabled(False)
        self.sequence_readout_button.setEnabled(False)
        self.sequence_plot.clear()
        self.feedback.setText(
            "Parametry robocze. Wybierz PODGLĄD SEKWENCJI, aby przeliczyć harmonogram."
            if self.mode_fields.currentIndex() >= 1
            else "Wybierz START. Symulator generuje dane syntetyczne; sprzęt wymaga konfiguracji."
        )

    def show_preview(self) -> None:
        """Compile the selected endpoint; never synthesize measurement values."""
        if self.acquisition is not None and self.mode_fields.currentIndex()>=1:
            self.acquisition.preview_pulsed()
            return
        self.invalidate_preview()
        try:
            start_ns = round(self.tau_start.value() * 1000)
            stop_ns = round(self.tau_stop.value() * 1000)
            if start_ns > stop_ns:
                raise ValueError("Start τ nie może być większe niż Stop τ.")
            if round(self.pi_duration.value()) > start_ns:
                raise ValueError("W obecnym kompilatorze impuls π musi być ≤ Start τ.")
            settings = T1Settings(
                initialization_ns=round(self.initialization.value() * 1000),
                pi_pulse_ns=round(self.pi_duration.value()),
                tau_ns=start_ns if self.preview_tau.currentIndex() == 0 else stop_ns,
                readout_ns=round(self.readout.value() * 1000),
                trigger_ns=round(self.trigger.value()),
                readout_delay_ns=round(self.delay.value()),
                laser_active_high=self.active_high.isChecked(),
            )
            if settings.trigger_ns > settings.readout_ns:
                raise ValueError("Trigger nie może być dłuższy niż okno odczytu.")
            sequences = [compile_t1(settings, with_pi=True)]
            if self.reference.isChecked():
                sequences.append(compile_t1(settings, with_pi=False))
        except ValueError as exc:
            self.feedback.setText(f"Błąd parametrów: {exc}")
            logger.warning("Podgląd T1 odrzucony: %s", exc)
            return

        self.last_sequences = tuple(sequences)
        self.sequence_autoscale_button.setEnabled(True)
        logger.info("Podgląd T1: tau=%d ns, cykl=%d ns, liczba cykli=%d.",
                    settings.tau_ns, sequences[0].duration_ns, len(sequences))
        tracks = [("Laser TTL", sequences[0].channels["laser"], "#27935a"),
                  ("MW π", sequences[0].channels["mw_gate"], "#297bc1"),
                  ("Trigger", sequences[0].channels["scope_trigger"], "#be7630")]
        if len(sequences) == 2:
            tracks.append(("MW referencja", sequences[1].channels["mw_gate"], "#8b66b1"))
        ticks = []
        for index, (name, pattern, color) in enumerate(tracks):
            offset = (len(tracks) - index - 1) * 2
            x, y, cursor = [], [], 0
            for duration, level in pattern:
                x.extend((cursor / 1000, (cursor + duration) / 1000))
                y.extend((offset + level, offset + level))
                cursor += duration
            self.sequence_plot.plot(x, y, pen=pg.mkPen(color, width=2))
            ticks.append((offset + 0.5, name))
        self.sequence_plot.getAxis("left").setTicks([ticks])
        self.sequence_plot.autoRange()
        self.tabs.setCurrentIndex(1)
        self.feedback.setText(
            f"Podgląd τ = {settings.tau_ns / 1000:g} µs; "
            f"cykl = {sequences[0].duration_ns / 1000:g} µs. "
            f"Laser ON = {int(settings.laser_active_high)}. "
            "To przebiegi logiczne, nie wyniki pomiaru. "
            "Dla referencji czasy lasera i triggera są identyczne."
        )

    def autoscale_sequence(self):
        if self.last_sequences:
            if self.demo is None:
                self.sequence_plot.setXRange(0, self.last_sequences[0].duration_ns / 1000, padding=.04)
            else:
                self.sequence_plot.enableAutoRange(x=True,y=True)
                self.sequence_plot.autoRange(padding=.04)

    def zoom_sequence(self, region):
        if not self.last_sequences:
            return
        seq = self.last_sequences[0]
        if region == 'mw':
            cursor = 0
            intervals = []
            for duration, voltage in seq.channels['iq_i']:
                if voltage:
                    intervals.append((cursor, cursor + duration))
                cursor += duration
            if not intervals:
                return
            start, end = intervals[0][0], intervals[-1][1]
            margin = max(300, (end - start) * .2)
            start, end = start - margin, end + margin
        else:
            start = seq.metadata['trigger_start_ns'] - 300
            end = seq.metadata['readout_start_ns'] + 2000
        self.sequence_plot.setXRange(start / 1000, end / 1000, padding=0)
