"""Diagnose staircase artefacts in CW ODMR spectra and compare line-shape models.

The DSO-X 3034A averages in hardware and returns WORD data whose occupied levels are
16 WORD units apart, i.e. a 12-bit grid over the ADC range. With 50 mV/div and a
27 mV photodiode level, one level is about 0.46 percentage points of contrast.
Averaging 256 acquisitions removes the noise that would otherwise dither the signal
across levels, so contrast values lock to discrete steps.

The script reads raw RF OFF/ON records, measures the level grid, simulates the
effect of averaging and vertical scale, and fits nine line models with AICc, BIC,
interleaved cross-validation and a residual bootstrap.

    python scripts/Analyze-CWQuantization.py [--output DIR]
"""
import argparse
import csv
import glob
import json
import math
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from scipy.optimize import least_squares
from scipy.special import voigt_profile
from scipy.stats import norm

from nv_lab.plot_style import ORIGIN_COLORS, apply_origin_style

ROOT = Path(__file__).resolve().parents[1]
BLACK, RED, BLUE, MAGENTA, OLIVE = ORIGIN_COLORS[:5]
GRAY = "#808080"
A14N = -2.16            # MHz, axial 14N hyperfine constant used by core/magnetics.py
X0 = 2870.0             # MHz, origin of the linear baseline

DATASETS = {
    "kampania 29.12, 0 A, AVER 256 (w toku)": "dist/campaign-field-20261229-positive/I_0.000A/cw/attempt-1/*.jsonl",
    "kampania 22.12, 0 A, AVER 256": "dist/campaign-field-20261222-log8-hires/I_0.000A/cw/attempt-1/*.json",
    "test 29.12, AVER 32": "dist/HW_CW_ODMRtest.json",
}


# ------------------------------------------------------------------ data
def load(label, pattern):
    path = sorted(glob.glob(str(ROOT / pattern)))[0]
    if path.endswith(".jsonl"):
        rows = [json.loads(line) for line in open(path, encoding="utf-8")]
        points = [r["data"] for r in rows if r["event"] == "point"]
    else:
        points = json.load(open(path, encoding="utf-8"))["points"]
    meta = points[0]["rf_off"][0]["metadata"]
    yinc = meta["preamble"][7]
    records = [np.asarray(p[k][0]["samples_v"]) for p in points for k in ("rf_off", "rf_on")]
    levels = np.unique(np.concatenate([np.round(r / yinc).astype(np.int64) for r in records[:200]]))
    step = int(np.gcd.reduce(np.diff(levels))) * yinc
    data = {
        "label": label, "path": Path(path).relative_to(ROOT).as_posix(), "aver": int(meta["waveform_count"]),
        "scale": float(meta["setup"]["scale_v_div"]), "yinc": yinc, "step": step,
        "f": np.array([p["frequency_hz"] for p in points]) / 1e6,
        "C": np.array([p["contrast"] for p in points]) * 100,
        "off": np.array([p["reference_v"] for p in points]),
        "on": np.array([p["signal_v"] for p in points]),
        "records": records,
    }
    data["q"] = step / np.median(data["off"]) * 100       # contrast of one level, p.p.
    return data


def effective_sigma(data):
    """Noise of the averaged record in levels, from records sitting on one level."""
    estimates = []
    for record in data["records"]:
        level = record / data["step"]
        if abs(level.mean() - round(level.mean())) < .05:
            off_level = np.mean(np.round(level) != round(level.mean()))
            if 0 < off_level < .5:
                estimates.append(.5 / norm.ppf(1 - off_level / 2))
            elif off_level == 0:
                estimates.append(.5 / norm.ppf(1 - .5 / len(level)))   # upper bound
    return float(np.median(estimates)) if estimates else float("nan")


def baseline_noise(data):
    """Robust point-to-point noise of contrast away from the resonance (p.p.)."""
    mask = np.abs(data["f"] - X0) > 14
    if mask.sum() < 10:
        mask = np.abs(data["f"] - X0) > 11
    d = np.diff(data["C"][mask])
    return float(1.4826 * np.median(np.abs(d - np.median(d))) / math.sqrt(2))


# ------------------------------------------------------------------ models
def lor(x, f0, w):
    return 1 / (1 + 4 * ((x - f0) / w) ** 2)


def gau(x, f0, w):
    return np.exp(-4 * math.log(2) * ((x - f0) / w) ** 2)


def voi(x, f0, wl, wg):
    sigma, gamma = max(wg, 1e-6) / (2 * math.sqrt(2 * math.log(2))), max(wl, 1e-6) / 2
    return voigt_profile(x - f0, sigma, gamma) / voigt_profile(0., sigma, gamma)


def hyperfine_doublet(x, d, e, line, *widths):
    total = 0
    for m in (-1, 0, 1):
        half = math.hypot(e, A14N * m)
        total = total + line(x, d - half, *widths) + line(x, d + half, *widths)
    return total / 3


def model_list():
    """(name, parameter names, profile(x, p) without baseline, initial guesses, lower, upper)."""
    E0 = (.8, 1.6, 2.4)
    return [
        ("Lorentz", ["A", "f0", "FWHM"], lambda x, p: p[0] * lor(x, p[1], p[2]),
         [[6, 2870, 11]], [0, 2860, 1], [30, 2880, 40]),
        ("Gauss", ["A", "f0", "FWHM"], lambda x, p: p[0] * gau(x, p[1], p[2]),
         [[6, 2870, 11]], [0, 2860, 1], [30, 2880, 40]),
        ("Voigt", ["A", "f0", "wL", "wG"], lambda x, p: p[0] * voi(x, p[1], p[2], p[3]),
         [[6, 2870, 6, 6]], [0, 2860, .05, .05], [30, 2880, 40, 40]),
        ("Super-Lorentz", ["A", "f0", "FWHM", "p"], lambda x, p: p[0] / (1 + np.abs(2 * (x - p[1]) / p[2]) ** p[3]),
         [[6, 2870, 11, 2.5]], [0, 2860, 1, 1], [30, 2880, 40, 8]),
        ("Tryplet 14N, E = 0", ["A", "D", "FWHM"], lambda x, p: p[0] * hyperfine_doublet(x, p[1], 0., lor, p[2]),
         [[3, 2870, 8]], [0, 2860, 1], [30, 2880, 40]),
        ("Dublet Lorentza D ± E", ["A", "D", "E", "FWHM"],
         lambda x, p: p[0] * (lor(x, p[1] - p[2], p[3]) + lor(x, p[1] + p[2], p[3])),
         [[3, 2870, e, 8] for e in E0], [0, 2860, 0, 1], [30, 2880, 8, 40]),
        ("Dublet + 14N (program)", ["A", "D", "E", "FWHM"],
         lambda x, p: p[0] * hyperfine_doublet(x, p[1], p[2], lor, p[3]),
         [[3, 2870, e, 8] for e in E0], [0, 2860, 0, 1], [30, 2880, 8, 40]),
        ("Dublet asymetryczny", ["A1", "f1", "w1", "A2", "f2", "w2"],
         lambda x, p: p[0] * lor(x, p[1], p[2]) + p[3] * lor(x, p[4], p[5]),
         [[3, 2870 - e, 8, 3, 2870 + e, 8] for e in E0], [0, 2855, 1, 0, 2860, 1], [30, 2880, 40, 30, 2885, 40]),
        ("Dublet Voigta + 14N", ["A", "D", "E", "wL", "wG"],
         lambda x, p: p[0] * hyperfine_doublet(x, p[1], p[2], voi, p[3], p[4]),
         [[3, 2870, e, 5, 4] for e in E0], [0, 2860, 0, .05, .05], [30, 2880, 8, 40, 40]),
    ]


def fit(x, y, model):
    name, names, profile, starts, lower, upper = model
    best = None
    for start in starts:
        p0 = [float(np.median(y)), 0.] + list(start)
        lo, hi = [-20, -1] + list(lower), [20, 1] + list(upper)
        res = least_squares(lambda p: p[0] + p[1] * (x - X0) + profile(x, p[2:]) - y, p0,
                            bounds=(lo, hi), x_scale="jac", max_nfev=4000)
        if best is None or res.cost < best.cost:
            best = res
    return best


def metrics(x, y, model, res):
    n, k = len(y), len(res.x)
    rss = float(res.fun @ res.fun)
    aicc = n * math.log(rss / n) + 2 * k + 2 * k * (k + 1) / (n - k - 1)
    bic = n * math.log(rss / n) + k * math.log(n)
    dw = float(np.sum(np.diff(res.fun) ** 2) / rss)
    folds = []
    for fold in range(5):          # interleaved 5-fold cross-validation
        test = np.arange(n) % 5 == fold
        r = fit(x[~test], y[~test], model)
        pred = r.x[0] + r.x[1] * (x[test] - X0) + model[2](x[test], r.x[2:])
        folds.append(np.mean((pred - y[test]) ** 2))
    jac = res.jac
    try:
        cov = np.linalg.pinv(jac.T @ jac) * rss / (n - k)
        err = np.sqrt(np.clip(np.diag(cov), 0, None))
    except np.linalg.LinAlgError:
        err = np.full(k, np.nan)
    params = dict(zip(["b0", "b1"] + model[1], res.x))
    errors = dict(zip(["b0", "b1"] + model[1], err))
    return {"k": k, "n": n, "rmse": math.sqrt(rss / n), "r2": 1 - rss / float(np.sum((y - y.mean()) ** 2)),
            "aicc": aicc, "bic": bic, "dw": dw, "cv": math.sqrt(np.mean(folds)), "params": params, "errors": errors}


def bootstrap(x, y, model, res, rounds=200, seed=386):
    rng = np.random.default_rng(seed)
    fitted = y - res.fun
    keep = []
    for _ in range(rounds):
        r = fit(x, fitted + rng.choice(res.fun, size=len(y), replace=True), model)
        keep.append(r.x)
    keep = np.array(keep)
    return dict(zip(["b0", "b1"] + model[1], keep.std(axis=0)))


# ------------------------------------------------------------------ figures
def figure_diagnosis(new, others, out):
    fig, ax = plt.subplots(2, 2, figsize=(11, 8))
    a = ax[0, 0]
    for k in range(0, 13):
        a.axhline(k * new["q"], color="0.85", lw=.6, zorder=0)
    a.plot(new["f"], new["C"], "o", ms=3.2, mfc="none", color=RED)
    a.set(xlabel="Częstotliwość (MHz)", ylabel="Kontrast (%)", title="(a) Najnowsze widmo: kontrast na poziomach co 1 krok")
    a.text(.02, .95, f"linie co q = {new['q']:.3f} p.p. (1 krok oscyloskopu)", transform=a.transAxes, va="top", fontsize=9)
    a = ax[0, 1]
    a.plot(new["f"], new["off"] / new["step"], "s", ms=3, mfc="none", color=BLACK, label="RF OFF")
    a.plot(new["f"], new["on"] / new["step"], "o", ms=3, mfc="none", color=BLUE, label="RF ON")
    lo, hi = math.floor((new["on"] / new["step"]).min()), math.ceil((new["off"] / new["step"]).max())
    for k in range(lo, hi + 1):
        a.axhline(k, color="0.85", lw=.6, zorder=0)
    a.set(xlabel="Częstotliwość (MHz)", ylabel=f"Średni sygnał (kroki po {new['step'] * 1e6:.1f} µV)",
          title="(b) Średnie RF OFF i RF ON przyklejone do poziomów")
    a.legend(loc="lower left")
    a = ax[1, 0]
    bins = np.linspace(-.5, .5, 21)
    for d, color in zip([new] + others, (RED, BLACK, BLUE)):
        values = np.concatenate([d["off"], d["on"]]) / d["step"]
        frac = values - np.round(values)
        a.hist(frac, bins=bins, histtype="step", lw=1.6, color=color, density=True,
               label=f"{d['label']} (σ = {d['sigma']:.2f} kroku)")
    a.axhline(1, color=GRAY, ls=":", lw=1)
    a.set(xlabel="Część ułamkowa średniej (kroki)", ylabel="Gęstość",
          title="(c) Rozkład średnich względem poziomów (płasko = brak schodków)")
    a.legend(fontsize=7.5, loc="upper right")
    a = ax[1, 1]
    record = new["records"][1]
    t = np.arange(len(record)) * 20e-3
    a.plot(t[:300], record[:300] * 1e3, ".", ms=3, color=BLUE)
    base = round(record.mean() / new["step"])
    for k in range(base - 2, base + 3):
        a.axhline(k * new["step"] * 1e3, color="0.85", lw=.6, zorder=0)
    a.set(xlabel="Czas w rekordzie (ms)", ylabel="Próbka (mV)", title="(d) Surowy rekord po AVER 256: 2–3 wartości")
    fig.tight_layout()
    for ext in ("png", "pdf"):
        fig.savefig(out / f"schodki_diagnoza.{ext}", dpi=150)
    plt.close(fig)


def transfer(x, sigma):
    """Exact expected mean of round(x + N(0, sigma)) in level units."""
    ks = np.arange(math.floor(x.min()) - 6, math.ceil(x.max()) + 7)
    upper = norm.cdf((ks[:, None] + .5 - x[None, :]) / sigma)
    lower = norm.cdf((ks[:, None] - .5 - x[None, :]) / sigma)
    return np.sum(ks[:, None] * (upper - lower), axis=0)


def simulate(f, c_true, off_v, sigma_v, slow_pp, step_v, seed=7, samples=1000):
    rng = np.random.default_rng(seed)
    result = []
    for c in c_true:
        values = []
        for level in (off_v, off_v * (1 - (c + rng.normal(0, slow_pp)) / 100)):
            record = level + rng.normal(0, sigma_v, samples)
            values.append(np.mean(step_v * np.round(record / step_v)))
        result.append((values[0] - values[1]) / values[0] * 100)
    return np.array(result)


def figure_averaging(datasets, dec22, curve, slow_pp, out):
    fig, ax = plt.subplots(2, 2, figsize=(11, 8))
    a = ax[0, 0]
    x = np.linspace(0, 3, 600)
    for sigma, color in zip((.05, .1, .2, .3, .6), (BLACK, RED, BLUE, MAGENTA, OLIVE)):
        a.plot(x, transfer(x, sigma), color=color, lw=1.4, label=f"σ = {sigma:g} kroku")
    a.plot(x, x, color=GRAY, ls=":", lw=1)
    a.set(xlabel="Prawdziwy sygnał (kroki)", ylabel="Średnia z próbek (kroki)",
          title="(a) Średnia skwantowanych próbek: mały szum = schody")
    a.legend(fontsize=8)
    a = ax[0, 1]
    for i, d in enumerate(datasets):
        a.plot([d["aver"]], [d["noise"]], ["o", "s", "^"][i], ms=8, mfc="none", color=(RED, BLACK, BLUE)[i], label=d["label"])
    test = next(d for d in datasets if d["aver"] == 32)
    n = np.array([16, 32, 64, 128, 256, 512])
    a.plot(n, test["noise"] * np.sqrt(32 / n), color=GRAY, ls="--", lw=1, label="1/√N od AVER 32 (bez kwantyzacji)")
    floor = np.mean([d["q"] for d in datasets]) / math.sqrt(6)
    a.axhline(floor, color=RED, ls=":", lw=1.2, label=f"kwantyzacja q/√6 = {floor:.2f} p.p.")
    a.set_xscale("log", base=2)
    a.set(xlabel="Uśrednianie oscyloskopu AVER", ylabel="Szum kontrastu poza linią (p.p.)",
          title="(b) Więcej uśrednień nie zmniejsza szumu")
    a.legend(fontsize=7.5)
    a = ax[1, 0]
    off_v = float(np.median(dec22["off"]))
    sigma_v = dec22["sigma"] * dec22["step"]
    for i, (scale, color) in enumerate(((.05, RED), (.005, BLUE), (.002, BLACK))):
        step_v = dec22["step"] * scale / dec22["scale"]
        sim = simulate(dec22["f"], curve, off_v, sigma_v, 0., step_v, seed=11 + i)
        a.plot(dec22["f"], sim + 4 * i, "o", ms=2.2, mfc="none", color=color,
               label=f"{scale * 1e3:g} mV/dz, krok {step_v / off_v * 100:.3f} p.p." + (" (+4 p.p.)" if i == 1 else " (+8 p.p.)" if i == 2 else ""))
    a.set(xlim=(2850, 2890), xlabel="Częstotliwość (MHz)", ylabel="Kontrast (%)",
          title="(c) Symulacja samej kwantyzacji (bez dryfu lasera)")
    a.legend(fontsize=7.5, loc="upper left")
    a = ax[1, 1]
    ks = [1, 2, 3, 4, 6, 8]
    noise, widths = [], []
    model = next(m for m in model_list() if m[0] == "Dublet + 14N (program)")
    for k in ks:
        m = len(dec22["f"]) // k * k
        fb = dec22["f"][:m].reshape(-1, k).mean(axis=1)
        cb = dec22["C"][:m].reshape(-1, k).mean(axis=1)
        mask = np.abs(fb - X0) > 14
        d = np.diff(cb[mask])
        noise.append(1.4826 * np.median(np.abs(d - np.median(d))) / math.sqrt(2))
        widths.append(fit(fb, cb, model).x[5])
    a.plot(ks, noise, "o-", color=BLACK, mfc="none", label="szum poza linią")
    a.plot(ks, noise[0] / np.sqrt(ks), color=GRAY, ls="--", lw=1, label="1/√k")
    a.set(xlabel="Punkty łączone w jeden (k)", ylabel="Szum kontrastu (p.p.)",
          title="(d) Łączenie sąsiednich punktów (22.12, krok 0,15 MHz)")
    for k, s, w in zip(ks, noise, widths):
        a.annotate(f"FWHM {w:.2f} MHz", (k, s), textcoords="offset points", xytext=(6, 4), fontsize=7)
    a.set_xlim(.5, 9.5)
    a.legend(fontsize=8)
    fig.tight_layout()
    for ext in ("png", "pdf"):
        fig.savefig(out / f"usrednianie.{ext}", dpi=150)
    plt.close(fig)
    return dict(zip(ks, zip(noise, widths)))


def figure_fits(d, results, out, tag):
    fig = plt.figure(figsize=(11, 9))
    grid = fig.add_gridspec(2, 2, height_ratios=(1, 1.25))
    a = fig.add_subplot(grid[0, 0])
    xs = np.linspace(d["f"].min(), d["f"].max(), 2000)
    a.plot(d["f"], d["C"], "o", ms=2.6, mfc="none", color=GRAY, label="pomiar")
    show = ["Lorentz", "Super-Lorentz", "Dublet + 14N (program)", "Dublet asymetryczny"]
    for name, color in zip(show, (BLACK, MAGENTA, RED, BLUE)):
        r = results[name]
        a.plot(xs, r["res"].x[0] + r["res"].x[1] * (xs - X0) + r["model"][2](xs, r["res"].x[2:]), color=color, lw=1.4, label=name)
    a.set(xlim=(2855, 2885), xlabel="Częstotliwość (MHz)", ylabel="Kontrast (%)", title=f"(a) Dopasowania: {d['label']}")
    a.legend(fontsize=7.5, loc="upper left")
    a = fig.add_subplot(grid[0, 1])
    names = list(results)
    dbic = np.array([results[n]["m"]["bic"] for n in names])
    dbic = dbic - dbic.min()
    order = np.argsort(dbic)[::-1]
    a.barh(range(len(names)), dbic[order], color=[RED if dbic[i] == 0 else "#C9C9C9" for i in order], height=.6)
    a.set_yticks(range(len(names)), [names[i] for i in order], fontsize=8)
    for y, i in enumerate(order):
        a.text(dbic[i] + max(dbic) * .01, y, f"{dbic[i]:.0f}", va="center", fontsize=7.5)
    a.set(xlim=(0, max(dbic) * 1.12), xlabel="ΔBIC względem najlepszego (mniej = lepiej)", title="(b) Porównanie modeli")
    a = fig.add_subplot(grid[1, :])
    shown = ["Dublet + 14N (program)", "Super-Lorentz", "Voigt", "Lorentz"]
    spacing = 1.3
    window = max(3, int(round(1.5 / np.median(np.diff(d["f"])))) | 1)
    for j, (name, color) in enumerate(zip(shown[::-1], (BLACK, BLUE, MAGENTA, RED))):
        r = results[name]
        residual = -r["res"].fun
        smooth = np.convolve(residual, np.ones(window) / window, mode="same")
        a.plot(d["f"], residual + j * spacing, ".", ms=2, color="#BDBDBD")
        a.plot(d["f"][window:-window], smooth[window:-window] + j * spacing, color=color, lw=1.6)
        a.axhline(j * spacing, color=GRAY, lw=.6, ls=":", zorder=0)
        a.text(d["f"].max() + .5, j * spacing, f"{name}\nRMSE {r['m']['rmse']:.3f} p.p., DW {r['m']['dw']:.2f}", va="center", fontsize=8)
    a.set(xlabel="Częstotliwość (MHz)", ylabel="Reszty (p.p., przesunięte)", xlim=(d["f"].min(), d["f"].max() + 14),
          title=f"(c) Reszty (kropki) i ich średnia krocząca {window * np.median(np.diff(d['f'])):.1f} MHz (linia); kwantyzacja q = {d['q']:.3f} p.p.")
    a.set_yticks([])
    fig.tight_layout()
    for ext in ("png", "pdf"):
        fig.savefig(out / f"dopasowania_{tag}.{ext}", dpi=150)
    plt.close(fig)


# ------------------------------------------------------------------ main
def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--output", type=Path, default=ROOT / "dist/raport_pomiarowy/schodki_cw_20261229")
    args = parser.parse_args(argv)
    args.output.mkdir(parents=True, exist_ok=True)
    apply_origin_style()
    datasets = [load(label, pattern) for label, pattern in DATASETS.items()]
    for d in datasets:
        d["sigma"] = effective_sigma(d)
        d["noise"] = baseline_noise(d)
    new, dec22, test = datasets
    jumps = np.diff(new["C"]) / new["q"]
    near = np.mean(np.abs(jumps - np.round(jumps)) < .15)
    figure_diagnosis(new, [dec22, test], args.output)

    rows, fits = [], {}
    for d, tag in ((dec22, "22_12"), (test, "test_29_12")):
        results = {}
        for model in model_list():
            res = fit(d["f"], d["C"], model)
            results[model[0]] = {"model": model, "res": res, "m": metrics(d["f"], d["C"], model, res)}
        best_bic = min(r["m"]["bic"] for r in results.values())
        results = dict(sorted(results.items(), key=lambda kv: kv[1]["m"]["bic"]))
        figure_fits(d, results, args.output, tag)
        fits[tag] = results
        for name, r in results.items():
            m, p = r["m"], r["m"]["params"]
            center = p.get("D", p.get("f0"))
            width = p.get("FWHM")
            if "f1" in p:
                center, width = (p["f1"] + p["f2"]) / 2, (p["w1"] + p["w2"]) / 2
                p = {**p, "E": abs(p["f2"] - p["f1"]) / 2}
            if "wL" in p:
                width = .5346 * p["wL"] + math.sqrt(.2166 * p["wL"] ** 2 + p["wG"] ** 2)
            rows.append({"dane": d["label"], "model": name, "k": m["k"], "n": m["n"], "RMSE_pp": round(m["rmse"], 4),
                         "R2": round(m["r2"], 5), "AICc": round(m["aicc"], 1), "BIC": round(m["bic"], 1),
                         "dBIC": round(m["bic"] - best_bic, 1), "DW": round(m["dw"], 3), "CV_RMSE_pp": round(m["cv"], 4),
                         "D_lub_f0_MHz": round(center, 3) if center else "",
                         "E_MHz": round(p["E"], 3) if "E" in p else "",
                         "FWHM_MHz": round(width, 3) if width else ""})
    program = fits["22_12"]["Dublet + 14N (program)"]
    boot = bootstrap(dec22["f"], dec22["C"], program["model"], program["res"])
    curve = program["res"].x[0] + program["res"].x[1] * (dec22["f"] - X0) + program["model"][2](dec22["f"], program["res"].x[2:])
    slow = math.sqrt(max(program["m"]["rmse"] ** 2 - dec22["q"] ** 2 / 6, 0))
    binning = figure_averaging(datasets, dec22, curve, slow, args.output)

    with open(args.output / "porownanie_modeli.csv", "w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    summary = {
        "zestawy": [{k: d[k] for k in ("label", "path", "aver", "scale", "step", "q", "sigma", "noise")} for d in datasets],
        "skoki_w_najnowszym": {"udzial_bliski_calkowitej_liczbie_krokow": near, "liczba": int(len(jumps))},
        "szum_wolny_pp": slow,
        "bootstrap_22_12": boot, "jacobian_22_12": program["m"]["errors"], "parametry_22_12": program["m"]["params"],
        "laczenie_punktow": {str(k): {"szum_pp": v[0], "FWHM_MHz": v[1]} for k, v in binning.items()},
    }
    (args.output / "podsumowanie.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1, default=float), encoding="utf-8")
    for d in datasets:
        print(f"{d['label']:42s} AVER {d['aver']:4d}  krok {d['step'] * 1e6:6.1f} uV = {d['q']:.3f} pp  "
              f"sigma {d['sigma']:.2f} kroku  szum {d['noise']:.3f} pp")
    print(f"skoki o całkowitą liczbę kroków (±0,15): {near:.0%} z {len(jumps)}; szum wolny {slow:.3f} pp")
    print("bootstrap D/E/FWHM:", {k: round(boot[k], 4) for k in ("D", "E", "FWHM")},
          "jacobian:", {k: round(program["m"]["errors"][k], 4) for k in ("D", "E", "FWHM")})
    for k, (s, w) in binning.items():
        print(f"łączenie k={k}: szum {s:.3f} pp, FWHM {w:.3f} MHz")
    for r in rows:
        print(f"{r['dane'][:22]:22s} {r['model']:26s} k={r['k']} RMSE={r['RMSE_pp']:.4f} dBIC={r['dBIC']:7.1f} "
              f"AICc={r['AICc']:8.1f} DW={r['DW']:.2f} CV={r['CV_RMSE_pp']:.4f} D={r['D_lub_f0_MHz']} E={r['E_MHz']} FWHM={r['FWHM_MHz']}")


if __name__ == "__main__":
    main()
