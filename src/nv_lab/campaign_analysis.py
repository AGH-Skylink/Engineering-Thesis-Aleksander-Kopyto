"""Recalculate recorded NV signals, fit repeats and produce a scientific report."""

import argparse
import csv
from dataclasses import asdict, dataclass, replace
from datetime import datetime
import json
import math
from pathlib import Path
from statistics import fmean
from textwrap import fill

import numpy as np
from scipy.optimize import curve_fit

from nv_lab.core.fitting import MeasurementSeries, fit_curve, measurement_series
from nv_lab.core.magnetics import (GAMMA_MHZ_PER_MT, doublet_pairs, doublet_transitions, estimate_field, fit_spectrum,
                                   fit_spin1_doublets, fit_zero_field_doublet, suggest_pairs)
from nv_lab.core.odmr import Waveform
from nv_lab.plot_style import apply_origin_style, origin_axes
from nv_lab.core.pulsed import FIXED_DARK_MODES, PulsedConfig, paired_contrast, window_means
from nv_lab.core.rabi import compare_rabi_models


MODE_LABELS = {"CW": "CW ODMR", "RABI": "Rabi", "PULSED_ODMR": "Pulsed ODMR", "T1": "T1", "T2": "T2 echo"}


@dataclass
class AnalysisFit:
    model: str
    x: np.ndarray
    y: np.ndarray
    parameters: dict
    r_squared: float
    delta_bic: float
    field: dict | None = None

    @property
    def identifiable(self):
        """Flag fits with substantial evidence over a constant signal."""
        return self.delta_bic > 6 and self.r_squared >= .5

    def summary(self):
        return {"model": self.model, "parameters": self.parameters, "r_squared": self.r_squared,
                "delta_bic": self.delta_bic, "field": self.field, "identifiable": self.identifiable}


@dataclass
class Scan:
    entry: dict
    document: dict
    series: MeasurementSeries
    audit: dict
    fit: AnalysisFit | None = None
    fit_error: str | None = None


def pulsed_signal(point, timing):
    ref, sig = (window_means(Waveform(**point[f"{phase}_trace"]), timing) for phase in ("reference", "signal"))
    if timing.reference_origin == "readout" and timing.mode in ("T1", "T2"):
        common = fmean(window["reference_v"]-window["baseline_v"] for window in (ref, sig))
        a, b = ((window["signal_v"]-window["baseline_v"])/common for window in (ref, sig))
    else:
        a, b = ref["ratio"], sig["ratio"]
    return paired_contrast(a, b) if timing.mode in FIXED_DARK_MODES else a-b


def audit_run(document):
    """Verify the archived acquisition metadata and independently reproduce Y."""
    config = document["config"]
    mode = config.get("mode", "CW_ODMR")
    pulsed = mode != "CW_ODMR"
    requested = config["average_count"] if pulsed else config["scope_average_count"]
    audit = {"points": len(document["points"]), "requested_averages": requested, "traces": 0,
             "clipped": 0, "insufficient_averages": 0, "unverified_trigger": 0,
             "invalid_trace": 0, "wrong_channel": 0, "unmatched_pairs": 0, "min_samples": None,
             "max_signal_error": 0., "cleanup_errors": document.get("cleanup_errors", [])}
    timing = PulsedConfig(**config) if pulsed else None
    for point in document["points"]:
        traces = [point["reference_trace"], point["signal_trace"]] if pulsed else point["rf_off"] + point["rf_on"]
        if not pulsed:
            audit["unmatched_pairs"] += int(len(point["rf_on"]) != config["averages"] or
                                            len(point["rf_off"]) != config["averages"]*int(config["reference"]))
        for trace in traces:
            metadata = trace["metadata"]
            count = len(trace["samples_v"])
            audit["traces"] += 1
            audit["min_samples"] = count if audit["min_samples"] is None else min(audit["min_samples"], count)
            audit["clipped"] += int(bool(metadata.get("clipped")))
            audit["wrong_channel"] += int(metadata.get("channel") != document["station"]["scope_channel"])
            if not document["simulated"]:
                audit["insufficient_averages"] += int(requested > 1 and metadata.get("waveform_count", 0) < requested)
                audit["unverified_trigger"] += int(pulsed and not metadata.get("trigger_verified"))
            try:
                Waveform(**trace).validate()
            except ValueError:
                audit["invalid_trace"] += 1
        if pulsed:
            expected = pulsed_signal(point, timing)
            if mode in FIXED_DARK_MODES:
                observed = paired_contrast(point["reference_ratio"], point["signal_ratio"])
            else:
                observed = point["difference"]
        else:
            signal = fmean(fmean(trace["samples_v"]) for trace in point["rf_on"])
            if config["reference"]:
                reference = fmean(fmean(trace["samples_v"]) for trace in point["rf_off"])
                expected, observed = (reference-signal)/reference, point["contrast"]
            else:
                expected, observed = signal, point["signal_v"]
        if expected is None or observed is None:
            audit["invalid_trace"] += 1
        else:
            audit["max_signal_error"] = max(audit["max_signal_error"], abs(expected-observed))
    audit["valid"] = (document["state"] == "COMPLETED" and audit["points"] == config["points"]
                      and not any(audit[key] for key in ("clipped", "insufficient_averages", "unverified_trigger",
                                                        "invalid_trace", "wrong_channel", "unmatched_pairs", "cleanup_errors"))
                      and audit["max_signal_error"] < 1e-10)
    return audit


def audit_csv(path, document, series):
    try:
        with path.open(encoding="utf-8-sig", newline="") as stream:
            rows = list(csv.DictReader(stream))
        if len(rows) != len(series.x) or any(row["run_id"] != document["run_id"] or row["state"] != document["state"] for row in rows):
            return False
        mode = series.mode
        axis = {"CW_ODMR": "frequency_hz", "PULSED_ODMR": "sweep_frequency_hz", "RABI": "mw_pulse_ns"}.get(mode, "time_ns")
        x = np.asarray([float(row[axis]) for row in rows])
        if mode not in ("CW_ODMR", "PULSED_ODMR"):
            x *= 1e-9
        signal = "contrast_fraction" if series.y_unit == "%" else "signal_v" if series.y_unit == "V" else "difference"
        y = np.asarray([float(row[signal]) for row in rows]) * (100 if series.y_unit == "%" else 1)
        return bool(np.allclose(x, series.x, rtol=0, atol=1e-12) and np.allclose(y, series.y, rtol=0, atol=1e-10))
    except (OSError, KeyError, ValueError):
        return False


def _fit_score(observed, modeled, parameter_count):
    residual = observed-modeled
    rss = float(residual@residual)
    variance = float(np.sum((observed-observed.mean())**2))
    if variance <= 0:
        raise ValueError("An acquisition with constant signal does not identify a fit.")
    return (1-rss/variance, len(observed)*math.log(variance/max(rss, np.finfo(float).tiny))
            - (parameter_count-1)*math.log(len(observed)))


def _std(covariance, index, scale=1.):
    value = covariance[index, index]
    return float(math.sqrt(value)*abs(scale)) if math.isfinite(value) and value >= 0 else None


SPECTRUM_LINE_MODELS = ("auto", "lorentz", "doublet")
# BIC gain required in "auto" before spin-1 doublets replace the Lorentzian sum.
DOUBLET_BIC_MARGIN = 6.


def _bic_against_constant(count, r_squared, extra_parameters):
    # Both spectrum models report R² on the original samples.
    return (-count*math.log(max(1-r_squared, np.finfo(float).tiny))
            - extra_parameters*math.log(count))


def _lorentz_analysis(series, fit, comparison):
    lines = fit.resonances
    dominant = max(lines, key=lambda line: abs(line.amplitude))
    pairs = suggest_pairs(fit)
    field = {"model": "lorentz", "lines": [asdict(line) for line in lines], "pairs": [asdict(pair) for pair in pairs],
             "strain_mhz": 0., "estimate": asdict(estimate_field(pairs)) if pairs else None,
             "resolution_scale_mt": dominant.fwhm_mhz/(2*GAMMA_MHZ_PER_MT), "comparison": comparison}
    parameters = {"line_model": "lorentz", "center_mhz": dominant.frequency_mhz, "center_std_mhz": dominant.center_std_mhz,
                  "fwhm_mhz": dominant.fwhm_mhz, "fwhm_std_mhz": dominant.fwhm_std_mhz,
                  "height": dominant.amplitude, "height_std": dominant.amplitude_std,
                  "measured_max": float(np.max(series.y)), "measured_min": float(np.min(series.y)),
                  "lines": len(lines), "lorentz_fwhm_mhz": dominant.fwhm_mhz, "lorentz_lines": len(lines),
                  "bic_gain_doublet": comparison["bic_gain_doublet"]}
    delta_bic = _bic_against_constant(len(series.x), fit.r_squared, 1+3*len(lines))
    return AnalysisFit(f"Lorentz × {len(lines)}", fit.x_mhz*1e6, fit.y, parameters, fit.r_squared, delta_bic, field)


def _doublet_analysis(series, fit, lorentz, comparison):
    lines = doublet_transitions(fit)
    # A free E absorbs the splitting of a single group, so it yields no B∥.
    pairs = () if fit.strain_fitted else doublet_pairs(fit)
    estimate = estimate_field(pairs, fit.strain_mhz) if pairs else None
    groups = []
    for doublet, (low, high) in zip(fit.doublets, fit.transitions_mhz()):
        groups.append({"axial_mhz": doublet.axial_mhz, "axial_std_mhz": doublet.axial_std_mhz,
                       "projection_mt": None if fit.strain_fitted else doublet.projection_mt,
                       "projection_std_mt": None if fit.strain_fitted else doublet.projection_std_mt,
                       "amplitude": doublet.amplitude, "amplitude_std": doublet.amplitude_std,
                       "low_mhz": low, "high_mhz": high})
    field = {"model": "spin1_doublets", "lines": [asdict(line) for line in lines], "pairs": [asdict(pair) for pair in pairs],
             "strain_mhz": fit.strain_mhz, "strain_std_mhz": fit.strain_std_mhz, "strain_fitted": fit.strain_fitted,
             "hyperfine_14n": fit.hyperfine, "D_mhz": fit.center_mhz, "D_std_mhz": fit.center_std_mhz,
             "doublets": groups, "estimate": asdict(estimate) if estimate else None,
             "resolution_scale_mt": fit.fwhm_mhz/(2*GAMMA_MHZ_PER_MT), "comparison": comparison}
    dominant = max(fit.doublets, key=lambda doublet: abs(doublet.amplitude))
    height_std = (abs(fit.peak_contrast*dominant.amplitude_std/dominant.amplitude)
                  if dominant.amplitude_std is not None and dominant.amplitude else None)
    lorentz_dominant = max(lorentz.resonances, key=lambda line: abs(line.amplitude)) if lorentz else None
    parameters = {"line_model": "doublet", "center_mhz": fit.center_mhz, "center_std_mhz": fit.center_std_mhz,
                  "fwhm_mhz": fit.fwhm_mhz, "fwhm_std_mhz": fit.fwhm_std_mhz,
                  "height": fit.peak_contrast, "height_std": height_std,
                  "measured_max": float(np.max(series.y)), "measured_min": float(np.min(series.y)),
                  "lines": len(lines), "doublets": len(fit.doublets),
                  "strain_mhz": fit.strain_mhz, "strain_std_mhz": fit.strain_std_mhz, "strain_fitted": fit.strain_fitted,
                  "projections_mt": [group["projection_mt"] for group in groups] if not fit.strain_fitted else [],
                  "lorentz_fwhm_mhz": lorentz_dominant.fwhm_mhz if lorentz_dominant else None,
                  "lorentz_lines": len(lorentz.resonances) if lorentz else None,
                  "bic_gain_doublet": comparison["bic_gain_doublet"]}
    axial = 0 if fit.strain_fitted else len(fit.doublets)
    extra = 3 + int(fit.strain_fitted) + axial + len(fit.doublets)
    delta_bic = _bic_against_constant(len(series.x), fit.r_squared, extra)
    nucleus = ", ¹⁴N" if fit.hyperfine else ""
    if fit.strain_fitted:
        label = f"Dublet symetryczny (Δ = {fit.strain_mhz:.2f} MHz{nucleus})"
    else:
        label = f"Dublety spinu 1 × {len(fit.doublets)} (E = {fit.strain_mhz:.2f} MHz{nucleus})"
    return AnalysisFit(label, fit.x_mhz*1e6, fit.y, parameters, fit.r_squared, delta_bic, field)


def analyze_spectrum(series, *, line_model="auto", strain_mhz=None, max_axial_mhz=None, hyperfine=True):
    """Fit an ODMR spectrum and describe its resonances and field.

    "lorentz" fits a BIC-selected sum of Lorentzians. "doublet" fits spin-1
    strain doublets D ± sqrt(E² + (γB∥ + A·m_I)²) (Mrózek, PhD thesis,
    sec. 2.1). "auto" keeps the doublets when they lower BIC by more than
    DOUBLET_BIC_MARGIN. With strain_mhz, E from the zero-field spectrum, BIC
    also selects the number of NV orientation groups and each group gives
    B∥. Without it a single symmetric doublet with free half-splitting
    Δ = sqrt(E² + (γB∥)²) is compared, because one spectrum does not
    separate E from B∥.
    """
    if line_model not in SPECTRUM_LINE_MODELS:
        raise ValueError(f"Nieznany model linii: {line_model}.")
    lorentz = lorentz_error = doublet = doublet_error = None
    try:
        lorentz = fit_spectrum(series)
    except ValueError as exc:
        if line_model == "lorentz":
            raise
        lorentz_error = str(exc)
    if line_model != "lorentz":
        try:
            if strain_mhz is None:
                doublet = fit_zero_field_doublet(series, hyperfine=hyperfine)
            else:
                doublet = fit_spin1_doublets(series, strain_mhz, hyperfine=hyperfine, max_axial_mhz=max_axial_mhz)
        except ValueError as exc:
            if line_model == "doublet" or lorentz is None:
                raise ValueError(f"{exc} {lorentz_error or ''}".strip()) from exc
            doublet_error = str(exc)
    gain = lorentz.bic-doublet.bic if lorentz is not None and doublet is not None else None
    comparison = {"lorentz_bic": lorentz.bic if lorentz else None, "doublet_bic": doublet.bic if doublet else None,
                  "lorentz_r_squared": lorentz.r_squared if lorentz else None,
                  "doublet_r_squared": doublet.r_squared if doublet else None,
                  "bic_gain_doublet": gain, "doublet_error": doublet_error, "requested": line_model,
                  "margin": DOUBLET_BIC_MARGIN}
    use_doublet = doublet is not None and (line_model == "doublet" or lorentz is None or gain > DOUBLET_BIC_MARGIN)
    return _doublet_analysis(series, doublet, lorentz, comparison) if use_doublet else _lorentz_analysis(series, lorentz, comparison)


def analyze_rabi(series, initial):
    x, y = series.x, series.y
    origin, span = x[0], x[-1]-x[0]
    t = (x-origin)/span
    step = float(np.median(np.diff(t)))

    def model(t, offset, a, b, frequency, log_decay):
        phase = 2*np.pi*frequency*t
        return offset + np.exp(-t/np.exp(log_decay))*(a*np.cos(phase)+b*np.sin(phase))

    frequency = initial.parameters["rabi_hz"]*span
    decay = initial.parameters["decay_s"]/span
    phase = 2*np.pi*frequency*t
    envelope = np.exp(-t/decay)
    amplitudes = np.linalg.lstsq(np.column_stack((np.ones_like(t), envelope*np.cos(phase), envelope*np.sin(phase))), y, rcond=None)[0]
    params, covariance = curve_fit(model, t, y, p0=(*amplitudes, frequency, math.log(decay)),
                                  bounds=([-np.inf]*3+[.5, math.log(step)], [np.inf]*3+[.25/step, math.log(20)]),
                                  maxfev=10000)
    offset, a, b, frequency, log_decay = params
    r_squared, delta_bic = _fit_score(y, model(t, *params), len(params))
    dense = np.linspace(0, 1, 1500)
    first = np.linspace(0, min(1., 1/frequency), 2000)
    peak = int(np.argmax(model(first, *params)))
    hz = frequency/span
    pi_ns = 5e8/hz
    parameters = {"rabi_mhz": float(hz/1e6), "rabi_std_mhz": _std(covariance, 3, 1/(span*1e6)),
                  "pi_half_period_ns": float(pi_ns), "pi_half_period_std_ns": _std(covariance, 3, pi_ns/frequency),
                  "first_max_ns": float((origin+span*first[peak])*1e9) if 0 < peak < len(first)-1 else None,
                  "envelope_ns": float(np.exp(log_decay)*span*1e9),
                  "envelope_std_ns": _std(covariance, 4, np.exp(log_decay)*span*1e9),
                  "offset": float(offset), "amplitude": float(math.hypot(a, b)),
                  "measured_max": float(y.max())}
    return AnalysisFit("Tłumiona oscylacja z fazą", origin+dense*span, model(dense, *params), parameters, r_squared, delta_bic)


def analyze_relaxation(series, initial):
    x, y = series.x, series.y
    span = x[-1]-x[0]
    t = x/span
    step = float(np.median(np.diff(t)))

    def model(t, offset, amplitude, log_tau):
        return offset + amplitude*np.exp(-t/np.exp(log_tau))

    def stretched(t, offset, amplitude, log_tau, exponent):
        return offset + amplitude*np.exp(-(t/np.exp(log_tau))**exponent)

    decay = initial.parameters["decay_s"]/span
    amplitudes = np.linalg.lstsq(np.column_stack((np.ones_like(t), np.exp(-t/decay))), y, rcond=None)[0]
    lower, upper = [-np.inf, -np.inf, math.log(step/2)], [np.inf, np.inf, math.log(20)]
    params, covariance = curve_fit(model, t, y, p0=(*amplitudes, math.log(decay)),
                                  bounds=(lower, upper), maxfev=10000)
    r_squared, delta_bic = _fit_score(y, model(t, *params), len(params))
    tau = float(np.exp(params[2])*span)
    parameters = {"decay_s": tau, "decay_std_s": _std(covariance, 2, tau),
                  "offset": float(params[0]), "amplitude": float(params[1]),
                  "range_in_tau": float(x[-1]/tau), "first_in_tau": float(x[0]/tau)}
    try:
        alt, alt_covariance = curve_fit(stretched, t, y, p0=(*params, 1.),
                                       bounds=(lower+[.3], upper+[3.]), maxfev=10000)
        _, score = _fit_score(y, stretched(t, *alt), len(alt))
        if score-delta_bic > 6:
            alt_tau = float(np.exp(alt[2])*span)
            parameters["stretched"] = {"decay_s": alt_tau, "decay_std_s": _std(alt_covariance, 2, alt_tau),
                                       "exponent": float(alt[3]), "exponent_std": _std(alt_covariance, 3),
                                       "bic_improvement": score-delta_bic}
    except (ValueError, RuntimeError):
        pass
    dense = np.linspace(t[0], t[-1], 1000)
    return AnalysisFit("Zanik wykładniczy + offset", dense*span, model(dense, *params), parameters, r_squared, delta_bic)


def analyze_series(series, *, detailed_rabi=False, spectrum_options=None):
    """Fit any recorded mode; spectrum_options are passed to analyze_spectrum."""
    if not np.all(np.isfinite(series.y)):
        raise ValueError("Nonfinite measurement values.")
    if series.mode in ("CW_ODMR", "PULSED_ODMR"):
        return analyze_spectrum(series, **(spectrum_options or {}))
    initial = fit_curve(series)
    if series.mode != "RABI":
        return analyze_relaxation(series, initial)
    if not detailed_rabi:
        return analyze_rabi(series, initial)
    comparison = compare_rabi_models(series, initial)
    selected = comparison.selected
    x = np.linspace(series.x.min(), series.x.max(), 2000)
    parameters = selected.parameters()
    parameters.update(measured_max=float(series.y.max()), comparison=comparison.summary())
    return AnalysisFit(selected.label, x, selected.predict(x), parameters, selected.r_squared, selected.delta_bic)


def load_scans(root, manifest):
    scans = []
    for entry in manifest["scans"]:
        if entry["state"] != "COMPLETED" or "data" not in entry:
            continue
        document = json.loads((root / entry["data"]).read_text(encoding="utf-8-sig"))
        series = measurement_series(document["config"], document["points"])
        audit = audit_run(document)
        audit["csv_consistent"] = audit_csv((root / entry["data"]).with_suffix(".csv"), document, series)
        audit["valid"] &= audit["csv_consistent"]
        scan = Scan(entry, document, series, audit)
        if audit["valid"]:
            try:
                scan.fit = analyze_series(series)
            except (ValueError, RuntimeError) as exc:
                scan.fit_error = str(exc)
        else:
            scan.fit_error = "Niezgodność surowych danych lub metadanych."
        scans.append(scan)
    return scans


def group_scans(scans):
    groups = {}
    for scan in scans:
        key = (scan.entry["mode"], scan.document["config"]["power_dbm"])
        groups.setdefault(key, []).append(scan)
    return groups


def group_mean(group):
    valid = [scan for scan in group if scan.audit["valid"] and np.all(np.isfinite(scan.series.y))]
    if not valid:
        return None, None, None
    series = valid[0].series
    if any(not np.array_equal(scan.series.x, series.x) for scan in valid[1:]):
        raise ValueError("Replicate axes differ. Fit the acquisitions individually.")
    matrix = np.stack([scan.series.y for scan in valid])
    mean = MeasurementSeries(series.mode, series.x, matrix.mean(axis=0), series.y_unit)
    spread = matrix.std(axis=0, ddof=1) if len(valid)>1 else None
    try:
        fit = analyze_series(mean)
    except (ValueError, RuntimeError):
        fit = None
    return mean, spread, fit


def repeat_statistics(group):
    collected = {}
    for scan in group:
        if scan.fit is None:
            continue
        for key, value in scan.fit.parameters.items():
            if isinstance(value, (int, float)) and math.isfinite(value):
                collected.setdefault(key, []).append(value)
    return {key: {"n": len(values), "mean": float(np.mean(values)),
                  "sd": float(np.std(values, ddof=1)) if len(values)>1 else None}
            for key, values in collected.items()}


def compare_readout(scans, window=(700, 4500)):
    """Apply the window selected from round one to independent later repeats."""
    rows = []
    for scan in scans:
        if scan.series.mode == "CW_ODMR" or scan.fit is None:
            continue
        config = PulsedConfig(**scan.document["config"])
        if (config.signal_start_ns, config.signal_stop_ns) == window:
            continue
        try:
            timing = replace(config, signal_start_ns=window[0], signal_stop_ns=window[1])
            timing.validate()
            y = np.asarray([pulsed_signal(point, timing) for point in scan.document["points"]], dtype=float)
            if scan.series.mode in FIXED_DARK_MODES:
                y *= 100
            alternative = MeasurementSeries(scan.series.mode, scan.series.x, y, scan.series.y_unit)
            fit = analyze_series(alternative)
        except (ValueError, RuntimeError):
            continue
        original_fit, original = scan.fit, scan.series
        def snr(series, model):
            rms = float(np.sqrt(np.mean((series.y-np.interp(series.x, model.x, model.y))**2)))
            amplitude = abs(model.parameters.get("height", model.parameters.get("amplitude")))
            return amplitude/rms if rms else None
        key, _, scale = _primary_parameters(scan.entry["mode"])[0]
        if scan.series.mode == "RABI":
            key, _, scale = _primary_parameters("RABI")[1]
        rows.append({"scan": scan.entry["name"], "mode": scan.entry["mode"],
                     "original_start_ns": config.signal_start_ns, "original_stop_ns": config.signal_stop_ns,
                     "new_start_ns": window[0], "new_stop_ns": window[1],
                     "original_r_squared": original_fit.r_squared, "new_r_squared": fit.r_squared,
                     "original_snr": snr(original, original_fit), "new_snr": snr(alternative, fit),
                     "parameter": key, "original_parameter": original_fit.parameters.get(key),
                     "new_parameter": fit.parameters.get(key), "display_scale": scale,
                     "original_height": original_fit.parameters.get("height"), "new_height": fit.parameters.get("height"),
                     "fit": fit.summary()})
    return rows


def write_csv(path, rows):
    if not rows:
        return
    fields = list(dict.fromkeys(key for row in rows for key in row))
    with path.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def export_results(out, scans, groups, manifest, windows):
    per_scan, points, per_group = [], [], []
    summary = {"campaign": manifest, "scans": [], "groups": [], "window_comparison": windows}
    for scan in scans:
        config = scan.document["config"]
        row = {"scan": scan.entry["name"], "run_id": scan.document["run_id"], "mode": scan.entry["mode"],
               "power_dbm": config["power_dbm"], "frequency_hz": config.get("frequency_hz"),
               "pi_ns": config.get("pi_ns"), "pi2_ns": config.get("pi2_ns"), "data": scan.entry["data"],
               **scan.audit, "fit_error": scan.fit_error}
        if scan.fit:
            row.update(r_squared=scan.fit.r_squared, delta_bic=scan.fit.delta_bic, **scan.fit.parameters)
        per_scan.append(row)
        summary["scans"].append({"name": scan.entry["name"], "data": scan.entry["data"], "config": config,
                                 "audit": scan.audit, "fit": scan.fit.summary() if scan.fit else None,
                                 "fit_error": scan.fit_error})
        for x, y in zip(scan.series.x, scan.series.y):
            points.append({"scan": scan.entry["name"], "mode": scan.entry["mode"], "power_dbm": config["power_dbm"],
                           "x": float(x), "x_unit": "Hz" if scan.series.mode in ("CW_ODMR", "PULSED_ODMR") else "s",
                           "signal": float(y), "signal_unit": scan.series.y_unit or "ratio", "run_id": scan.document["run_id"]})
    for (mode, power), group in groups.items():
        mean, spread, fit = group_mean(group)
        statistics = repeat_statistics(group)
        row = {"mode": mode, "power_dbm": power, "scans": len(group), "valid_scans": sum(s.audit["valid"] for s in group),
               "fit_scans": sum(s.fit is not None for s in group)}
        for parameter, values in statistics.items():
            row[f"{parameter}_mean"] = values["mean"]
            row[f"{parameter}_sd"] = values["sd"]
        if fit:
            row.update(mean_curve_r_squared=fit.r_squared, mean_curve_delta_bic=fit.delta_bic)
        per_group.append(row)
        summary["groups"].append({"mode": mode, "power_dbm": power, "statistics": statistics,
                                  "fit_mean_curve": fit.summary() if fit else None,
                                  "valid_scans": row["valid_scans"]})
        if mean is not None:
            write_csv(out / f"mean_{mode}_{power:g}dBm.csv", [{"x": float(x),
                       "signal_mean": float(y), "signal_sd": None if spread is None else float(spread[i]),
                       "x_unit": "Hz" if mode in ("CW", "PULSED_ODMR") else "s", "signal_unit": mean.y_unit or "ratio"}
                       for i, (x, y) in enumerate(zip(mean.x, mean.y))])
    write_csv(out / "campaign_results.csv", per_scan)
    write_csv(out / "campaign_points.csv", points)
    write_csv(out / "campaign_summary.csv", per_group)
    write_csv(out / "window_comparison.csv", [{key: value for key, value in row.items() if key != "fit"} for row in windows])
    (out / "analysis.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")
    return summary


def _axis(mode):
    if mode in ("CW", "PULSED_ODMR"):
        return 1e-6, "Częstotliwość MW (MHz)"
    if mode == "RABI":
        return 1e9, "Długość impulsu MW (ns)"
    if mode == "T1":
        return 1e3, "τ (ms)"
    return 1e6, "2τ (µs)"


def _primary_parameters(mode):
    if mode in ("CW", "PULSED_ODMR"):
        return (("center_mhz", "f₀ (MHz)", 1.), ("center_std_mhz", "u f₀ (MHz)", 1.),
                ("fwhm_mhz", "FWHM (MHz)", 1.), ("height", "Kontrast (p.p.)", 1.))
    if mode == "RABI":
        return (("rabi_mhz", "fR (MHz)", 1.), ("first_max_ns", "1. maksimum (ns)", 1.),
                ("pi_half_period_ns", "½ okresu (ns)", 1.), ("envelope_ns", "Zanik (ns)", 1.))
    factor, unit = (1e3, "ms") if mode == "T1" else (1e6, "µs")
    return (("decay_s", f"{mode} ({unit})", factor), ("decay_std_s", f"u fitu ({unit})", factor),
            ("amplitude", "Amplituda", 1.), ("offset", "Offset", 1.))


def _number(value, scale=1., frequency=False):
    if value is None:
        return "—"
    return f"{value*scale:.3f}" if frequency else f"{value*scale:.4g}"


def _statistic(stats, key, scale=1.):
    if key not in stats:
        return "—"
    record = stats[key]
    value = _number(record["mean"], scale, key == "center_mhz")
    return value if record["sd"] is None else f"{value} ± {_number(record['sd'], scale, key == 'center_mhz')}"


def _page(plt, title, subtitle, page):
    figure = plt.figure(figsize=(8.27, 11.69), facecolor="white")
    figure.text(.075, .95, title, fontsize=22, fontweight="bold", color="#152743", va="top")
    figure.text(.075, .905, subtitle, fontsize=10, color="#52627a", va="top")
    figure.text(.075, .035, "NV Lab  •  Kampania pomiarowa", fontsize=8, color="#52627a")
    figure.text(.925, .035, str(page), ha="right", fontsize=8, color="#52627a")
    return figure


def _paragraph(figure, y, text, *, size=10.4, width=92, color="#253550"):
    wrapped = "\n".join(fill(line, width=width) for line in text.splitlines())
    figure.text(.075, y, wrapped, fontsize=size, va="top", color=color, linespacing=1.5)
    return y - .018*(wrapped.count("\n")+1) - .012


def _table(figure, rectangle, columns, rows, widths=None, fontsize=9):
    axis = figure.add_axes(rectangle)
    axis.axis("off")
    table = axis.table(cellText=rows, colLabels=columns, colWidths=widths, cellLoc="center", bbox=[0, 0, 1, 1])
    table.auto_set_font_size(False)
    table.set_fontsize(fontsize)
    for (row, _), cell in table.get_celld().items():
        cell.set_edgecolor("#d9e3ef")
        if row == 0:
            cell.set_facecolor("#dce8f8")
            cell.set_text_props(color="#1b365d", fontweight="bold")
        else:
            cell.set_facecolor("#f5f8fc" if row % 2 else "white")
            cell.set_text_props(color="#20334f")


def _plot_style(axis):
    """Origin-like axes for every report figure (see nv_lab.plot_style)."""
    origin_axes(axis)


def _summary_page(plt, pdf, manifest, scans, groups):
    started = datetime.fromisoformat(manifest["started_utc"]).astimezone()
    ended = datetime.fromisoformat(manifest["ended_utc"]).astimezone() if manifest.get("ended_utc") else None
    time_text = started.strftime("%d.%m.%Y %H:%M") + (f" – {ended:%H:%M}" if ended else " – w toku")
    figure = _page(plt, "Kampania eksperymentalna NV", f"{time_text}   |   {manifest['state']}   |   "
                   f"{'SYMULACJA' if manifest['simulated'] else 'POMIARY SPRZĘTOWE'}", 1)
    total_points = sum(s.audit["points"] for s in scans)
    total_traces = sum(s.audit["traces"] for s in scans)
    valid = sum(s.audit["valid"] for s in scans)
    figure.text(.075, .855, f"{len(scans)} skanów   ·   {total_points:,} punktów   ·   {total_traces:,} przebiegów".replace(",", " "),
                fontsize=14, fontweight="bold", color="#2468ad")
    rows = []
    for (mode, power), group in groups.items():
        statistics = repeat_statistics(group)
        key, label, factor = _primary_parameters(mode)[0]
        if mode == "RABI":
            key, label, factor = _primary_parameters(mode)[1]
        _, _, fit = group_mean(group)
        rows.append([MODE_LABELS[mode], f"{power:g}", str(len(group)), label,
                     _statistic(statistics, key, factor), _number(fit.r_squared if fit else None)])
    if rows:
        _table(figure, [.075, .60, .85, .21], ["Pomiar", "dBm", "n", "Parametr", "Średnia ± SD", "R² średniej"],
               rows, [.19, .09, .07, .23, .25, .17], fontsize=8.6)
    y = _paragraph(figure, .575, f"Kryteria akwizycji spełniło {valid}/{len(scans)} skanów. "
                   "Sprawdzono kompletność punktów, kanał CH2, obcięcie, uśrednianie sprzętowe, świeży trigger "
                   "impulsowy i zgodność odtworzonego sygnału z zapisem CSV/JSON.")
    cw, pulsed = groups.get(("CW", -10.)), groups.get(("PULSED_ODMR", -10.))
    if cw and pulsed:
        ca = repeat_statistics(cw).get("height", {}).get("mean")
        pa = repeat_statistics(pulsed).get("height", {}).get("mean")
        if ca is not None and pa is not None:
            y = _paragraph(figure, y, f"Kontrast dopasowanego rezonansu przy −10 dBm wynosi {ca:.3f} p.p. dla CW "
                           f"oraz {pa:.3f} p.p. dla Pulsed ODMR. Różnica {pa-ca:+.3f} p.p. "
                           "Oba sygnały obliczono z par RF OFF/ON albo odczytów bez/z impulsem; okna i czasy opisano dalej.")
    field_groups = [group_mean(group)[2] for key, group in groups.items() if key[0] in ("CW", "PULSED_ODMR")]
    resolved = [fit for fit in field_groups if fit and fit.field["estimate"] is not None]
    if resolved:
        y = _paragraph(figure, y, f"Rozdzielone pary występują w {len(resolved)} średnich widmach. "
                       "Dopasowania podają projekcje przy E = 0 MHz i wymagają fizycznego przypisania orientacji NV.")
    else:
        y = _paragraph(figure, y, "Liczbowe wyznaczenie pola B wymaga rozdzielonych par Zeemana. "
                       "W zmierzonych widmach brak takich par, więc wynik pola pozostaje nieokreślony.")
    y = _paragraph(figure, y, "Niepewności SD w tabeli opisują rozrzut niezależnych powtórzeń (n). "
                   "u fitu pochodzi z lokalnej macierzy kowariancji modelu. R² i ΔBIC porównują dopasowanie "
                   "do stałego poziomu. Niepewności nie obejmują systematycznej kalibracji pola, mocy ani temperatury.")
    if scans:
        ident = scans[0].document["identities"]
        pulse = ident.get("pulse_streamer", {})
        pulse_text = (f"Pulse Streamer {pulse.get('serial', '—')} · firmware {pulse.get('firmware', '—')}"
                      if isinstance(pulse, dict) else str(pulse))
        figure.text(.075, max(y-.025, .125), "Aparatura", fontsize=12, fontweight="bold", color="#152743")
        _paragraph(figure, max(y-.025, .125)-.024, f"{ident.get('scope', '—')}\n{ident.get('sg386', '—')}\n"
                   + pulse_text, size=8.7, width=105)
    pdf.savefig(figure)
    plt.close(figure)


def _mode_page(plt, pdf, mode, power, group, page):
    factor, xlabel = _axis(mode)
    mean, spread, fitted = group_mean(group)
    figure = _page(plt, MODE_LABELS[mode], f"{power:g} dBm   |   {len(group)} powtórzeń   |   pomiar {group[0].document['config']['points']} punktów", page)
    main = figure.add_axes([.12, .55, .81, .32])
    residual = figure.add_axes([.12, .385, .81, .115])
    colors = ("#7a9cd0", "#62a38f", "#cfa770", "#968ac3")
    for i, scan in enumerate(group):
        main.plot(scan.series.x*factor, scan.series.y, ".-", color=colors[i % len(colors)], lw=.7, ms=2.8,
                  alpha=.72, label=scan.entry["name"].split("/")[0])
    if mean is not None:
        main.plot(mean.x*factor, mean.y, ".", ms=4, color="#193f78", label="Średnia")
        if spread is not None:
            main.fill_between(mean.x*factor, mean.y-spread, mean.y+spread, color="#739ad2", alpha=.16, label="± SD")
        if fitted is not None:
            main.plot(fitted.x*factor, fitted.y, linewidth=1.8, color="#b56819", label="Fit średniej")
            difference = mean.y-np.interp(mean.x, fitted.x, fitted.y)
            residual.plot(mean.x*factor, difference, ".", ms=3, color="#193f78")
    unit = group[0].series.y_unit
    main.set_ylabel("Kontrast (%)" if unit == "%" else "Różnica stosunków odczytu")
    main.tick_params(labelbottom=False)
    residual.axhline(0, color="#858e99", linewidth=.8)
    residual.set_ylabel("Reszty")
    residual.set_xlabel(xlabel)
    _plot_style(main)
    _plot_style(residual)
    main.legend(loc="best", fontsize=8, ncol=2, frameon=False)
    fields = _primary_parameters(mode)
    rows = []
    for index, scan in enumerate(group):
        fit = scan.fit
        rows.append([str(index+1)]+[_number(fit.parameters.get(key), scale, key == "center_mhz") if fit else "—" for key, _, scale in fields]
                    +[_number(fit.r_squared if fit else None)])
    statistics = repeat_statistics(group)
    rows.append(["Śr. ± SD"]+[_statistic(statistics, key, scale) for key, _, scale in fields]+["—"])
    rows.append(["Fit średniej"]+[_number(fitted.parameters.get(key), scale, key == "center_mhz") if fitted else "—" for key, _, scale in fields]+
                [_number(fitted.r_squared if fitted else None)])
    _table(figure, [.075, .19, .85, .13], ["Seria"]+[label for _, label, _ in fields]+["R²"], rows, fontsize=8.1)
    cfg = group[0].document["config"]
    if mode == "CW":
        text = f"AVER {cfg['scope_average_count']}×, {cfg['averages']} para RF OFF/ON na punkt, CH2 50 mV/div. "
        text += "Kontrast = 100·(OFF−ON)/OFF. Wysokość Lorentza względem dopasowanego tła podano w p.p."
    else:
        text = f"AVER {cfg['average_count']}×, CH2 50 mV/div, f = {cfg['frequency_hz']/1e6:.4f} MHz (poza skanem f), "
        text += f"π = {cfg['pi_ns']} ns, okno {cfg['signal_start_ns']}–{cfg['signal_stop_ns']} ns od laser ON. "
        if mode == "RABI":
            text += "Pierwsze maksimum i połowę okresu podano oddzielnie; tłumienie i faza przesuwają maksimum sygnału."
        elif mode == "PULSED_ODMR":
            text += f"Ciemna przerwa {cfg['dark_ns']/1000:g} µs, kontrast z pary bez π/z π."
        elif mode == "T1":
            text += "Inwersja/bez MW, czas od końca π do ponownego włączenia lasera."
        else:
            text += f"π/2 = {cfg['pi2_ns']} ns, echo Hahna, fazy końcowego π/2 0°/180°."
    y = _paragraph(figure, .165, text, size=9, width=103)
    if fitted is not None:
        alt = fitted.parameters.get("stretched")
        if alt:
            scale = 1e3 if mode == "T1" else 1e6
            y = _paragraph(figure, y, f"Zanik rozciągnięty daje T = {alt['decay_s']*scale:.3g}, "
                           f"p = {alt['exponent']:.3g}, poprawa BIC {alt['bic_improvement']:.1f}. "
                           "Tabela zachowuje model wykładniczy wspólny dla powtórzeń.", size=8.7, width=105)
        elif mode in ("T1", "T2"):
            _paragraph(figure, y, f"Zakres trwa do {fitted.parameters['range_in_tau']:.2f} × T. "
                       f"ΔBIC wobec stałej: {fitted.delta_bic:.1f}.", size=8.7, width=105)
    pdf.savefig(figure)
    plt.close(figure)


def _magnetometry_page(plt, pdf, groups, page):
    figure = _page(plt, "Pole magnetyczne", "Analiza rozszczepienia rezonansów w danych ODMR", page)
    axis = figure.add_axes([.12, .50, .81, .36])
    rows = []
    estimates = []
    for (mode, power), group in groups.items():
        if mode not in ("CW", "PULSED_ODMR"):
            continue
        mean, _, fit = group_mean(group)
        if mean is None or fit is None:
            continue
        # Show line shapes together without hiding their measured units in the table.
        scale = np.ptp(mean.y)
        baseline = np.min(mean.y)
        axis.plot(mean.x/1e6, (mean.y-baseline)/scale, ".-", lw=.9, ms=2.7, label=f"{MODE_LABELS[mode]}, {power:g} dBm")
        field = fit.field
        estimate = field["estimate"]
        if estimate:
            estimates.append((mode, power, estimate))
        rows.append([f"{MODE_LABELS[mode]} {power:g}", str(fit.parameters["lines"]),
                     _number(fit.parameters["center_mhz"], frequency=True), _number(fit.parameters["fwhm_mhz"]),
                     str(len(field["pairs"])), _number(field["resolution_scale_mt"])])
    axis.set_xlabel("Częstotliwość (MHz)")
    axis.set_ylabel("Sygnał znormalizowany 0–1")
    axis.legend(fontsize=8, frameon=False)
    _plot_style(axis)
    if rows:
        _table(figure, [.075, .32, .85, .115], ["Tryb / dBm", "Linie", "f₀ (MHz)", "FWHM (MHz)", "Pary", "Skala (mT)"],
               rows, [.28, .10, .17, .18, .10, .17], fontsize=8.4)
    y = .29
    if estimates:
        for mode, power, field in estimates:
            projections = ", ".join(f"{v:.4f} mT" for v in field["projections_mt"])
            y = _paragraph(figure, y, f"{MODE_LABELS[mode]} {power:g} dBm — projekcje przy E = 0: {projections}.", size=9.5)
    else:
        y = _paragraph(figure, y, "W badanych widmach dopasowanie nie wyodrębniło rozdzielonych par f−/f+. "
                       "Szerokość linii ogranicza możliwość wyznaczenia pola z rozszczepienia. Skala w tabeli to FWHM/(2γ), "
                       "orientacyjna separacja odpowiadająca szerokości linii, bez interpretacji jako pomiar B lub jego granica.", size=9.5)
    y = _paragraph(figure, y, "Model osiowy NV: |B∥| = √[((f+−f−)/2)²−E²]/γ; γ = 28,02495 MHz/mT. "
                   "Cztery różne projekcje dają |B| = √(3/4·ΣB∥²). Wektor wymaga przypisania osi krystalicznych i znaków. "
                   "E pochodzi z kalibracji rozszczepienia zeropolowego.", size=9.5)
    _paragraph(figure, max(y, .085), "Rekonstrukcję pola opisano w M. Chipaux i in., Magnetic imaging with an ensemble of NV centres (arXiv:1410.0178) "
               "oraz Proximity-Induced Artefacts in Magnetic Imaging with NV Ensembles, Sensors 18, 1290 (doi:10.3390/s18041290).", size=8.2, width=110)
    pdf.savefig(figure)
    plt.close(figure)


def _waveform_page(plt, pdf, scans, page):
    figure = _page(plt, "Kontrola przebiegów", "Zapisane napięcia CH2 przy najsilniejszym sygnale i okna odczytu", page)
    example_modes = ("PULSED_ODMR", "RABI", "T1", "T2")
    for i, mode in enumerate(example_modes):
        scan = next((scan for scan in scans if scan.entry["mode"] == mode and scan.audit["valid"]), None)
        if scan is None:
            continue
        cfg = PulsedConfig(**scan.document["config"])
        index = int(np.argmax(scan.series.y)) if mode in FIXED_DARK_MODES else 0
        point = scan.document["points"][index]
        axis = figure.add_axes([.12, .72-i*.181, .81, .13])
        reference_label, signal_label = ("Faza 180°", "Faza 0°") if mode == "T2" else ("Bez MW", "Z MW")
        for key, name, color in (("reference_trace", reference_label, "#259275"),
                                 ("signal_trace", signal_label, "#2468ad")):
            trace = point[key]
            t = (trace["t0_s"]+trace["dt_s"]*np.arange(len(trace["samples_v"])))*1e6-cfg.trigger_lead_ns/1000
            axis.plot(t, np.asarray(trace["samples_v"])*1000, linewidth=.9, label=name, color=color)
        for name, (start, stop) in cfg.integration_windows_ns().items():
            color = {"baseline": "#9ba3ae", "signal": "#7ca9e9", "reference": "#80cdb4"}[name]
            axis.axvspan((start-cfg.trigger_lead_ns)/1000, (stop-cfg.trigger_lead_ns)/1000, color=color, alpha=.28)
        axis.set_title(f"{MODE_LABELS[mode]} — {point['index']+1}. punkt", fontsize=10, loc="left")
        axis.set_ylabel("mV")
        axis.set_xlabel("Czas od laser ON (µs)", fontsize=9)
        _plot_style(axis)
        if i == 0:
            axis.legend(loc="lower right", fontsize=8, frameon=False)
    _paragraph(figure, .095, "Szary obszar oznacza tło ciemne, niebieski integrację sygnału, a zielony okno referencyjne. "
               "W T1 i T2 użyto wspólnej skali pary z późnego okna. Surowe przebiegi każdego punktu są w plikach JSON.",
               size=8.6, width=110)
    pdf.savefig(figure)
    plt.close(figure)


def _readout_page(plt, pdf, windows, page):
    figure = _page(plt, "Okno integracji", "Wpływ integracji 0,7–4,5 µs na jakość sygnału", page)
    axis = figure.add_axes([.12, .51, .81, .34])
    modes = ("RABI", "PULSED_ODMR", "T1", "T2")
    groups = {mode: [row for row in windows if row["mode"] == mode] for mode in modes}
    x = np.arange(len(modes))
    for i, mode in enumerate(modes):
        records = groups[mode]
        if not records:
            continue
        before = [row["original_r_squared"] for row in records]
        after = [row["new_r_squared"] for row in records]
        axis.bar(x[i]-.16, np.mean(before), width=.3, color="#7b98c3", label="Okno pomiaru" if i == 0 else None)
        axis.bar(x[i]+.16, np.mean(after), width=.3, color="#268e74", label="0,7–4,5 µs" if i == 0 else None)
        for a, b in zip(before, after):
            axis.plot([i-.16, i+.16], [a, b], "o-", color="#263e5c", lw=.6, ms=3, alpha=.7)
    axis.set_xticks(x, [MODE_LABELS[mode] for mode in modes])
    axis.set_ylabel("R² dopasowania")
    axis.set_ylim(0, 1.06)
    axis.legend(frameon=False, loc="lower right")
    _plot_style(axis)
    rows = []
    for mode, records in groups.items():
        if records:
            validation = [row for row in records if row["scan"].startswith(("round-02/", "round-03/")) and
                          row["original_snr"] is not None and row["new_snr"] is not None]
            indices = [row for row in records if row["original_snr"] is not None and row["new_snr"] is not None]
            before = float(np.mean([row["original_snr"] for row in indices])) if indices else None
            after = float(np.mean([row["new_snr"] for row in indices])) if indices else None
            rows.append([MODE_LABELS[mode], str(len(records)), _number(before), _number(after),
                         f"{sum(r['new_snr'] > r['original_snr'] for r in validation)}/{len(validation)}" if validation else "—"])
    if rows:
        _table(figure, [.075, .32, .85, .135], ["Tryb", "n", "SNR pomiaru", "SNR 0,7–4,5 µs", "Poprawa — II/III"],
               rows, [.22, .08, .23, .25, .22], fontsize=9)
    y = _paragraph(figure, .28, "Dłuższe okno wybrano na podstawie przebiegów pierwszej serii. "
                   "W seriach II i III sprawdzano ten sam przedział, bez ponownego strojenia okna. SNR to stosunek "
                   "amplitudy dopasowania do RMS reszt, użyty do porównania identycznych zapisów CH2.", size=10)
    _paragraph(figure, y, "Postprocessing zachowuje okno tła, sposób referencji, próbki, RF i sekwencje pomiarowe. "
               "Zestawienie window_comparison.csv zawiera parametry oraz R² obu fitów dla każdego skanu. "
               "Zmiana okna nie jest zmianą czasu koherencji próbki. Wartości dopasowań mogą się przesunąć przez szum i odpowiedź optyczną.", size=10)
    pdf.savefig(figure)
    plt.close(figure)


def write_report(path, manifest, scans, groups, windows):
    import matplotlib
    matplotlib.use("Agg")
    from matplotlib import pyplot as plt
    from matplotlib.backends.backend_pdf import PdfPages

    apply_origin_style(plt)
    with PdfPages(path, metadata={"Title": "NV Lab — kampania pomiarowa", "Subject": "ODMR, Rabi, T1, T2 echo i pole magnetyczne"}) as pdf:
        _summary_page(plt, pdf, manifest, scans, groups)
        page = 2
        for (mode, power), group in groups.items():
            _mode_page(plt, pdf, mode, power, group, page)
            page += 1
        _magnetometry_page(plt, pdf, groups, page)
        _waveform_page(plt, pdf, scans, page+1)
        if windows:
            _readout_page(plt, pdf, windows, page+2)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("campaign", type=Path, help="Folder containing campaign.json and raw runs")
    parser.add_argument("--output-dir", type=Path)
    args = parser.parse_args(argv)
    manifest = json.loads((args.campaign / "campaign.json").read_text(encoding="utf-8-sig"))
    scans = load_scans(args.campaign, manifest)
    if not scans:
        parser.error("The campaign has no completed scans.")
    out = args.output_dir or args.campaign / "analysis"
    out.mkdir(parents=True, exist_ok=True)
    groups = group_scans(scans)
    windows = compare_readout(scans)
    export_results(out, scans, groups, manifest, windows)
    write_report(out / "report.pdf", manifest, scans, groups, windows)
    print(f"Analyzed {len(scans)} completed scans; report: {out / 'report.pdf'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
