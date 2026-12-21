"""Off-resonance controls and a microwave-power Rabi series for the thesis."""

import argparse
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import subprocess
import sys
import time

from nv_lab.campaign import execute_scan, scan_options, write_manifest


def replace_options(options, **values):
    options = list(options)
    for key, value in values.items():
        flag = "--"+key.replace("_", "-")
        if flag in options:
            options[options.index(flag)+1] = str(value)
        else:
            options.extend((flag, str(value)))
    return options


def validation_plan(frequency_mhz, pi_ns):
    window = (700, 4500)
    control = [
        ("control-off-resonance/t2", "T2", replace_options(scan_options("T2", 2820, pi_ns, window), points=51, scope_averages=512)),
        ("control-off-resonance/t1", "T1", replace_options(scan_options("T1", 2820, pi_ns, window), points=31, scope_averages=256)),
    ]
    for power, stop, dark, points in ((-15, 1600, 5000, 81), (-20, 2600, 5000, 101), (-25, 5500, 8000, 111)):
        options = replace_options(scan_options("RABI", frequency_mhz, pi_ns, window), power_dbm=power,
                                  stop_ns=stop, dark_ns=dark, points=points, scope_averages=512)
        control.append((f"rabi-power/{power}dBm", "RABI", options))
    return control


def wait_for_campaign(path):
    while True:
        manifest = json.loads(path.read_text(encoding="utf-8-sig"))
        if manifest["state"] == "COMPLETED":
            if any(scan.get("cleanup_errors") for scan in manifest["scans"]):
                raise RuntimeError("Poprzednia kampania nie potwierdziła wyłączenia wyjść.")
            return
        if manifest["state"] != "RUNNING":
            raise RuntimeError(f"Poprzednia kampania zakończyła się stanem {manifest['state']}.")
        deadline = datetime.fromisoformat(manifest["deadline_utc"])
        if datetime.now(timezone.utc) > deadline+timedelta(minutes=5):
            raise TimeoutError("Nie potwierdzono zakończenia poprzedniej kampanii.")
        time.sleep(10)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--hardware", action="store_true")
    parser.add_argument("--station-config", type=Path, default=Path("dist/local_config.json"))
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--after-manifest", type=Path, help="Wait for confirmed completion of the preceding campaign")
    parser.add_argument("--frequency-mhz", type=float, default=2870.1)
    parser.add_argument("--pi-ns", type=int, default=160)
    parser.add_argument("--minutes", type=float, default=70)
    parser.add_argument("--validate-only", action="store_true")
    args = parser.parse_args(argv)
    plan = validation_plan(args.frequency_mhz, args.pi_ns)
    if args.validate_only:
        for name, mode, options in plan:
            command = [sys.executable, "-m", "nv_lab.measurement", "--mode", mode,
                       "--station-config", str(args.station_config), "--wiring-verified", "--validate-only", *options]
            if args.hardware:
                command.append("--hardware")
            subprocess.run(command, check=True, stdout=subprocess.DEVNULL)
            print(f"{name}: configuration valid")
        return 0
    if args.after_manifest:
        print(f"Waiting for {args.after_manifest}", flush=True)
        wait_for_campaign(args.after_manifest)
    args.output_dir.mkdir(parents=True, exist_ok=False)
    start = datetime.now(timezone.utc)
    deadline = start+timedelta(minutes=args.minutes)
    manifest = {"started_utc": start.isoformat(), "deadline_utc": deadline.isoformat(), "simulated": not args.hardware,
                "purpose": "off-resonance controls and Rabi vs generator power", "rounds": 1,
                "state": "RUNNING", "scans": []}
    write_manifest(args.output_dir/"campaign.json", manifest)
    try:
        for name, mode, options in plan:
            execute_scan(args, manifest, mode, options, name, deadline)
        complete = {scan["name"] for scan in manifest["scans"] if scan["state"] == "COMPLETED"}
        manifest["state"] = "COMPLETED" if len(complete) == len(plan) else "PARTIAL"
        return 0 if manifest["state"] == "COMPLETED" else 1
    except Exception as exc:
        manifest["state"], manifest["error"] = "ERROR", str(exc)
        raise
    finally:
        manifest["ended_utc"] = datetime.now(timezone.utc).isoformat()
        write_manifest(args.output_dir/"campaign.json", manifest)


if __name__ == "__main__":
    raise SystemExit(main())
