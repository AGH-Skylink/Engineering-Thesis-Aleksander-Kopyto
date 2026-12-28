"""Compare one-Lorentzian and spin-1 strain-doublet fits of field-campaign ODMR spectra.

Near zero field the NV ensemble resonance is a doublet D ± E (lattice strain
and local electric fields, Mrózek, PhD thesis, sec. 2.1). Each orientation
group then gives transitions D ± sqrt(E² + (γB∥ + A·m_I)²). The script fits
E from the 0 A spectrum, refits every CW and Pulsed spectrum, fits the joint
spin-1 model with and without E, and writes figures and tables.
"""

import argparse
import json
import math
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
from matplotlib import pyplot as plt
from matplotlib.backends.backend_pdf import PdfPages
import numpy as np

from nv_lab.campaign_analysis import write_csv
from nv_lab.core.field_calibration import FieldSpectrum, fit_field_model
from nv_lab.core.fitting import measurement_series
from nv_lab.core.magnetics import GAMMA_MHZ_PER_MT, fit_spectrum, fit_spin1_doublets, fit_zero_field_doublet
from nv_lab.plot_style import BLACK, BLUE, RED, apply_origin_style, origin_axes


ROOT = Path(__file__).resolve().parents[1]
MODES = {"CW": "CW ODMR", "PULSED_ODMR": "Pulsed ODMR"}
# Residual laboratory field (about the geomagnetic field) added to the coil field bound.
RESIDUAL_FIELD_MT = .06


def load_spectra(campaign):
    manifest = json.loads((campaign/"campaign.json").read_text(encoding="utf-8-sig"))
    selected = {}
    for entry in manifest["scans"]:
        if entry["mode"] in MODES and entry["state"] == "COMPLETED" and entry.get("data"):
            selected[(entry["mode"], entry["current_a"])] = entry  # the last completed attempt wins
    spectra = []
    for (mode, current), entry in sorted(selected.items(), key=lambda item: (item[0][0] != "CW", item[0][1])):
        document = json.loads((campaign/entry["data"].replace("\\", "/")).read_text(encoding="utf-8-sig"))
        spectra.append({"mode": mode, "current_a": current, "measured_current_a": entry.get("measured_current_a", current),
                        "data": entry["data"], "series": measurement_series(document["config"], document["points"])})
    return spectra


def joint_models(spectra, mode, reference, factor):
    scans = [FieldSpectrum(s["measured_current_a"], s["series"].x/1e6, s["series"].y) for s in spectra if s["mode"] == mode]
    if len({scan.current_a for scan in scans}) < 3:
        return []
    variants = (("E = 0", {}), ("E dopasowane + 14N, wspólna FWHM",
                                {"fit_strain": True, "strain_mhz": 2., "hyperfine": True, "shared_width": True}))
    rows = []
    for label, options in variants:
        for direction in ("110", "free"):
            try:
                model = fit_field_model(scans, reference, factor, direction, **options)
            except ValueError as exc:
                rows.append({"mode": mode, "model": label, "direction": direction, "error": str(exc)})
                continue
            rows.append({"mode": mode, "model": label, "direction": direction, "bic": model.bic,
                         "magnitude_mt_per_a": model.magnitude_mt_per_a, "magnitude_std_mt_per_a": model.magnitude_std_mt_per_a,
                         "E_mhz": model.strain_mhz, "E_std_mhz": model.strain_std_mhz, "D_mhz": float(model.zero_field_mhz[0]),
                         "fwhm_mhz": float(np.mean(model.widths_mhz)), "min_scan_r2": min(model.scan_r_squared),
                         "max_scan_r2": max(model.scan_r_squared)})
    best = min((row["bic"] for row in rows if "bic" in row), default=None)
    for row in rows:
        if "bic" in row:
            row["delta_bic_to_best"] = row["bic"] - best
    return rows


def spectrum_page(pdf, rows, title):
    fig, axes = plt.subplots(len(rows), 3, figsize=(11.7, 1.9*len(rows)+.8), squeeze=False,
                             gridspec_kw={"width_ratios": [2.1, 1, 1]})
    fig.suptitle(title, fontsize=11, x=.01, ha="left")
    for axis_row, row in zip(axes, rows):
        x, y = row["series"].x/1e6, row["series"].y
        old, new = row["old"], row["new"]
        axis = axis_row[0]
        axis.plot(x, y, "s", ms=1.8, mew=0, color=BLACK)
        axis.plot(old.x_mhz, old.y, color=BLUE, ls="--", lw=1.1, label=f"{len(old.resonances)} × Lorentz, R² {old.r_squared:.4f}")
        axis.plot(new.x_mhz, new.y, color=RED, lw=1.3,
                  label=f"dublety spinu 1 × {len(new.doublets)}, R² {new.r_squared:.4f}, ΔBIC {old.bic-new.bic:.0f}")
        for low, high in new.transitions_mhz():
            axis.axvline(low, color=RED, lw=.6, ls=":")
            axis.axvline(high, color=RED, lw=.6, ls=":")
        projections = ", ".join(f"{doublet.projection_mt:.3f}" for doublet in new.doublets)
        axis.set_title(f"B cewki {row['field_mt']:.3f} mT · B∥ = [{projections}] mT", fontsize=8, loc="left")
        axis.set_ylabel("Kontrast (%)", fontsize=8)
        axis.legend(fontsize=6.5, loc="upper left")
        for axis, fit, color, label in ((axis_row[1], old, BLUE, "reszty: Lorentz"), (axis_row[2], new, RED, "reszty: dublety")):
            axis.plot(x, y-np.interp(x, fit.x_mhz, fit.y), "s", ms=1.4, mew=0, color=color)
            axis.axhline(0, color=BLACK, lw=.7)
            axis.set_ylim(-1.3, 1.3)
            axis.set_title(label, fontsize=8, loc="left")
        for axis in axis_row:
            origin_axes(axis)
            axis.tick_params(which="major", labelsize=7, length=4)
            axis.tick_params(which="minor", length=2)
    for axis in axes[-1]:
        axis.set_xlabel("Częstotliwość (MHz)", fontsize=8)
    fig.tight_layout(rect=(0, 0, 1, .98))
    pdf.savefig(fig)
    return fig


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--campaign", type=Path, default=ROOT/"dist/campaign-field-20261222-log8-hires")
    parser.add_argument("--profile", type=Path, default=ROOT/"dist/kalibracja_cewki.json")
    parser.add_argument("--output", type=Path, default=ROOT/"dist/raport_pomiarowy/magnetyka_20261222_log8_hires/model_dubletow")
    parser.add_argument("--no-hyperfine", action="store_true", help="Pomija nierozdzieloną strukturę nadsubtelną 14N.")
    args = parser.parse_args(argv)
    profile = json.loads(args.profile.read_text(encoding="utf-8-sig"))
    factor = profile["calibration"]["joint_spin1"]["magnitude_mt_per_a"]
    hyperfine = not args.no_hyperfine
    apply_origin_style(plt)
    spectra = load_spectra(args.campaign)
    zero = [s for s in spectra if s["mode"] == "CW" and s["current_a"] == 0]
    if not zero:
        raise SystemExit("Kampania nie zawiera widma CW przy 0 A, potrzebnego do wyznaczenia E.")
    reference = fit_zero_field_doublet(zero[0]["series"], hyperfine=hyperfine)
    rows = []
    for spectrum in spectra:
        field = spectrum["measured_current_a"]*factor
        old = fit_spectrum(spectrum["series"])
        new = fit_spin1_doublets(spectrum["series"], reference.strain_mhz, hyperfine=hyperfine,
                                 max_axial_mhz=GAMMA_MHZ_PER_MT*(1.3*field+RESIDUAL_FIELD_MT))
        rows.append({**spectrum, "field_mt": field, "old": old, "new": new})
    out = args.output
    out.mkdir(parents=True, exist_ok=True)
    table = [{"mode": row["mode"], "current_a": row["current_a"], "field_coil_mt": row["field_mt"],
              "lorentz_lines": len(row["old"].resonances), "lorentz_r2": row["old"].r_squared,
              "lorentz_fwhm_mhz": max(row["old"].resonances, key=lambda line: abs(line.amplitude)).fwhm_mhz,
              "doublets": len(row["new"].doublets), "doublet_r2": row["new"].r_squared,
              "delta_bic": row["old"].bic-row["new"].bic, "D_mhz": row["new"].center_mhz, "D_std_mhz": row["new"].center_std_mhz,
              "E_mhz": row["new"].strain_mhz, "fwhm_mhz": row["new"].fwhm_mhz, "fwhm_std_mhz": row["new"].fwhm_std_mhz,
              "contrast_pct": row["new"].peak_contrast,
              "projections_mt": ";".join(f"{d.projection_mt:.5f}" for d in row["new"].doublets),
              "projection_std_mt": ";".join("" if d.projection_std_mt is None else f"{d.projection_std_mt:.5f}" for d in row["new"].doublets),
              "data": row["data"]} for row in rows]
    write_csv(out/"dopasowania_dubletow.csv", table)
    pulsed_reference = min((row for row in rows if row["mode"] == "PULSED_ODMR"), key=lambda row: row["current_a"], default=None)
    joint = joint_models(spectra, "CW", reference.center_mhz, factor)
    if pulsed_reference is not None:
        joint += joint_models(spectra, "PULSED_ODMR", pulsed_reference["new"].center_mhz, factor)
    write_csv(out/"model_wspolny.csv", joint)
    with PdfPages(out/"porownanie_modeli.pdf") as pdf:
        for mode, label in MODES.items():
            selected = [row for row in rows if row["mode"] == mode]
            if selected:
                fig = spectrum_page(pdf, selected, f"{label}: jeden Lorentz i dublety D ± √(E² + (γB∥ + A·m_I)²), E = {reference.strain_mhz:.2f} MHz")
                fig.savefig(out/f"porownanie_{mode.lower()}.png", dpi=110)
                plt.close(fig)
    best = {mode: min((row for row in joint if row.get("mode") == mode and "bic" in row), key=lambda row: row["bic"], default=None)
            for mode in MODES}
    lines = ["# Model dubletów spinu 1 dla widm w funkcji pola", "",
             f"Widmo CW przy 0 A dopasowano dubletem D ± √(E² + (A·m_I)²){' ze strukturą 14N' if hyperfine else ''}: "
             f"D = {reference.center_mhz:.3f} ± {reference.center_std_mhz:.3f} MHz, E = {reference.strain_mhz:.3f} ± {reference.strain_std_mhz:.3f} MHz, "
             f"FWHM = {reference.fwhm_mhz:.2f} ± {reference.fwhm_std_mhz:.2f} MHz.",
             "Rozszczepienie zeropolowe wynika z naprężeń sieci i lokalnych pól elektrycznych (Mrózek, praca doktorska, rozdz. 2.1, rys. 2.3b). "
             "Satelity 13C leżą około ±60 MHz od D (rys. 2.6a), poza zakresem tych widm.", "",
             "| Tryb | B cewki (mT) | Lorentz: linie, R² | Dublety: K, R² | ΔBIC | B∥ (mT) |", "|---|---:|---|---|---:|---|"]
    for row in table:
        lines.append(f"| {MODES[row['mode']]} | {row['field_coil_mt']:.3f} | {row['lorentz_lines']}, {row['lorentz_r2']:.4f} | "
                     f"{row['doublets']}, {row['doublet_r2']:.4f} | {row['delta_bic']:.0f} | {row['projections_mt'].replace(';', ', ')} |")
    lines += ["", "ΔBIC > 10 oznacza bardzo silne wsparcie modelu dubletów względem dopasowania sumą funkcji Lorentza.",
              "Gdy γB∥ < E, rozszczepienie rośnie w przybliżeniu jak E + (γB∥)²/(2E), więc najmniejsze pola słabo wyznaczają B∥.", ""]
    for mode, row in best.items():
        if row:
            lines.append(f"Wspólny model {MODES[mode]} o najniższym BIC: {row['model']}, kierunek {row['direction']}, "
                         f"|B|/I = {row['magnitude_mt_per_a']:.4f} ± {row['magnitude_std_mt_per_a'] or math.nan:.4f} mT/A, "
                         f"E = {row['E_mhz']:.3f} MHz. Pełne porównanie: [model_wspolny.csv](model_wspolny.csv).")
    lines += ["", "Pliki: [porownanie_modeli.pdf](porownanie_modeli.pdf), [dopasowania_dubletow.csv](dopasowania_dubletow.csv).",
              f"Polecenie: `python scripts/Compare-ODMRLineModels.py --campaign {(args.campaign.relative_to(ROOT) if args.campaign.is_relative_to(ROOT) else args.campaign).as_posix()}`"]
    (out/"README.md").write_text("\n".join(lines)+"\n", encoding="utf-8")
    print(f"Zapisano wyniki w {out}")


if __name__ == "__main__":
    main()
