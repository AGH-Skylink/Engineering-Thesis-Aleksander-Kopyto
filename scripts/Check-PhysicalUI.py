"""Verify the real Qt acquisition path, monitor channels, and 4096 scope averages."""

import argparse
from dataclasses import asdict
from datetime import datetime, timedelta, timezone
import json
import logging
import os
from pathlib import Path
import time

from PySide6.QtWidgets import QApplication
from PySide6.QtGui import QFont, QFontDatabase

from nv_lab.campaign import write_manifest
from nv_lab.campaign_analysis import audit_csv, audit_run
from nv_lab.core.fitting import measurement_series
from nv_lab.ui.main_window import MainWindow


def wait_until(app, predicate, seconds):
    deadline = time.monotonic() + seconds
    while not predicate() and time.monotonic() < deadline:
        app.processEvents()
        time.sleep(.025)
    app.processEvents()
    return predicate()


def curves(window):
    return {2: window.photodiode_curve, **window.monitor_curves}


def curve_counts(window):
    return {str(channel): len(curve.getData()[0]) if curve.getData()[0] is not None else 0
            for channel, curve in curves(window).items()}


def save_capture(window, path):
    if not window.grab().save(str(path)):
        raise RuntimeError(f"Could not capture {path}")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--hardware", action="store_true", required=True)
    parser.add_argument("--station-dir", type=Path, default=Path("dist"))
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args(argv)
    output = args.output_dir.resolve()
    station_dir = args.station_dir.resolve()
    output.mkdir(parents=True, exist_ok=False)
    raw = output/"gui-pulsed-4096"
    raw.mkdir()
    profile = station_dir/"kalibracja_impulsowa.json"
    if not (station_dir/"local_config.json").is_file() or not profile.is_file():
        parser.error("The station and pulse calibration files are required.")
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    os.chdir(station_dir)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)s | %(message)s")
    started = datetime.now(timezone.utc)
    entry = {"mode": "PULSED_ODMR", "name": "gui-pulsed-4096", "attempt": 1, "state": "RUNNING",
             "directory": raw.name}
    manifest = {"purpose": "physical GUI validation, three monitor channels, 4096 hardware averages",
                "started_utc": started.isoformat(), "deadline_utc": (started+timedelta(minutes=20)).isoformat(),
                "simulated": False, "rounds": 1, "state": "RUNNING", "scans": [entry]}
    manifest_path = output/"campaign.json"
    write_manifest(manifest_path, manifest)
    result = {}
    app = QApplication([])
    app.setStyle("Fusion")
    if not QFontDatabase.families() and os.name == "nt":
        for font_name in ("segoeui.ttf", "segoeuib.ttf", "consola.ttf"):
            QFontDatabase.addApplicationFont(str(Path(os.environ["WINDIR"])/"Fonts"/font_name))
        app.setFont(QFont("Segoe UI", 9))
    window = MainWindow()
    controller = window.acquisition
    try:
        window.resize(1920, 1024)
        window.show()
        window.environment.setCurrentIndex(1)
        window.set_mode(1)
        window.workspace_tabs.setCurrentIndex(0)
        controller.output_dir = raw
        low, high = window.odmr_ranges[1]
        low.setValue(2855)
        high.setValue(2885)
        window.power.setValue(-10)
        window.pulsed_points.setValue(13)
        window.pulsed_averages.setValue(4096)
        window.monitor_enabled.setChecked(True)
        window.cw_scope_manual.setChecked(True)
        window.cw_scope_scale.setValue(.05)
        window.cw_scope_offset.setValue(0)
        cfg = controller.config()
        if controller.simulated or not controller.station_config.wiring_verified or cfg.pi_ns != 160:
            raise RuntimeError("The calibrated physical station was not loaded.")
        if (cfg.signal_start_ns, cfg.signal_stop_ns, cfg.average_count) != (700, 4500, 4096):
            raise RuntimeError("Pulse integration or hardware averaging differs from the intended profile.")
        if controller.monitor_channels() != (3, 4):
            raise RuntimeError("CH3 and CH4 monitors are unavailable.")
        entry["configuration"] = asdict(cfg)
        write_manifest(manifest_path, manifest)
        app.processEvents()
        window.start_button.click()
        if controller.worker is None:
            raise RuntimeError(window.feedback.text())
        deadline = time.monotonic()+15*60
        captured = False
        while controller.worker is not None and time.monotonic() < deadline:
            app.processEvents()
            if not captured and len(controller.points) >= 7 and all(curve_counts(window).values()):
                save_capture(window, output/"01-pomiar-na-zywo.png")
                captured = True
            time.sleep(.04)
        if controller.worker is not None:
            controller.stop()
            raise TimeoutError("The GUI measurement exceeded its 15-minute acquisition window.")
        run = controller.last_run
        if run is None:
            raise RuntimeError(window.feedback.text())
        entry.update(state=run.state, points=len(run.points), error=run.error, cleanup_errors=run.cleanup_errors)
        files = list(raw.glob("HW_*.json"))
        if len(files) != 1:
            raise RuntimeError("The GUI did not save exactly one raw JSON.")
        entry["data"] = str(files[0].relative_to(output))
        document = json.loads(files[0].read_text(encoding="utf-8-sig"))
        audit = audit_run(document)
        audit["csv_consistent"] = audit_csv(files[0].with_suffix(".csv"), document,
                                            measurement_series(document["config"], document["points"]))
        result["audit"] = audit
        result["monitor_samples"] = curve_counts(window)
        result["monitor_panels_visible"] = {str(ch): window.monitor_panels[ch].isVisible() for ch in (3, 4)}
        result["acquisition_state"] = run.state
        save_capture(window, output/"02-pomiar-zakonczony.png")
        monitor_data = {}
        for channel, curve in curves(window).items():
            x, y = curve.getData()
            if x is not None:
                monitor_data[str(channel)] = {"time_s": x.tolist(), "samples_v": y.tolist()}
        (output/"monitor-last.json").write_text(json.dumps(monitor_data), encoding="utf-8")
        window.workspace_tabs.setCurrentIndex(3)
        if not wait_until(app, lambda: window.interpretation.worker is None, 45):
            raise RuntimeError("The result interpretation did not finish.")
        save_capture(window, output/"03-interpretacja-pulsed.png")
        fit = window.interpretation.fit
        result["interpretation"] = fit.summary() if fit else None
        result["ok"] = (run.state == "COMPLETED" and audit["valid"] and audit["csv_consistent"]
                        and all(result["monitor_samples"].values()) and all(result["monitor_panels_visible"].values())
                        and captured and fit is not None and fit.identifiable)
        manifest["state"] = "COMPLETED" if run.state == "COMPLETED" else "ERROR"
    except Exception as exc:
        result["error"] = str(exc)
        result["ok"] = False
        if entry["state"] == "RUNNING":
            entry["state"] = "ERROR"
            entry["error"] = str(exc)
        manifest["state"] = "ERROR"
        logging.exception("Physical UI check failed")
    finally:
        if controller.worker is not None:
            controller.stop()
            while not wait_until(app, lambda: controller.worker is None, 15):
                logging.warning("Waiting for the acquisition's OFF procedure.")
        while not wait_until(app, lambda: window.interpretation.worker is None and not window.magnetics.busy
                             and window.magnetics.spectrum.worker is None, 15):
            logging.warning("Waiting for GUI workers to finish.")
        window.close()
        app.processEvents()
        manifest["gui_validation_ok"] = result.get("ok", False)
        manifest["ended_utc"] = datetime.now(timezone.utc).isoformat()
        write_manifest(manifest_path, manifest)
        (output/"gui_validation.json").write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
