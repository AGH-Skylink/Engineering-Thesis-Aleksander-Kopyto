"""Repeated NV measurements with an initial optical/microwave calibration."""

import argparse
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import subprocess
import sys

from nv_lab.core.fitting import fit_curve, measurement_series


def write_manifest(path, document):
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(document, indent=2, ensure_ascii=False), encoding="utf-8")
    temporary.replace(path)


def scan_options(mode, frequency_mhz, pi_ns, readout_window=None, high_averages=False,
                 high_resolution=False):
    common = ["--scope-scale-v-div", "0.05", "--scope-offset-v", "0", "--power-dbm", "-10"]
    if mode == "CW":
        low, high, points, averages = (2840, 2900, 121, 256) if high_averages else (2820, 2920, 201, 64)
        return common + ["--start-mhz", str(low), "--stop-mhz", str(high), "--points", str(points),
                         "--averages", "1", "--scope-averages", str(averages)]
    start, stop = readout_window or (700, 2000 if mode == "PULSED_ODMR" else 1050)
    common += ["--timings-verified", "--frequency-mhz", str(frequency_mhz), "--pi-ns", str(pi_ns),
               "--pi2-ns", str(round(pi_ns/2)), "--signal-start-ns", str(start), "--signal-stop-ns", str(stop)]
    if mode == "RABI":
        points = 640 if high_resolution else 80
        averages = 2048 if high_resolution else (1024 if high_averages else 128)
        return common + ["--start-ns", "15", "--stop-ns", "900", "--points", str(points),
                         "--scope-averages", str(averages)]
    if mode == "PULSED_ODMR":
        points = 968 if high_resolution else 121
        averages = 2048 if high_resolution else (512 if high_averages else 128)
        return common + ["--start-mhz", "2840", "--stop-mhz", "2900", "--points", str(points),
                         "--dark-ns", "3000", "--mw-near-readout", "--scope-averages", str(averages)]
    if mode == "T1":
        return common + ["--start-ns", "20000", "--stop-ns", "25000000", "--points", "61",
                         "--scope-averages", "512" if high_averages else "128"]
    return common + ["--start-ns", "2200", "--stop-ns", "250000", "--points", "101",
                     "--scope-averages", "1024" if high_averages else "256"]


def calibration_fit(document):
    try:
        return fit_curve(measurement_series(document["config"], document["points"]))
    except ValueError:
        return None


def execute_scan(args, manifest, mode, options, name, deadline):
    for attempt in range(1, 3):
        if datetime.now(timezone.utc) >= deadline:
            return None
        directory = args.output_dir / name / f"attempt-{attempt}"
        directory.mkdir(parents=True, exist_ok=False)
        command = [sys.executable, "-m", "nv_lab.measurement", "--mode", mode,
                   "--output-dir", str(directory), "--deadline", deadline.isoformat(),
                   "--station-config", str(args.station_config), "--wiring-verified", *options]
        if args.hardware:
            command.append("--hardware")
        entry = {"name": name, "mode": mode, "attempt": attempt, "options": options,
                 "directory": str(directory.relative_to(args.output_dir)), "state": "RUNNING"}
        manifest["scans"].append(entry)
        write_manifest(args.output_dir / "campaign.json", manifest)
        print(f"{name} attempt {attempt}: START", flush=True)
        with (directory / "measurement.log").open("w", encoding="utf-8") as log:
            completed = subprocess.run(command, stdout=log, stderr=subprocess.STDOUT, check=False)
        files = list(directory.glob("*.json"))
        document = json.loads(files[0].read_text(encoding="utf-8-sig")) if len(files) == 1 else None
        entry.update(return_code=completed.returncode, state=document["state"] if document else "ERROR",
                     points=len(document["points"]) if document else 0)
        if document:
            entry["data"] = str(files[0].relative_to(args.output_dir))
            entry["error"] = document.get("error")
            entry["cleanup_errors"] = document.get("cleanup_errors", [])
        if document and entry["state"] == "COMPLETED":
            fit = calibration_fit(document)
            if fit is not None:
                entry["fit"] = {**fit.parameters, "r_squared": fit.r_squared}
        write_manifest(args.output_dir / "campaign.json", manifest)
        print(f"{name}: {entry['state']} {entry['points']} points", flush=True)
        if document and document.get("cleanup_errors"):
            raise RuntimeError(f"Nie potwierdzono wyłączenia wyjść po {name}.")
        if entry["state"] == "COMPLETED":
            return document
        if entry["state"] == "STOPPED" or not document:
            return None
    return None


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--hardware", action="store_true")
    parser.add_argument("--station-config", type=Path, default=Path("dist/local_config.json"))
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--rounds", type=int, default=3)
    parser.add_argument("--minutes", type=float, default=140)
    parser.add_argument("--frequency-mhz", type=float, default=2870)
    parser.add_argument("--pi-ns", type=int, default=150)
    modes = ("CW", "RABI", "PULSED_ODMR", "T1", "T2")
    parser.add_argument("--modes", nargs="+", choices=modes, default=modes)
    parser.add_argument("--readout-window-ns", type=int, nargs=2, metavar=("START", "STOP"))
    parser.add_argument("--fixed-calibration", action="store_true", help="Keep the supplied frequency and π across the campaign")
    parser.add_argument("--high-averages", action="store_true", help="Use 256–1024 scope averages and a focused CW range")
    parser.add_argument("--high-resolution", action="store_true",
                        help="Use 640 Rabi and 968 pulsed ODMR points with 2048 scope averages")
    parser.add_argument("--narrow-survey", action="store_true", help="Additionally scan the ODMR line at -25 dBm")
    args = parser.parse_args(argv)
    if args.rounds < 1 or args.minutes <= 0:
        parser.error("Rounds and duration must be positive.")
    if len(set(args.modes)) != len(args.modes):
        parser.error("Each mode must appear at most once.")
    args.output_dir.mkdir(parents=True, exist_ok=False)
    started = datetime.now(timezone.utc)
    deadline = started + timedelta(minutes=args.minutes)
    manifest = {"started_utc": started.isoformat(), "deadline_utc": deadline.isoformat(),
                "simulated": not args.hardware, "rounds": args.rounds, "modes": args.modes,
                "readout_window_ns": args.readout_window_ns, "high_averages": args.high_averages,
                "high_resolution": args.high_resolution, "state": "RUNNING", "scans": []}
    frequency, pi = args.frequency_mhz, args.pi_ns
    manifest["calibration"] = {"frequency_mhz": frequency, "pi_ns": pi}
    write_manifest(args.output_dir / "campaign.json", manifest)
    try:
        for round_number in range(1, args.rounds + 1):
            for mode in args.modes:
                if datetime.now(timezone.utc) >= deadline:
                    return 130
                name = f"round-{round_number:02d}/{mode.lower()}"
                result = execute_scan(args, manifest, mode, scan_options(mode, frequency, pi, args.readout_window_ns,
                                                                      args.high_averages, args.high_resolution), name, deadline)
                if not args.fixed_calibration and round_number == 1 and result is not None and mode in ("CW", "RABI"):
                    fit = calibration_fit(result)
                    if mode == "CW" and fit is not None and fit.r_squared >= .8 and fit.parameters["height"] > 0:
                        frequency = round(fit.parameters["center_hz"] / 1e5) / 10
                    if mode == "RABI" and fit is not None and fit.r_squared >= .65:
                        peak_ns = fit.parameters.get("first_peak_s", 0) * 1e9
                        if 75 <= peak_ns <= 300:
                            pi = round(peak_ns / 5) * 5
                    manifest["calibration"] = {"frequency_mhz": frequency, "pi_ns": pi}
                    write_manifest(args.output_dir / "campaign.json", manifest)
        if args.narrow_survey and datetime.now(timezone.utc) < deadline:
            center = round(frequency)
            for repeat in range(1, 3):
                power = -35 if args.high_averages and repeat == 2 else -25
                half_span = 10 if args.high_averages else 15
                points = 81 if args.high_averages else 121
                options = ["--scope-scale-v-div", "0.05", "--scope-offset-v", "0", "--power-dbm", str(power),
                           "--start-mhz", str(center-half_span), "--stop-mhz", str(center+half_span), "--points", str(points),
                           "--averages", "1", "--scope-averages", "256" if args.high_averages else "128"]
                execute_scan(args, manifest, "CW", options, f"narrow-survey-{repeat}", deadline)
        finished = {entry["name"] for entry in manifest["scans"] if entry["state"] == "COMPLETED"}
        expected = len(args.modes) * args.rounds + (2 if args.narrow_survey else 0)
        manifest["state"] = "COMPLETED" if len(finished) == expected else "PARTIAL"
        return 0 if manifest["state"] == "COMPLETED" else 1
    except KeyboardInterrupt:
        return 130
    except Exception as exc:
        manifest["state"] = "ERROR"
        manifest["error"] = str(exc)
        raise
    finally:
        if manifest["state"] == "RUNNING":
            manifest["state"] = "STOPPED"
        manifest["ended_utc"] = datetime.now(timezone.utc).isoformat()
        write_manifest(args.output_dir / "campaign.json", manifest)


if __name__ == "__main__":
    raise SystemExit(main())
