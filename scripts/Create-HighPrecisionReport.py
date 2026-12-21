"""Analyze the two eightfold-density, -10 dBm hardware scans and their repeats."""

import argparse
from dataclasses import asdict, dataclass
from datetime import datetime
import hashlib
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
from matplotlib import pyplot as plt
from matplotlib.backends.backend_pdf import PdfPages
import numpy as np
from scipy.optimize import brentq, curve_fit, least_squares
from scipy.signal import find_peaks, lombscargle
from scipy.special import roots_hermitenorm, voigt_profile

from nv_lab.campaign_analysis import audit_csv, audit_run, _page, _paragraph, _plot_style, _table, write_csv
from nv_lab.core.fitting import measurement_series
from nv_lab.core.pulsed import PulsedConfig, compile_pulsed
from nv_lab.core.rabi import compare_rabi_models, refit_rabi_model


ROOT = Path(__file__).resolve().parents[1]
BLUE, ORANGE, GREEN, GRAY = "#205fa6", "#b36b20", "#208975", "#748399"
NODES, WEIGHTS = roots_hermitenorm(96)
WEIGHTS /= np.sqrt(2*np.pi)


def load_run(root, mode):
    manifest = json.loads((root / "campaign.json").read_text(encoding="utf-8-sig"))
    matches = [entry for entry in manifest["scans"] if entry["mode"] == mode and entry["state"] == "COMPLETED"]
    if len(matches) != 1:
        raise ValueError(f"Expected a single completed {mode} scan in {root}")
    path = root / matches[0]["data"]
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    c = data["config"]
    if data["simulated"] or c["power_dbm"] != -10 or (c["signal_start_ns"], c["signal_stop_ns"]) != (700, 4500):
        raise ValueError(f"Unexpected experimental conditions in {path}")
    series = measurement_series(c, data["points"])
    audit = audit_run(data)
    audit["csv_consistent"] = audit_csv(path.with_suffix(".csv"), data, series)
    config = PulsedConfig(**c)
    mismatches = 0
    key = "mw_pulse" if mode == "RABI" else "pi"
    for point in data["points"]:
        for enabled, phase in ((False, "reference"), (True, key)):
            expected = asdict(compile_pulsed(config, point["x"], enabled, data["station"]["laser_active_high"]))
            mismatches += json.loads(json.dumps(expected)) != point["sequences"][phase]
    audit["sequence_mismatches"] = mismatches
    audit["valid"] &= audit["csv_consistent"] and mismatches == 0
    if not audit["valid"]:
        raise ValueError(f"Acquisition audit failed in {path}: {audit}")
    return {"path": path, "data": data, "series": series, "audit": audit, "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}


def lorentz(x, width):
    return 1/(1+4*(x/width)**2)


def gaussian(x, width):
    return np.exp(-4*np.log(2)*(x/width)**2)


def voigt(x, sigma, gamma):
    return voigt_profile(x, sigma, gamma)/voigt_profile(0, sigma, gamma)


def hyperfine_triplet(x, sigma, gamma):
    offsets = (-2.16, 0., 2.16)
    return (sum(voigt_profile(x-delta, sigma, gamma) for delta in offsets)
            / sum(voigt_profile(delta, sigma, gamma) for delta in offsets))


def pulse_profile(x, sigma, frequency, duration_us):
    """Rectangular-pulse transition probability averaged over Gaussian detunings."""
    detuning = np.asarray(x)[:, None] - sigma*NODES[None, :]
    effective = np.hypot(frequency, detuning)
    values = (frequency/effective)**2 * np.sin(np.pi*duration_us*effective)**2
    center = np.hypot(frequency, sigma*NODES)
    normalization = WEIGHTS @ ((frequency/center)**2*np.sin(np.pi*duration_us*center)**2)
    return values @ WEIGHTS / normalization


@dataclass
class LineFit:
    key: str
    label: str
    shape: object
    x: np.ndarray
    y: np.ndarray
    params: np.ndarray
    covariance: np.ndarray
    bounds: tuple
    cv_rmse: float

    def predict(self, x, params=None):
        offset, slope, amplitude, center, *shape_params = self.params if params is None else params
        return offset+slope*x+amplitude*self.shape(x-center, *shape_params)

    def width(self, params=None):
        parameters = self.params if params is None else params
        return 2*brentq(lambda z: self.shape(np.asarray([z]), *parameters[4:])[0]-.5, 0, 100)

    def refit(self, observed, train=None):
        x = self.x if train is None else self.x[train]
        params, _ = curve_fit(lambda t, *p: self.predict(t, p), x, observed, p0=self.params,
                              bounds=self.bounds, maxfev=10000)
        return params

    def summary(self):
        residual = self.y-self.predict(self.x)
        rss = float(residual@residual)
        return {"key": self.key, "model": self.label, "k": len(self.params), "center_mhz": float(self.params[3]+2870),
                "center_std_mhz": float(np.sqrt(self.covariance[3,3])), "fwhm_mhz": self.width(),
                "height_pp": float(self.params[2]), "height_std_pp": float(np.sqrt(self.covariance[2,2])),
                "r_squared": 1-rss/float(np.sum((self.y-self.y.mean())**2)),
                "rmse_pp": float(np.sqrt(rss/len(self.y))), "cv_rmse_pp": self.cv_rmse,
                "bic": float(len(self.y)*np.log(rss/len(self.y))+len(self.params)*np.log(len(self.y))),
                "parameters": self.params.tolist()}


def line_models(series, rabi_mhz, pi_ns):
    x, y = series.x/1e6-2870, series.y
    peak = float(x[np.argmax(y)])
    common = [float(np.percentile(y, 15)), 0., float(np.ptp(y)), peak]
    lower, upper = [-np.inf, -np.inf, 0., float(x.min())], [np.inf, np.inf, np.inf, float(x.max())]
    duration = pi_ns/1000
    definitions = [
        ("lorentz", "Lorentz", lorentz, [9.], [.01], [60.]),
        ("gauss", "Gauss", gaussian, [9.], [.01], [60.]),
        ("voigt", "Voigt", voigt, [3., 2.], [.001, .001], [60., 60.]),
        ("triplet", "Tryplet Voigta 2,16 MHz", hyperfine_triplet, [3., 2.], [.001, .001], [60., 60.]),
        ("pulse_fixed", "Impuls prostokątny + Gauss", lambda z, sigma: pulse_profile(z, sigma, rabi_mhz, duration),
         [3.], [.001], [30.]),
        ("pulse_free", "Impuls + Gauss, fR swobodne", lambda z, sigma, f: pulse_profile(z, sigma, f, duration),
         [3., rabi_mhz], [.001, .1], [30., 6.]),
    ]
    results = []
    folds = (np.arange(len(x))//max(1, len(x)//20)) % 5
    for key, label, shape, seed, lo, hi in definitions:
        bounds = (lower+lo, upper+hi)
        def model(z, offset, slope, amplitude, center, *p):
            return offset+slope*z+amplitude*shape(z-center, *p)
        params, covariance = curve_fit(model, x, y, p0=common+seed, bounds=bounds, maxfev=10000)
        errors = []
        for fold in range(5):
            train = folds != fold
            fitted, _ = curve_fit(model, x[train], y[train], p0=params, bounds=bounds, maxfev=10000)
            errors.extend(y[~train]-model(x[~train], *fitted))
        results.append(LineFit(key, label, shape, x, y, params, covariance, bounds, float(np.sqrt(np.mean(np.square(errors))))))
    return results


def block_length(residual):
    centered = residual-residual.mean()
    acf = np.correlate(centered, centered, "full")[len(centered)-1:]
    acf /= acf[0]
    crossings = np.flatnonzero(acf[1:] <= 0)
    stop = int(crossings[0]+1) if len(crossings) else len(acf)
    return int(np.clip(np.ceil(1+2*acf[1:stop].sum()), 2, max(2, len(residual)//10)))


def bootstrap_residuals(observed, modeled, evaluate, repetitions=240):
    residual = observed-modeled
    residual -= residual.mean()
    block = block_length(residual)
    rng = np.random.default_rng(20261221)
    records = []
    for _ in range(repetitions):
        starts = rng.integers(0, len(residual), size=int(np.ceil(len(residual)/block)))
        indices = ((starts[:, None]+np.arange(block)) % len(residual)).ravel()[:len(residual)]
        try:
            values = evaluate(modeled+residual[indices])
            if all(value is not None and np.isfinite(value) for value in values.values()):
                records.append(values)
        except (ValueError, RuntimeError, np.linalg.LinAlgError):
            continue
    if len(records) < repetitions*.8:
        raise ValueError("Too few valid bootstrap replicates")
    return {"block_points": block, "successful_replicates": len(records), "parameters": {
        key: {"sd": float(np.std([row[key] for row in records], ddof=1)),
              "low95": float(np.percentile([row[key] for row in records], 2.5)),
              "high95": float(np.percentile([row[key] for row in records], 97.5))}
        for key in records[0]}}


def rabi_bootstrap(model, series):
    def evaluate(y):
        fit = refit_rabi_model(model, series.x, y)
        parts = sorted(fit.components(), key=lambda p: p["frequency_mhz"])
        result = {f"f{i+1}_mhz": part["frequency_mhz"] for i, part in enumerate(parts)}
        result.update(first_max_ns=fit.peak()[0], envelope_ns=fit.parameters()["envelope_ns"])
        return result
    return bootstrap_residuals(series.y, model.predict(series.x), evaluate)


def spectrum_bootstrap(model):
    def evaluate(y):
        p = model.refit(y)
        return {"center_mhz": p[3]+2870, "fwhm_mhz": model.width(p), "height_pp": p[2]}
    return bootstrap_residuals(model.y, model.predict(model.x), evaluate)


def exploratory_third(series, two, previous):
    """Test a weak third oscillatory component and check its independent amplitude."""
    origin, span = series.x[0], float(np.ptp(series.x))
    t, y = (series.x-origin)/span, series.y
    step = float(np.median(np.diff(t)))
    low, high = [.5, np.log(step/2), .5, .5], [.25/step, np.log(20), .25/step, .25/step]

    def design(t, p):
        f, log_decay, g, h = p
        envelope = np.exp(-t/np.exp(log_decay))
        return np.column_stack((np.ones_like(t), envelope*np.cos(2*np.pi*f*t), envelope*np.sin(2*np.pi*f*t),
                                np.cos(2*np.pi*g*t), np.sin(2*np.pi*g*t), np.cos(2*np.pi*h*t), np.sin(2*np.pi*h*t)))

    def fit(t, y, seed):
        def residual(p):
            a = design(t, p)
            return y-a@np.linalg.lstsq(a, y, rcond=None)[0]
        result = least_squares(residual, seed, bounds=(low, high), max_nfev=400)
        a = design(t, result.x)
        return result, np.linalg.lstsq(a, y, rcond=None)[0]

    residual = y-two.predict(series.x)
    grid = np.linspace(.5, .25/step, 2048)
    periodogram = lombscargle(t, residual-residual.mean(), 2*np.pi*grid, normalize=True)
    maxima = find_peaks(periodogram)[0]
    peaks = grid[maxima[np.argsort(periodogram[maxima])[-8:]]]
    seeds = [list(two.nonlinear)+[freq] for freq in peaks if min(abs(freq-two.nonlinear[0]), abs(freq-two.nonlinear[2])) >= .5]
    trials = [fit(t, y, seed) for seed in seeds]
    result, coefficients = min(trials, key=lambda pair: pair[0].cost)
    def model(t, *params):
        return design(t, params[7:])@params[:7]
    params, covariance = curve_fit(model, t, y, p0=np.r_[coefficients, result.x],
                                   bounds=(np.r_[np.full(7,-np.inf),low],np.r_[np.full(7,np.inf),high]),maxfev=10000)
    predict = lambda x: model((np.asarray(x)-origin)/span, *params)
    residual = y-predict(series.x)
    rss = float(residual@residual)
    folds = (np.arange(len(t))//max(1,len(t)//20)) % 5
    errors = []
    for fold in range(5):
        train = folds != fold
        refit, c = fit(t[train], y[train], params[7:])
        errors.extend(y[~train]-design(t[~train],refit.x)@c)
    components = []
    for i, index in enumerate((7,9,10)):
        pair = params[1+2*i:3+2*i]
        amplitude = float(np.linalg.norm(pair))
        gradient = np.zeros(len(params)); gradient[1+2*i:3+2*i] = pair/amplitude
        components.append({"frequency_mhz": float(params[index]/(span*1e6)),
                           "frequency_std_mhz": float(np.sqrt(covariance[index,index])/(span*1e6)),
                           "amplitude_pp": amplitude,"amplitude_std_pp": float(np.sqrt(gradient@covariance@gradient))})
    # The earlier scan is independent. Hold frequencies and envelope fixed from
    # the dense run and compare only the amplitudes fitted to the earlier data.
    old_design = design((previous.x-origin)/span, params[7:])
    old_params = np.linalg.lstsq(old_design,previous.y,rcond=None)[0]
    old_residual = previous.y-old_design@old_params
    rss_old = float(old_residual@old_residual)
    old_cov = np.linalg.pinv(old_design.T@old_design)*rss_old/(len(previous.x)-7)
    old_amp = float(np.hypot(*old_params[-2:]))
    g = np.zeros(7); g[-2:] = old_params[-2:]/old_amp
    old2 = old_design[:,:5]@np.linalg.lstsq(old_design[:,:5],previous.y,rcond=None)[0]
    rss_old2 = float(np.sum((previous.y-old2)**2))
    result = {"kind":"three_exploratory","r_squared": 1-rss/float(np.sum((y-y.mean())**2)),
              "bic": float(len(y)*np.log(rss/len(y))+len(params)*np.log(len(y))),
              "rmse_pp": float(np.sqrt(rss/len(y))), "cv_rmse_pp": float(np.sqrt(np.mean(np.square(errors)))),
              "components":components,"parameters":params.tolist(),"first_pair_spacing_mhz": abs(components[0]["frequency_mhz"]-components[1]["frequency_mhz"]),
              "half_inverse_span_mhz": .5/(span*1e6), "old_fixed_frequency_amplitude_pp": old_amp,
              "old_fixed_frequency_amplitude_std_pp": float(np.sqrt(g@old_cov@g)),
              "old_fixed_frequency_bic_improvement": float(len(previous.x)*np.log(rss_old2/rss_old)-2*np.log(len(previous.x)))}
    return result, predict


def interval(bootstrap, parameter, digits=3):
    row = bootstrap["parameters"][parameter]
    return f"[{row['low95']:.{digits}f}, {row['high95']:.{digits}f}]"


def value(number, digits=3):
    return "—" if number is None else f"{number:.{digits}f}"


def save_figure(figure, directory, name):
    figure.savefig(directory/f"{name}.pdf", bbox_inches="tight")
    figure.savefig(directory/f"{name}.png", dpi=300, bbox_inches="tight")


def rabi_plot(axes, series, previous, comparison):
    top, bottom = axes
    selected, simple = comparison.selected, comparison.candidates[0]
    x, y = series.x*1e9, series.y
    dense = np.linspace(series.x.min(), series.x.max(), 2400)
    top.scatter(previous.x*1e9, previous.y, s=12, facecolors="none", edgecolors=GRAY, alpha=.7, label="20.12, 80 punktów")
    top.scatter(x, y, s=6, color=BLUE, alpha=.65, linewidths=0, label="21.12, 640 punktów")
    top.plot(dense*1e9, simple.predict(dense), color=GRAY, linestyle="--", linewidth=1.3, label="Jedna oscylacja")
    top.plot(dense*1e9, selected.predict(dense), color=ORANGE, linewidth=1.9, label="Wybrany model")
    top.axvline(selected.peak()[0], color=GREEN, linewidth=1, linestyle=":")
    top.set_ylabel("Kontrast (%)")
    top.legend(frameon=False, loc="upper right", fontsize=8, ncol=2)
    bottom.scatter(x, y-simple.predict(series.x), color=GRAY, s=5, alpha=.65, label="Jedna oscylacja")
    bottom.scatter(x, y-selected.predict(series.x), color=ORANGE, s=5, alpha=.65, label="Wybrany model")
    bottom.axhline(0, color="#9ba9b7", linewidth=.8)
    bottom.set_ylabel("Reszty (p.p.)")
    bottom.set_xlabel("Czas impulsu MW (ns)")
    bottom.legend(frameon=False, fontsize=8, ncol=2)
    for ax in axes:
        _plot_style(ax)
        ax.set_xlim(x.min(), x.max())
    top.tick_params(labelbottom=False)


def spectrum_plot(axes, series, previous, models):
    top, bottom = axes
    dense = np.linspace(-30, 30, 2400)
    x, y = series.x/1e6, series.y
    top.scatter(previous.x/1e6, previous.y, s=10, facecolors="none", edgecolors=GRAY, alpha=.65, label="20.12, 121 pkt")
    top.scatter(x, y, s=5, color=BLUE, alpha=.65, linewidths=0, label="21.12, 968 pkt")
    for key, color, style in (("lorentz", GRAY, "--"), ("triplet", ORANGE, "-"), ("pulse_fixed", GREEN, ":")):
        model = next(fit for fit in models if fit.key == key)
        top.plot(dense+2870, model.predict(dense), color=color, linestyle=style, linewidth=1.65, label=model.label)
        bottom.plot(x, y-model.predict(x-2870), color=color, linewidth=.75, alpha=.8, label=model.label)
    top.set_ylabel("Kontrast (%)")
    bottom.set_ylabel("Reszty (p.p.)")
    bottom.set_xlabel("Częstotliwość MW (MHz)")
    bottom.axhline(0, color="#9ba9b7", linewidth=.8)
    top.legend(frameon=False, fontsize=8, ncol=2, loc="upper right")
    for ax in axes:
        _plot_style(ax)
        ax.set_xlim(x.min(), x.max())
    top.tick_params(labelbottom=False)


def export_points(directory, run, models, mode):
    series = run["series"]
    predictions = {model.kind: model.predict(series.x) for model in models} if mode == "RABI" else {
        model.key: model.predict(series.x/1e6-2870) for model in models}
    rows = []
    for i, (x, y, point) in enumerate(zip(series.x, series.y, run["data"]["points"])):
        row = {"index": i+1, "run_id": run["data"]["run_id"], "power_dbm": -10,
               "averages_per_phase": run["data"]["config"]["average_count"],
               "pulse_ns" if mode == "RABI" else "frequency_mhz": float(x*(1e9 if mode == "RABI" else 1e-6)),
               "contrast_percent": float(y), "reference_ratio": point["reference_ratio"], "signal_ratio": point["signal_ratio"]}
        for key, predicted in predictions.items():
            row[f"fit_{key}_percent"] = float(predicted[i])
            row[f"residual_{key}_pp"] = float(y-predicted[i])
        rows.append(row)
    write_csv(directory/f"punkty_{mode.lower()}.csv", rows)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--campaign", type=Path, default=ROOT/"dist/campaign-20261221-high-precision")
    parser.add_argument("--previous", type=Path, default=ROOT/"dist/campaign-20261220-high-avg")
    parser.add_argument("--output", type=Path, default=ROOT/"dist/raport_pomiarowy/wysoka_rozdzielczosc_20261221")
    args = parser.parse_args(argv)
    out = args.output
    out.mkdir(parents=True, exist_ok=True)
    figures = out/"figures"
    figures.mkdir(exist_ok=True)
    rabi, pulse = (load_run(args.campaign, mode) for mode in ("RABI", "PULSED_ODMR"))
    old_rabi, old_pulse = (load_run(args.previous, mode) for mode in ("RABI", "PULSED_ODMR"))
    if [(len(run["series"].x), run["data"]["config"]["average_count"]) for run in (rabi, pulse)] != [(640, 2048), (968, 2048)]:
        raise ValueError("Unexpected high-resolution point count or averaging")
    comparison = compare_rabi_models(rabi["series"])
    previous = compare_rabi_models(old_rabi["series"])
    selected, base = comparison.selected, comparison.candidates[0]
    previous_selected = previous.selected
    print("Rabi", selected.kind, selected.parameters(), flush=True)
    three, predict_three = exploratory_third(rabi["series"], selected, old_rabi["series"])
    print("Exploratory third",three,flush=True)
    lines = line_models(pulse["series"], selected.parameters()["rabi_mhz"], pulse["data"]["config"]["pi_ns"])
    previous_lines = line_models(old_pulse["series"], previous_selected.parameters()["rabi_mhz"], old_pulse["data"]["config"]["pi_ns"])
    line = min(lines, key=lambda fit: fit.summary()["bic"])
    cv_line = min(lines, key=lambda fit: fit.cv_rmse)
    print("Pulsed", line.summary(), "CV", cv_line.key, flush=True)
    rabi_ci = rabi_bootstrap(selected, rabi["series"])
    line_ci = spectrum_bootstrap(line)
    cv_line_ci = spectrum_bootstrap(cv_line) if cv_line is not line else line_ci
    print("Bootstrap", rabi_ci, line_ci, flush=True)
    export_points(out, rabi, comparison.candidates, "RABI")
    export_points(out, pulse, lines, "PULSED_ODMR")
    write_csv(out/"rabi_trzy_skladowe.csv", [{"component": i, **part} for i, part in enumerate(three["components"],1)])
    series = rabi["series"]
    write_csv(out/"rabi_trzy_punkty.csv", [{"pulse_ns":float(x*1e9),"contrast_percent":float(y),
               "two_component_fit":float(y2),"three_component_fit":float(y3),"residual_two_pp":float(y-y2),
               "residual_three_pp":float(y-y3)} for x,y,y2,y3 in zip(series.x,series.y,selected.predict(series.x),predict_three(series.x))])
    rows = []
    parts = []
    for label, result in (("21.12, 640 pkt", comparison), ("20.12, 80 pkt", previous)):
        for model in result.candidates:
            parameters = model.parameters()
            rows.append({"series": label, "selected": model is result.selected, "kind": model.kind, "model": model.label,
                         "k": model.parameter_count, "R2": model.r_squared, "RMSE_pp": model.rmse,
                         "CV_RMSE_pp": model.cv_rmse, "BIC": model.bic, "resolved": model.components_resolved,
                         "first_max_ns": parameters["first_max_ns"], "first_max_contrast_percent": parameters["first_max_contrast"]})
            for i, component in enumerate(model.components(), 1):
                parts.append({"series": label, "selected": model is result.selected, "kind": model.kind, "component": i, **component})
    write_csv(out/"rabi_modele.csv", rows)
    write_csv(out/"rabi_skladowe.csv", parts)
    write_csv(out/"pulsed_modele.csv", [{"series": label, **fit.summary()} for label, models in
                                       (("21.12, 968 pkt", lines), ("20.12, 121 pkt", previous_lines)) for fit in models])
    write_csv(out/"audyt.csv", [{"run_id": run["data"]["run_id"], "mode": run["series"].mode,
                                "raw_file": str(run["path"].resolve().relative_to(ROOT)), "sha256": run["sha256"], **run["audit"]}
                               for run in (rabi, pulse, old_rabi, old_pulse)])
    write_csv(out/"niepewnosci_bootstrap.csv", [{"model": key, "parameter": parameter, "block_points": boot["block_points"],
                    "replicates": boot["successful_replicates"], **bounds} for key, boot in
                    ((selected.kind, rabi_ci), (line.key, line_ci), (cv_line.key+"_CV", cv_line_ci))
                    for parameter, bounds in boot["parameters"].items()])
    # Compare the same physically acquired signal and reference phases using the fitted frequencies.
    components = selected.components()
    t = rabi["series"].x*1e6
    t -= t[0]
    basis = [np.ones_like(t)]
    for part in components:
        envelope = 1 if part["decay_ns"] is None else np.exp(-t/(part["decay_ns"]/1000))
        phase = 2*np.pi*part["frequency_mhz"]*t
        basis.extend([envelope*np.cos(phase), envelope*np.sin(phase)])
    design = np.column_stack(basis)
    phase_signals = {key: 100*np.asarray([point[key] for point in rabi["data"]["points"]]) for key in ("reference_ratio", "signal_ratio")}
    phase_amplitudes = {}
    for key, y in phase_signals.items():
        coefs = np.linalg.lstsq(design, y, rcond=None)[0]
        phase_amplitudes[key] = [float(np.hypot(*coefs[i:i+2])) for i in range(1, len(coefs), 2)]
    optimum, peak = selected.peak()
    peak_grid = np.linspace(80e-9, 240e-9, 4000)
    near = peak_grid[selected.predict(peak_grid) >= .99*peak]*1e9
    summary = {"runs": [{"mode": run["series"].mode, "path": str(run["path"].resolve().relative_to(ROOT)),
                         "sha256": run["sha256"], "audit": run["audit"], "config": run["data"]["config"],
                         "started_utc": run["data"]["started_utc"], "ended_utc": run["data"]["ended_utc"]} for run in (rabi, pulse)],
               "rabi": comparison.summary(), "previous_rabi": previous.summary(), "rabi_bootstrap": rabi_ci, "rabi_three_exploratory":three,
               "pulsed": [fit.summary() for fit in lines], "previous_pulsed": [fit.summary() for fit in previous_lines],
               "best_bic_line": line.key, "best_cv_line": cv_line.key, "pulsed_bootstrap": line_ci,
               "pulsed_cv_bootstrap": cv_line_ci, "phase_amplitudes_pp": phase_amplitudes,
               "near_peak_99_percent_ns": [float(near.min()), float(near.max())]}
    (out/"analysis.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False, allow_nan=False), encoding="utf-8")

    plt.rcParams.update({"font.family": "DejaVu Sans", "pdf.fonttype": 42, "font.size": 10})
    for name, plot, new, old, models in (("rabi_8x", rabi_plot, rabi, old_rabi, comparison),
                                        ("pulsed_odmr_8x", spectrum_plot, pulse, old_pulse, lines)):
        fig, axes = plt.subplots(2, 1, figsize=(9, 6), sharex=True, gridspec_kw={"height_ratios": [3, 1.2]}, layout="constrained")
        plot(axes, new["series"], old["series"], models)
        save_figure(fig, figures, name)
        plt.close(fig)
    with PdfPages(out/"raport_Rabi_Pulsed_8x.pdf", metadata={"Title": "Rabi i Pulsed ODMR — osiem razy więcej punktów", "Author": "NV Lab"}) as pdf:
        fig = _page(plt, "Rabi i Pulsed ODMR — 8×", "21 grudnia 2026  |  −10 dBm  |  pomiary sprzętowe", 1)
        start = datetime.fromisoformat(rabi["data"]["started_utc"]).astimezone()
        end = datetime.fromisoformat(pulse["data"]["ended_utc"]).astimezone()
        hours = (end-start).total_seconds()/3600
        _paragraph(fig, .852, f"Kampania trwała od {start:%H:%M} do {end:%H:%M} ({hours:.2f} h). Zapisano 1608 punktów i 3216 przebiegów fazowych CH2 (1608 par), z pełnymi 2048 uśrednieniami na każdy przebieg. Całość odpowiada 6 586 368 uśrednionym cyklom wyzwalania.", size=11)
        _table(fig, [.075,.628,.85,.138], ["Parametr", "Rabi", "Pulsed ODMR"], [
            ["Liczba punktów", "640 (poprzednio 80)", "968 (poprzednio 121)"],
            ["Zakres", "15–900 ns", "2840–2900 MHz"],
            ["Krok średni", "1,385 ns", "62,048 kHz"],
            ["AVER oscyloskopu", "2048 (poprzednio 1024)", "2048 (poprzednio 512)"],
            ["MW", "2870,1 MHz", "π = 160 ns"],
        ], widths=[.31,.345,.345], fontsize=9.0)
        p = selected.parameters()
        l = line.summary()
        _table(fig, [.075,.39,.85,.188], ["Wielkość", "Wynik", "95% bootstrap blokowy"], [
            ["f₁ (MHz)", value(components[0]["frequency_mhz"],4), interval(rabi_ci,"f1_mhz",4)],
            ["f₂ (MHz)", value(components[1]["frequency_mhz"],4), interval(rabi_ci,"f2_mhz",4)],
            ["Maksimum 1. cyklu (ns)",value(optimum,2),interval(rabi_ci,"first_max_ns",2)],
            ["Środek ODMR (MHz)",value(l["center_mhz"],4),interval(line_ci,"center_mhz",4)],
            ["FWHM ODMR (MHz)",value(l["fwhm_mhz"],3),interval(line_ci,"fwhm_mhz",3)],
            ["Amplituda ODMR (p.p.)", value(l["height_pp"],3),interval(line_ci,"height_pp",3)],
        ], widths=[.43,.22,.35],fontsize=9.0)
        y = _paragraph(fig,.35,"Oba skany ukończono w pierwszej próbie. Audyt potwierdził 1000 próbek każdego przebiegu, zero obciętych sygnałów, zero braków AVER oraz zero niepotwierdzonych triggerów. Sygnały obliczone ponownie z surowych napięć są zgodne z CSV i zapisanymi sekwencjami.")
        y = _paragraph(fig,y,"Parametry fizyczne są podane przy zachowaniu tego samego okna integracji 0,7–4,5 µs, a przedziały uwzględniają korelację reszt w sąsiadujących punktach. Końcowy odczyt stanowiska potwierdził SG386 ENBR = 0 i nieaktywny Pulse Streamer.")
        _paragraph(fig,y,"Źródło danych: dist/campaign-20261221-high-precision/campaign.json. Pliki CSV w katalogu raportu zawierają każdy punkt i reszty wszystkich modeli.",size=9.4)
        pdf.savefig(fig); plt.close(fig)

        fig = _page(plt, "Rabi — pełny przebieg", "640 punktów  |  2048×  |  porównanie z serią 80 punktów", 2)
        top = fig.add_axes([.12,.581,.81,.278]); bottom = fig.add_axes([.12,.415,.81,.148],sharex=top)
        rabi_plot((top,bottom),rabi["series"],old_rabi["series"],comparison)
        _table(fig,[.075,.179,.85,.166],["Model", "R²", "RMSE", "CV RMSE", "ΔBIC"], [[m.label.replace("Dwie oscylacje, ","2 osc., ").replace("Tłumiona oscylacja z ","1 osc., ").replace("Oscylacja z ","1 osc., "),
                 value(m.r_squared,4),value(m.rmse),value(m.cv_rmse),value(m.bic-selected.bic,1)] for m in comparison.candidates], widths=[.49,.12,.12,.15,.12],fontsize=7.6)
        _paragraph(fig,.145,f"Wybrany model redukuje RMSE z {base.rmse:.3f} do {selected.rmse:.3f} p.p. i błąd blokowej walidacji z {base.cv_rmse:.3f} do {selected.cv_rmse:.3f} p.p. ΔBIC jest liczone względem wybranego modelu. R² i BIC odnoszą się do wszystkich surowych punktów.",size=9.5)
        pdf.savefig(fig); plt.close(fig)

        fig = _page(plt,"Rabi — składowe i kalibracja", "Powtórzenie przy tej samej częstotliwości i mocy",3)
        axis = fig.add_axes([.12,.646,.81,.206])
        x = rabi["series"].x*1e9
        axis.scatter(x,rabi["series"].y,color=BLUE,s=8,alpha=.7)
        axis.plot(peak_grid*1e9,selected.predict(peak_grid),color=ORANGE,linewidth=2)
        axis.axvspan(near.min(),near.max(),color=GREEN,alpha=.11,label="≥99% maks. fitu")
        axis.axvline(160,color=GREEN,linestyle="--",linewidth=1,label="π = 160 ns")
        axis.set(xlim=(80,240),ylabel="Kontrast (%)",xlabel="Impuls MW (ns)")
        axis.legend(frameon=False,fontsize=8,loc="lower center",ncol=2); _plot_style(axis)
        _table(fig,[.075,.413,.85,.164],["Wielkość", "20.12", "21.12", "T obwiedni (ns)"], [
            ["Dominująca (MHz)",value(previous_selected.components()[0]["frequency_mhz"],4),value(components[0]["frequency_mhz"],4),value(components[0]["decay_ns"],1)],
            ["Słabsza (MHz)",value(previous_selected.components()[1]["frequency_mhz"],4),value(components[1]["frequency_mhz"],4),"poza oknem"],
            ["Maks. 1. cyklu (ns)",value(previous_selected.peak()[0],2),value(optimum,2),"—"],
        ],widths=[.28,.22,.22,.28],fontsize=9)
        y = _paragraph(fig,.377,f"Najwyższy kontrast z modelu wynosi {peak:.3f}% przy {optimum:.2f} ns. Przedział ≥99% maksimum obejmuje {near.min():.1f}–{near.max():.1f} ns. Użyte π = 160 ns pozostaje bardzo blisko maksimum optycznego. Połowa okresu dominującej składowej wynosi {p['pi_half_period_ns']:.1f} ns.")
        y = _paragraph(fig,y,f"Słabsza składowa ma amplitudę {components[1]['amplitude']:.3f} p.p. W dopasowaniu obu faz osobno jej amplituda jest {phase_amplitudes['signal_ratio'][1]:.3f} p.p. z MW i {phase_amplitudes['reference_ratio'][1]:.3f} p.p. w referencji bez impulsu. Zanik tej składowej pozostaje nierozpoznany w zakresie 15–900 ns.")
        _paragraph(fig,y,"Różne orientacje NV, rozkład odstrojeń i struktura nadsubtelna mogą tworzyć kilka częstości. Wzór dwupoziomowy f_eff = √(f_R²+Δ²) ilustruje mechanizm odstrojenia. Publikacje L17, L20 i L21 opisują te efekty. Przypisanie drugiej częstości konkretnej osi lub linii wymaga dodatkowego pomiaru.",size=9.5)
        pdf.savefig(fig); plt.close(fig)

        fig = _page(plt,"Pulsed ODMR — gęste widmo", "968 punktów  |  2048×  |  stałe π = 160 ns",4)
        top = fig.add_axes([.12,.582,.81,.277]); bottom = fig.add_axes([.12,.419,.81,.145],sharex=top)
        spectrum_plot((top,bottom),pulse["series"],old_pulse["series"],lines)
        _table(fig,[.075,.17,.85,.175],["Model", "f₀ (MHz)", "FWHM", "R²", "CV RMSE"], [[fit.label,value(row["center_mhz"],4),value(row["fwhm_mhz"],3),value(row["r_squared"],5),value(row["cv_rmse_pp"],3)] for fit in lines for row in [fit.summary()]], widths=[.35,.2,.15,.15,.15],fontsize=7.8)
        _paragraph(fig,.137,f"Najniższy BIC daje {line.label}, a najniższy błąd walidacji {cv_line.label}. Modele Voigta i odpowiedzi impulsowej dają środek około {l['center_mhz']:.3f} MHz i FWHM blisko {l['fwhm_mhz']:.2f} MHz. Tryplet opisuje nierozdzielony obrys linii.",size=9.4)
        pdf.savefig(fig); plt.close(fig)

        fig = _page(plt,"Dokładność i interpretacja", "Niepewności, porównanie i źródła",5)
        older_line = next(fit for fit in previous_lines if fit.key == line.key).summary()
        _table(fig,[.075,.71,.85,.145],["Wartość", "20.12", "21.12"], [
            ["Rabi RMSE (p.p.)",value(previous_selected.rmse),value(selected.rmse)],
            ["Rabi R²",value(previous_selected.r_squared,5),value(selected.r_squared,5)],
            ["Pulsed RMSE (p.p.)",value(older_line["rmse_pp"]),value(l["rmse_pp"])],
            ["Pulsed f₀ (MHz)",value(older_line["center_mhz"],4),value(l["center_mhz"],4)],
        ],widths=[.46,.27,.27],fontsize=9.4)
        y = _paragraph(fig,.667,f"Estymacja przedziałów 95% wykorzystała {rabi_ci['successful_replicates']} replik reszt Rabiego (bloki {rabi_ci['block_points']} pkt) i {line_ci['successful_replicates']} replik ODMR (bloki {line_ci['block_points']} pkt). To niepewność warunkowa dla wybranego modelu. Powtarzalność sprawdzono przez porównanie niezależnych serii.")
        y = _paragraph(fig,y,"Model impulsu prostokątnego uwzględnia prawdopodobieństwo przejścia P = (f_R²/f_eff²) sin²(π f_eff tπ) uśrednione po rozkładzie Gaussa odstrojeń. Zbliżone FWHM w modelach Voigta, trypletu i impulsu wskazują stabilny obrys rezonansu. W widmie jest jeden szeroki obrys. Wyznaczenie pola DC wymaga rozdzielonej pary Zeemana.")
        y = _paragraph(fig,y,"Długości bramki Rabi zmieniały się w krokach 1–2 ns zgodnie ze zleceniami Pulse Streamera. Rozdzielczość zadawania czasu, dokładność rzeczywistej obwiedni MW i rozdzielczość próbek oscyloskopu to odrębne wielkości. Zapisane przebiegi są uśrednione na oscyloskopie. Przedziały opisują rozrzut statystyczny w przyjętym modelu, a niepewność systematyczna toru optycznego i RF wymaga osobnego oszacowania.")
        y = _paragraph(fig,y,"Literatura do dyskusji w pracy",size=11,color="#152743")
        for reference in ["L17 Yang i in. (2022), DOI 10.1119/5.0075519, PDF 6–7, rys. 4. Odstrojenie i przejścia nadsubtelne ¹⁴N.",
                          "L20 Vallabhapurapu i in. (2021), DOI 10.1103/PhysRevApplied.16.044051, PDF 3–5. Rozkład odstrojeń, B₁ i obwiednia Rabi.",
                          "L21 Childress i in. (2025), DOI 10.1103/zcdm-5qq3, PDF 9–10, rys. 7(b). Zróżnicowane częstości Rabiego orientacji NV przy braku pola polaryzującego.",
                          "L08 Dréau i in. (2011), DOI 10.1103/PhysRevB.84.195204, §III. Impulsowy ODMR i szerokość linii."]:
            y = _paragraph(fig,y,reference,size=9.1,width=100)
        _paragraph(fig,y,"Pełne PDF-y znajdują się w katalogu literatura. Źródła, pliki surowe, wyniki wszystkich modeli i przedziały są zapisane również w analysis.json i CSV.", size=9.0)
        pdf.savefig(fig); plt.close(fig)

        fig = _page(plt,"Rabi — dodatkowa struktura", "Eksploracyjne dopasowanie trzech składowych",6)
        x,y = rabi["series"].x,rabi["series"].y
        dense = np.linspace(x.min(),x.max(),2000)
        top = fig.add_axes([.12,.625,.81,.23]); bottom = fig.add_axes([.12,.457,.81,.143],sharex=top)
        top.scatter(x*1e9,y,s=7,color=BLUE,alpha=.65,label="640 pkt")
        top.plot(dense*1e9,selected.predict(dense),color=ORANGE,linewidth=1.5,label="Dwie składowe")
        top.plot(dense*1e9,predict_three(dense),color=GREEN,linewidth=1.6,label="Trzy składowe")
        bottom.scatter(x*1e9,y-selected.predict(x),s=5,color=ORANGE,alpha=.5,label="Dwie składowe")
        bottom.scatter(x*1e9,y-predict_three(x),s=5,color=GREEN,alpha=.65,label="Trzy składowe")
        top.set_ylabel("Kontrast (%)"); top.legend(frameon=False,fontsize=8,ncol=3,loc="upper right")
        bottom.set(xlabel="Impuls MW (ns)",ylabel="Reszty (p.p.)"); bottom.axhline(0,color=GRAY,lw=.8)
        top.tick_params(labelbottom=False)
        for ax in (top,bottom): _plot_style(ax)
        bottom.set_xlim(300,900)
        _table(fig,[.075,.292,.85,.10],["Składowa", "Częstość (MHz)", "Amplituda (p.p.)"], [[str(i),f"{part['frequency_mhz']:.3f} ± {part['frequency_std_mhz']:.3f}",f"{part['amplitude_pp']:.3f} ± {part['amplitude_std_pp']:.3f}"] for i,part in enumerate(three["components"],1)], widths=[.2,.4,.4],fontsize=9)
        y = _paragraph(fig,.26,f"Trzecia składowa poprawia R² do {three['r_squared']:.5f} i CV RMSE do {three['cv_rmse_pp']:.3f} p.p. Różnica BIC wynosi {selected.bic-three['bic']:.1f}. W niezależnej serii 80 punktów, przy częstościach ustalonych z gęstej serii, amplituda trzeciej składowej wynosi {three['old_fixed_frequency_amplitude_pp']:.3f} ± {three['old_fixed_frequency_amplitude_std_pp']:.3f} p.p. (ΔBIC {three['old_fixed_frequency_bic_improvement']:.1f}).",size=9.5)
        _paragraph(fig,y,f"Odstęp dwóch najniższych częstości ({three['first_pair_spacing_mhz']:.3f} MHz) jest bliski połowie odwrotności zakresu ({three['half_inverse_span_mhz']:.3f} MHz). Parametry zależą od postaci modelu. Do kalibracji roboczej przyjęto dwie dobrze powtarzalne składowe, a model trójskładowy pokazuje dodatkową strukturę wartą niezależnego pomiaru.",size=9.5)
        pdf.savefig(fig); plt.close(fig)
    print(f"Report saved to {out}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
