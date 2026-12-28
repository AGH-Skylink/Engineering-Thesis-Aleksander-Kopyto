"""Reproduce the consolidated thesis report from archived hardware measurements."""

import argparse
from dataclasses import dataclass, replace
from datetime import datetime
import json
import math
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
from matplotlib import pyplot as plt
from matplotlib.backends.backend_pdf import PdfPages
import numpy as np
from scipy.optimize import brentq, curve_fit
from scipy.special import voigt_profile

from nv_lab.plot_style import apply_origin_style
from nv_lab.campaign_analysis import (
    MODE_LABELS, AnalysisFit, _axis, _number, _page, _paragraph, _plot_style,
    _primary_parameters, _table, _waveform_page, _readout_page, analyze_series, analyze_spectrum,
    compare_readout, group_mean, load_scans, pulsed_signal, repeat_statistics, write_csv,
)
from nv_lab.core.fitting import MeasurementSeries
from nv_lab.core.magnetics import GAMMA_MHZ_PER_MT, NV_AXES, NV_AXIS_LABELS, ZeemanPair, estimate_field
from nv_lab.core.pulsed import FIXED_DARK_MODES, PulsedConfig


ROOT = Path(__file__).resolve().parents[1]
WINDOW = (700, 4500)
MODES = ("CW", "PULSED_ODMR", "RABI", "T1", "T2")
BLUE = "#205fa6"
GREEN = "#238b78"
ORANGE = "#b06819"
SLATE = "#657d9b"
RED = "#ad4857"


@dataclass
class Campaign:
    key: str
    title: str
    root: Path
    manifest: dict
    scans: list

    @classmethod
    def read(cls, key, title, root):
        path = root / "campaign.json"
        manifest = json.loads(path.read_text(encoding="utf-8-sig")) if path.exists() else {"state": "PENDING", "scans": []}
        if manifest.get("simulated"):
            raise ValueError(f"{root} is simulated. The experimental report requires hardware data.")
        return cls(key, title, root, manifest, load_scans(root, manifest))

    def select(self, mode, power=-10):
        return [s for s in self.scans if s.entry["mode"] == mode and s.document["config"]["power_dbm"] == power]


def reprocess(scan):
    """Recompute the original paired readout, retaining the archived sequence."""
    if scan.entry["mode"] == "CW" or not scan.audit["valid"]:
        return scan
    timing = PulsedConfig(**scan.document["config"])
    timing = replace(timing, signal_start_ns=WINDOW[0], signal_stop_ns=WINDOW[1])
    timing.validate()
    y = np.asarray([pulsed_signal(p, timing) for p in scan.document["points"]], float)
    if timing.mode in FIXED_DARK_MODES:
        y *= 100
    series = MeasurementSeries(scan.series.mode, scan.series.x, y, scan.series.y_unit)
    try:
        return replace(scan, series=series, fit=analyze_series(series), fit_error=None)
    except (ValueError, RuntimeError) as exc:
        return replace(scan, series=series, fit=None, fit_error=str(exc))


def relative(path):
    return str(path.resolve().relative_to(ROOT)).replace("\\", "/")


def cfg_averages(scan):
    cfg = scan.document["config"]
    return cfg.get("scope_average_count", cfg.get("average_count"))


def supported(scan):
    """A minimum evidence gate for assigning a physical parameter to a curve."""
    fit = scan.fit
    return bool(scan.audit["valid"] and fit and fit.identifiable)


def off_resonance(scan):
    return scan.entry["name"].startswith("control-off-resonance/") or scan.entry["name"].startswith("control-mw-off/")


def constant_fit(scan):
    x, y = scan.series.x, scan.series.y
    return AnalysisFit("Stały poziom", np.asarray([x[0], x[-1]]), np.full(2, y.mean()),
                       {"mean": float(y.mean()), "sample_sd": float(y.std(ddof=1))}, 0., 0.)


def fit_for_report(scan):
    if supported(scan):
        return scan.fit
    return constant_fit(scan)


def uncertainty(fit, key):
    std_keys = {"center_mhz": "center_std_mhz", "rabi_mhz": "rabi_std_mhz",
                "fwhm_mhz": "fwhm_std_mhz", "height": "height_std",
                "pi_half_period_ns": "pi_half_period_std_ns", "envelope_ns": "envelope_std_ns",
                "decay_s": "decay_std_s"}
    return fit.parameters.get(std_keys.get(key, "")) if fit else None


def stretched_curve(scan, x):
    """Reconstruct the alternative relaxation model from its fitted T and p."""
    fit = scan.fit
    alternate = fit.parameters.get("stretched") if fit else None
    if not alternate:
        return None
    tau, exponent = alternate["decay_s"], alternate["exponent"]
    shape = np.exp(-(scan.series.x/tau)**exponent)
    offset, amplitude = np.linalg.lstsq(np.column_stack((np.ones_like(shape), shape)), scan.series.y, rcond=None)[0]
    return offset+amplitude*np.exp(-(np.asarray(x)/tau)**exponent)


def value_text(value, error=None, scale=1, digits=3):
    if value is None:
        return "—"
    text = f"{value*scale:.{digits}f}"
    if error is not None:
        text += f" ± {error*scale:.{digits}f}"
    return text


def stat_text(group, key, scale=1, digits=3):
    record = repeat_statistics(group).get(key, {})
    return value_text(record.get("mean"), record.get("sd"), scale, digits)


def single_text(scan, key, scale=1, digits=3):
    if not scan or not supported(scan):
        return "—"
    return value_text(scan.fit.parameters.get(key), uncertainty(scan.fit, key), scale, digits)


def fit_description(scan):
    if off_resonance(scan):
        return "Kontrola − parametr empiryczny" if supported(scan) else "Kontrola − stały poziom"
    return "Model identyfikowalny" if supported(scan) else "Brak rozpoznawalnego modelu fizycznego"


def scan_row(campaign, scan, processing="akwizycja"):
    cfg = scan.document["config"]
    fit = fit_for_report(scan)
    row = {
        "kampania": campaign.key, "skan": scan.entry["name"], "run_id": scan.document["run_id"],
        "tryb": scan.entry["mode"], "obrobka": processing, "plik_JSON": relative(campaign.root / scan.entry["data"]),
        "moc_dBm": cfg["power_dbm"], "AVER": cfg_averages(scan), "czestotliwosc_stala_Hz": cfg.get("frequency_hz"),
        "pi_ns": cfg.get("pi_ns"), "pi2_ns": cfg.get("pi2_ns"),
        "okno_start_ns": cfg.get("signal_start_ns") if processing == "akwizycja" else WINDOW[0],
        "okno_stop_ns": cfg.get("signal_stop_ns") if processing == "akwizycja" else WINDOW[1],
        "status_fizyczny": fit_description(scan), "model": fit.model, "R2": fit.r_squared,
        "delta_BIC": fit.delta_bic, "nominalny_R2": scan.fit.r_squared if scan.fit else None,
        "nominalny_delta_BIC": scan.fit.delta_bic if scan.fit else None,
        "fit_error": scan.fit_error, **scan.audit,
    }
    for key, value in fit.parameters.items():
        if isinstance(value, dict):
            row.update({f"{key}_{name}": v for name, v in value.items()})
        else:
            row[key] = value
    if fit.field:
        row["resolved_pairs"] = len(fit.field["pairs"])
        row["resolution_scale_mt"] = fit.field["resolution_scale_mt"]
    return row


def mean_fit(group):
    return group_mean(group) if group else (None, None, None)


def get_high(campaign, mode, power=-10):
    return next(iter(campaign.select(mode, power)), None)


def y_label(mode):
    return "Kontrast (%)" if mode in ("CW", "PULSED_ODMR", "RABI") else "Różnica odczytów (1)"


def save_figure(figure, directory, name):
    figure.savefig(directory / f"{name}.pdf", bbox_inches="tight")
    figure.savefig(directory / f"{name}.png", dpi=300, bbox_inches="tight")


def add_page(pdf, figure):
    pdf.savefig(figure)
    plt.close(figure)


def group_rows(primary, optimized, high, verification=None):
    rows = []
    for mode in MODES:
        batches = [("3 powtórzenia", primary.select(mode)), ("dłuższe okno", optimized.select(mode)),
                   ("wysokie AVER", high.select(mode))]
        if verification:
            batches.append(("walidacja GUI/EXE", verification.select(mode)))
        for label, group in batches:
            if not group or (mode == "CW" and label == "dłuższe okno"):
                continue
            row = {"tryb": mode, "seria": label, "n": len(group), "AVER": cfg_averages(group[0])}
            for key, stats in repeat_statistics(group).items():
                row[key + "_mean"] = stats["mean"]
                row[key + "_sd"] = stats["sd"]
            _, _, fit = mean_fit(group)
            row["R2_mean_curve"] = fit.r_squared if fit else None
            rows.append(row)
    return rows


def summary_page(pdf, campaigns, primary, optimized, high, page, preview):
    scans = [s for campaign in campaigns for s in campaign.scans]
    valid = sum(s.audit["valid"] for s in scans)
    total_points = sum(s.audit["points"] for s in scans)
    total_traces = sum(s.audit["traces"] for s in scans)
    completed = all(c.manifest["state"] == "COMPLETED" for c in campaigns)
    date = datetime.fromisoformat(primary.manifest["started_utc"]).astimezone().strftime("%d.%m.%Y")
    figure = _page(plt, "Raport pomiarowy NV Lab", f"{date}   |   Aparatura laboratoryjna   |   " +
                   ("WERSJA ROBOCZA" if preview or not completed else "KAMPANIE ZAKOŃCZONE"), page)
    figure.text(.075, .852, f"{len(scans)} skanów   ·   {total_points:,} punktów   ·   {total_traces:,} przebiegów".replace(",", " "),
                fontsize=14, fontweight="bold", color=BLUE)
    rows = [[c.title, c.manifest["state"], str(len(c.scans)), str(sum(s.audit["points"] for s in c.scans)),
             str(sum(s.audit["valid"] for s in c.scans))] for c in campaigns]
    _table(figure, [.075, .697, .85, .12], ["Kampania", "Stan", "Skany", "Punkty", "Poprawne"], rows,
           [.30, .24, .12, .17, .17], fontsize=9)
    rows = []
    for mode, key, unit, scale in (("CW", "center_mhz", "f₀ (MHz)", 1), ("CW", "height", "Kontrast (p.p.)", 1),
                                  ("PULSED_ODMR", "height", "Kontrast (p.p.)", 1),
                                  ("RABI", "rabi_mhz", "fR (MHz)", 1), ("RABI", "first_max_ns", "1. maksimum (ns)", 1),
                                  ("T1", "decay_s", "T1 (ms)", 1e3), ("T2", "decay_s", "T2 (µs)", 1e6)):
        rows.append([MODE_LABELS[mode], unit, stat_text(primary.select(mode), key, scale),
                     stat_text(optimized.select(mode), key, scale) if mode != "CW" else "—",
                     single_text(get_high(high, mode), key, scale)])
    _table(figure, [.075, .433, .85, .224], ["Tryb", "Parametr", "Pierwotne ± SD", "Okno 0,7–4,5 µs", "Wys. AVER ± u"],
           rows, [.17, .21, .22, .21, .19], fontsize=7.8)
    y = _paragraph(figure, .402, f"{valid}/{len(scans)} skanów spełniło kryteria akwizycji. Surowe przebiegi CH2 "
                   "i metadane oscyloskopu pozwalają odtworzyć każdy punkt z dokładnością zapisu; sprawdzono "
                   "przesterowanie, liczbę akwizycji, świeży trigger impulsowy i zgodność CSV/JSON.")
    y = _paragraph(figure, y, "Seria podstawowa przedstawia trzy powtórzenia przy −10 dBm oraz skany wąskopasmowe "
                   "przy −25 dBm. Seria wysokiego AVER wykorzystuje skorygowane okna oraz π = 160 ns, π/2 = 80 ns. "
                   "Porównanie dopasowań, kontrole poza rezonansem i odniesienia do literatury są na kolejnych stronach.")
    y = _paragraph(figure, y, "SD to rozrzut pomiędzy powtórzeniami, u to lokalna niepewność fitu. "
                   "Nieznane pozostają sygnatura próbki, jej zawartość NV i N, temperatura oraz kalibracja pola i lokalnej amplitudy MW. "
                   "Wartości relaksacji podlegają ocenie kontroli na dalszych stronach.")
    _paragraph(figure, y, "Dane to pomiary sprzętowe. Pliki fity_wszystkich_skanow.pdf, parametry_fitow.csv "
               "i wyniki_zbiorcze.csv zawierają pełny materiał do odtworzenia tabel i wykresów.", size=9.6)
    add_page(pdf, figure)


def method_page(pdf, primary, high, page):
    figure = _page(plt, "Metody i kontrola jakości", "Konfiguracja stanowiska i znaczenie dopasowań", page)
    ident = primary.scans[0].document["identities"]
    pulse = ident.get("pulse_streamer", {})
    y = _paragraph(figure, .855, f"Oscyloskop — {ident.get('scope', '—')}\n"
                   f"Generator — {ident.get('sg386', '—')}\n"
                   f"Pulse Streamer — {pulse.get('serial', '—') if isinstance(pulse, dict) else pulse}. "
                   "Fotodioda jest podłączona do CH2, trigger D0 do CH1, monitor anteny do CH3 i MODULATION OUT do CH4.",
                   size=9.6, width=103)
    y = _paragraph(figure, y, "D1 steruje przełącznikiem MW (1 → antena, 0 → 50 Ω), D3 AOM aktywnym stanem niskim. "
                   "I/Q zapewnia amplitudę i fazę. W CW laser jest ciągły, a pary RF OFF/ON rejestrowane po ustaleniu. "
                   "W impulsowych inicjalizacja i odczyt są rozdzielone od impulsów MW. CH2 ustawiono na 50 mV/div.")
    y = _paragraph(figure, y, "Pomiary impulsowe wykorzystują zbocze narastające CH1, 0,25 V i tryb NORM. "
                   "Rekord CH2 zawiera 1000 próbek na 20 µs, a w CW 1000 próbek na 20 ms. "
                   "Zapis WORD/LSBF i preambuła umożliwiają przeliczenie kodów na napięcie.", size=9.7)
    y = _paragraph(figure, y, "CW i Pulsed ODMR — 100·(R−S)/R, gdzie R i S są odpowiednimi odczytami bez/z MW. "
                   "Z widma wyznaczono położenie, FWHM i wysokość Lorentza nad tłem. Liczbę linii dobiera BIC. "
                   "Rabi — tłumiona oscylacja z dowolną fazą i offsetem. Osobno wyznaczono połowę okresu i pierwsze maksimum.")
    y = _paragraph(figure, y, "T1 — różnica odczytów bez/z π przy czasie od zakończenia MW do rozświetlenia. "
                   "T2 — różnica faz 180° i 0° ostatniego impulsu π/2, z osią całkowitego czasu swobodnej ewolucji 2τ. "
                   "Dopasowano A·exp(−t/T)+C. Sprawdzono alternatywny zanik rozciągnięty przy poprawie BIC > 6.")
    rows = []
    for mode in MODES:
        p, h = get_high(primary, mode), get_high(high, mode)
        if not p:
            continue
        cfg = p.document["config"]
        rows.append([MODE_LABELS[mode], str(cfg["points"]), str(cfg_averages(p)),
                     str(h.document["config"]["points"]) if h else "—", str(cfg_averages(h)) if h else "—",
                     "ciągły" if mode == "CW" else f"{cfg['signal_start_ns']/1000:g}–{cfg['signal_stop_ns']/1000:g}"])
    _table(figure, [.075, .247, .85, .17], ["Tryb", "Punkty I–III", "AVER I–III", "Punkty wys.", "AVER wys.", "Okno pierw. (µs)"],
           rows, fontsize=8.4)
    y = _paragraph(figure, .222, "Wysokie AVER realizowane jest przez oscyloskop. Każdy punkt zawiera świeże "
                   "przebiegi dwóch stanów. Analiza zachowuje znaki sygnału i jednostki fizyczne. Dodatkowe modele "
                   "o ΔBIC ≤ 6 lub R² < 0,5 wskazują zbyt słabe dane do przypisania parametru fizycznego; wtedy "
                   "raport pokazuje dopasowanie stałego poziomu. Modele kontrolne opisują przebieg empiryczny.", size=9.5)
    _paragraph(figure, y, "Literatura metodyczna [L02]–[L09], [S01]–[S03], [K01]. Szczegółowe sekwencje i "
               "konfiguracje znajdują się w surowych JSON-ach. Pełne adresy i lokalne PDF-y podano w bibliografii.", size=9.1)
    add_page(pdf, figure)


def sequence_example(scan):
    mode = scan.entry["mode"]
    if mode == "PULSED_ODMR":
        index = int(np.argmax(scan.series.y))
    elif mode == "RABI" and supported(scan) and scan.fit.parameters["first_max_ns"] is not None:
        index = int(np.argmin(np.abs(scan.series.x*1e9-scan.fit.parameters["first_max_ns"])))
    else:
        index = 0
    point = scan.document["points"][index]
    signal_key = {"PULSED_ODMR": "pi", "RABI": "mw_pulse", "T1": "pi", "T2": "phase_0"}[mode]
    reference_key = "phase_180" if mode == "T2" else "reference"
    return point["sequences"][signal_key], point["sequences"][reference_key], point


def level_intervals(pattern, level):
    intervals, cursor = [], 0
    for duration, value in pattern:
        if value == level:
            intervals.append((cursor, cursor+duration))
        cursor += duration
    return intervals


def analog_at(pattern, time_ns):
    cursor = 0
    for duration, value in pattern:
        cursor += duration
        if time_ns < cursor:
            return value
    return None


def sequence_audit(campaigns):
    """Check the stored TTL and I/Q patterns independently of acquired voltages."""
    rows = []
    for campaign in campaigns:
        for scan in campaign.scans:
            mode = scan.entry["mode"]
            if mode == "CW":
                continue
            cfg = PulsedConfig(**scan.document["config"])
            laser_level = int(scan.document["station"]["laser_active_high"])
            failed = []
            for point in scan.document["points"]:
                seq = point["sequences"]
                signal_key = {"PULSED_ODMR": "pi", "RABI": "mw_pulse", "T1": "pi", "T2": "phase_0"}[mode]
                reference_key = "phase_180" if mode == "T2" else "reference"
                signal, reference = seq[signal_key], seq[reference_key]
                meta = signal["metadata"]
                duration, readout = signal["duration_ns"], meta["readout_start_ns"]
                channel, refchannel = signal["channels"], reference["channels"]
                errors = []
                if any(sum(dt for dt, _ in pattern) != duration
                       for pattern in (*channel.values(), *refchannel.values())) or reference["duration_ns"] != duration:
                    errors.append("duration")
                if any(channel[ch] != refchannel[ch] for ch in ("laser", "scope_trigger")):
                    errors.append("matching laser/trigger")
                trigger = readout-cfg.trigger_lead_ns
                if level_intervals(channel["scope_trigger"], 1) != [(trigger, trigger+cfg.trigger_ns)]:
                    errors.append("trigger")
                if level_intervals(channel["laser"], laser_level) != [(0, cfg.initialization_ns), (readout, readout+cfg.readout_ns)]:
                    errors.append("laser")
                mw = level_intervals(channel["mw_gate"], 1)
                refmw = level_intervals(refchannel["mw_gate"], 1)
                if mode == "T2":
                    if len(mw) != 3 or mw != refmw:
                        errors.append("echo gates")
                    else:
                        lengths = [stop-start for start, stop in mw]
                        gaps = [mw[i+1][0]-mw[i][1] for i in range(2)]
                        last = mw[-1][0]
                        if lengths != [cfg.pi2_ns, cfg.pi_ns, cfg.pi2_ns] or gaps != [point["x"]/2]*2:
                            errors.append("echo times")
                        if analog_at(channel["iq_i"], last) != .5 or analog_at(refchannel["iq_i"], last) != -.5:
                            errors.append("echo phase")
                        if mw[-1][1]+cfg.guard_ns != readout:
                            errors.append("echo readout")
                else:
                    length = round(point["x"]) if mode == "RABI" else cfg.pi_ns
                    if len(mw) != 1 or refmw:
                        errors.append("MW/reference")
                    else:
                        start, stop = mw[0]
                        if stop-start != length or stop >= readout:
                            errors.append("pulse length")
                        if mode in FIXED_DARK_MODES and readout-cfg.initialization_ns != cfg.dark_ns:
                            errors.append("fixed dark time")
                        if mode == "T1" and readout-stop != point["x"]:
                            errors.append("T1 evolution")
                if errors:
                    failed.append(f'{point["index"]+1}: {", ".join(errors)}')
            rows.append({"kampania": campaign.key, "scan": scan.entry["name"], "tryb": mode,
                         "run_id": scan.document["run_id"], "points": len(scan.document["points"]),
                         "failed_points": len(failed), "details": " | ".join(failed[:10]),
                         "trigger_lead_ns": cfg.trigger_lead_ns, "pi_ns": cfg.pi_ns, "pi2_ns": cfg.pi2_ns})
    return rows


def sequence_axes(axis, scan, signal, reference, point):
    cfg = PulsedConfig(**scan.document["config"])
    metadata = signal["metadata"]
    readout = metadata["readout_start_ns"]
    active_high = scan.document["station"]["laser_active_high"]

    def steps(pattern, baseline, scaling, invert=False):
        x = np.r_[0, np.cumsum([duration for duration, _ in pattern])]
        y = np.array([value for _, value in pattern])
        if invert:
            y = 1-y
        y = np.r_[y, y[-1]]
        return (x-readout)/1000, baseline+scaling*y

    for channel, baseline, scaling, color, invert in (
            ("laser", 3, .7, GREEN, not active_high), ("mw_gate", 2, .7, ORANGE, False),
            ("scope_trigger", 1, .7, BLUE, False), ("iq_i", 0, .7, "#9361ad", False)):
        x, y = steps(signal["channels"][channel], baseline, scaling, invert)
        axis.step(x, y, where="post", linewidth=1.6, color=color)
    if cfg.mode == "T2":
        x, y = steps(reference["channels"]["iq_i"], 0, .7)
        axis.step(x, y, where="post", linewidth=1.3, color=RED, linestyle="--", label="I, faza 180°")
        axis.legend(loc="upper right", fontsize=7.6, frameon=True, facecolor="white", framealpha=.95)
    for key, (start, stop) in cfg.integration_windows_ns().items():
        color = {"baseline": "#9ba3ae", "signal": "#7ca9e9", "reference": "#80cdb4"}[key]
        axis.axvspan((start-cfg.trigger_lead_ns)/1000, (stop-cfg.trigger_lead_ns)/1000, color=color, alpha=.19)
    axis.axvline(0, color=SLATE, lw=.9, linestyle="--")
    begin = min((cfg.initialization_ns-readout)/1000, min((w[0]-cfg.trigger_lead_ns)/1000
                for w in cfg.integration_windows_ns().values()))-.7
    end = max((w[1]-cfg.trigger_lead_ns)/1000 for w in cfg.integration_windows_ns().values())+.7
    axis.set_xlim(begin, end)
    axis.set_ylim(-.5, 3.95)
    axis.set_yticks([.0, 1.32, 2.32, 3.32], ["I (±0,5 V)", "D0 trigger", "D1 MW", "Laser ON"])
    axis.set_xlabel("Czas względem włączenia lasera odczytu (µs)")
    _plot_style(axis)
    if cfg.mode == "PULSED_ODMR":
        label = f"{point['x']/1e6:g} MHz, π {cfg.pi_ns} ns, ciemna przerwa {cfg.dark_ns/1000:g} µs"
    elif cfg.mode == "RABI":
        label = f"{cfg.frequency_hz/1e6:g} MHz, impuls {point['x']:g} ns"
    elif cfg.mode == "T1":
        label = f"π {cfg.pi_ns} ns, τ {point['x']/1000:g} µs"
    else:
        label = f"π/2 {cfg.pi2_ns} ns, π {cfg.pi_ns} ns, 2τ {point['x']/1000:g} µs"
    axis.set_title(f"{MODE_LABELS[scan.entry['mode']]} · {label}", fontsize=10.4, loc="left")


def sequences_page(pdf, directory, primary, high, modes, checks, page):
    figure = _page(plt, "Sekwencje i synchronizacja", "Rzeczywiste wzorce Pulse Streamera zapisane w JSON", page)
    for mode, position in zip(modes, (.655, .342)):
        scan = get_high(high, mode) or get_high(primary, mode)
        if scan is None:
            continue
        signal, reference, point = sequence_example(scan)
        axis = figure.add_axes([.16, position, .77, .205])
        sequence_axes(axis, scan, signal, reference, point)
        publication, axis = plt.subplots(figsize=(7.1, 3.55))
        sequence_axes(axis, scan, signal, reference, point)
        publication.tight_layout()
        save_figure(publication, directory, "sekwencja_"+mode.lower())
        plt.close(publication)
        cfg = scan.document["config"]
        meta = signal["metadata"]
        note = f"Inicjalizacja {cfg['initialization_ns']/1000:g} µs, odczyt {cfg['readout_ns']/1000:g} µs, trigger {cfg['trigger_ns']} ns, AVER {cfg['average_count']}."
        if mode in ("RABI", "PULSED_ODMR"):
            note += f" Od końca impulsu do laser ON {meta['tau_ns']} ns."
        _paragraph(figure, position-.056, note, size=9.0, width=108)
    relevant = [row for row in checks if row["tryb"] in modes]
    points = sum(row["points"] for row in relevant)
    failures = sum(row["failed_points"] for row in relevant)
    _paragraph(figure, .144, "Laser ON jest stanem logicznym wiązki, odpowiadającym D3 LOW. D1 HIGH kieruje RF do anteny. "
               "Analogowe Q = 0; w T2 fazę końcowego impulsu zmienia znak I. Zacieniono tło (szare), "
               "sygnał (niebieskie) i referencję (zielone). Pokazano fragment pojedynczej zapisanej sekwencji. "
               f"Audyt wzorców TTL/IQ: {points-failures}/{points} punktów zgodnych.", size=9.3)
    add_page(pdf, figure)


def mode_axes(main, residual, original, better, high, mode):
    factor, xlabel = _axis(mode)
    mean, spread, fit = mean_fit(better)
    old, _, _ = mean_fit(original)
    if old is not None and mode != "CW":
        main.plot(old.x*factor, old.y, ".", color=SLATE, alpha=.5, ms=3, label="Śr. pierwotna")
    if mean is not None:
        main.plot(mean.x*factor, mean.y, ".", color=BLUE, ms=4, label="Śr. 3 powtórzeń")
        if spread is not None:
            main.fill_between(mean.x*factor, mean.y-spread, mean.y+spread, color=BLUE, alpha=.13, label="± SD")
        if fit:
            main.plot(fit.x*factor, fit.y, color=BLUE, linewidth=1.5, label="Fit średniej")
            residual.plot(mean.x*factor, mean.y-np.interp(mean.x, fit.x, fit.y), ".", color=BLUE, ms=3)
    if high:
        s = high.series
        hfit = fit_for_report(high)
        main.plot(s.x*factor, s.y, ".", color=GREEN, ms=4, label=f"AVER {cfg_averages(high)}")
        main.plot(hfit.x*factor, hfit.y, color=GREEN, linewidth=1.5, label="Fit wys. AVER")
        residual.plot(s.x*factor, s.y-np.interp(s.x, hfit.x, hfit.y), ".", color=GREEN, ms=3)
        if supported(high) and stretched_curve(high, hfit.x) is not None:
            main.plot(hfit.x*factor, stretched_curve(high, hfit.x), "--", color=ORANGE, linewidth=1.3,
                      label="Fit rozciągnięty")
            residual.plot(s.x*factor, s.y-stretched_curve(high, s.x), "x", color=ORANGE, ms=3, alpha=.7)
    main.set_ylabel(y_label(mode))
    main.tick_params(labelbottom=False)
    main.legend(fontsize=8, frameon=False, ncol=2)
    residual.axhline(0, color=SLATE, lw=.7)
    residual.set_ylabel("Reszty")
    residual.set_xlabel(xlabel)
    for axis in (main, residual):
        _plot_style(axis)


def mode_page(pdf, directory, primary, optimized, high_campaign, mode, page):
    original, better = primary.select(mode), optimized.select(mode)
    high = get_high(high_campaign, mode)
    figure = _page(plt, MODE_LABELS[mode], "Powtórzenia przy −10 dBm i dodatkowy pomiar z większym AVER", page)
    main = figure.add_axes([.12, .562, .81, .3])
    residual = figure.add_axes([.12, .425, .81, .095])
    mode_axes(main, residual, original, better, high, mode)
    rows = []
    fields = _primary_parameters(mode)
    for key, label, factor in fields:
        rows.append([label, stat_text(original, key, factor),
                     stat_text(better, key, factor) if mode != "CW" else "—", single_text(high, key, factor)])
    _, _, old_fit = mean_fit(original)
    _, _, better_fit = mean_fit(better)
    rows.append(["R² krzywej", _number(old_fit.r_squared if old_fit else None),
                 _number(better_fit.r_squared if better_fit and mode != "CW" else None),
                 _number(fit_for_report(high).r_squared if high else None)])
    _table(figure, [.075, .221, .85, .15], ["Parametr", "Pierwotne ± SD", "Dłuższe okno ± SD", "Wys. AVER ± u"],
           rows, [.27, .24, .24, .25], fontsize=8.6)
    explanations = {
        "CW": "Położenie rezonansu oraz wysokość i szerokość linii wyznaczono z Lorentza. "
              "Porównanie obejmuje inną rozpiętość skanu przy wysokim AVER i identyczną amplitudę źródła RF.",
        "PULSED_ODMR": "Stały impuls π oraz skan częstotliwości. Lepsze okno integracji zachowuje krótką "
                       "przerwę ciemną. Wysokość rezonansu podano w punktach procentowych względem tła.",
        "RABI": "Pierwsze maksimum jest roboczą kalibracją impulsu. Połowa okresu wynika z częstotliwości "
                "oscylacji, a ich różnicę powoduje obserwowana faza i tłumienie. Wymaga to dyskusji toru MW.",
        "T1": "Czas relaksacji wyznaczono względem odstępu od π do odczytu. "
              "Porównanie uwzględnia zakres czasowy, offset i wpływ okna integracji.",
        "T2": "Dopasowanie dotyczy zaniku różnicy dwóch faz echa Hahna względem 2τ. "
              "Interpretację jako T2 oceniono z uwzględnieniem kontroli poza rezonansem.",
    }
    y = _paragraph(figure, .192, explanations[mode], size=9.5)
    if high and supported(high):
        cfg = high.document["config"]
        note = f"Wys. AVER {cfg_averages(high)}×, {cfg['points']} punktów, ΔBIC = {high.fit.delta_bic:.1f}."
        if mode == "RABI":
            effective = high.fit.parameters["rabi_mhz"]/GAMMA_MHZ_PER_MT*1000
            note += f" Skala sprzężenia MW fR/γ = {effective:.1f} µT; przeliczenie na lokalne B₁ wymaga polaryzacji i orientacji."
        if mode in ("T1", "T2"):
            note += f" Ostatni punkt obejmuje {high.fit.parameters['range_in_tau']:.2f} × T."
            alt = high.fit.parameters.get("stretched")
            if alt:
                scale = 1e3 if mode == "T1" else 1e6
                unit = "ms" if mode == "T1" else "µs"
                note += f" Zanik rozciągnięty T = {value_text(alt['decay_s'], alt['decay_std_s'], scale, 2)} {unit}, "
                note += f"p = {value_text(alt['exponent'], alt['exponent_std'], digits=2)}, poprawa BIC {alt['bic_improvement']:.1f}."
        _paragraph(figure, y, note, size=9.2)
    publication, axes = plt.subplots(2, 1, figsize=(7.1, 5), sharex=True, gridspec_kw={"height_ratios": [3, 1]})
    mode_axes(*axes, original, better, high, mode)
    publication.tight_layout()
    save_figure(publication, directory, mode.lower() + "_porownanie")
    plt.close(publication)
    add_page(pdf, figure)


def residual_metrics(scan):
    if not supported(scan):
        return None
    fit, series = scan.fit, scan.series
    rms = float(np.sqrt(np.mean((series.y-np.interp(series.x, fit.x, fit.y))**2)))
    amplitude = abs(fit.parameters.get("height", fit.parameters.get("amplitude", 0.)))
    return (rms, amplitude/rms) if rms > 0 else None


def averaging_records(optimized, high, verification):
    rows = []
    pairs = [(mode, optimized.select(mode), get_high(high, mode)) for mode in MODES]
    if verification:
        pairs.append(("PULSED_ODMR", optimized.select("PULSED_ODMR"), get_high(verification, "PULSED_ODMR")))
    for mode, group, scan in pairs:
        if not group or scan is None:
            continue
        initial = [residual_metrics(s) for s in group]
        initial = [v for v in initial if v is not None]
        current = residual_metrics(scan)
        if not initial or current is None:
            continue
        rms, snr = np.asarray(initial).mean(axis=0)
        snr_sd = float(np.asarray(initial)[:, 1].std(ddof=1)) if len(initial)>1 else None
        rows.append({"tryb": MODE_LABELS[mode], "n": len(initial), "AVER_podstawowe": cfg_averages(group[0]),
                     "AVER_wysokie": cfg_averages(scan), "RMS_podstawowe": float(rms), "SNR_podstawowe": float(snr),
                     "SNR_podstawowe_sd": snr_sd, "RMS_wysokie": current[0], "SNR_wysokie": current[1],
                     "wzrost_SNR": float(current[1]/snr), "ideal_sqrt_N": math.sqrt(cfg_averages(scan)/cfg_averages(group[0])),
                     "run_id": scan.document["run_id"]})
    return rows


def averaging_axes(axis, rows):
    positions = np.arange(len(rows))
    axis.bar(positions-.16, [r["wzrost_SNR"] for r in rows], width=.30, color=GREEN, label="Zmierzony wzrost SNR")
    axis.bar(positions+.16, [r["ideal_sqrt_N"] for r in rows], width=.30, color=SLATE, alpha=.7,
             label="Model √(N₂/N₁)")
    axis.axhline(1, color="#74849a", linestyle="--", linewidth=.8)
    axis.set_xticks(positions, [f"{r['tryb']}\n{r['AVER_wysokie']}×" for r in rows], fontsize=8.3)
    axis.set_ylabel("Względny wzrost")
    axis.legend(frameon=False, loc="best", fontsize=8)
    _plot_style(axis)


def averaging_page(pdf, directory, rows, page):
    figure = _page(plt, "Uśrednianie sprzętowe", "Porównanie po zastosowaniu tego samego przedziału integracji", page)
    axis = figure.add_axes([.12, .535, .81, .33])
    averaging_axes(axis, rows)
    table_rows = [[r["tryb"], f"{r['AVER_podstawowe']} → {r['AVER_wysokie']}",
                   value_text(r["SNR_podstawowe"], r["SNR_podstawowe_sd"], digits=2),
                   f"{r['SNR_wysokie']:.2f}", f"{r['wzrost_SNR']:.2f}", f"{r['ideal_sqrt_N']:.2f}"] for r in rows]
    if table_rows:
        _table(figure, [.075, .302, .85, .17], ["Tryb", "AVER", "SNR I–III ± SD", "SNR wys.", "Wzrost", "Model √N"],
               table_rows, [.22, .18, .24, .14, .12, .10], fontsize=8.5)
    y = _paragraph(figure, .277, "SNR zdefiniowano jako stosunek amplitudy dopasowania względem tła do RMS reszt. "
                   "Dla każdej serii podstawowej obliczono SNR osobno; tabela podaje średnią oraz SD. "
                   "Dla pomiaru wysokiego AVER obliczono ten sam wskaźnik z pojedynczego skanu.")
    y = _paragraph(figure, y, "Model √N dotyczy średniej niezależnego, stacjonarnego szumu. "
                   "Zmiana zakresu CW, polepszona kalibracja impulsów, dryft i niedoskonałości modelu powodują "
                   "odstępstwa od idealnej skali. RMS reszt obejmuje również systematyczne niedopasowanie.")
    _paragraph(figure, y, "Metadane każdego przebiegu potwierdzają faktyczny licznik oscyloskopu. "
               "Wartości w tabeli można porównać w pliku usrednianie.csv; wcześniejszy wpływ wyboru okna przedstawiono osobno.",
               size=9.4)
    publication, axis = plt.subplots(figsize=(7.1, 4))
    averaging_axes(axis, rows)
    publication.tight_layout()
    save_figure(publication, directory, "usrednianie_snr")
    plt.close(publication)
    add_page(pdf, figure)


def spectrum_groups(primary, better, high, verification=None):
    groups = [("CW I–III, −10", primary.select("CW")),
              ("Pulsed I–III, −10", better.select("PULSED_ODMR")),
              ("CW I–II, −25", primary.select("CW", -25))]
    for mode, power in (("CW", -10), ("PULSED_ODMR", -10), ("CW", -25), ("CW", -35)):
        group = high.select(mode, power)
        if group:
            groups.append((f"{MODE_LABELS[mode]} wys., {power:g}", group))
    if verification and verification.scans:
        groups.append(("Pulsed GUI, −10", verification.select("PULSED_ODMR")))
        groups.append(("CW EXE, −10", verification.select("CW")))
    return [(label, group) for label, group in groups if group]


def magnetic_results(primary, better, high, verification=None):
    results = []
    for label, group in spectrum_groups(primary, better, high, verification):
        mean, _, fit = mean_fit(group)
        reliable = bool(fit and fit.identifiable)
        results.append((label, group, mean, fit if reliable else None))
    return results


def spectrum_axes(axis, results):
    # Normalize only for shape comparison. The table retains natural contrast units.
    for label, _, mean, _ in results:
        if mean is None or np.ptp(mean.y) <= 0:
            continue
        axis.plot(mean.x / 1e6, (mean.y-mean.y.min())/np.ptp(mean.y), ".-",
                  linewidth=.75, markersize=2.6, alpha=.85, label=label)
    axis.set_xlim(2848, 2892)
    axis.set_xlabel("Częstotliwość (MHz)")
    axis.set_ylabel("Sygnał 0–1")
    axis.legend(fontsize=7.6, loc="best", ncol=2, frameon=False)
    _plot_style(axis)


def magnetometry_page(pdf, directory, results, page):
    figure = _page(plt, "Interpretacja pola B", "Rzeczywiste widma w kilku warunkach mocy i rozdzielczości", page)
    axis = figure.add_axes([.12, .55, .81, .315])
    spectrum_axes(axis, results)
    rows = []
    csv_rows = []
    estimates = []
    for label, group, _, fit in results:
        params = fit.parameters if fit else {}
        field = fit.field if fit else {}
        estimate = field.get("estimate")
        n_pairs = len(field.get("pairs", ())) if fit else None
        rows.append([label, _number(params.get("center_mhz"), frequency=True), _number(params.get("fwhm_mhz")),
                     _number(params.get("height")), str(params.get("lines", "—")), str(n_pairs) if n_pairs is not None else "—",
                     _number(field.get("resolution_scale_mt"))])
        csv_rows.append({"seria": label, "n": len(group), "moc_dBm": group[0].document["config"]["power_dbm"],
                         "AVER": cfg_averages(group[0]), "center_mhz": params.get("center_mhz"),
                         "fwhm_mhz": params.get("fwhm_mhz"), "contrast_pp": params.get("height"),
                         "lines": params.get("lines"), "pairs": n_pairs, "resolution_scale_mt": field.get("resolution_scale_mt"),
                         "projections_mt": json.dumps(estimate["projections_mt"]) if estimate else None,
                         "magnitude_mt": estimate.get("magnitude_mt") if estimate else None,
                         "R2": fit.r_squared if fit else None, "delta_BIC": fit.delta_bic if fit else None})
        if estimate:
            estimates.append((label, estimate))
    _table(figure, [.075, .296, .85, .19], ["Widmo / dBm", "f₀ MHz", "FWHM MHz", "C p.p.", "Linie", "Pary", "Skala mT"],
           rows, [.26, .15, .16, .12, .09, .09, .13], fontsize=7.7)
    y = .267
    if estimates:
        for label, estimate in estimates:
            projections = ", ".join(f"{v:.4g}" for v in estimate["projections_mt"])
            y = _paragraph(figure, y, f"{label} — projekcje przy E = 0 MHz wynoszą {projections} mT. "
                           "Przypisanie orientacji i E wymaga kalibracji.", size=9.0)
    else:
        y = _paragraph(figure, y, "Dane pozostawiają B nieokreślone. W żadnym z wiarygodnych widm nie rozpoznano "
                       "rozdzielonych par Zeemana. Skala FWHM/(2γ) z tabeli orientacyjnie określa separację "
                       "odpowiadającą szerokości linii. Liczbowe B wymaga rozpoznania par.", size=9.2)
    y = _paragraph(figure, y, "W modelu osiowym |B∥| = √[((f+−f−)/2)²−E²]/γ, γ = 28,02495 MHz/mT. "
                   "Dla 4 orientacji |B| = √(3/4·ΣB∥²); znaki i osie wyznaczają wektor. "
                   "Przesunięcie środka zależy od D, temperatury i materiału. Acosta, errata (2011), "
                   "podaje dD/dT = −75,0 ± 0,6 kHz/K. E wymaga kalibracji zeropolowej.", size=9.2)
    _paragraph(figure, y, "[L02], [L12], [L13], [L14], [L15]. W zakładce Interpretacja wyników można odtworzyć "
               "rozdzielanie teoretycznej pary przy zmianie B oraz zestawić model z własnym widmem.", size=9.0)
    publication, axis = plt.subplots(figsize=(7.1, 3.8))
    spectrum_axes(axis, results)
    publication.tight_layout()
    save_figure(publication, directory, "widma_pole_magnetyczne")
    plt.close(publication)
    add_page(pdf, figure)
    return csv_rows


def field_example_page(pdf, directory, page):
    figure = _page(plt, "Odczyt pola — przykład modelowy", "Ilustracja obliczeń z par Zeemana przy E = 0 MHz", page)
    gamma, center = GAMMA_MHZ_PER_MT, 2870.
    x = np.linspace(2840, 2900, 1600)
    top = figure.add_axes([.12, .66, .81, .195])
    for projection, color in zip((0., .2, .4), (SLATE, GREEN, ORANGE)):
        delta = gamma*projection
        y = sum(1/(1+4*((x-c)/12)**2) for c in (center-delta, center+delta))
        top.plot(x, y/y.max(), color=color, label=f"B∥ = {projection:g} mT")
    top.set_ylabel("Kontrast norm.")
    top.set_title("Dwie linie, FWHM 12 MHz — wpływ rozszczepienia na kształt", fontsize=10.4, loc="left")
    top.tick_params(labelbottom=False)
    top.legend(frameon=False, ncol=3, fontsize=8)
    _plot_style(top)
    vector = np.array([.8, .4, .1])
    projections = NV_AXES@vector
    pairs = [ZeemanPair(center-gamma*abs(p), center+gamma*abs(p), axis=i, sign=1 if p >= 0 else -1)
             for i, p in enumerate(projections)]
    estimate = estimate_field(pairs)
    bottom = figure.add_axes([.12, .397, .81, .205])
    colors = (BLUE, GREEN, ORANGE, "#9361ad")
    total = np.zeros_like(x)
    rows = []
    for pair, name, color, projection in zip(pairs, NV_AXIS_LABELS, colors, projections):
        y = sum(1/(1+4*((x-frequency)/1.)**2) for frequency in (pair.low_mhz, pair.high_mhz))
        total += y
        for frequency in (pair.low_mhz, pair.high_mhz):
            bottom.axvline(frequency, color=color, alpha=.65, linewidth=.9)
        rows.append([name, f"{pair.low_mhz:.3f}", f"{pair.high_mhz:.3f}", f"{projection:+.4f}", f"{abs(projection):.4f}"])
    bottom.plot(x, total/total.max(), color="#29476b", linewidth=1.5)
    bottom.set_title("Cztery orientacje NV, przykładowe FWHM 1 MHz", fontsize=10.4, loc="left")
    bottom.set_ylabel("Kontrast norm.")
    bottom.set_xlabel("Częstotliwość (MHz)")
    _plot_style(bottom)
    _table(figure, [.075, .224, .85, .115], ["Oś NV", "f− (MHz)", "f+ (MHz)", "B∥ (mT)", "|B∥| (mT)"], rows, fontsize=8.5)
    y = _paragraph(figure, .198, f"Przykład modelowy: dla pierwszej pary Δf = "
                   f"{pairs[0].high_mhz-pairs[0].low_mhz:.3f} MHz daje |B∥| = {abs(projections[0]):.4f} mT. "
                   f"Z czterech projekcji otrzymujemy |B| = {estimate.magnitude_mt:.3f} mT, a po przypisaniu "
                   f"znaków B = ({', '.join(f'{v:.3f}' for v in estimate.vector_mt)}) mT.", size=9.7)
    _paragraph(figure, y, "Górny rysunek ilustruje zlewanie rezonansów o szerokości podobnej do zmierzonej. "
               "Dolny wykorzystuje węższe, teoretyczne linie i znane orientacje. Wartości są przykładowe; "
               "rzeczywiste widma przedstawiono na poprzedniej stronie. [L02], [L12], [L13].", size=9.1)
    save_figure(figure, directory, "pole_modelowe")
    add_page(pdf, figure)


def line_shape_records(results):
    """Compare single-line shapes with the same linear background in MHz."""
    records, curves = [], {}
    for label, group, series, fitted in results:
        doublet = None
        if fitted is not None and fitted.parameters.get("line_model") == "doublet":
            # Compare the single-line shapes against the selected strain doublet.
            doublet = fitted
            try:
                fitted = analyze_spectrum(series, line_model="lorentz")
            except ValueError:
                fitted = None
        if fitted is None or fitted.parameters["lines"] != 1:
            continue
        x, y = series.x/1e6, series.y
        origin = float(x.mean())
        z = x-origin
        span, step = float(np.ptp(x)), float(np.median(np.diff(x)))
        p = fitted.parameters
        center = p["center_mhz"]-origin
        width, height = p["fwhm_mhz"], p["height"]
        variance = float(np.sum((y-y.mean())**2))
        models = {}
        predictions = np.interp(series.x, fitted.x, fitted.y)
        models["Lorentz"] = (p["center_mhz"], width, height, predictions, fitted.x/1e6, fitted.y, 5)

        def gaussian(t, offset, slope, amplitude, c, fwhm):
            return offset+slope*t+amplitude*np.exp(-4*np.log(2)*((t-c)/fwhm)**2)

        def voigt(t, offset, slope, amplitude, c, sigma, gamma):
            return offset+slope*t+amplitude*voigt_profile(t-c, sigma, gamma)/voigt_profile(0, sigma, gamma)

        dense = np.linspace(z[0], z[-1], 1200)
        background = float(np.percentile(y, 15))
        lower = [-np.inf, -np.inf, 0., z[0], step*.2]
        upper = [np.inf, np.inf, np.inf, z[-1], span]
        try:
            params, _ = curve_fit(gaussian, z, y, p0=[background, 0., height, center, width],
                                  bounds=(lower, upper), maxfev=10000)
            models["Gauss"] = (params[3]+origin, params[4], params[2], gaussian(z, *params),
                               dense+origin, gaussian(dense, *params), 5)
        except (RuntimeError, ValueError):
            pass
        try:
            params, _ = curve_fit(voigt, z, y, p0=[background, 0., height, center, max(step*.2, width/4), max(step*.2, width/4)],
                                  bounds=(lower+[step*.2], upper+[span]), maxfev=10000)
            sigma, gamma = params[4:]
            half = brentq(lambda t: voigt_profile(t, sigma, gamma)/voigt_profile(0, sigma, gamma)-.5,
                          0., 10*(sigma+gamma))
            models["Voigt"] = (params[3]+origin, 2*half, params[2], voigt(z, *params),
                               dense+origin, voigt(dense, *params), 6)
        except (RuntimeError, ValueError):
            pass
        if doublet is not None:
            q = doublet.parameters
            groups = q["doublets"]
            count = 4 + int(q["strain_fitted"]) + (0 if q["strain_fitted"] else groups) + groups
            models["Dublet E + ¹⁴N"] = (q["center_mhz"], q["fwhm_mhz"], q["height"], np.interp(series.x, doublet.x, doublet.y),
                                        doublet.x/1e6, doublet.y, count)
        current = []
        for name, (c, w, h, predicted, dense_x, dense_y, count) in models.items():
            residual = y-predicted
            rss = float(residual@residual)
            bic = len(y)*math.log(max(rss/len(y), np.finfo(float).tiny))+count*math.log(len(y))
            row = {"seria": label, "n": len(group), "N_punktow": len(y), "model": name, "center_mhz": float(c),
                   "fwhm_mhz": float(w), "height_pp": float(h), "R2": 1-rss/variance, "BIC": bic}
            current.append(row)
            if label in ("CW ODMR wys., -10", "Pulsed ODMR wys., -10"):
                curves.setdefault(label, {"x": x, "y": y, "models": {}})["models"][name] = (dense_x, dense_y)
        best = min(row["BIC"] for row in current)
        for row in current:
            row["delta_BIC_to_best"] = row["BIC"]-best
        records.extend(current)
    return records, curves


def line_shapes_page(pdf, directory, results, curves, page):
    figure = _page(plt, "Czułość na model linii", "Lorentz, Gauss i Voigt dla nierozdzielonego rezonansu", page)
    colors = {"Lorentz": BLUE, "Gauss": ORANGE, "Voigt": GREEN}
    for label, position in (("CW ODMR wys., -10", .655), ("Pulsed ODMR wys., -10", .405)):
        data = curves.get(label)
        if data is None:
            continue
        axis = figure.add_axes([.12, position, .81, .20])
        axis.plot(data["x"], data["y"], ".", color=SLATE, ms=3, label="Dane")
        for name, (x, y) in data["models"].items():
            axis.plot(x, y, color=colors[name], linewidth=1.3, label=name)
        axis.set_title(label, fontsize=11, loc="left")
        axis.set_xlabel("Częstotliwość (MHz)")
        if label.startswith("CW"):
            axis.tick_params(labelbottom=False)
            axis.set_xlabel("")
        axis.set_ylabel("Kontrast (%)")
        axis.legend(frameon=False, loc="best", ncol=2, fontsize=8)
        _plot_style(axis)
    rows = []
    for label in ("CW ODMR wys., -10", "Pulsed ODMR wys., -10"):
        for row in results:
            if row["seria"] == label:
                rows.append([label.split(" wys.")[0], row["model"], f"{row['center_mhz']:.3f}",
                             f"{row['fwhm_mhz']:.3f}", f"{row['R2']:.4f}", f"{row['delta_BIC_to_best']:.2f}"])
    if rows:
        _table(figure, [.075, .227, .85, .126], ["Tryb", "Model", "f₀ MHz", "FWHM MHz", "R²", "ΔBIC od min."],
               rows, [.22, .18, .16, .16, .13, .15], fontsize=7.8)
    y = _paragraph(figure, .205, "Porównano modele jednego rezonansu z tym samym liniowym tłem. Gauss opisuje "
                   "m.in. niejednorodne poszerzenie, Lorentz poszerzenie jednorodne, a Voigt łączy oba kształty. "
                   "Zestawienie stosuje BIC = n ln(RSS/n)+k ln n, przy czym mniejsze BIC jest korzystniejsze.", size=9.4)
    preferred = []
    for label in ("CW ODMR wys., -10", "Pulsed ODMR wys., -10"):
        candidates = [r for r in results if r["seria"] == label]
        if candidates:
            best = min(candidates, key=lambda r: r["BIC"])
            centers = [r["center_mhz"] for r in candidates]
            preferred.append(f"{label.split(' wys.')[0]}: {best['model']}, zakres f₀ {np.ptp(centers):.3f} MHz")
    text = " · ".join(preferred)
    _paragraph(figure, y, f"{text}. Rozrzut f₀ i FWHM ilustruje wrażliwość na kształt. "
               "Podstawowe zestawienia korzystają z Lorentza. Wszystkie porównania zapisano w ksztalt_linii.csv. [L05], [L07].",
               size=9.3)
    publication, axes = plt.subplots(2, 1, figsize=(7.1, 6), sharex=True)
    for axis, (label, data) in zip(axes, curves.items()):
        axis.plot(data["x"], data["y"], ".", color=SLATE, ms=3, label="Dane")
        for name, (x, y) in data["models"].items():
            axis.plot(x, y, color=colors[name], label=name, linewidth=1.4)
        axis.set_title(label, loc="left", fontsize=11)
        axis.set_ylabel("Kontrast (%)")
        axis.legend(frameon=False, fontsize=8)
        _plot_style(axis)
    axes[-1].set_xlabel("Częstotliwość (MHz)")
    publication.tight_layout()
    save_figure(publication, directory, "ksztalty_linii")
    plt.close(publication)
    add_page(pdf, figure)


def rabi_power_records(high, controls):
    group = high.select("RABI") + [s for s in controls.scans if s.entry["mode"] == "RABI"]
    rows = []
    for scan in sorted(group, key=lambda s: s.document["config"]["power_dbm"]):
        power = scan.document["config"]["power_dbm"]
        fit = scan.fit
        accepted = supported(scan) and uncertainty(fit, "rabi_mhz") is not None and uncertainty(fit, "rabi_mhz") > 0
        rows.append({"scan": scan.entry["name"], "moc_dBm": power, "sqrt_P_mW": 10**(power/20),
                     "AVER": cfg_averages(scan), "fR_MHz": fit.parameters.get("rabi_mhz") if fit else None,
                     "u_fR_MHz": uncertainty(fit, "rabi_mhz"), "first_max_ns": fit.parameters.get("first_max_ns") if fit else None,
                     "measured_max_percent": float(np.max(scan.series.y)),
                     "fit_peak_to_peak_pp": float(np.ptp(fit.y)) if fit else None,
                     "R2": fit.r_squared if fit else None, "delta_BIC": fit.delta_bic if fit else None,
                     "fit_accepted": accepted})
    valid = [row for row in rows if row["fit_accepted"]]
    regression = None
    if len(valid) >= 3:
        x = np.asarray([row["sqrt_P_mW"] for row in valid])
        y = np.asarray([row["fR_MHz"] for row in valid])
        w = 1 / np.asarray([row["u_fR_MHz"] for row in valid])**2
        slope = (w*x*y).sum() / (w*x*x).sum()
        chi_square = np.sum(w*(y-slope*x)**2)
        chi_reduced = chi_square/(len(valid)-1)
        centered = y-y.mean()
        regression = {"n": len(valid), "slope": float(slope), "slope_std": float(np.sqrt(max(1., chi_reduced)/(w*x*x).sum())),
                      "chi_square_reduced": float(chi_reduced),
                      "r_squared": float(1-np.sum((y-slope*x)**2)/(centered@centered)) if centered@centered else None}
        def detuned(power_root, coupling, detuning):
            return np.hypot(coupling*power_root, detuning)

        try:
            params, covariance = curve_fit(detuned, x, y, p0=(max(.001, slope*.8), max(.001, float(y.min())*.5)),
                                          sigma=1/np.sqrt(w), absolute_sigma=True, bounds=(0, np.inf), maxfev=10000)
            alternate_chi = float(np.sum(w*(y-detuned(x, *params))**2))
            scale = max(1., alternate_chi/(len(valid)-2))
            u = [float(np.sqrt(max(0, v*scale))) if math.isfinite(v) else None for v in np.diag(covariance)]
            improvement = float(chi_square-alternate_chi-math.log(len(valid)))
            identified = improvement > 6 and u[1] is not None and params[1] > u[1]
            regression["detuned_model"] = {"coupling": float(params[0]), "detuning_mhz": float(params[1]),
                                           "u_coupling": u[0] if identified else None,
                                           "u_detuning_mhz": u[1] if identified else None,
                                           "chi_square_reduced": alternate_chi/(len(valid)-2),
                                           "bic_improvement": improvement, "identifiable": bool(identified)}
        except (ValueError, RuntimeError):
            pass
    return rows, regression


def power_axes(axis, records, result):
    for row in records:
        if row["fR_MHz"] is None:
            continue
        color, marker = (GREEN, "o") if row["fit_accepted"] else (RED, "x")
        axis.errorbar(row["sqrt_P_mW"], row["fR_MHz"], yerr=row["u_fR_MHz"], color=color, marker=marker, capsize=3)
        axis.annotate(f'{row["moc_dBm"]:g} dBm', (row["sqrt_P_mW"], row["fR_MHz"]),
                      textcoords="offset points", xytext=(5, 6), fontsize=8)
    x = np.linspace(0, .35, 101)
    axis.plot(x, 4.433*x, "--", color=SLATE, label="Kałdan 2020, W7 [K01]", linewidth=1.2)
    if result:
        axis.plot(x, result["slope"]*x, color=BLUE, label="Fit własny", linewidth=1.5)
        alternate = result.get("detuned_model")
        if alternate and alternate["bic_improvement"] > 6:
            axis.plot(x, np.hypot(alternate["coupling"]*x, alternate["detuning_mhz"]), "--",
                      color=ORANGE, label="Model z odstrojeniem", linewidth=1.5)
    axis.set_xlim(0, .37)
    axis.set_xlabel("√P generatora (√mW)")
    axis.set_ylabel("Częstotliwość Rabiego (MHz)")
    axis.set_ylim(bottom=0)
    axis.legend(fontsize=8, loc="upper left", frameon=False)
    _plot_style(axis)


def rabi_power_page(pdf, directory, rows, regression, page):
    figure = _page(plt, "Rabi a amplituda MW", "Weryfikacja zależności fR ∝ √P i kalibracji π", page)
    axis = figure.add_axes([.12, .525, .81, .34])
    power_axes(axis, rows, regression)
    if rows:
        table_rows = [[f'{row["moc_dBm"]:g}', str(row["AVER"]), value_text(row["fR_MHz"], row["u_fR_MHz"]),
                       _number(row["first_max_ns"]), _number(row["measured_max_percent"]), _number(row["R2"]),
                       "tak" if row["fit_accepted"] else "—"] for row in rows]
        _table(figure, [.075, .31, .85, .15], ["Moc dBm", "AVER", "fR ± u (MHz)", "1. max (ns)", "Cmax (%)", "R²", "Uwzgl."],
               table_rows, [.13, .11, .25, .17, .14, .10, .10], fontsize=8.2)
    y = .283
    if regression:
        y = _paragraph(figure, y, f"Fit ważony przez początek układu daje k = "
                       f"{value_text(regression['slope'], regression['slope_std'])} MHz/√mW dla n = {regression['n']}. "
                       f"R² = {_number(regression['r_squared'])}; zredukowane χ² = {regression['chi_square_reduced']:.2f}. "
                       "Niepewność uwzględnia rozrzut względem modelu.", size=9.4, width=105)
        alternate = regression.get("detuned_model")
        if alternate and alternate["bic_improvement"] > 6:
            y = _paragraph(figure, y, f"Alternatywny f = √(k²P+Δ²) poprawia BIC o {alternate['bic_improvement']:.1f}, "
                           f"Δ = {value_text(alternate['detuning_mhz'], alternate['u_detuning_mhz'])} MHz. "
                           "Składowa opisowa może wynikać z odstrojenia lub wielu przejść. [L17]", size=9.1, width=105)
    else:
        y = _paragraph(figure, y, "Za mało identyfikowalnych oscylacji do wyznaczenia nachylenia z co najmniej trzech mocy. "
                       "Dostępne dopasowania pokazano z ich niepewnościami.", size=9.6)
    y = _paragraph(figure, y, "Porównanie [K01] rys. 15 — k = 4,433 ± 0,046 MHz/√mW dla W7, "
                   "R² = 0,99893. Geometria anteny, tłumienie, wzmocnienie i modulacja I/Q wpływają na sprzężenie MW.",
                   size=9.2, width=105)
    _paragraph(figure, y, "Stała częstotliwość 2870,1 MHz; zakres impulsu rośnie przy malejącej mocy. "
               "[L05], [L07], [L09], [L17]. Krzywe poszczególnych skanów są w atlasie fitów.", size=9.2, width=105)
    publication, axis = plt.subplots(figsize=(6.8, 4.2))
    power_axes(axis, rows, regression)
    publication.tight_layout()
    save_figure(publication, directory, "rabi_moc")
    plt.close(publication)
    add_page(pdf, figure)


def early_late(scan):
    cutoffs = (2e-3, 20e-3) if scan.entry["mode"] == "T1" else (20e-6, 200e-6)
    early = scan.series.y[scan.series.x <= cutoffs[0]]
    late = scan.series.y[scan.series.x >= cutoffs[1]]
    if min(len(early), len(late)) < 2:
        return None
    delta = early.mean()-late.mean()
    sem = math.sqrt(early.var(ddof=1)/len(early) + late.var(ddof=1)/len(late))
    return float(delta), float(sem), len(early), len(late)


def control_records(high, controls):
    rows = []
    for mode in ("T1", "T2"):
        on = get_high(high, mode)
        for off in (s for s in controls.scans if s.entry["mode"] == mode and off_resonance(s)):
            if not on:
                continue
            a, b = early_late(on), early_late(off)
            if a is None or b is None:
                continue
            ratio = abs(b[0]/a[0]) if a[0] != 0 else None
            ratio_std = math.hypot(b[1]/a[0], b[0]*a[1]/a[0]**2) if a[0] != 0 else None
            rows.append({"tryb": mode, "control": off.entry["name"], "frequency_on_MHz": on.document["config"]["frequency_hz"]/1e6,
                         "frequency_control_MHz": off.document["config"]["frequency_hz"]/1e6,
                         "AVER_on": cfg_averages(on), "AVER_control": cfg_averages(off),
                         "delta_on": a[0], "sem_on": a[1], "delta_control": b[0], "sem_control": b[1],
                         "n_early_on": a[2], "n_late_on": a[3], "n_early_control": b[2], "n_late_control": b[3],
                         "ratio": ratio, "ratio_std": ratio_std, "control_within_2sem": abs(b[0]) <= 2*b[1],
                         "control_fit_supported": supported(off)})
    return rows


def control_axes(axis, high, controls, mode):
    factor, xlabel = _axis(mode)
    on = get_high(high, mode)
    if on:
        scan, fit = on, fit_for_report(on)
        axis.plot(scan.series.x*factor, scan.series.y, ".", ms=4, color=BLUE,
                  label=f"Rezonans {scan.document['config']['frequency_hz']/1e6:g} MHz")
        axis.plot(fit.x*factor, fit.y, color=BLUE, linewidth=1.4)
        alternative = stretched_curve(scan, fit.x)
        if alternative is not None:
            axis.plot(fit.x*factor, alternative, "--", color=GREEN, linewidth=1.4, label="Fit rozciągnięty")
    colors = (ORANGE, RED, SLATE)
    for index, scan in enumerate(s for s in controls.scans if s.entry["mode"] == mode and off_resonance(s)):
        color = colors[index % len(colors)]
        label = f"{scan.document['config']['frequency_hz']/1e6:g} MHz / {scan.document['config']['power_dbm']:g} dBm"
        axis.plot(scan.series.x*factor, scan.series.y, ".", ms=3.5, color=color, label=f"Kontrola {label}")
        fit = fit_for_report(scan)
        axis.plot(fit.x*factor, fit.y, color=color, linewidth=1.2, linestyle="--")
    axis.set_xlabel(xlabel)
    axis.set_ylabel(y_label(mode))
    if axis.get_legend_handles_labels()[0]:
        axis.legend(loc="best", frameon=False, fontsize=8)
    _plot_style(axis)


def controls_page(pdf, directory, high, controls, records, page):
    figure = _page(plt, "Kontrole poza rezonansem", "Ocena specyficzności odpowiedzi spinowej w T1 i T2", page)
    for mode, position in (("T1", .66), ("T2", .402)):
        axis = figure.add_axes([.12, position, .81, .193])
        control_axes(axis, high, controls, mode)
        axis.set_title(MODE_LABELS[mode], loc="left", fontsize=11, fontweight="bold")
    rows = [[row["tryb"], f'{row["frequency_control_MHz"]:g}', value_text(row["delta_on"], row["sem_on"], digits=4),
             value_text(row["delta_control"], row["sem_control"], digits=4),
             value_text(row["ratio"], row["ratio_std"], digits=3)] for row in records]
    if rows:
        _table(figure, [.075, .242, .85, .099], ["Tryb", "Kontrola MHz", "Δ rezonans ± SEM", "Δ kontrola ± SEM", "Iloraz ± u"],
               rows, [.11, .13, .28, .28, .20], fontsize=8.2)
    y = _paragraph(figure, .215, "Δ to różnica średnich punktów wczesnych i późnych. Przedziały T1 ≤ 2 ms i ≥ 20 ms, "
                   "T2 ≤ 20 µs i ≥ 200 µs. SEM opisuje tu rozrzut punktów w tych przedziałach, obejmuje część "
                   "rzeczywistego zaniku. Kontrole zachowują timing i odczyt, wykorzystując odstrojenie MW.", size=9.3)
    if records:
        for row in records:
            if row["ratio"] is None:
                continue
            text = (f"{row['tryb']}: zanik w kontroli ma {row['ratio']*100:.1f}% skali odpowiedzi rezonansowej. ")
            if row["control_within_2sem"] and row["ratio"] < .2:
                text += "Kontrola mieści się w dwóch SEM wokół zera, co wspiera interpretację odpowiedzi spinowej."
            elif row["ratio"] < .2:
                text += "Pozostały efekt czasowy jest mały względem sygnału rezonansowego."
            elif row["ratio"] < .5:
                text += "Część odpowiedzi może pochodzić od tła zależnego od czasu sekwencji."
            else:
                text += "Porównywalny zanik wymaga ostrożności w przypisaniu stałej czasowej spinom."
            y = _paragraph(figure, y, text, size=9.2)
    else:
        _paragraph(figure, y, "Pomiary kontrolne w toku.", size=9.2)
    publication, axes = plt.subplots(2, 1, figsize=(7, 6.1))
    for axis, mode in zip(axes, ("T1", "T2")):
        control_axes(axis, high, controls, mode)
        axis.set_title(MODE_LABELS[mode], loc="left", fontsize=11, fontweight="bold")
    publication.tight_layout()
    save_figure(publication, directory, "kontrole_poza_rezonansem")
    plt.close(publication)
    add_page(pdf, figure)


def literature_rows(primary, optimized, high, regression):
    sources = {row["id"]: row for row in json.loads((ROOT/"literatura/sources.json").read_text(encoding="utf-8-sig"))}
    sources["K01"] = {"file": "../prace_mrozka/Mikołaj_Kałdan_praca_licencjacka.pdf", "doi": None}
    sources["K02"] = {"file": "../prace_mrozka/DOKTORSKA_MM.pdf", "doi": None}
    rows = []

    def add(mode, label, key, scale, unit, source, value, location, conditions, interpretation):
        baseline = repeat_statistics(primary.select(mode)).get(key, {})
        current = repeat_statistics(optimized.select(mode)).get(key, {})
        h = get_high(high, mode)
        p = h.fit.parameters if h and supported(h) else {}
        src = sources[source]
        rows.append({"tryb": MODE_LABELS[mode], "parametr": label, "jednostka": unit,
                     "wlasne_pierwotne_mean": baseline["mean"]*scale if baseline else None,
                     "wlasne_pierwotne_sd": baseline["sd"]*scale if baseline.get("sd") is not None else None,
                     "wlasne_okno_mean": current["mean"]*scale if current else None,
                     "wlasne_okno_sd": current["sd"]*scale if current.get("sd") is not None else None,
                     "wlasne_wys_aver": p[key]*scale if key in p and p[key] is not None else None,
                     "wlasne_wys_u": uncertainty(h.fit, key)*scale if p and uncertainty(h.fit, key) is not None else None,
                     "opublikowana_wartosc": value, "warunki_odniesienia": conditions, "interpretacja": interpretation,
                     "zrodlo": source, "lokalizacja": location, "plik": "literatura/"+src["file"],
                     "DOI": src.get("doi")})

    add("CW", "f₀", "center_mhz", 1, "MHz", "K01", "2870,17 ± 0,03", "PDF 13, tab. 2",
        "Diament W7, nominalne zerowe pole, stanowisko historyczne.",
        "Podobna częstotliwość zeropolowa. Środek nierozdzielonej linii zależy od D, temperatury i naprężeń.")
    add("CW", "FWHM", "fwhm_mhz", 1, "MHz", "L05", "około 10", "PDF 4–5, rys. 3",
        "Wysokie stężenie NV w próbce HPHT, B = 28 G wzdłuż [111], niejednorodne poszerzenie.",
        "Zbliżony rząd szerokości, choć tutaj dopasowano Lorentza, a tam opisano kształt zbliżony do Gaussa.")
    add("CW", "Kontrast", "height", 1, "p.p.", "K02", "kilka do kilkunastu %", "rozdz. 2.2–2.4",
        "Historyczny opis zespołów NV, przy zerowym polu, zależność od parametrów układu.",
        "Własny kontrast około 7 p.p. jest typowy dla tej skali sygnału.")
    add("CW", "FWHM", "fwhm_mhz", 1, "MHz", "L07", "zwężenie około ×2", "PDF 4–6, rys. 2–3",
        "Zespoły NV, zmienna moc optyczna i częstotliwość Rabiego.",
        "Publikacja daje mechanizm do interpretacji zależności mocy i szerokości; moc optyczna tutaj nie była kalibrowana.")
    add("PULSED_ODMR", "Kontrast", "height", 1, "p.p.", "L08", "25%, 22%, 18%", "PDF 7, rys. 6(b)",
        "Pojedyncze NV, odpowiednio π = 0,3; 1; 3 µs, przy odpowiednich mocach MW.",
        "Własny zespół daje mniejszy kontrast, a stan optyczny i geometria pojedynczego NV różnią się od zespołu.")
    add("PULSED_ODMR", "FWHM", "fwhm_mhz", 1, "MHz", "L08", "węższe przy dłuższym π", "PDF 6–7, rys. 5–6",
        "Impulsowe ESR pojedynczego centrum, ograniczenie poszerzenia mocowego.",
        "Porównanie FWHM dotyczy widm CW i Pulsed. Czas echa wyznacza osobny pomiar 2τ.")
    add("RABI", "fR", "rabi_mhz", 1, "MHz", "L05", "1,2 oraz 1,6", "PDF 4",
        "MW probe i pump na rezonansie, zespół NV, 28 G.",
        "Porównywalny rząd częstotliwości oscylacji, zależny od sprzężenia MW; ich ΩR/(2π) odpowiada naszemu fR.")
    add("RABI", "fR", "rabi_mhz", 1, "MHz", "L09", "około 12", "PDF 2",
        "Zespoły NV w warstwie powierzchniowej, 480 G i π około 40 ns.",
        "Silniejszy lokalny napęd MW może prowadzić do krótszych impulsów.")
    add("RABI", "Pierwsze maksimum", "first_max_ns", 1, "ns", "K01", "70 ± 5", "PDF 16, tab. 3",
        "W7, π z odczytu wykresu przy +5 dBm.",
        "Nasza robocza kalibracja ma inny poziom źródła RF, −10 dBm, oraz inne możliwe sprzężenie anteny.")
    add("T1", "T1", "decay_s", 1e3, "ms", "L06", "2,9 ± 0,1; 5,5 ± 0,1; 6,0 ± 0,1", "PDF 2–3; PDF 6, tab. S2",
        "Próbki S2, S8, S3 przy 300 K; tab. S2 podaje około 6 ms i 25 G.",
        "Własny zanik jest zgodny z milisekundową skalą relaksacji podłużnej przy temperaturze pokojowej.")
    add("T1", "T1", "decay_s", 1e3, "ms", "K01", "3,121 ± 0,044", "PDF 20, tab. 4",
        "W7, nominalnie zerowe B. Historyczny układ i kalibracja.",
        "Różnica czasu może zależeć od próbki, temperatury, pola i detekcji. Bieżąca próbka wymaga identyfikacji.")
    add("T1", "T1", "decay_s", 1e3, "ms", "L04", "zależność od B i orientacji", "PDF 7–8, rys. 5–7",
        "Zespoły NV, relaksacja krzyżowa w pobliżu degeneracji poziomów różnych orientacji.",
        "Zeropolowy T1 może różnić się od pomiaru z polem osiowym.")
    add("T2", "T2 echo", "decay_s", 1e6, "µs", "L10", "23 ± 4, 123 ± 10, 282 ± 7, 631 ± 9", "PDF 3, rys. 2",
        "Próbki A/B, różne orientacje pola. Zespoły NV i echo Hahna w temperaturze pokojowej.",
        "Własna skala kilkudziesięciu µs występuje w literaturze dla zespołów, silnie zależy od warunków.")
    add("T2", "T2 echo", "decay_s", 1e6, "µs", "L09", "12,5 → 9,1", "PDF 8, dyskusja A-4-low",
        "Płytkie centra NV, implantacja 4 keV, przed i po wygrzewaniu w O₂.",
        "Ważny wpływ środowiska spinowego i powierzchni, porównanie wymaga informacji o próbce.")
    add("T2", "T2 echo", "decay_s", 1e6, "µs", "K01", "0,3332 ± 0,0044", "PDF 26, tab. 5",
        "W7, HPHT, [NV] około 20 ppm, nominalnie zerowe B.",
        "Duża różnica względem bieżących wyników. Kontrola odstrojenia i identyfikacja próbki są niezbędne do porównania.")
    add("T2", "T2 echo", "decay_s", 1e6, "µs", "L11", "T2,other = 694 ± 82", "PDF 2–3, rys. 2, równ. (1)",
        "Zespoły, szeroki zakres [N]; 1/T2 = [N]/(160 ± 12 µs·ppm) + 1/T2,other.",
        "Duży rozrzut T2 zależy od środowiska spinowego. Do wnioskowania o [N] potrzebne są niezależne warunki próbki.")
    add("RABI", "fR", "rabi_mhz", 1, "MHz", "L16", "2,69 ± 0,02", "PDF 8, rys. 4(e), równ. (3)",
        "Zespół HPHT, dydaktyczne stanowisko z anteną PCB, rezonans 2,49 GHz.",
        "Zbliżony rząd częstotliwości oscylacji. Autorzy również dopuszczają przesunięcie fazowe w dopasowaniu.")
    add("RABI", "Pierwsze maksimum", "first_max_ns", 1, "ns", "L16", "π = 144 ns", "PDF 8–9, §V.C, rys. 4(e)",
        "Robocza kalibracja π = 144 ns, π/2 = 72 ns. Napęd 2,69 MHz, antena PCB.",
        "Także w tej pracy kalibracja z krzywej różni się od połowy okresu 186 ns. To istotny punkt odniesienia do naszych nastaw.")
    add("T1", "T1", "decay_s", 1e3, "ms", "L16", "1,64 ± 0,25", "PDF 6, rys. 3(b)",
        "Zespół HPHT, odczyt lock-in, zmiana fluorescencji po inicjalizacji.",
        "Relaksacja na tym dydaktycznym stanowisku zachodzi w podobnym rzędzie milisekund.")
    add("T2", "T2 echo", "decay_s", 1e6, "µs", "L16", "1,2 ± 0,2", "PDF 8–10, rys. 5",
        "HPHT, przejście przesunięte z pola statycznego do 2,49 GHz; konwencjonalne echo i jednopulsowe CPMG.",
        "Wynik wyraźnie krótszy od zmierzonego tutaj; materiał i warunki pola mają duże znaczenie.")
    add("RABI", "fR", "rabi_mhz", 1, "MHz", "L17", "0,667 ± 0,005; 2,35 ± 0,06", "PDF 6–7, rys. 4, §VI.C",
        "Pierwsza wartość na rezonansie i druga dla odstrojenia 2,16 MHz od linii hiperfinowej, B = 1,3 mT.",
        "Detuning i nierozdzielone przejścia mogą zwiększać pozorną częstotliwość Rabiego. Dopasowanie zespołu daje wielkość efektywną.")
    add("T2", "T2 echo", "decay_s", 1e6, "µs", "L17", "11,7 ± 0,2; 63 ± 10", "PDF 9–10, rys. 7",
        "Odpowiednio B = 1,3 i 5,84 mT; dla drugiej wartości uwzględniono nawroty koherencji 13C.",
        "Skala około 63 µs jest zgodna z rzędem naszego echa; warunki pola i widma są różne.")
    add("T2", "T2 echo", "decay_s", 1e6, "µs", "L18", "57 ± 4; 58 ± 8", "PDF 8, tabela 1",
        "Próbki HPHT 2a i 4ad, [N] < 10 ppm, [NV] 0,06 i 0,54 ppm, B = 86,5 G.",
        "Podobna skala koherencji w scharakteryzowanych płytkach HPHT. Próbki o większych stężeniach NV i N miały krótsze T2; autorzy wskazują rolę wszystkich paramagnetycznych domieszek.")
    add("T2", "T2 echo", "decay_s", 1e6, "µs", "L19", "83 (echo geometryczne)", "PDF 2–4, rys. 3",
        "Pojedyncze NV, B = 0, geometryczna kontrola zdegenerowanego dubletu impulsem 2π.",
        "Ilustruje złożoność koherencji przy zerowym polu. Stosowano inną metodę niż konwencjonalne echo Hahna w NV Lab.")
    def rabi_range(campaign):
        return [float(np.ptp(s.fit.y)) for s in campaign.select("RABI") if supported(s)]

    original, longer, high_range = rabi_range(primary), rabi_range(optimized), rabi_range(high)
    if original and longer:
        rows.append({"tryb": "Rabi", "parametr": "Zakres fitu p-p", "jednostka": "p.p.",
                     "wlasne_pierwotne_mean": float(np.mean(original)), "wlasne_pierwotne_sd": float(np.std(original, ddof=1)) if len(original)>1 else None,
                     "wlasne_okno_mean": float(np.mean(longer)), "wlasne_okno_sd": float(np.std(longer, ddof=1)) if len(longer)>1 else None,
                     "wlasne_wys_aver": high_range[0] if high_range else None,
                     "opublikowana_wartosc": "5,7 → 2,8%",
                     "warunki_odniesienia": "Próbka A-4-low, płytkie NV, przed i po wygrzewaniu w O₂.",
                     "interpretacja": "Autorzy również określają kontrast Rabiego jako zakres peak-to-peak fitu. Nasz zakres jest wyznaczony w zmierzonym przedziale czasów.",
                     "zrodlo": "L09", "lokalizacja": "PDF 2 i 8, metody i dyskusja A-4-low",
                     "plik": "literatura/"+sources["L09"]["file"], "DOI": sources["L09"]["doi"]})
    if regression:
        rows.append({"tryb": "Rabi", "parametr": "k = fR/√P", "jednostka": "MHz/√mW",
                     "wlasne_wys_aver": regression["slope"], "wlasne_wys_u": regression["slope_std"],
                     "opublikowana_wartosc": "4,433 ± 0,046", "warunki_odniesienia": "W7, moc generatora.",
                     "interpretacja": "Nachylenie zależy od sprzężenia MW i użytej mocy na wejściu toru.",
                     "zrodlo": "K01", "lokalizacja": "PDF 17, rys. 15", "plik": "prace_mrozka/Mikołaj_Kałdan_praca_licencjacka.pdf"})
    return rows


def literature_page(pdf, rows, page, title, comparisons):
    figure = _page(plt, title, "Porównanie z przewodnimi wynikami opublikowanymi oraz materiałami laboratorium", page)
    selected = [rows[i] for i in comparisons]
    table_rows = []
    for row in selected:
        digits = 2 if row["parametr"] != "f₀" else 3
        own = value_text(row.get("wlasne_okno_mean"), row.get("wlasne_okno_sd"), digits=digits)
        if row.get("wlasne_wys_aver") is not None:
            own += "\n" + value_text(row["wlasne_wys_aver"], row.get("wlasne_wys_u"), digits=digits)
        published = row["opublikowana_wartosc"]
        if len(published) > 24:
            published = published.replace("; ", ";\n").replace(", 282", ",\n282")
        table_rows.append([f"{row['tryb']}\n{row['parametr']} ({row['jednostka']})", own, published,
                           f"[{row['zrodlo']}]"])
    height = min(.265, .048*(len(table_rows)+1))
    _table(figure, [.075, .86-height, .85, height], ["Parametr", "Własne ± SD\nWys. ± u", "Literatura", "Źródło"],
           table_rows, [.29, .29, .31, .11], fontsize=8.5)
    y = .83-height
    for row in selected:
        y = _paragraph(figure, y, f"[{row['zrodlo']}] {row['lokalizacja']}. {row['warunki_odniesienia']} "
                       f"{row['interpretacja']}", size=9.0, width=106)
    _paragraph(figure, y, "W pełnym zestawieniu porownanie_literatura.csv zapisano także pierwotne wyniki, lokalne "
               "nazwy PDF i DOI. Warunki pomiarów oraz definicje kontrastu i niepewności należy uwzględnić przy cytowaniu.", size=8.7, width=110)
    add_page(pdf, figure)


def bibliography_page(pdf, page, instruments=False, additional=False):
    title = "Dokumentacja i materiały lokalne" if instruments else "Bibliografia naukowa — uzupełnienie" if additional else "Bibliografia naukowa"
    figure = _page(plt, title, "Pełne PDF-y w katalogu literatura · indeks i SHA-256 w sources.json", page)
    records = json.loads((ROOT/"literatura/sources.json").read_text(encoding="utf-8-sig"))
    y = .87
    if instruments:
        selected = [r for r in records if r["id"].startswith("S")]
    else:
        selected = [r for r in records if r["id"].startswith("L") and (int(r["id"][1:]) > 15) == additional]
    for row in selected:
        label = f"[{row['id']}] {row['title']}"
        if row.get("doi"):
            label += f"  ·  DOI {row['doi']}"
        y = _paragraph(figure, y, label, size=8.3, width=110)
    if instruments:
        y = _paragraph(figure, y, "[K01] M. Kałdan, Impulsowa manipulacja spinem centrum barwnego azot-wakancja "
                       "w krysztale diamentu, praca licencjacka, 2020.\n"
                       "[K02] M. Mrózek, Mikrofalowa spektroskopia saturacyjna w centrach barwnych NV− w diamentach, "
                       "rozprawa doktorska, 2016. Obydwa PDF-y znajdują się w prace_mrozka.", size=10)
        _paragraph(figure, y, "Każdy z podstawowych materiałów został pobrany i odczytany. Bibliografia podaje DOI "
                   "wersji czasopism, zapisano publiczne wersje autorskie. Errata [L14] (DOI 10.1103/PhysRevLett.106.209901) "
                   "jest dostępna jako pełny tekst na stronie APS, a zweryfikowane wartości zapisano w notatce "
                   "Acosta_2011_errata_notatka.md. Pobranie PDF tej erraty zostało zablokowane przez serwer.",
                   size=9.8)
    add_page(pdf, figure)


def atlas_page(pdf, campaign, scan, alternate, page):
    mode = scan.entry["mode"]
    cfg = scan.document["config"]
    fit = fit_for_report(scan)
    factor, xlabel = _axis(mode)
    figure = _page(plt, MODE_LABELS[mode], f"{campaign.title}   |   {scan.entry['name']}   |   {scan.document['run_id']}", page)
    main = figure.add_axes([.12, .53, .81, .335])
    residual = figure.add_axes([.12, .386, .81, .10])
    series = scan.series
    main.plot(series.x*factor, series.y, ".", color=BLUE, ms=4, label="Oryginalny pomiar")
    main.plot(fit.x*factor, fit.y, color=ORANGE, linewidth=1.5, label=fit.model)
    residual.plot(series.x*factor, series.y-np.interp(series.x, fit.x, fit.y), ".", color=BLUE, ms=3.5)
    stretched = stretched_curve(scan, fit.x) if supported(scan) else None
    if stretched is not None:
        main.plot(fit.x*factor, stretched, "--", color=RED, linewidth=1.3, label="Zanik rozciągnięty")
        residual.plot(series.x*factor, series.y-stretched_curve(scan, series.x), "x", color=RED, ms=3.0, alpha=.75)
    if alternate:
        altfit = fit_for_report(alternate)
        s = alternate.series
        main.plot(s.x*factor, s.y, ".", color=GREEN, ms=3.5, alpha=.7, label="Okno 0,7–4,5 µs")
        main.plot(altfit.x*factor, altfit.y, color=GREEN, lw=1.4, label="Fit dłuższego okna")
        residual.plot(s.x*factor, s.y-np.interp(s.x, altfit.x, altfit.y), ".", color=GREEN, ms=3.5)
    main.set_ylabel(y_label(mode))
    main.tick_params(labelbottom=False)
    main.legend(loc="best", fontsize=8, ncol=2, frameon=False)
    residual.set_xlabel(xlabel)
    residual.set_ylabel("Reszty")
    residual.axhline(0, color=SLATE, lw=.7)
    for axis in (main, residual):
        _plot_style(axis)
    rows = []
    for key, label, scale in _primary_parameters(mode):
        rows.append([label, value_text(fit.parameters.get(key), uncertainty(fit, key), scale),
                     value_text(altfit.parameters.get(key), uncertainty(altfit, key), scale) if alternate else "—"])
    if not supported(scan):
        rows = [["Śr. poziom", _number(fit.parameters["mean"]), "—"],
                ["SD punktów", _number(fit.parameters["sample_sd"]), "—"]]
    rows += [["R²", _number(fit.r_squared), _number(altfit.r_squared) if alternate else "—"],
             ["ΔBIC", _number(fit.delta_bic), _number(altfit.delta_bic) if alternate else "—"]]
    if stretched is not None:
        params = fit.parameters["stretched"]
        rows.append(["T rozciąg. (ms)" if mode == "T1" else "T rozciąg. (µs)",
                     value_text(params["decay_s"], params["decay_std_s"], 1e3 if mode == "T1" else 1e6), "—"])
        rows.append(["p rozciągnięty", value_text(params["exponent"], params["exponent_std"]), "—"])
    _table(figure, [.075, .164, .85, .167], ["Parametr", "Akwizycja", "Dłuższa integracja"], rows, fontsize=8.8)
    y = _paragraph(figure, .144, f"AVER = {cfg_averages(scan)}, moc = {cfg['power_dbm']:g} dBm, "
                   f"{scan.audit['points']} punktów i {scan.audit['traces']} przebiegów. "
                   f"Metadane i CSV: {'poprawne' if scan.audit['valid'] else 'WYMAGAJĄ SPRAWDZENIA'}. {fit_description(scan)}.",
                   size=8.8, width=110)
    _paragraph(figure, y, f"Źródło: {relative(campaign.root / scan.entry['data'])}", size=7.2, width=125)
    add_page(pdf, figure)


def conclusion_page(pdf, campaigns, primary, optimized, high, controls, magnetic, regression, station_snapshot, page):
    figure = _page(plt, "Ocena wyników i ograniczenia", "Podsumowanie materiału do rozdziałów eksperymentalnych pracy", page)
    y = .865
    count = sum(len(c.scans) for c in campaigns)
    y = _paragraph(figure, y, f"Zarchiwizowano {count} ukończonych skanów ze wszystkimi surowymi przebiegami. "
                   "Tryby CW, Pulsed ODMR, Rabi, T1 i T2 zostały zbadane w co najmniej trzech powtórzeniach. "
                   "Dodatkowa seria sprawdza skuteczność wydłużenia okna i zwiększenia uśredniania.")
    cw, pulse = get_high(high, "CW"), get_high(high, "PULSED_ODMR")
    if cw and pulse and supported(cw) and supported(pulse):
        difference = pulse.fit.parameters["height"]-cw.fit.parameters["height"]
        err_a, err_b = uncertainty(cw.fit, "height"), uncertainty(pulse.fit, "height")
        u_difference = math.hypot(err_a, err_b) if err_a is not None and err_b is not None else None
        y = _paragraph(figure, y, f"Z wysokiego AVER otrzymano kontrast CW = {cw.fit.parameters['height']:.2f} p.p. "
                       f"i Pulsed ODMR = {pulse.fit.parameters['height']:.2f} p.p. "
                       f"Ich FWHM wynoszą odpowiednio {cw.fit.parameters['fwhm_mhz']:.2f} i "
                       f"{pulse.fit.parameters['fwhm_mhz']:.2f} MHz. Różnica kontrastów wynosi "
                       f"{value_text(difference, u_difference, digits=2)} p.p., co pokazuje zbliżoną skalę sygnału.")
    rabi = get_high(high, "RABI")
    if rabi and supported(rabi):
        y = _paragraph(figure, y, f"Kalibracja Rabiego przy −10 dBm daje fR = "
                       f"{single_text(rabi, 'rabi_mhz')} MHz, pierwsze maksimum = {single_text(rabi, 'first_max_ns')} ns; "
                       f"połowa okresu = {single_text(rabi, 'pi_half_period_ns')} ns. "
                       "W sekwencjach wykorzystano robocze π = 160 ns i π/2 = 80 ns.")
    for mode, factor, unit in (("T1", 1e3, "ms"), ("T2", 1e6, "µs")):
        scan = get_high(high, mode)
        if scan and supported(scan):
            estimates = [r for r in controls if r["tryb"] == mode and r["ratio"] is not None]
            remark = ""
            if estimates:
                ratio = max(r["ratio"] for r in estimates)
                remark = f" Największy stosunek zaniku kontrolnego do rezonansowego wynosi {ratio:.2%}."
            y = _paragraph(figure, y, f"{MODE_LABELS[mode]} — stała czasowa z wysokiego AVER "
                           f"{single_text(scan, 'decay_s', factor)} {unit}; "
                           f"powtórzenia po integracji {stat_text(optimized.select(mode), 'decay_s', factor)} {unit}." + remark)
            alternate = scan.fit.parameters.get("stretched")
            if alternate:
                y = _paragraph(figure, y, f"Alternatywny zanik rozciągnięty {mode} daje T = "
                               f"{value_text(alternate['decay_s'], alternate['decay_std_s'], factor, 2)} {unit}, "
                               f"p = {value_text(alternate['exponent'], alternate['exponent_std'], digits=2)}; "
                               f"poprawa BIC {alternate['bic_improvement']:.1f}.", size=9.7)
    if not any(fit and fit.field["estimate"] for _, _, _, fit in magnetic):
        y = _paragraph(figure, y, "W widmach brak rozdzielonych par Zeemana. Odtworzenie projekcji i wektora B "
                       "jest zaimplementowane i przetestowane liczbowo, a obecne pomiary pozostawiają wielkość pola "
                       "nieokreśloną. Praca powinna uwzględnić rozdzielczość widmową oraz kalibrację E, D i cewek.")
    if station_snapshot:
        found = station_snapshot.get("hmp4040", [])
        state = "wykryto w VISA" if found else "brak w wykrytych zasobach VISA"
        y = _paragraph(figure, y, f"Stan po zakończeniu kampanii: SG386 ENBR? = "
                       f"{station_snapshot.get('sg386', {}).get('ENBR?', '—')}, "
                       f"Pulse Streamer isStreaming = {station_snapshot.get('pulse_streamer', {}).get('streaming', '—')}. "
                       f"HMP4040 — {state}. Szczegóły w stanowisko_koncowe.json.", size=9.4)
    _paragraph(figure, y, "Porównania materiałowe wymagają ustalenia bieżącej próbki, jej stężenia NV/N, temperatury "
               "i warunków pola. Publikacje i historyczne wyniki W7 podają niezależne wartości referencyjne. "
               "Wartości w raporcie opisują stan tego stanowiska podczas kampanii.", size=9.5)
    add_page(pdf, figure)


def gui_page(pdf, verification, page):
    figure = _page(plt, "Walidacja interfejsu na sprzęcie", "Pulsed ODMR z AVER 4096 i podglądem CH2, CH3, CH4", page)
    path = verification.root/"gui_validation.json"
    result = json.loads(path.read_text(encoding="utf-8-sig")) if path.is_file() else {}
    image = verification.root/"02-pomiar-zakonczony.png"
    if image.is_file():
        axis = figure.add_axes([.075, .46, .85, .403])
        axis.imshow(plt.imread(image))
        axis.axis("off")
    audit = result.get("audit", {})
    counts = result.get("monitor_samples", {})
    rows = [["Akwizycja", result.get("acquisition_state", "w toku")],
            ["AVER żądane", str(audit.get("requested_averages", "—"))],
            ["Za mało uśrednień", str(audit.get("insufficient_averages", "—"))],
            ["Niepotwierdzony trigger", str(audit.get("unverified_trigger", "—"))],
            ["Liczba próbek podglądu CH2 / CH3 / CH4", " / ".join(str(counts.get(str(ch), "—")) for ch in (2, 3, 4))],
            ["Wynik walidacji GUI", "poprawny" if result.get("ok") else "weryfikacja wymagana"]]
    cli_check = verification.manifest.get("package_cli_validation")
    if cli_check:
        rows.append(["Sprzętowy test zainstalowanego EXE przez CLI",
                     f"{cli_check.get('points', 0)} punktów, " + ("poprawny" if cli_check.get("ok") else "błąd")])
    _table(figure, [.075, .241, .85, .17], ["Sprawdzenie", "Wynik"], rows, [.62, .38], fontsize=9)
    y = _paragraph(figure, .212, "Pomiar wykonano przy użyciu normalnego przycisku START w PySide6. "
                   "Podgląd monitorów pochodził z zatrzymanego rekordu oscyloskopu, a ustawienie AVER "
                   "dotyczy wspólnej akwizycji. Zapisano zrzut z trwającego pomiaru, zakończonego skanu i zakładki Interpretacja.", size=9.7)
    _paragraph(figure, y, "Dane tego skanu, ostatnie przebiegi monitorów oraz obrazy są w folderze "
               f"{verification.root.name}. W atlasie znajduje się dopasowanie także skanów walidacyjnych.", size=9.4)
    add_page(pdf, figure)
    return result


def create_report(campaigns, output, preview):
    primary, high, *additional = campaigns
    control_campaigns = [campaign for campaign in additional if campaign.key != "gui"]
    verification = next((campaign for campaign in additional if campaign.key == "gui"), None)
    controls = replace(control_campaigns[0], scans=[s for c in control_campaigns for s in c.scans])
    optimized = replace(primary, scans=[reprocess(s) for s in primary.scans])
    alternates = {s.document["run_id"]: s for s in optimized.scans if s.entry["mode"] != "CW"}
    windows = compare_readout(primary.scans, WINDOW)
    timing_checks = sequence_audit(campaigns)
    averaging = averaging_records(optimized, high, verification)
    magnetic = magnetic_results(primary, optimized, high, verification)
    shapes, shape_curves = line_shape_records(magnetic)
    power_rows, regression = rabi_power_records(high, controls)
    control_rows = control_records(high, controls)
    references = literature_rows(primary, optimized, high, regression)
    output.mkdir(parents=True, exist_ok=True)
    snapshot_path = output/"stanowisko_koncowe.json"
    station_snapshot = json.loads(snapshot_path.read_text(encoding="utf-8-sig")) if snapshot_path.is_file() else None
    figures = output / "figures"
    figures.mkdir(exist_ok=True)
    apply_origin_style(plt)
    scan_rows, point_rows = [], []
    with PdfPages(output/"fity_wszystkich_skanow.pdf", metadata={"Title": "NV Lab — atlas fitów pomiarowych"}) as pdf:
        page = 1
        for campaign in campaigns:
            for scan in campaign.scans:
                alternate = alternates.get(scan.document["run_id"])
                atlas_page(pdf, campaign, scan, alternate, page)
                page += 1
                variants = [("akwizycja", scan)]
                if alternate:
                    variants.append(("okno_700_4500_ns", alternate))
                for processing, variant in variants:
                    scan_rows.append(scan_row(campaign, variant, processing))
                    fit = fit_for_report(variant)
                    x, y = variant.series.x, variant.series.y
                    alternative = stretched_curve(variant, x) if supported(variant) else None
                    for i, (xx, yy, model) in enumerate(zip(x, y, np.interp(x, fit.x, fit.y))):
                        point_rows.append({"kampania": campaign.key, "run_id": scan.document["run_id"],
                                           "skan": scan.entry["name"], "tryb": scan.entry["mode"], "obrobka": processing,
                                           "x": float(xx), "x_unit": "Hz" if scan.entry["mode"] in ("CW", "PULSED_ODMR") else "s",
                                           "y": float(yy), "y_unit": variant.series.y_unit or "1",
                                           "y_fit": float(model), "residual": float(yy-model),
                                           "y_fit_stretched": float(alternative[i]) if alternative is not None else None,
                                           "residual_stretched": float(yy-alternative[i]) if alternative is not None else None})
    with PdfPages(output/"raport_pomiarowy.pdf", metadata={"Title": "NV Lab — zbiorczy raport eksperymentalny 2026"}) as pdf:
        summary_page(pdf, campaigns, primary, optimized, high, 1, preview)
        method_page(pdf, primary, high, 2)
        sequences_page(pdf, figures, primary, high, ("PULSED_ODMR", "RABI"), timing_checks, 3)
        sequences_page(pdf, figures, primary, high, ("T1", "T2"), timing_checks, 4)
        page = 5
        for mode in MODES:
            mode_page(pdf, figures, primary, optimized, high, mode, page)
            page += 1
        magnetic_rows = magnetometry_page(pdf, figures, magnetic, page)
        field_example_page(pdf, figures, page+1)
        page += 1
        line_shapes_page(pdf, figures, shapes, shape_curves, page+1)
        rabi_power_page(pdf, figures, power_rows, regression, page+2)
        controls_page(pdf, figures, high, controls, control_rows, page+3)
        _waveform_page(plt, pdf, high.scans if len(high.scans) >= 5 else primary.scans, page+4)
        _readout_page(plt, pdf, windows, page+5)
        averaging_page(pdf, figures, averaging, page+6)
        literature_page(pdf, references, page+7, "ODMR a literatura", range(6))
        auxiliary_rabi = [i for i, row in enumerate(references) if row["parametr"] in ("k = fR/√P", "Zakres fitu p-p")]
        literature_page(pdf, references, page+8, "Rabi a literatura", [6, 7, 8] + auxiliary_rabi)
        literature_page(pdf, references, page+9, "T1 a literatura", [9, 10, 11])
        literature_page(pdf, references, page+10, "T2 a literatura", [12, 13, 14, 15])
        teaching = [i for i, row in enumerate(references) if row["zrodlo"] == "L16" or
                    (row["zrodlo"] == "L17" and row["tryb"] == "Rabi")]
        materials = [i for i, row in enumerate(references) if row["zrodlo"] in ("L17", "L18", "L19") and row["tryb"] == "T2 echo"]
        literature_page(pdf, references, page+11, "Odniesienie do pracowni dydaktycznych", teaching)
        literature_page(pdf, references, page+12, "Koherencja a materiał i pole", materials)
        conclusion_page(pdf, campaigns, primary, optimized, high, control_rows, magnetic, regression, station_snapshot, page+13)
        gui_result = gui_page(pdf, verification, page+14) if verification else None
        bibliography_page(pdf, page+15 if verification else page+14)
        bibliography_page(pdf, page+16 if verification else page+15, additional=True)
        bibliography_page(pdf, page+17 if verification else page+16, instruments=True)
    groups = group_rows(primary, optimized, high, verification)
    if regression:
        power_fit_row = {key: value for key, value in regression.items() if key != "detuned_model"}
        power_fit_row.update({f"detuned_{key}": value for key, value in regression.get("detuned_model", {}).items()})
    else:
        power_fit_row = {"status": "Za mało identyfikowalnych oscylacji", "n": sum(row["fit_accepted"] for row in power_rows)}
    for filename, rows in (("parametry_fitow.csv", scan_rows), ("punkty_i_fity.csv", point_rows),
                           ("wyniki_zbiorcze.csv", groups), ("porownanie_literatura.csv", references),
                           ("widma_i_pole.csv", magnetic_rows), ("rabi_moc.csv", power_rows), ("rabi_regresja.csv", [power_fit_row]),
                           ("ksztalt_linii.csv", shapes),
                           ("kontrole.csv", control_rows), ("usrednianie.csv", averaging), ("sequence_audit.csv", timing_checks),
                           ("okno_odczytu.csv", [{k: v for k, v in row.items() if k != "fit"} for row in windows])):
        write_csv(output/filename, rows)
    result = {"campaigns": [{"key": c.key, "root": relative(c.root), "manifest": c.manifest} for c in campaigns],
              "n_completed_scans": sum(len(c.scans) for c in campaigns),
              "n_valid": sum(s.audit["valid"] for c in campaigns for s in c.scans),
              "n_points": sum(s.audit["points"] for c in campaigns for s in c.scans),
              "n_traces": sum(s.audit["traces"] for c in campaigns for s in c.scans),
              "groups": groups, "scans": scan_rows, "magnetic_spectra": magnetic_rows, "line_shapes": shapes,
              "rabi_power": power_rows, "rabi_power_regression": regression, "controls": control_rows,
              "window_comparison": windows, "averaging": averaging, "sequence_audit": timing_checks,
              "literature": references, "gui_validation": gui_result, "station_snapshot": station_snapshot}
    (output/"analysis.json").write_text(json.dumps(result, indent=2, ensure_ascii=False, allow_nan=False), encoding="utf-8")
    key_results = []
    for mode, key, scale, unit in (("CW", "center_mhz", 1, "MHz"), ("CW", "height", 1, "p.p."),
                                   ("PULSED_ODMR", "height", 1, "p.p."), ("RABI", "rabi_mhz", 1, "MHz"),
                                   ("T1", "decay_s", 1e3, "ms"), ("T2", "decay_s", 1e6, "µs")):
        scan = get_high(high, mode)
        if scan:
            label = dict(center_mhz="f₀", height="kontrast", rabi_mhz="fR", decay_s="T")[key]
            key_results.append(f"| {MODE_LABELS[mode]} | {label} | {single_text(scan, key, scale)} {unit} | {cfg_averages(scan)}× |")
    result_table = "\n".join(key_results)
    index = f"""# Raport pomiarowy NV Lab

Zakończone skany sprzętowe: {result['n_completed_scans']}. Punkty: {result['n_points']}.
Przebiegi: {result['n_traces']}. Poprawne według audytu: {result['n_valid']}.

## Wyniki wysokiego AVER

| Tryb | Parametr | Fit ± u (gdy dostępna) | AVER |
|---|---|---:|---:|
{result_table}

## Pliki

- [Raport zbiorczy](raport_pomiarowy.pdf) — wszystkie metody, porównania, pole i literatura.
- [Atlas fitów](fity_wszystkich_skanow.pdf) — każdy ukończony skan, reszty i konfiguracja.
- [Parametry fitów](parametry_fitow.csv) — wyniki per skan, parametry, AVER, metadane i ścieżki surowe.
- [Punkty oraz wartości fitu](punkty_i_fity.csv) — oś w Hz lub s, oryginalne jednostki Y i reszty.
- [Wyniki zbiorcze](wyniki_zbiorcze.csv) — powtórzenia, dłuższa integracja oraz wysokie AVER.
- [Porównanie z literaturą](porownanie_literatura.csv) — publikacje, wartości liczbowe i warunki odniesienia.
- [Widma i pole](widma_i_pole.csv), [kształty linii](ksztalt_linii.csv), [Rabi a moc](rabi_moc.csv), [regresja mocy](rabi_regresja.csv), [kontrole](kontrole.csv), [okno odczytu](okno_odczytu.csv) i [uśrednianie](usrednianie.csv).
- [Audyt sekwencji TTL/IQ](sequence_audit.csv) — automatyczna kontrola czasu triggera, lasera, impulsów MW i faz echa.
- Katalog `figures/` zawiera wektorowe PDF-y i PNG 300 dpi.
- `analysis.json` zawiera podsumowanie i oryginalne manifesty kampanii.

Surowe dane pozostają w katalogach:
"""
    index += "".join(f"- [{c.title}](../{c.root.name}/campaign.json) — manifest i pomiary.\n" for c in campaigns)
    if station_snapshot:
        index += "\n[Odczyt końcowy aparatury](stanowisko_koncowe.json) — ustawienia i potwierdzenie stanu wyjść.\n"
    index += "\nRaport odtwarza `scripts/Create-MeasurementReport.py` z wyników istniejących kampanii. " \
             "Szczegóły bibliograficzne są w `literatura/README.md`, schemat pracy w `docs/SCHEMAT_PRACY_INZYNIERSKIEJ.pdf`.\n"
    (output/"README.md").write_text(index, encoding="utf-8")
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--primary", type=Path, default=ROOT/"dist/campaign-20261220")
    parser.add_argument("--high", type=Path, default=ROOT/"dist/campaign-20261220-high-avg")
    parser.add_argument("--control", type=Path, default=ROOT/"dist/campaign-20261220-controls")
    parser.add_argument("--extra-control", type=Path, action="append", default=[])
    parser.add_argument("--gui", type=Path, default=ROOT/"dist/campaign-20261220-gui-verification")
    parser.add_argument("--output", type=Path, default=ROOT/"dist/raport_pomiarowy")
    parser.add_argument("--preview", action="store_true", help="Allow incomplete campaign data for layout checks")
    args = parser.parse_args(argv)
    campaigns = [Campaign.read("primary", "Trzy serie", args.primary),
                 Campaign.read("high", "Wysokie AVER", args.high),
                 Campaign.read("controls", "Kontrole i moc", args.control)]
    for i, folder in enumerate(args.extra_control, 1):
        campaigns.append(Campaign.read(f"extra-control-{i}", f"Kontrola dodatkowa {i}", folder))
    campaigns.append(Campaign.read("gui", "GUI / AVER 4096", args.gui))
    if not args.preview and any(c.manifest["state"] != "COMPLETED" for c in campaigns):
        parser.error("Complete the experimental campaigns before writing the final report.")
    result = create_report(campaigns, args.output, args.preview)
    print(f"Raport: {args.output}, {result['n_completed_scans']} skanów, {result['n_valid']} poprawnych.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
