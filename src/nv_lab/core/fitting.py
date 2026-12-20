"""Fit exported measurement series in Hz, seconds and their displayed Y units."""

from collections.abc import Mapping
from dataclasses import dataclass
from itertools import product
from math import ceil, log

import numpy as np

from nv_lab.core.pulsed import FIXED_DARK_MODES, paired_contrast


@dataclass(frozen=True)
class MeasurementSeries:
    mode: str
    x: np.ndarray
    y: np.ndarray
    y_unit: str


@dataclass(frozen=True)
class CurveFit:
    x: np.ndarray
    y: np.ndarray
    parameters: dict[str, float]
    r_squared: float


def measurement_series(config, points):
    """Accept current point objects as well as previously saved JSON point records."""
    def field(point, name):
        return point[name] if isinstance(point, Mapping) else getattr(point, name)

    settings = config.get if isinstance(config, Mapping) else lambda key, default: getattr(config, key, default)
    mode = settings("mode", "CW_ODMR")
    if mode == "CW_ODMR":
        x = [field(point, "frequency_hz") for point in points]
        referenced = settings("reference", True)
        values = [field(point, "contrast" if referenced else "signal_v") for point in points]
        y = np.asarray(values, dtype=float) * (100 if referenced else 1)
        return MeasurementSeries(mode, np.asarray(x, dtype=float), y, "%" if referenced else "V")

    x = np.asarray([field(point, "x") for point in points], dtype=float)
    if mode != "PULSED_ODMR":
        x *= 1e-9
    if mode in FIXED_DARK_MODES:
        values = [paired_contrast(field(point, "reference_ratio"), field(point, "signal_ratio")) for point in points]
        return MeasurementSeries(mode, x, 100 * np.asarray(values, dtype=float), "%")
    return MeasurementSeries(mode, x, np.asarray([field(point, "difference") for point in points], dtype=float), "")


def measurement_labels(mode, referenced=True):
    if mode == "CW_ODMR":
        y_axis = ("Kontrast (OFF−ON)/OFF", "%") if referenced else ("Sygnał RF ON", "V")
        return ("Częstotliwość", "Hz"), y_axis
    if mode == "PULSED_ODMR":
        return ("Częstotliwość", "Hz"), ("Kontrast (bez π − z π) / bez π", "%")
    if mode == "RABI":
        return ("Szerokość impulsu MW", "s"), ("Kontrast (bez MW − z MW) / bez MW", "%")
    if mode == "T2":
        return ("Czas t = 2τ", "s"), ("Różnica faz 180° − 0°", "")
    return ("Czas τ", "s"), ("Różnica znormalizowana: bez π − z π", "")


def _lorentzian(x, center, log_width):
    return (1 / (1 + ((x - center) / np.exp(log_width)) ** 2),)


def _rabi(x, frequency, log_decay):
    phase = 2 * np.pi * frequency * x
    envelope = np.exp(-x / np.exp(log_decay))
    return envelope * np.cos(phase), envelope * np.sin(phase)


def _exponential(x, log_decay):
    return (np.exp(-x / np.exp(log_decay)),)


def _search(basis, x, y, grids):
    # For each trial of the nonlinear parameters, solve the offset and amplitudes
    # by linear least squares. Refine the smallest residual on locally finer grids.
    ones = np.ones_like(x)

    def evaluate(parameters):
        design = np.column_stack((ones, *basis(x, *parameters)))
        amplitudes, _, rank, _ = np.linalg.lstsq(design, y, rcond=None)
        residual = y - design @ amplitudes
        return float(residual @ residual) if rank == design.shape[1] else np.inf, parameters, amplitudes

    initial = tuple(grids)
    best = min(map(evaluate, product(*initial)), key=lambda trial: trial[0])
    spacing = np.asarray([grid[1] - grid[0] for grid in initial])
    for _ in range(5):
        local = [np.linspace(max(grid[0], value - step), min(grid[-1], value + step), 7)
                 for grid, value, step in zip(initial, best[1], spacing)]
        candidate = min(map(evaluate, product(*local)), key=lambda trial: trial[0])
        if candidate[0] < best[0]:
            best = candidate
        spacing /= 3
    return best


def fit_curve(series):
    """Fit a single resonance, damped Rabi oscillations, or exponential relaxation."""
    finite = np.isfinite(series.x) & np.isfinite(series.y)
    x, y = series.x[finite], series.y[finite]
    if len(x) < 8:
        raise ValueError("Dopasowanie wymaga co najmniej ośmiu poprawnych punktów.")
    order = np.argsort(x)
    x, y = x[order], y[order]
    if np.any(np.diff(x) <= 0):
        raise ValueError("Punkty osi poziomej muszą być różne.")
    offset, span = x[0], x[-1] - x[0]
    scaled = (x - offset) / span
    step = float(np.median(np.diff(scaled)))
    centered = y - y.mean()
    variation = float(centered @ centered)
    if variation <= 0:
        raise ValueError("Sygnał jest stały w całym zakresie.")

    if series.mode in ("CW_ODMR", "PULSED_ODMR"):
        basis = _lorentzian
        grids = (np.linspace(step/2, 1-step/2, min(2*len(x), 81)), np.linspace(log(step/2), 0, 15))
    elif series.mode == "RABI":
        basis = _rabi
        max_frequency = 0.25 / step
        if max_frequency <= 1:
            raise ValueError("Zbyt rzadkie próbkowanie do wyznaczenia okresu Rabiego.")
        grids = (np.linspace(1, max_frequency, max(9, ceil(5 * max_frequency))),
                 np.linspace(log(2*step), log(10), 12))
    elif series.mode in ("T1", "T2"):
        basis = _exponential
        grids = (np.linspace(log(step), log(10), 48),)
    else:
        raise ValueError("Brak modelu dla tego trybu pomiaru.")

    rss, nonlinear, amplitudes = _search(basis, scaled, y, grids)
    # Require evidence for the additional parameters compared with a constant.
    penalty = (len(nonlinear) + len(amplitudes) - 1) * log(len(x))
    if not np.isfinite(rss) or len(x) * log(max(rss / variation, np.finfo(float).tiny)) + penalty >= 0:
        raise ValueError("W tym zakresie punkty nie wyznaczają modelu lepiej niż stały poziom.")

    if basis is _lorentzian:
        center, width = nonlinear
        parameters = {"center_hz": float(offset + center*span), "fwhm_hz": float(2*np.exp(width)*span),
                      "height": float(amplitudes[1])}
    elif basis is _rabi:
        frequency, decay = nonlinear
        if frequency < 1.005 or frequency > 0.995 * grids[0][-1]:
            raise ValueError("Okres Rabiego wypada na granicy zakresu. Potrzebny dłuższy lub gęstszy skan.")
        parameters = {"rabi_hz": float(frequency/span), "pi_s": float(span/(2*frequency)),
                      "decay_s": float(np.exp(decay)*span)}
    else:
        decay = nonlinear[0]
        if decay <= grids[0][0] + 0.005 or decay >= grids[0][-1] - 0.005:
            raise ValueError("Czas zaniku wypada na granicy dopasowania. Zmień zakres czasów pomiaru.")
        parameters = {"decay_s": float(np.exp(decay)*span)}

    dense = np.linspace(0, 1, 600)
    fitted = np.column_stack((np.ones_like(dense), *basis(dense, *nonlinear))) @ amplitudes
    if basis is _rabi:
        first_period = np.flatnonzero(dense <= 1/nonlinear[0])
        peak = int(first_period[np.argmax(fitted[first_period])])
        if first_period[0] < peak < first_period[-1]:
            parameters["first_peak_s"] = float(offset + span*dense[peak])
    return CurveFit(offset + span*dense, fitted, parameters, float(1 - rss/variation))
