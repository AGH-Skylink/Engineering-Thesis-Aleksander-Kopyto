"""ODMR resonance fitting and low-field NV Zeeman magnetometry.

Frequencies are in MHz here, fields in mT. The fitted lines are measured
resonances. Assigning them to NV orientations is a separate physical input.
"""

from dataclasses import dataclass
import math

import numpy as np
from scipy.ndimage import gaussian_filter1d
from scipy.optimize import least_squares
from scipy.signal import find_peaks, peak_widths

from nv_lab.core.fitting import MeasurementSeries


GAMMA_MHZ_PER_MT = 28.02495
NV_AXES = np.array(((1, 1, 1), (1, -1, -1), (-1, 1, -1), (-1, -1, 1)), dtype=float) / math.sqrt(3)
NV_AXIS_LABELS = ("[111]", "[1 -1 -1]", "[-1 1 -1]", "[-1 -1 1]")


@dataclass(frozen=True)
class Resonance:
    frequency_mhz: float
    fwhm_mhz: float
    amplitude: float
    center_std_mhz: float | None = None
    fwhm_std_mhz: float | None = None
    amplitude_std: float | None = None


@dataclass(frozen=True)
class SpectrumFit:
    resonances: tuple[Resonance, ...]
    x_mhz: np.ndarray
    y: np.ndarray
    r_squared: float
    sample_step_mhz: float
    bic: float


@dataclass(frozen=True)
class ZeemanPair:
    low_mhz: float
    high_mhz: float
    low_std_mhz: float | None = None
    high_std_mhz: float | None = None
    axis: int | None = None
    sign: int | None = None


@dataclass(frozen=True)
class FieldEstimate:
    projections_mt: tuple[float, ...]
    projection_std_mt: tuple[float | None, ...]
    magnitude_mt: float | None
    magnitude_std_mt: float | None
    vector_mt: tuple[float, float, float] | None
    vector_residual_mt: float | None


def _bic(residual, parameters):
    return len(residual) * math.log(max(float(residual @ residual) / len(residual), np.finfo(float).tiny)) + parameters * math.log(len(residual))


def _lorentzian_sum(x, parameters):
    values = parameters[0] + parameters[1] * x
    for height, center, width in parameters[2:].reshape((-1, 3)):
        values = values + height / (1 + 4 * ((x - center) / width) ** 2)
    return values


def fit_spectrum(series: MeasurementSeries, max_lines=8):
    """Select visible Lorentzian peaks using BIC and fit the original samples."""
    if series.mode not in ("CW_ODMR", "PULSED_ODMR"):
        raise ValueError("Obliczenie pola wymaga widma CW lub Pulsed ODMR.")
    if not 1 <= max_lines <= 8:
        raise ValueError("Liczba linii modelu musi mieścić się w zakresie 1–8.")
    finite = np.isfinite(series.x) & np.isfinite(series.y)
    x, y = series.x[finite] / 1e6, series.y[finite]
    order = np.argsort(x)
    x, y = x[order], y[order]
    if len(x) < 12 or np.any(np.diff(x) <= 0):
        raise ValueError("Widmo wymaga co najmniej 12 różnych punktów częstotliwości.")
    if series.y_unit not in ("%", "V"):
        raise ValueError("Nieznana jednostka sygnału ODMR.")
    span = float(x[-1] - x[0])
    step = float(np.median(np.diff(x)))
    origin = (x[0] + x[-1]) / 2
    z = (x - origin) / span
    scale = float(np.ptp(y))
    if scale <= 0:
        raise ValueError("Widmo jest stałe.")
    direction = -1 if series.y_unit == "V" else 1
    baseline = float(np.median(y))
    signal = direction * (y - baseline) / scale
    second_difference = np.diff(signal, n=2)
    noise = max(float(np.median(np.abs(second_difference - np.median(second_difference)))) / (.67449 * math.sqrt(6)), 1e-8)
    smooth = gaussian_filter1d(signal, sigma=1.0, mode="nearest")
    peaks, properties = find_peaks(smooth, prominence=max(3 * noise, .015), distance=2)
    if not len(peaks):
        raise ValueError("W przebiegu nie wykryto wyraźnego maksimum rezonansowego.")
    ranked = peaks[np.argsort(properties["prominences"])[::-1]][:max_lines]
    slope, offset = np.polyfit(z, signal, 1)
    best_bic = _bic(signal - (offset + slope * z), 2) - 6
    best = None
    # Each center starts at a measured maximum. Bounds keep lines assigned to
    # their original neighborhoods while the global fit accounts for overlap.
    for count in range(1, min(len(ranked), (len(x)-3)//3) + 1):
        indices = np.sort(ranked[:count])
        widths = peak_widths(smooth, indices, rel_height=.5)[0] * step / span
        initial = [float(np.percentile(signal, 20)), float(slope)]
        lower, upper = [-5., -10.], [5., 10.]
        middle = (z[indices[:-1]] + z[indices[1:]]) / 2
        edges = np.r_[z[0], middle, z[-1]]
        min_width = 1.5 * step / span
        for i, index in enumerate(indices):
            height = max(.01, float(smooth[index] - np.percentile(signal, 20)))
            initial.extend((height, float(z[index]), float(np.clip(widths[i], min_width, .99))))
            lower.extend((0., float(edges[i]), min_width))
            upper.extend((5., float(edges[i+1]), 1.))
        fit = least_squares(lambda p: _lorentzian_sum(z, p) - signal, initial,
                            bounds=(lower, upper), x_scale="jac", max_nfev=600)
        lines = fit.x[2:].reshape((-1, 3))
        if not fit.success or np.any(lines[:, 0] < 3 * noise) or np.any(lines[:, 2] <= min_width * 1.001):
            continue
        score = _bic(fit.fun, len(fit.x))
        if score < best_bic:
            best_bic, best = score, fit
    if best is None:
        raise ValueError("Dane nie uzasadniają dopasowania rozróżnialnej linii ODMR.")

    jacobian = best.jac
    rank = np.linalg.matrix_rank(jacobian)
    covariance = None
    if rank == len(best.x) and len(x) > rank:
        covariance = np.linalg.pinv(jacobian.T @ jacobian) * (best.fun @ best.fun) / (len(x)-rank)
    lines = []
    for i, (height, center, width) in enumerate(best.x[2:].reshape((-1, 3))):
        center_index = 3 + 3*i
        center_std = width_std = amplitude_std = None
        if covariance is not None:
            center_std = float(span * math.sqrt(max(0, covariance[center_index, center_index])))
            width_std = float(span * math.sqrt(max(0, covariance[center_index+1, center_index+1])))
            amplitude_std = float(scale * math.sqrt(max(0, covariance[center_index-1, center_index-1])))
        lines.append(Resonance(float(origin+span*center), float(span*width), float(direction*scale*height),
                               center_std, width_std, amplitude_std))
    dense = np.linspace(z[0], z[-1], 1000)
    predicted = baseline + direction * scale * _lorentzian_sum(dense, best.x)
    variation = np.sum((signal - signal.mean())**2)
    return SpectrumFit(tuple(lines), origin + dense*span, predicted,
                       float(1 - best.fun@best.fun/variation), step, best_bic)


def suggest_pairs(fit: SpectrumFit):
    """Suggest resolved pairs consistent with a shared spin-1 spectrum."""
    lines = fit.resonances
    if not 2 <= len(lines) <= 8:
        return ()
    middle = len(lines)//2
    # A central unresolved group can coexist with one or more resolved outer
    # doublets, as in a field close to the diamond [110] direction.
    paired = tuple(zip(lines[:middle], reversed(lines[middle+len(lines)%2:])))
    centers = [(low.frequency_mhz+high.frequency_mhz)/2 for low, high in paired]
    # For equal D, E and |B|, the trace of the squared spin-1 Hamiltonian
    # gives f_-² + f_+² - f_- f_+ = D² + 3(E² + (gamma B)²).
    invariants = [math.hypot(center,math.sqrt(3)*(high.frequency_mhz-low.frequency_mhz)/2)
                  for center,(low,high) in zip(centers,paired)]
    if len(lines)%2:
        centers.append(lines[middle].frequency_mhz)
        invariants.append(lines[middle].frequency_mhz)
    median_width = float(np.median([line.fwhm_mhz for line in lines]))
    if min(max(centers)-min(centers),max(invariants)-min(invariants)) > max(1.0, median_width/2):
        return ()
    for low, high in paired:
        spacing = high.frequency_mhz - low.frequency_mhz
        uncertainty = math.hypot(low.center_std_mhz or 0, high.center_std_mhz or 0)
        if (spacing < max(2*fit.sample_step_mhz, (low.fwhm_mhz+high.fwhm_mhz)/2, 3*uncertainty)
                or max(low.fwhm_mhz,high.fwhm_mhz)>3*min(low.fwhm_mhz,high.fwhm_mhz)):
            return ()
    return tuple(ZeemanPair(low.frequency_mhz, high.frequency_mhz, low.center_std_mhz, high.center_std_mhz)
                 for low, high in paired)


def magnitude_from_pair(pair, zero_field_mhz, zero_field_std_mhz=None, strain_mhz=0.):
    """Spin-1 trace invariant with a known D and E. Uncertainty is local to the fit."""
    low,high=pair.low_mhz,pair.high_mhz
    if not all(math.isfinite(v) for v in (low,high,zero_field_mhz,strain_mhz)) or not 0<low<high or zero_field_mhz<=0 or strain_mhz<0:
        raise ValueError("Niepoprawna para rezonansów lub parametry D/E.")
    center,half=(low+high)/2,(high-low)/2
    squared=((center-zero_field_mhz)*(center+zero_field_mhz)/3+half**2-strain_mhz**2)/GAMMA_MHZ_PER_MT**2
    if squared<=0:
        raise ValueError("Środki linii są niezgodne z przyjętym D/E w modelu modułu pola.")
    magnitude=math.sqrt(squared)
    deviations=(pair.low_std_mhz,pair.high_std_mhz,zero_field_std_mhz)
    std=None
    if all(value is not None for value in deviations):
        if any(not math.isfinite(value) or value<0 for value in deviations):
            raise ValueError("Niepoprawna niepewność częstotliwości.")
        gradients=((2*low-high),(2*high-low),-2*zero_field_mhz)
        std=math.sqrt(sum((gradient*value)**2 for gradient,value in zip(gradients,deviations)))/(6*GAMMA_MHZ_PER_MT**2*magnitude)
    return magnitude,std


def estimate_field(pairs, strain_mhz=0.0):
    """Use axial Zeeman splitting, with an optional calibrated transverse ZFS E."""
    pairs = tuple(pairs)
    if not 1 <= len(pairs) <= 4 or not math.isfinite(strain_mhz) or strain_mhz < 0:
        raise ValueError("Podaj od jednej do czterech par rezonansów i poprawne E.")
    projections, uncertainties = [], []
    axes, signed, assigned = [], [], set()
    for pair in pairs:
        if not all(math.isfinite(f) and f > 0 for f in (pair.low_mhz, pair.high_mhz)) or pair.high_mhz <= pair.low_mhz:
            raise ValueError("Częstotliwość f+ musi być wyższa od f−.")
        half_split = (pair.high_mhz - pair.low_mhz) / 2
        if half_split < strain_mhz:
            raise ValueError("Rozszczepienie jest mniejsze od przyjętego 2E.")
        axial_mhz = math.sqrt(max(0, half_split**2 - strain_mhz**2))
        projection = axial_mhz / GAMMA_MHZ_PER_MT
        projections.append(projection)
        std = None
        if axial_mhz > 0 and pair.low_std_mhz is not None and pair.high_std_mhz is not None:
            if any(not math.isfinite(s) or s < 0 for s in (pair.low_std_mhz, pair.high_std_mhz)):
                raise ValueError("Niepoprawna niepewność częstotliwości.")
            std = half_split * math.hypot(pair.low_std_mhz, pair.high_std_mhz) / (2*GAMMA_MHZ_PER_MT*axial_mhz)
        uncertainties.append(std)
        if pair.axis is not None:
            if pair.axis not in range(4) or pair.axis in assigned:
                raise ValueError("Każde przypisanie osi NV musi być jednoznaczne.")
            assigned.add(pair.axis)
        if pair.sign is not None:
            if pair.axis is None or pair.sign not in (-1, 1):
                raise ValueError("Znak projekcji wymaga wskazania osi NV.")
            axes.append(pair.axis)
            signed.append(pair.sign * projection)

    magnitude = math.sqrt(.75*sum(p*p for p in projections)) if len(projections) == 4 else None
    magnitude_std = None
    if magnitude and all(s is not None for s in uncertainties):
        magnitude_std = math.sqrt(sum((.75*p*s/magnitude)**2 for p,s in zip(projections, uncertainties)))
    vector = residual = None
    if len(axes) >= 3:
        matrix = NV_AXES[axes]
        fitted, _, rank, _ = np.linalg.lstsq(matrix, signed, rcond=None)
        if rank == 3:
            vector = tuple(map(float, fitted))
            residual = float(np.sqrt(np.mean((matrix@fitted - signed)**2)))
            if magnitude is None:
                magnitude = float(np.linalg.norm(fitted))
    return FieldEstimate(tuple(projections), tuple(uncertainties), magnitude, magnitude_std, vector, residual)


def coil_field_mt(calibration, currents_a):
    matrix, currents = np.asarray(calibration, dtype=float), np.asarray(currents_a, dtype=float)
    if matrix.shape != (3, 3) or currents.shape != (3,) or not np.all(np.isfinite(matrix)) or not np.all(np.isfinite(currents)):
        raise ValueError("Kalibracja wymaga macierzy 3×3 w mT/A i trzech prądów w A.")
    return tuple(map(float, matrix @ currents))
