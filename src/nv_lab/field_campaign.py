"""Calibrate a square coil and measure NV spin dynamics versus its current."""

import argparse
from contextlib import contextmanager
from dataclasses import asdict, replace
from datetime import datetime, timedelta, timezone
import json
import logging
import math
from pathlib import Path
import signal
from threading import Event, Thread, Timer
import time

import numpy as np

from nv_lab.campaign import write_manifest
from nv_lab.campaign_analysis import analyze_series, audit_run
from nv_lab.core.coil import SquareCoil, logarithmic_field_currents
from nv_lab.core.fitting import measurement_series
from nv_lab.core.magnetics import (GAMMA_MHZ_PER_MT, estimate_field, fit_spectrum, fit_spin1_doublets,
                                   fit_zero_field_doublet, suggest_pairs, ZeemanPair)
from nv_lab.core.odmr import CW_AVERAGED_TIME_RANGE_S, CWConfig, SCOPE_AVERAGES, StationConfig
from nv_lab.core.pulsed import PulsedConfig, compile_pulsed
from nv_lab.core.resonance_grid import resonance_grid
from nv_lab.experiments.cw_odmr import Cancelled, run_cw, utc_now
from nv_lab.experiments.pulsed import run_pulsed
from nv_lab.experiments.storage import RunJournal, save_csv, save_run
from nv_lab.hardware.coil_guard import CoilGuard, MAX_COIL_SETPOINT_A
from nv_lab.hardware.hmp4040 import CoilSettings
from nv_lab.hardware.hmp4040 import MAX_COIL_RESISTANCE_OHM
from nv_lab.hardware.simulators import SimStation


logger = logging.getLogger(__name__)
MODES = ("CW", "RABI", "PULSED_ODMR", "T1", "T2")


class FieldAtPoints:
    """Keep the field stable during each paired acquisition, cooling at boundaries."""
    def __init__(self, guard, current, stop, config, station):
        self.guard, self.current, self.stop = guard, current, stop
        self.config,self.station=config,station
        # Limit the duration of a single exposure independently of the current cap.
        # At a point boundary the next window can begin after cooling.
        if max(30.,point_budget(config,station)+5.) > 60.:
            raise ValueError("Czas pojedynczego punktu przekracza okno zasilania cewki.")
        self.records = []

    def _wait(self, seconds):
        if self.stop.wait(seconds):
            raise Cancelled()

    def _cooling_rest(self, state):
        if self.guard.simulated:
            return 0.
        if self.current<=1.:
            return 1.
        measured=state.get("resistance_ohm")
        rise=(measured/self.guard.resistance_ohm-1.) if measured is not None else 0.
        # Reduce duty cycle before the guardian reaches its 5% warm limit.
        # Joule heating scales approximately with I². Longer breaks near the
        # threshold allow the entire winding to cool between field windows.
        rest=max(5.,5.*self.current**2)
        if rise>=.035:
            rest=max(rest,120.)
        elif rise>=.02:
            rest=max(rest,45.)
        return rest

    def _ready(self,budget):
        try:
            state = self.guard.request("status")
        except RuntimeError:
            if self.guard.limit_fault:
                raise
            # A window may have expired between two already completed points.
            state = self.guard.request("off")
        if self.current == 0:
            if state["enabled"]:
                state = self.guard.request("off")
            return state
        if state["enabled"] and state["remaining_s"] >= budget:
            return state
        if state["enabled"]:
            self.guard.request("off")
            self._wait(self._cooling_rest(state))
        for attempt in range(3):
            self._wait(0)
            state = self.guard.request("enable", self.current, max(30.,budget+5.))
            if not state["warm"]:
                return state
            logger.info("Cewka %.2f A: przerwa na ostygnięcie (R=%.4f Ω)", self.current, state["resistance_ohm"])
            if attempt == 2:
                self.guard.request("off")
                self.stop.set()
                raise Cancelled("Trzy kontrole powyżej progu chłodzenia. Sprawdź cewkę i przewody.")
            self._wait(0. if self.guard.simulated else max(60.,self._cooling_rest(state)))

    @contextmanager
    def point(self, index, x):
        before = self._ready(point_budget(self.config,self.station,x))
        try:
            yield
            after = self.guard.request("status")
            if self.current > 0 and not after["enabled"]:
                raise RuntimeError("Cewka została wyłączona podczas punktu.")
            self.records.append({"index": index, "x": x, "before": before, "after": after})
        except BaseException:
            self.guard.request("off")
            raise


def point_budget(config, station, x=None):
    if isinstance(config, CWConfig):
        # AVER captures take one scope record per acquisition. VISA has an
        # extended completion timeout, so the coil window must account for
        # the physical acquisition time as well as command/transfer overhead.
        capture=max(station.timeout_s,1.25*CW_AVERAGED_TIME_RANGE_S*config.scope_average_count+1.5)
        phases=2 if config.reference else 1
        return phases*config.averages*(capture+config.settling_s)+2.
    longest = compile_pulsed(config, config.stop if x is None else x, True, station.laser_active_high)
    return 2*longest.duration_for_repeats_ns(config.average_count+2)*1e-9+2*station.timeout_s+2.


def acquire(root, manifest, guard, station_config, config, current, mode, name, stop):
    directory = root / name
    directory.mkdir(parents=True, exist_ok=False)
    field = FieldAtPoints(guard, current, stop, config, station_config)
    polarity = manifest.get("coil_polarity", 1)
    factor = manifest.get("field_factor_mt_per_a") or SquareCoil(**manifest["coil_profile"]["geometry"]).field_factor_mt_per_a()
    snapshot = {"address": guard.settings.address, "channel": guard.channel, "identity": guard.identity,
                "coil_polarity": polarity, "field_factor_mt_per_a": factor,
                "target_coil_field_mt": polarity*current*factor,
                "target_current_a": current, "initial": guard.initial, "points": field.records}
    entry = {"name": name, "mode": mode, "current_a": current, "config": asdict(config), "state": "RUNNING"}
    entry["target_coil_field_mt"] = snapshot["target_coil_field_mt"]
    manifest["scans"].append(entry)
    write_manifest(root/"campaign.json", manifest)
    if guard.simulated:
        station = SimStation(station_config, bias_field_mt=snapshot["target_coil_field_mt"])
    else:
        from nv_lab.hardware.station import RealStation
        station = RealStation(station_config)
    journal, base = None, None

    def started(run):
        nonlocal journal, base
        run.coil_snapshot = snapshot
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        base = directory / f"{'SIM' if guard.simulated else 'HW'}_{mode}_{stamp}_{run.run_id[:8]}"
        journal = RunJournal(base.with_suffix(".jsonl"))
        journal.write("start", run.document())

    def point(record):
        journal.write("coil_point", field.records[-1])
        journal.write("point", asdict(record))

    logger.info("START | %.3f A | %s | %d punktów", current, mode, config.points)
    result = None
    document = None
    try:
        runner = run_cw if mode == "CW" else run_pulsed
        result = runner(station, config, stop, on_point=point, on_start=started,
                        on_devices=lambda identities: journal.write("devices", identities), point_context=field.point)
    finally:
        try:
            snapshot["final"] = guard.request("off")
        except Exception as exc:
            snapshot["off_error"] = str(exc)
            if result is not None:
                result.state = "ERROR"
                result.cleanup_errors.append(f"HMP4040 OFF: {exc}")
        if result is not None and journal is not None:
            journal.write("end", {"state": result.state, "error": result.error,
                                  "cleanup_errors": result.cleanup_errors, "coil_final": snapshot.get("final")})
            journal.close()
            journal = None
            document = result.document()
            save_run(result, base.with_suffix(".json"))
            save_csv(result, base.with_suffix(".csv"))
            entry.update(state=result.state, points=len(result.points), error=result.error,
                         cleanup_errors=result.cleanup_errors, data=str(base.with_suffix(".json").relative_to(root)),
                         coil_final=snapshot.get("final"))
            if field.records:
                readings = [record[phase] for record in field.records for phase in ("before", "after")]
                entry["measured_current_a"] = float(np.mean([row["current_a"] for row in readings]))
                entry["coil_field_mt"] = polarity*factor*entry["measured_current_a"]
                entry["current_sd_a"] = float(np.std([row["current_a"] for row in readings]))
                resistances = [row.get("resistance_ohm") for row in readings if row.get("resistance_ohm") is not None]
                entry["max_resistance_ohm"] = max(resistances) if resistances else None
            write_manifest(root/"campaign.json", manifest)
        if journal is not None:
            journal.close()
    if result is None:
        raise RuntimeError("Pomiar nie zwrócił danych.")
    if document is None:
        entry.update(state="ERROR", points=len(result.points), error=result.error or "Brak dziennika pomiaru.")
        write_manifest(root/"campaign.json", manifest)
        raise RuntimeError(entry["error"])
    if guard.limit_fault:
        raise RuntimeError(entry.get("error") or "Zadziałało zabezpieczenie prądu lub rezystancji cewki. HMP4040 OFF.")
    if snapshot.get("off_error") or result.cleanup_errors:
        raise RuntimeError(f"Nie potwierdzono procedury OFF po {name}.")
    logger.info("%s | %.3f A | %s | %d/%d | cewka OFF", result.state, current, mode, len(result.points), config.points)
    return entry, document


def acquire_retry(root, manifest, guard, station_config, config, current, mode, name, stop):
    directory = root/name
    previous = [int(path.name.removeprefix("attempt-")) for path in directory.glob("attempt-*")
                if path.name.removeprefix("attempt-").isdigit()]
    first = max(previous, default=0)+1
    for attempt in (first, first+1):
        entry, document = acquire(root, manifest, guard, station_config, config, current, mode,
                                  f"{name}/attempt-{attempt}", stop)
        if entry["state"] == "COMPLETED" or stop.is_set():
            break
        logger.info("Ponawiam %s przy %.3f A po błędzie %s", mode, current, entry.get("error"))
        if not guard.simulated and stop.wait(3.):
            break
    return entry, document


def previous_scan(manifest, current, mode, *, calibrated=False, reliable=False):
    for entry in reversed(manifest["scans"]):
        if entry["current_a"] != current or entry["mode"] != mode or entry["state"] != "COMPLETED" or not entry.get("data"):
            continue
        if calibrated and not entry.get("calibrated_pi_ns" if mode == "RABI" else "calibration"):
            continue
        if reliable:
            fit = entry.get("fit") or {}
            if not fit.get("identifiable"):
                continue
            if mode in ("T1", "T2"):
                parameters = fit.get("parameters", {})
                if parameters.get("range_in_tau", 0) < 2 or parameters.get("first_in_tau", 1) > .3:
                    continue
        return entry
    return None


def cw_configuration(current, coil, step_mhz, averages, *, focus_profile=None):
    if focus_profile is not None:
        grid = resonance_grid(focus_profile, current, step_mhz)
        return CWConfig(start_hz=grid[0], stop_hz=grid[-1], points=len(grid), frequency_grid_hz=grid,
                        averages=1, scope_average_count=averages, scope_scale_v_div=.05)
    half_span = max(30., 1.1*coil.field_factor_mt_per_a()*current*GAMMA_MHZ_PER_MT+15.)
    low, high = max(2000., 2870.-half_span), min(3000., 2870.+half_span)
    points = int(math.ceil((high-low)/step_mhz))+1
    return CWConfig(start_hz=low*1e6, stop_hz=high*1e6, points=points, power_dbm=-10.,
                    averages=1, scope_average_count=averages, scope_scale_v_div=.05, scope_offset_v=0.)


# Residual laboratory field (about the geomagnetic field) added to the doublet field bound.
DOUBLET_RESIDUAL_FIELD_MT = .06


def doublet_model(series, expected_field_mt=None, strain_mhz=None):
    """Spin-1 strain-doublet fit recorded next to the line calibration; never stops acquisition.

    At zero current it yields D and E (Mrózek, PhD thesis, sec. 2.1); later
    spectra reuse that E and bound γB∥ by the expected coil field.
    """
    try:
        if expected_field_mt is None:
            fit = fit_zero_field_doublet(series)
        elif strain_mhz is not None:
            bound = GAMMA_MHZ_PER_MT*(1.3*abs(expected_field_mt)+DOUBLET_RESIDUAL_FIELD_MT)
            fit = fit_spin1_doublets(series, strain_mhz, max_axial_mhz=bound)
        else:
            return None
    except (ValueError, RuntimeError) as exc:
        return {"error": str(exc)}
    groups = [{"axial_mhz": doublet.axial_mhz, "axial_std_mhz": doublet.axial_std_mhz,
               "projection_mt": None if fit.strain_fitted else doublet.projection_mt,
               "projection_std_mt": None if fit.strain_fitted else doublet.projection_std_mt,
               "amplitude": doublet.amplitude, "low_mhz": low, "high_mhz": high}
              for doublet, (low, high) in zip(fit.doublets, fit.transitions_mhz())]
    return {"D_mhz": fit.center_mhz, "D_std_mhz": fit.center_std_mhz, "strain_mhz": fit.strain_mhz,
            "strain_std_mhz": fit.strain_std_mhz, "strain_fitted": fit.strain_fitted, "hyperfine_14n": fit.hyperfine,
            "fwhm_mhz": fit.fwhm_mhz, "fwhm_std_mhz": fit.fwhm_std_mhz, "peak_contrast": fit.peak_contrast,
            "r_squared": fit.r_squared, "bic": fit.bic, "doublets": groups}


def calibration_result(document, reference_mhz=2870., expected_field_mt=None, strain_mhz=None):
    series = measurement_series(document["config"], document["points"])
    spectrum = fit_spectrum(series)
    lines = sorted(spectrum.resonances, key=lambda item: item.frequency_mhz)
    pairs = list(suggest_pairs(spectrum))
    field_limit = expected_field_mt*1.35+.35 if expected_field_mt is not None else None
    if field_limit is not None:
        pairs = [pair for pair in pairs if (pair.high_mhz-pair.low_mhz)/(2*GAMMA_MHZ_PER_MT) <= field_limit]
    if not pairs:
        # An unresolved inner group can coexist with a clearly split outer pair.
        # Require symmetry around the zero-field resonance and a resolved spacing.
        for low in lines:
            for high in lines:
                spacing = high.frequency_mhz-low.frequency_mhz
                if low.frequency_mhz >= reference_mhz or high.frequency_mhz <= reference_mhz:
                    continue
                center=(high.frequency_mhz+low.frequency_mhz)/2
                tolerance=max(2.,(low.fwhm_mhz+high.fwhm_mhz)/4)
                if field_limit is None:
                    plausible=abs(center-reference_mhz)<=tolerance
                else:
                    invariant=math.hypot(center,math.sqrt(3)*spacing/2)
                    upper=math.hypot(reference_mhz,math.sqrt(3)*GAMMA_MHZ_PER_MT*field_limit)
                    plausible=(reference_mhz-tolerance<=invariant<=upper+tolerance and spacing/(2*GAMMA_MHZ_PER_MT)<=field_limit)
                if not plausible:
                    continue
                if spacing >= max((low.fwhm_mhz+high.fwhm_mhz)/2, 2*spectrum.sample_step_mhz):
                    pairs.append(ZeemanPair(low.frequency_mhz, high.frequency_mhz, low.center_std_mhz, high.center_std_mhz))
        if pairs:
            pairs = [max(pairs, key=lambda pair: pair.high_mhz-pair.low_mhz)]
    field = estimate_field(pairs) if pairs else None
    target = max(lines, key=lambda line: abs(line.amplitude)).frequency_mhz
    branch = "dominująca linia"
    if pairs:
        outer = max(pairs, key=lambda pair: pair.high_mhz-pair.low_mhz)
        target = outer.low_mhz
        branch = "zewnętrzna gałąź f−"
    doublets = doublet_model(series, expected_field_mt, strain_mhz)
    if doublets is not None and "bic" in doublets:
        doublets["bic_gain_over_lorentz"] = spectrum.bic-doublets["bic"]
    return {"lines": [asdict(line) for line in lines], "pairs": [asdict(pair) for pair in pairs],
            "field": asdict(field) if field else None, "frequency_mhz": target, "branch": branch,
            "r_squared": spectrum.r_squared, "sample_step_mhz": spectrum.sample_step_mhz,"reference_mhz":reference_mhz,
            "doublet_model": doublets}


def pulse_configuration(mode, frequency_mhz, pi, args, cw):
    common = dict(mode=mode, frequency_hz=frequency_mhz*1e6, power_dbm=-10., pi_ns=pi, pi2_ns=max(3,round(pi/2)),
                  signal_start_ns=700, signal_stop_ns=4500, timings_verified=True, scope_scale_v_div=.05, scope_offset_v=0.)
    if mode == "RABI":
        return PulsedConfig(**common,start=15,stop=1200,points=args.rabi_points,average_count=args.pulse_averages)
    if mode == "PULSED_ODMR":
        if cw.frequency_grid_hz is not None:
            return PulsedConfig(**common,start=cw.start_hz,stop=cw.stop_hz,points=cw.points,
                                frequency_grid_hz=cw.frequency_grid_hz,average_count=args.pulse_averages,
                                dark_ns=3000).with_mw_near_readout()
        # Retain the full magnetic spectrum to compare CW and pulsed line positions.
        points = max(args.odmr_points, int(math.ceil((cw.stop_hz-cw.start_hz)/1.5e6))+1)
        return PulsedConfig(**common,start=cw.start_hz,stop=cw.stop_hz,points=points,
                            average_count=args.pulse_averages,dark_ns=3000).with_mw_near_readout()
    if mode == "T1":
        return PulsedConfig(**{**common,"signal_start_ns":args.relaxation_signal_start_ns,"signal_stop_ns":args.relaxation_signal_stop_ns},
                            start=20000,stop=args.t1_stop_ms*1e6,points=args.t1_points,average_count=args.t1_averages,
                            axis_spacing=args.relaxation_spacing)
    return PulsedConfig(**{**common,"signal_start_ns":args.relaxation_signal_start_ns,"signal_stop_ns":args.relaxation_signal_stop_ns},
                        start=2200,stop=args.t2_stop_us*1000,points=args.t2_points,average_count=args.t2_averages or args.pulse_averages,
                        axis_spacing=args.relaxation_spacing)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--hardware", action="store_true")
    parser.add_argument("--station-config", type=Path, default=Path("dist/local_config.json"))
    parser.add_argument("--coil-profile", type=Path, default=Path("dist/kalibracja_cewki.json"))
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--currents", nargs="+", type=float)
    parser.add_argument("--pulse-currents", nargs="+", type=float)
    parser.add_argument("--log-fields",nargs=3,type=float,metavar=("B_MIN_MT","B_MAX_MT","COUNT"),
                        help="Positive logarithmic fields in mT, plus a zero-current CW reference")
    parser.add_argument("--modes", nargs="+", choices=MODES)
    parser.add_argument("--cw-step-mhz", type=float, default=.6)
    parser.add_argument("--focus-resonances", action="store_true",
                        help="Split background intervals by four near predicted transitions in CW and Pulsed ODMR")
    parser.add_argument("--reversed-coil", action="store_true",
                        help="Confirm physically reversed wiring relative to calibration. Does not switch polarity.")
    parser.add_argument("--cw-averages", type=int, choices=SCOPE_AVERAGES, default=64)
    parser.add_argument("--pulse-averages", type=int, choices=SCOPE_AVERAGES, default=256)
    parser.add_argument("--t1-averages", type=int, choices=SCOPE_AVERAGES, default=128)
    parser.add_argument("--t2-averages", type=int, choices=SCOPE_AVERAGES)
    parser.add_argument("--rabi-points", type=int, default=141)
    parser.add_argument("--odmr-points", type=int, default=161)
    parser.add_argument("--t1-points", type=int, default=51)
    parser.add_argument("--t2-points", type=int, default=81)
    parser.add_argument("--relaxation-spacing", choices=("linear","log"), default="linear")
    parser.add_argument("--t1-stop-ms", type=float, default=25.)
    parser.add_argument("--t2-stop-us", type=float, default=250.)
    parser.add_argument("--relaxation-signal-start-ns", type=int, default=700)
    parser.add_argument("--relaxation-signal-stop-ns", type=int, default=4500)
    parser.add_argument("--minutes", type=float, default=360.)
    parser.add_argument("--stop-file", type=Path, help="Stop safely when this file appears")
    parser.add_argument("--resume", action="store_true", help="Continue a finished or interrupted campaign using its completed calibrations")
    parser.add_argument("--repeat-unidentified", action="store_true", help="With --resume, repeat pulsed scans whose fitted parameters are not resolved")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)s | %(message)s")
    profile = json.loads(args.coil_profile.read_text(encoding="utf-8-sig"))
    profile["max_current_a"] = min(profile["max_current_a"], MAX_COIL_SETPOINT_A)
    profile["max_resistance_ohm"] = MAX_COIL_RESISTANCE_OHM
    if args.log_fields is not None:
        if args.resume or args.currents is not None or args.pulse_currents is not None:
            parser.error("--log-fields dotyczy nowej kampanii i zastępuje listy prądów.")
        low,high,count=args.log_fields
        if not count.is_integer():
            parser.error("Liczba pól musi być całkowita.")
        factor=(profile.get("calibration") or {}).get("joint_spin1",{}).get("magnitude_mt_per_a") or profile["field_factor_geometry_mt_per_a"]
        try:
            args.pulse_currents=logarithmic_field_currents(low,high,int(count),factor,profile["max_current_a"])
        except ValueError as exc:
            parser.error(str(exc))
        args.currents=[0.,*args.pulse_currents]
    manifest_path = args.output_dir/"campaign.json"
    previous = json.loads(manifest_path.read_text(encoding="utf-8-sig")) if args.resume else None
    polarity = -1 if args.reversed_coil else 1
    if previous is not None and (polarity != previous.get("coil_polarity", 1)
            or args.focus_resonances != previous.get("focus_resonances", False)
            or (args.focus_resonances and args.cw_step_mhz != previous["background_step_mhz"])):
        parser.error("Wznowienie wymaga tej samej polaryzacji i siatki częstotliwości.")
    if args.repeat_unidentified and not args.resume:
        parser.error("--repeat-unidentified wymaga --resume.")
    if previous is not None:
        if previous["state"] == "RUNNING":
            parser.error("Kampania nadal ma stan RUNNING. Zakończ poprzedni proces przed wznowieniem.")
        if previous.get("limit_fault") or any("przekroczony dopuszczalny prąd" in (row.get("error") or "") for row in previous["scans"]):
            parser.error("Poprzednia kampania wykryła przekroczenie limitu prądu lub rezystancji. Sprawdź zasilacz i cewkę.")
        if previous["simulated"] == args.hardware or any(previous["coil_profile"][key] != profile[key] for key in ("address","identity","channel","geometry")):
            parser.error("Stanowisko lub profil cewki nie odpowiada poprzedniej kampanii.")
        if args.currents is None:
            args.currents = previous["currents_a"]
        if args.pulse_currents is None:
            args.pulse_currents = previous["pulse_currents_a"]
        if args.modes is None:
            args.modes = previous["modes"]
        if (list(args.currents) != previous["currents_a"] or list(args.pulse_currents) != previous["pulse_currents_a"]
                or list(args.modes) != previous["modes"]):
            parser.error("Wznowienie korzysta z listy prądów i trybów zapisanej w kampanii.")
    if args.currents is None:
        args.currents = [i for i in (0., .5, 1., 1.5, 2., 2.5) if i < profile["max_current_a"]]+[profile["max_current_a"]]
    if args.modes is None:
        args.modes = MODES
    coil = SquareCoil(**profile["geometry"])
    station = StationConfig(**json.loads(args.station_config.read_text(encoding="utf-8-sig"))["station"])
    station.validate(not args.hardware)
    pulse_currents = args.pulse_currents if args.pulse_currents is not None else args.currents
    if (not args.currents or len(set(args.currents)) != len(args.currents)
            or any(not math.isfinite(i) or not 0 <= i <= profile["max_current_a"] for i in args.currents)
            or any(i not in args.currents for i in pulse_currents) or not math.isfinite(args.minutes) or args.minutes <= 0
            or not math.isfinite(args.cw_step_mhz) or args.cw_step_mhz <= 0):
        parser.error(f"Sprawdź parametry kampanii. Zakres prądu to 0…{profile['max_current_a']:.3f} A.")
    if "CW" not in args.modes:
        parser.error("Kampania wymaga widma CW do wyznaczenia rezonansu przy każdym prądzie.")
    factor = ((profile.get("calibration") or {}).get("joint_spin1") or {}).get("magnitude_mt_per_a") or profile["field_factor_geometry_mt_per_a"]
    grids = {}
    for current in args.currents:
        cw = cw_configuration(current, coil, args.cw_step_mhz, args.cw_averages,
                              focus_profile=profile if args.focus_resonances else None)
        cw.validate()
        if current in pulse_currents and "PULSED_ODMR" in args.modes:
            pulse_configuration("PULSED_ODMR", 2870., 160, args, cw).validate()
        grids[current] = cw
    started = datetime.now(timezone.utc)
    deadline = (started+timedelta(minutes=args.minutes)).isoformat()
    if previous is None:
        args.output_dir.mkdir(parents=True, exist_ok=False)
        manifest = {"state":"RUNNING","started_utc":started.isoformat(),"deadline_utc":deadline,
                    "coil_polarity":polarity,"field_factor_mt_per_a":factor,
                    "focus_resonances":args.focus_resonances,"background_step_mhz":args.cw_step_mhz,
                    "simulated":not args.hardware,"coil_profile":profile,"power_dbm":-10.,"currents_a":args.currents,
                    "pulse_currents_a":pulse_currents,"modes":args.modes,"scans":[]}
    else:
        manifest = previous
        manifest.setdefault("sessions", []).append({"state":manifest["state"],"ended_utc":manifest.get("ended_utc"),
                                                   "deadline_utc":manifest.get("deadline_utc"),"coil_final":manifest.get("coil_final"),
                                                   "error":manifest.get("error"),"coil_profile":manifest["coil_profile"]})
        for key in ("ended_utc","coil_final","coil_cleanup_error","error"):
            manifest.pop(key,None)
        manifest.update(state="RUNNING",deadline_utc=deadline,resumed_utc=started.isoformat(),coil_profile=profile)
    write_manifest(manifest_path, manifest)
    log_handler = logging.FileHandler(args.output_dir/"campaign.log",encoding="utf-8")
    log_handler.setFormatter(logging.Formatter("%(asctime)s | %(levelname)s | %(message)s"))
    logging.getLogger().addHandler(log_handler)
    stop = Event()
    timer = Timer(args.minutes*60, stop.set)
    def watch_stop_file():
        while not stop.wait(.25):
            if args.stop_file.exists():
                stop.set()

    previous_handler = signal.signal(signal.SIGINT, lambda *_: stop.set())
    guard = None
    try:
        timer.start()
        if args.stop_file is not None:
            Thread(target=watch_stop_file, daemon=True).start()
        resistance = profile.get("guard_resistance_ohm", profile["resistance_ohm"])
        settings = CoilSettings(address=profile["address"], channels=(profile["channel"], *[c for c in range(1,5) if c!=profile["channel"]][:2]),
                                connected_channels=(profile["channel"],),max_current_a=profile["max_current_a"],
                                max_voltage_v=profile.get("voltage_limit_v",5.),resistance_ohm=resistance)
        guard = CoilGuard(settings, station.backend, profile["channel"], resistance,
                          profile["max_current_a"], simulated=not args.hardware)
        if args.hardware and guard.identity != profile["identity"]:
            raise RuntimeError("Identyfikacja zasilacza różni się od profilu cewki.")
        manifest["supply_identity"] = guard.identity
        for current in args.currents:
            if stop.is_set(): break
            name = f"I_{current:.3f}A"
            entry = previous_scan(manifest,current,"CW",calibrated=True)
            if entry is not None:
                cal = entry["calibration"]
                cw = CWConfig(**entry["config"])
                logger.info("CW | %.3f A | korzystam z zapisanego widma i kalibracji",current)
            else:
                cw = grids[current]
                entry, document = acquire_retry(args.output_dir, manifest, guard, station, cw, current, "CW", name+"/cw", stop)
                if entry["state"] != "COMPLETED":
                    if stop.is_set(): break
                    continue
                try:
                    baseline=previous_scan(manifest,0.,"CW",calibrated=True)
                    reference=baseline["calibration"]["frequency_mhz"] if baseline else 2870.
                    strain=((baseline["calibration"].get("doublet_model") or {}).get("strain_mhz") if baseline else None)
                    cal = calibration_result(document,reference,factor*current if current>0 else None,strain)
                    entry["calibration"] = cal
                    logger.info("CW | %.3f A | %s %.6f MHz | %d linii", current, cal["branch"], cal["frequency_mhz"], len(cal["lines"]))
                    doublets = cal.get("doublet_model") or {}
                    if "bic" in doublets:
                        logger.info("CW | %.3f A | dublety %d | D %.3f MHz | E %.3f MHz | ΔBIC względem Lorentza %.0f", current,
                                    len(doublets["doublets"]), doublets["D_mhz"], doublets["strain_mhz"], doublets["bic_gain_over_lorentz"])
                except (ValueError, RuntimeError) as exc:
                    entry["fit_error"] = str(exc)
                    write_manifest(manifest_path, manifest)
                    continue
                write_manifest(manifest_path, manifest)
            if current not in pulse_currents or len(args.modes) == 1:
                continue
            frequency, pi = cal["frequency_mhz"], 160
            if "RABI" in args.modes:
                prior_rabi = previous_scan(manifest,current,"RABI",calibrated=True)
                calibrated = prior_rabi is not None
                if calibrated:
                    frequency=prior_rabi["config"]["frequency_hz"]/1e6
                    pi=prior_rabi["calibrated_pi_ns"]
                    logger.info("Rabi | %.3f A | korzystam z zapisanego π = %d ns przy %.6f MHz",current,pi,frequency)
                strongest = max(cal["lines"], key=lambda line: abs(line["amplitude"]))["frequency_mhz"]
                for retry in (0,1):
                    if calibrated or stop.is_set(): break
                    config = pulse_configuration("RABI", frequency, pi, args, cw)
                    if retry:
                        frequency = strongest
                        config = replace(config, frequency_hz=frequency*1e6, stop=1800,
                                         average_count=min(512, config.average_count*2))
                    rabi_entry, rabi_doc = acquire_retry(args.output_dir, manifest, guard, station, config, current,
                                                        "RABI", name+f"/rabi-calibration-{retry+1}", stop)
                    if rabi_entry["state"] != "COMPLETED":
                        if stop.is_set(): break
                        continue
                    try:
                        fit = analyze_series(measurement_series(rabi_doc["config"],rabi_doc["points"]),detailed_rabi=True)
                        rabi_entry["fit"] = fit.summary()
                        peak = fit.parameters["first_max_ns"]
                        if not fit.identifiable or peak is None or not 30 <= peak <= 700:
                            raise ValueError("Rabi: nie rozpoznano maksimum do kalibracji π.")
                        pi = max(5,round(peak/5)*5)
                        rabi_entry["calibrated_pi_ns"] = pi
                        calibrated = True
                    except (ValueError,RuntimeError) as exc:
                        rabi_entry["fit_error"] = str(exc)
                    write_manifest(manifest_path, manifest)
                    if calibrated or stop.is_set(): break
                if not calibrated:
                    continue
            for mode in ("PULSED_ODMR","T1","T2"):
                if mode not in args.modes or stop.is_set(): continue
                if previous_scan(manifest,current,mode,reliable=args.repeat_unidentified) is not None:
                    logger.info("%s | %.3f A | korzystam z zapisanego skanu",mode,current)
                    continue
                config = pulse_configuration(mode,frequency,pi,args,cw)
                row, data = acquire_retry(args.output_dir,manifest,guard,station,config,current,mode,name+"/"+mode.lower(),stop)
                if row["state"] == "COMPLETED":
                    try:
                        row["fit"] = analyze_series(measurement_series(data["config"],data["points"])).summary()
                    except (ValueError,RuntimeError) as exc:
                        row["fit_error"] = str(exc)
                write_manifest(manifest_path,manifest)
        expected = len(args.currents)+len(pulse_currents)*(len(args.modes)-1)
        completed = len({(row["current_a"],row["mode"]) for row in manifest["scans"] if row["state"]=="COMPLETED"})
        manifest["state"] = "STOPPED" if stop.is_set() else "COMPLETED" if completed==expected else "PARTIAL"
    except Exception as exc:
        manifest["state"],manifest["error"] = "ERROR",str(exc)
        logger.exception("Błąd kampanii magnetycznej")
    finally:
        timer.cancel()
        stop.set()
        if guard is not None:
            try:
                manifest["coil_final"] = guard.close()
            except Exception as exc:
                manifest["state"] = "ERROR"
                manifest["coil_cleanup_error"] = str(exc)
            if guard.limit_fault:
                manifest["limit_fault"] = True
        manifest["ended_utc"] = utc_now()
        write_manifest(args.output_dir/"campaign.json",manifest)
        signal.signal(signal.SIGINT,previous_handler)
        logging.getLogger().removeHandler(log_handler)
        log_handler.close()
    return 0 if manifest["state"]=="COMPLETED" else 130 if manifest["state"]=="STOPPED" else 1


if __name__ == "__main__":
    raise SystemExit(main())
