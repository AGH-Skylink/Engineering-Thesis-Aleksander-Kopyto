"""Compare damped nutation models for a measured Rabi trace.

Frequencies describe observed oscillation components.  More than one component
can arise from detuning, hyperfine structure or different NV orientations.
Only additional components supported by the data are selected.
"""

from dataclasses import dataclass
import math

import numpy as np
from scipy.optimize import least_squares, minimize_scalar
from scipy.signal import find_peaks, lombscargle

from nv_lab.core.fitting import MeasurementSeries, fit_curve


def _oscillation(t, frequency, log_decay, exponent=1.):
    envelope = np.exp(-(t / np.exp(log_decay)) ** exponent)
    phase = 2 * np.pi * frequency * t
    return envelope * np.cos(phase), envelope * np.sin(phase)


def _one(t, p):
    return _oscillation(t, *p)


def _drift(t, p):
    return (*_oscillation(t, *p), t)


def _two_shared(t, p):
    f, log_decay, g = p
    return (*_oscillation(t, f, log_decay), *_oscillation(t, g, log_decay))


def _two_persistent(t, p):
    f, log_decay, g = p
    phase = 2 * np.pi * g * t
    return (*_oscillation(t, f, log_decay), np.cos(phase), np.sin(phase))


def _two_decays(t, p):
    return (*_oscillation(t, *p[:2]), *_oscillation(t, *p[2:]))


_MODELS = {
    "single": ("Jedna tłumiona oscylacja", _one),
    "stretched": ("Oscylacja z rozciągniętą obwiednią", _one),
    "drift": ("Tłumiona oscylacja z trendem liniowym", _drift),
    "two_shared": ("Dwie oscylacje, wspólna obwiednia", _two_shared),
    "two_persistent": ("Dwie oscylacje, jedna z rozpoznanym zanikiem", _two_persistent),
    "two_decays": ("Dwie oscylacje, osobne obwiednie", _two_decays),
}


def _design(kind, t, nonlinear):
    basis = _MODELS[kind][1]
    return np.column_stack((np.ones_like(t), *basis(t, nonlinear)))


def _project(kind, t, y, nonlinear):
    design = _design(kind, t, nonlinear)
    coefficients = np.linalg.lstsq(design, y, rcond=None)[0]
    return y - design @ coefficients, coefficients


def _fit_nonlinear(kind, t, y, bounds, seed, max_nfev=300):
    return least_squares(lambda p: _project(kind, t, y, p)[0], seed, bounds=bounds,
                         max_nfev=max_nfev)


def _std(covariance, gradient):
    if covariance is None:
        return None
    variance = float(gradient @ covariance @ gradient)
    return math.sqrt(variance) if math.isfinite(variance) and variance >= 0 else None


def _separated(kind, nonlinear):
    # A finite scan span limits frequency discrimination even when densely sampled.
    # Require at least half the inverse-span frequency separation for two components.
    return not kind.startswith("two_") or abs(nonlinear[0] - nonlinear[2]) >= .5


@dataclass
class RabiModelFit:
    kind: str
    origin_s: float
    span_s: float
    nonlinear: np.ndarray
    coefficients: np.ndarray
    covariance: np.ndarray | None
    bounds: tuple
    points: int
    rss: float
    variance: float
    cv_rmse: float | None = None
    components_resolved: bool = True

    @property
    def label(self):
        return _MODELS[self.kind][0]

    @property
    def parameter_count(self):
        return len(self.coefficients) + len(self.nonlinear)

    @property
    def r_squared(self):
        return 1 - self.rss / self.variance

    @property
    def rmse(self):
        return math.sqrt(self.rss / self.points)

    @property
    def bic(self):
        rss = max(self.rss, np.finfo(float).eps * self.variance)
        return self.points * math.log(rss / self.points) + self.parameter_count * math.log(self.points)

    @property
    def delta_bic(self):
        constant = self.points * math.log(self.variance / self.points) + math.log(self.points)
        return constant - self.bic

    def predict(self, x):
        return _design(self.kind, (np.asarray(x) - self.origin_s) / self.span_s, self.nonlinear) @ self.coefficients

    def _parameter_std(self, index, scale=1.):
        gradient = np.zeros(self.parameter_count)
        gradient[index] = scale
        return _std(self.covariance, gradient)

    def components(self):
        count = len(self.coefficients)
        indices = [(1, 2, 0, 1)]
        if self.kind.startswith("two_"):
            second_decay = {"two_shared": 1, "two_persistent": None, "two_decays": 3}[self.kind]
            indices.append((3, 4, 2, second_decay))
        result = []
        for a_index, b_index, f_index, decay_index in indices:
            a, b = self.coefficients[[a_index, b_index]]
            amplitude = float(np.hypot(a, b))
            gradient = np.zeros(self.parameter_count)
            if amplitude:
                gradient[[a_index, b_index]] = [a / amplitude, b / amplitude]
            frequency_mhz = float(self.nonlinear[f_index] / (self.span_s * 1e6))
            decay_ns = None if decay_index is None else float(np.exp(self.nonlinear[decay_index]) * self.span_s * 1e9)
            result.append({
                "frequency_mhz": frequency_mhz,
                "frequency_std_mhz": self._parameter_std(count + f_index, 1 / (self.span_s * 1e6)),
                "amplitude": amplitude,
                "amplitude_std": _std(self.covariance, gradient),
                "phase_deg": float(np.degrees(np.arctan2(-b, a))),
                "decay_ns": decay_ns,
                "decay_std_ns": None if decay_index is None else self._parameter_std(count + decay_index, decay_ns),
            })
        return sorted(result, key=lambda row: row["amplitude"], reverse=True)

    def peak(self):
        """The strongest interior maximum within the dominant component's first period."""
        frequency = self.components()[0]["frequency_mhz"] * 1e6
        stop = self.origin_s + min(self.span_s, 1 / frequency)
        x = np.linspace(self.origin_s, stop, 2001)
        y = self.predict(x)
        index = int(np.argmax(y))
        if index in (0, len(x) - 1):
            return None, None
        result = minimize_scalar(lambda t: -self.predict(np.array([self.origin_s + self.span_s * t]))[0],
                                 bounds=((x[index - 1] - self.origin_s) / self.span_s,
                                         (x[index + 1] - self.origin_s) / self.span_s), method="bounded",
                                 options={"xatol": 1e-10})
        return float((self.origin_s + self.span_s * result.x) * 1e9), float(-result.fun)

    def parameters(self):
        components = self.components()
        main = components[0]
        frequency, uncertainty = main["frequency_mhz"], main["frequency_std_mhz"]
        half_period = 500 / frequency
        first_max, peak_value = self.peak()
        result = {"rabi_mhz": frequency, "rabi_std_mhz": uncertainty,
                  "pi_half_period_ns": half_period,
                  "pi_half_period_std_ns": None if uncertainty is None else half_period * uncertainty / frequency,
                  "first_max_ns": first_max, "first_max_contrast": peak_value,
                  "envelope_ns": main["decay_ns"], "envelope_std_ns": main["decay_std_ns"],
                  "offset": float(self.coefficients[0]), "amplitude": main["amplitude"],
                  "components": components}
        if self.kind == "stretched":
            result.update(envelope_exponent=float(self.nonlinear[2]),
                          envelope_exponent_std=self._parameter_std(len(self.coefficients) + 2))
        if self.kind == "drift":
            result["slope_per_us"] = float(self.coefficients[-1] / (self.span_s * 1e6))
        return result

    def summary(self):
        return {"kind": self.kind, "model": self.label, "parameter_count": self.parameter_count,
                "r_squared": self.r_squared, "rmse": self.rmse, "bic": self.bic,
                "delta_bic": self.delta_bic, "cv_rmse": self.cv_rmse,
                "components_resolved": self.components_resolved, "parameters": self.parameters(),
                "origin_s": self.origin_s, "span_s": self.span_s,
                "coefficients": self.coefficients.tolist(), "nonlinear": self.nonlinear.tolist()}


@dataclass
class RabiComparison:
    selected: RabiModelFit
    candidates: list[RabiModelFit]

    def summary(self):
        return {"selected": self.selected.kind, "models": [model.summary() for model in self.candidates]}


def _resolve_components(fit):
    if not fit.kind.startswith("two_"):
        return True
    if fit.covariance is None or not _separated(fit.kind, fit.nonlinear):
        return False
    gradient = np.zeros(fit.parameter_count)
    count = len(fit.coefficients)
    gradient[count], gradient[count + 2] = 1, -1
    separation_std = _std(fit.covariance, gradient)
    if separation_std is None or abs(fit.nonlinear[0] - fit.nonlinear[2]) <= 2 * separation_std:
        return False
    for index in (0, 2):
        value = fit.nonlinear[index]
        if any(np.isclose(value, bound[index], rtol=1e-6, atol=1e-6) for bound in fit.bounds):
            return False
    if fit.kind == "two_decays" and any(np.isclose(fit.nonlinear[index], bound[index], rtol=1e-6, atol=1e-6)
                                        for index in (1, 3) for bound in fit.bounds):
        return False
    return all(component["amplitude_std"] is not None and component["amplitude"] > 2 * component["amplitude_std"]
               and component["frequency_std_mhz"] is not None
               and component["frequency_mhz"] > 2 * component["frequency_std_mhz"]
               for component in fit.components())


def _candidate(kind, t, y, origin, span, bounds, seeds):
    trials = []
    for seed in seeds:
        try:
            trial = _fit_nonlinear(kind, t, y, bounds, seed)
        except (ValueError, RuntimeError, np.linalg.LinAlgError):
            continue
        if trial.success and _separated(kind, trial.x):
            trials.append(trial)
    if not trials:
        return None
    best = min(trials, key=lambda trial: trial.cost)
    _, coefficients = _project(kind, t, y, best.x)
    count = len(coefficients)
    values = np.r_[coefficients, best.x]
    low, high = (np.r_[np.full(count, sign * np.inf), bound] for sign, bound in zip((-1, 1), bounds))

    def residual(p):
        return y - _design(kind, t, p[count:]) @ p[:count]

    # Refit the full parameter vector to estimate the local covariance, including
    # the correlations between the phase, amplitude, decay and frequencies.
    try:
        result = least_squares(residual, values, bounds=(low, high), x_scale="jac", max_nfev=150)
    except (ValueError, RuntimeError, np.linalg.LinAlgError):
        return None
    if not result.success or not _separated(kind, result.x[count:]):
        return None
    rss = float(result.fun @ result.fun)
    variance = float(np.sum((y - y.mean()) ** 2))
    _, singular, vh = np.linalg.svd(result.jac, full_matrices=False)
    covariance = None
    if len(y) > len(values) and singular[-1] > singular[0] * np.finfo(float).eps * max(result.jac.shape):
        covariance = (vh.T / singular ** 2) @ vh * rss / (len(y) - len(values))
        if not np.all(np.isfinite(covariance)):
            covariance = None
    model = RabiModelFit(kind, origin, span, result.x[count:], result.x[:count], covariance,
                         bounds, len(y), rss, variance)
    model.components_resolved = _resolve_components(model)
    return model


def _blocked_cv(model, t, y):
    # Distributed contiguous blocks withhold neighbouring measurements together.
    # Refit the model to the remaining samples before predicting a held-out block.
    blocks = (np.arange(len(t)) // max(1, len(t) // 20)) % 5
    errors = []
    for fold in range(5):
        train = blocks != fold
        test = ~train
        if int(train.sum()) <= model.parameter_count:
            return None
        try:
            fitted = _fit_nonlinear(model.kind, t[train], y[train], model.bounds, model.nonlinear)
        except (ValueError, RuntimeError, np.linalg.LinAlgError):
            return None
        if not fitted.success or not _separated(model.kind, fitted.x):
            return None
        _, coefficients = _project(model.kind, t[train], y[train], fitted.x)
        errors.extend(y[test] - _design(model.kind, t[test], fitted.x) @ coefficients)
    return float(np.sqrt(np.mean(np.square(errors))))


def refit_rabi_model(model, x, y):
    """Refit a selected functional form to a repeated or resampled series."""
    t = (np.asarray(x) - model.origin_s) / model.span_s
    y = np.asarray(y)
    result = _fit_nonlinear(model.kind, t, y, model.bounds, model.nonlinear)
    if not result.success or not _separated(model.kind, result.x):
        raise ValueError("Nie udało się powtórzyć modelu Rabiego.")
    residual, coefficients = _project(model.kind, t, y, result.x)
    return RabiModelFit(model.kind, model.origin_s, model.span_s, result.x, coefficients, None,
                        model.bounds, len(y), float(residual @ residual), float(np.sum((y-y.mean())**2)))


def compare_rabi_models(series: MeasurementSeries, initial=None) -> RabiComparison:
    """Fit alternative envelopes/components and retain the simplest supported model.

    BIC improvement of at least six and lower held-out RMS error are required
    before adding parameters. Close or poorly resolved pairs remain unselected.
    """
    x, y = np.asarray(series.x, dtype=float), np.asarray(series.y, dtype=float)
    if len(x) < 8 or not np.all(np.isfinite(x)) or not np.all(np.isfinite(y)):
        raise ValueError("Rabi requires at least eight finite measurements.")
    order = np.argsort(x)
    x, y = x[order], y[order]
    if np.any(np.diff(x) <= 0) or np.ptp(y) <= 0:
        raise ValueError("Rabi requires distinct pulse durations and nonconstant signal.")
    origin, span = float(x[0]), float(np.ptp(x))
    t = (x - origin) / span
    step = float(np.median(np.diff(t)))
    initial = initial or fit_curve(MeasurementSeries("RABI", x, y, series.y_unit))
    low, high = [.5, math.log(step / 2)], [.25 / step, math.log(20.)]
    seed = [initial.parameters["rabi_hz"] * span, math.log(initial.parameters["decay_s"] / span)]
    single = _candidate("single", t, y, origin, span, (low, high), [seed])
    if single is None:
        raise ValueError("Nie udało się dopasować oscylacji Rabiego.")
    candidates = [single]
    if len(t) < 20:
        return RabiComparison(single, candidates)
    p = single.nonlinear.tolist()
    proposals = [
        ("stretched", (low + [.35], high + [3.]), [p + [exponent] for exponent in (.7, 1., 2.)]),
        ("drift", (low, high), [p]),
    ]
    # The residual spectrum provides independent start frequencies. Multistart
    # fitting is needed because beating and decay create several local minima.
    residual = y - single.predict(x)
    grid = np.linspace(low[0], high[0], 2048)
    if np.ptp(residual) > np.finfo(float).eps * max(1., np.ptp(y)):
        spectrum = lombscargle(t, residual - residual.mean(), 2*np.pi*grid, normalize=True)
        peaks = find_peaks(spectrum)[0]
        secondary = list(grid[peaks[np.argsort(spectrum[peaks])[-6:]]]) + [p[0] / 2, 1.5 * p[0], 2 * p[0]]
        secondary = [f for f in secondary if low[0] < f < high[0] and abs(f - p[0]) >= .5]
        proposals.extend([
            ("two_shared", (low + [low[0]], high + [high[0]]), [p + [f] for f in secondary]),
            ("two_persistent", (low + [low[0]], high + [high[0]]), [p + [f] for f in secondary]),
            ("two_decays", (low + low, high + high),
             [p + [f, math.log(decay)] for f in secondary for decay in (.15, .45, 1.5)]),
        ])
    for kind, bounds, seeds in proposals:
        candidate = _candidate(kind, t, y, origin, span, bounds, seeds)
        if candidate is not None:
            candidates.append(candidate)
    for candidate in candidates:
        candidate.cv_rmse = _blocked_cv(candidate, t, y)
    # A substantial in-sample gain alone is insufficient for selecting a second
    # component. Validate the improvement with held-out neighbouring blocks.
    eligible = [single] + [model for model in candidates[1:]
                           if model.components_resolved and single.bic - model.bic > 6
                           and model.cv_rmse is not None and single.cv_rmse is not None
                           and model.cv_rmse < single.cv_rmse]
    selected = single
    for model in sorted(eligible, key=lambda m: (m.parameter_count, m.bic)):
        if selected.bic - model.bic > 6 and model.cv_rmse < selected.cv_rmse:
            selected = model
    return RabiComparison(selected, candidates)
