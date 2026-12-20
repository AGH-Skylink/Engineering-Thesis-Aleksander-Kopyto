"""Run and save a measurement without the GUI (simulation by default)."""
import argparse
from dataclasses import asdict, replace
from datetime import datetime, timezone
import logging
import json
from pathlib import Path
from threading import Event, Timer
import signal

from nv_lab.core.odmr import CWConfig, SCOPE_AVERAGES, StationConfig
from nv_lab.core.pulsed import FIXED_DARK_MODES, PulsedConfig
from nv_lab.experiments.cw_odmr import run_cw
from nv_lab.experiments.pulsed import run_pulsed
from nv_lab.experiments.storage import RunJournal, save_csv, save_run
from nv_lab.hardware.simulators import SimStation


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--hardware", action="store_true", help="Use real instruments; default is simulation")
    parser.add_argument("--profile-run", type=Path, help="Reuse measurement and station settings from a run JSON")
    parser.add_argument("--station-config", type=Path, help="Load station wiring and addresses from local_config.json")
    parser.add_argument("--mode", choices=("CW", "PULSED_ODMR", "RABI", "T1", "T2"))
    parser.add_argument("--start-ns", type=int)
    parser.add_argument("--stop-ns", type=int)
    parser.add_argument("--frequency-mhz", type=float)
    parser.add_argument("--pi-ns", type=int)
    parser.add_argument("--pi2-ns", type=int)
    parser.add_argument("--capture-ns", type=int)
    parser.add_argument("--laser-on-ns", type=int, help="Laser ON duration for Pulsed ODMR or Rabi")
    parser.add_argument("--dark-ns", type=int, help="Total laser OFF duration for Pulsed ODMR or Rabi")
    parser.add_argument("--mw-delay-ns", type=int, help="Delay from laser OFF to the first microwave pulse")
    parser.add_argument("--mw-near-readout", action="store_true", help="Place the fixed π pulse before the dark baseline (Pulsed ODMR)")
    parser.add_argument("--signal-start-ns", type=int, help="Start of the signal window relative to laser readout ON")
    parser.add_argument("--signal-stop-ns", type=int, help="End of the signal window relative to laser readout ON")
    parser.add_argument("--timings-verified", action="store_true")
    parser.add_argument("--validate-only", action="store_true", help="Check settings without connecting")
    parser.add_argument("--deadline", help="Stop acquisition at an ISO timestamp with UTC offset")
    parser.add_argument("--start-mhz", type=float)
    parser.add_argument("--stop-mhz", type=float)
    parser.add_argument("--points", type=int)
    parser.add_argument("--averages", type=int)
    parser.add_argument("--power-dbm", type=float)
    parser.add_argument("--settling-ms", type=float)
    parser.add_argument("--samples", type=int)
    parser.add_argument("--scope-averages", type=int, choices=SCOPE_AVERAGES)
    parser.add_argument("--scope-scale-v-div", type=float)
    parser.add_argument("--scope-offset-v", type=float)
    parser.add_argument("--no-reference", action="store_true")
    parser.add_argument("--fail-after", type=int, help="Simulated scope error at this capture number")
    parser.add_argument("--output-dir", type=Path, default=Path("runs"))
    parser.add_argument("--sg")
    parser.add_argument("--scope")
    parser.add_argument("--pulse")
    parser.add_argument("--visa", help="Use @ivi for system VISA")
    parser.add_argument("--channel", type=int)
    parser.add_argument("--wiring-verified", action="store_true")
    parser.add_argument("--direct-rf", action="store_true", help="Disable external I/Q (legacy station uses I/Q)")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)s | %(message)s")
    try:
        station_config = StationConfig(scope_address="")
        mode = args.mode or "CW"
        profile_config = {}
        if args.profile_run:
            profile = json.loads(args.profile_run.read_text(encoding="utf-8-sig"))
            profile_config = profile["config"]
            profile_mode = profile_config.get("mode", "CW")
            mode = args.mode or profile_mode
            if mode != profile_mode:
                raise ValueError("Selected mode does not match the saved profile.")
            if args.hardware and profile.get("simulated") is not False:
                raise ValueError("Hardware replay requires a hardware profile.")
            if args.hardware and mode == "CW" and profile.get("state") != "COMPLETED":
                raise ValueError("CW hardware replay requires a completed profile.")
            station_config = StationConfig(**profile["station"])
        if args.station_config:
            local = json.loads(args.station_config.read_text(encoding="utf-8-sig"))
            station_config = StationConfig(**local["station"])
        overrides = {"start_hz": args.start_mhz * 1e6 if args.start_mhz is not None else None,
                     "stop_hz": args.stop_mhz * 1e6 if args.stop_mhz is not None else None,
                     "points": args.points, "averages": args.averages, "power_dbm": args.power_dbm,
                     "settling_s": args.settling_ms / 1000 if args.settling_ms is not None else None,
                     "waveform_points": args.samples, "scope_average_count": args.scope_averages,
                     "scope_scale_v_div": args.scope_scale_v_div, "scope_offset_v": args.scope_offset_v}
        if mode == "CW":
            if any(value is not None for value in (args.start_ns, args.stop_ns, args.frequency_mhz,
                    args.pi_ns, args.pi2_ns, args.capture_ns, args.laser_on_ns, args.dark_ns,
                    args.mw_delay_ns, args.signal_start_ns, args.signal_stop_ns)) or args.timings_verified or args.mw_near_readout:
                raise ValueError("Pulse timing options require a pulsed mode.")
            config = replace(CWConfig(**profile_config),
                             **{key: value for key, value in overrides.items() if value is not None})
            if args.no_reference:
                config = replace(config, reference=False)
        else:
            if args.no_reference or args.averages is not None:
                raise ValueError("Use the CW mode for software averages and unpaired acquisition.")
            if args.mw_near_readout and args.mw_delay_ns is not None:
                raise ValueError("Choose either explicit MW delay or --mw-near-readout.")
            if mode == "PULSED_ODMR" and (args.start_ns is not None or args.stop_ns is not None):
                raise ValueError("Pulsed ODMR scans frequency. Use --start-mhz/--stop-mhz.")
            if mode != "PULSED_ODMR" and (args.start_mhz is not None or args.stop_mhz is not None):
                raise ValueError("This mode scans time. Use --start-ns/--stop-ns, with --frequency-mhz for RF.")
            if mode not in FIXED_DARK_MODES and any(value is not None for value in
                    (args.laser_on_ns, args.dark_ns)):
                raise ValueError("Fixed dark timing options require Pulsed ODMR or Rabi.")
            start, end = {"PULSED_ODMR": (2.82e9, 2.92e9), "RABI": (8, 3000),
                          "T1": (100_000, 1_000_000), "T2": (5_000, 200_000)}[mode]
            pulse_options = {"start": overrides["start_hz"] if mode == "PULSED_ODMR" else args.start_ns,
                             "stop": overrides["stop_hz"] if mode == "PULSED_ODMR" else args.stop_ns,
                             "frequency_hz": args.frequency_mhz * 1e6 if args.frequency_mhz is not None else None,
                             "pi_ns": args.pi_ns, "pi2_ns": args.pi2_ns, "capture_ns": args.capture_ns,
                             "initialization_ns": args.laser_on_ns, "dark_ns": args.dark_ns,
                             "mw_delay_ns": args.mw_delay_ns, "signal_start_ns": args.signal_start_ns,
                             "signal_stop_ns": args.signal_stop_ns,
                             "scope_scale_v_div": args.scope_scale_v_div, "scope_offset_v": args.scope_offset_v,
                             "points": args.points, "power_dbm": args.power_dbm, "average_count": args.scope_averages,
                             "settling_s": overrides["settling_s"], "waveform_points": args.samples}
            values = dict(profile_config or {"mode": mode, "start": start, "stop": end})
            values.update({key: value for key, value in pulse_options.items() if value is not None})
            values["timings_verified"] = args.timings_verified
            config = PulsedConfig(**values)
            if args.mw_near_readout:
                config = config.with_mw_near_readout()
            if args.hardware and not config.timings_verified:
                raise ValueError("Confirm pulsed timing on the station with --timings-verified.")
            if mode == "T2" and (args.direct_rf or not station_config.sg_iq):
                raise ValueError("T2 phase cycling requires external I/Q.")
        station_overrides = {"backend": args.visa, "sg_address": args.sg, "scope_address": args.scope,
                             "pulse_address": args.pulse, "scope_channel": args.channel,
                             "simulation_fail_after": args.fail_after}
        station_config = replace(station_config, wiring_verified=args.wiring_verified,
            **{key: value for key, value in station_overrides.items() if value is not None})
        if args.direct_rf:
            station_config = replace(station_config, sg_iq=False)
        config.validate()
        station_config.validate(not args.hardware)
        deadline = datetime.fromisoformat(args.deadline) if args.deadline else None
        if deadline is not None and (deadline.utcoffset() is None or deadline <= datetime.now(timezone.utc)):
            raise ValueError("Deadline must be in the future and include a UTC offset.")
    except (OSError, KeyError, TypeError, ValueError) as exc:
        parser.error(str(exc))
    if args.validate_only:
        print(json.dumps({"hardware": args.hardware, "config": asdict(config), "station": asdict(station_config)}))
        return 0
    if args.hardware:
        from nv_lab.hardware.station import RealStation
        station = RealStation(station_config)
    else:
        station = SimStation(station_config)
    stop = Event()
    timer = Timer(max(0, (deadline - datetime.now(timezone.utc)).total_seconds()), stop.set) if deadline else None
    previous = signal.signal(signal.SIGINT, lambda *_: stop.set())
    journal = None
    base = None
    try:
        if timer is not None:
            timer.start()
        def started(run):
            nonlocal journal, base
            stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
            base = args.output_dir / f"{'HW' if args.hardware else 'SIM'}_{mode}_{stamp}_{run.run_id[:8]}"
            journal = RunJournal(base.with_suffix(".jsonl"))
            journal.write("start", run.document())
        runner = run_cw if mode == "CW" else run_pulsed
        result = runner(station, config, stop, lambda p: journal.write("point", asdict(p)), on_start=started,
                        on_devices=lambda ids: journal.write("devices", ids))
        if journal:
            journal.write("end", {"state": result.state, "error": result.error,
                                   "cleanup_errors": result.cleanup_errors, "identities": result.identities})
        if base:
            save_run(result, base.with_suffix(".json"))
            save_csv(result, base.with_suffix(".csv"))
            print(f"Saved: {base}.json")
        print(f"{'SIMULATED' if result.simulated else 'HARDWARE'} | {result.state} | {len(result.points)} points")
        return 0 if result.state == "COMPLETED" else 130 if result.state == "STOPPED" else 1
    finally:
        if timer is not None:
            timer.cancel()
        if journal:
            journal.close()
        signal.signal(signal.SIGINT, previous)


if __name__ == "__main__":
    raise SystemExit(main())
