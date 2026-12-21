"""Review a measured curve and its fitted parameters without opening hardware."""

import logging

import pyqtgraph as pg
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QDialogButtonBox, QLabel, QVBoxLayout

from nv_lab.campaign_analysis import analyze_series
from nv_lab.core.fitting import fit_curve, measurement_labels

logger = logging.getLogger(__name__)


class FitDialog(QDialog):
    def __init__(self, series, title, parent):
        super().__init__(parent)
        self.setWindowTitle(f"Analiza — {title}")
        self.resize(960, 600)
        layout = QVBoxLayout(self)
        x_axis, y_axis = measurement_labels(series.mode, referenced=series.y_unit == "%")
        plot = parent._plot(title, *x_axis)
        plot.getAxis("bottom").enableAutoSIPrefix(True)
        plot.setLabel("left", y_axis[0], units=y_axis[1])
        plot.addLegend()
        plot.plot(series.x, series.y, pen=None, symbol="o", symbolSize=5,
                  symbolBrush="#2468d9", symbolPen=None, name="Odczytane punkty")
        layout.addWidget(plot, 1)
        summary = QLabel()
        summary.setWordWrap(True)
        summary.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(summary)
        try:
            self.fit = analyze_series(series, detailed_rabi=True) if series.mode == "RABI" else fit_curve(series)
        except (ValueError, RuntimeError) as exc:
            self.fit = None
            summary.setText(str(exc))
        else:
            plot.plot(self.fit.x, self.fit.y, pen=pg.mkPen("#e47830", width=2), name="Dopasowanie")
            summary.setText(self._summary(series))
            logger.info("Dopasowanie %s · %s", series.mode, summary.text())
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.button(QDialogButtonBox.StandardButton.Close).setText("Zamknij")
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _summary(self, series):
        p = self.fit.parameters
        if "center_hz" in p:
            unit = "p.p." if series.y_unit == "%" else series.y_unit
            text = (f"Pojedyncza linia Lorentza · f₀ = {p['center_hz']/1e6:.4f} MHz · "
                    f"FWHM = {p['fwhm_hz']/1e6:.3f} MHz · amplituda = {p['height']:.4g} {unit}")
        elif "components" in p:
            frequencies = " / ".join(f"{component['frequency_mhz']:.3f}" for component in p["components"])
            text = (f"{self.fit.model} · częstości: {frequencies} MHz · "
                    f"½ okresu dominującego = {p['pi_half_period_ns']:.1f} ns")
            if p["first_max_ns"] is not None:
                text += f" · maksimum pierwszego cyklu = {p['first_max_ns']:.1f} ns"
        else:
            text = f"Zanik wykładniczy · {series.mode} = {p['decay_s']*1e6:.4g} µs"
        return f"{text} · R² = {self.fit.r_squared:.4f}"
