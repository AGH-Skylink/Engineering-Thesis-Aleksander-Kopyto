"""Magnetic field analysis and the three-coil supply controls."""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QSplitter, QHBoxLayout, QWidget

from nv_lab.ui.coil_panel import CoilsPanel
from nv_lab.ui.spectrum_panel import SpectrumPanel


class MagneticsPanel(QWidget):
    def __init__(self, station, settings, simulated, output_dir, parent=None):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        splitter = QSplitter(Qt.Orientation.Horizontal)
        self.spectrum = SpectrumPanel(output_dir)
        self.coils = CoilsPanel(station, settings, simulated)
        self.spectrum.setMinimumWidth(530)
        self.coils.setMinimumWidth(350)
        splitter.addWidget(self.spectrum)
        splitter.addWidget(self.coils)
        splitter.setChildrenCollapsible(False)
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 2)
        splitter.setSizes([780, 460])
        layout.addWidget(splitter)

    @property
    def busy(self):
        return self.coils.busy

    def configure(self, station, settings, simulated, output_dir):
        self.coils.configure(station, settings, simulated)
        self.spectrum.output_dir = output_dir

    def set_measurement_running(self, running):
        self.coils.set_measurement_running(running)

    def accept_run(self, run):
        self.spectrum.accept_run(run)

    def snapshot(self):
        return self.coils.snapshot()

    def request_close(self):
        spectrum_ready = self.spectrum.request_close()
        coils_ready = self.coils.request_close()
        return spectrum_ready and coils_ready
