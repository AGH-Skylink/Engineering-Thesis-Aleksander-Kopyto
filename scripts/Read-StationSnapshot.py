"""Read instrument settings after an experiment without changing its outputs."""

import argparse
from dataclasses import asdict, replace
from datetime import datetime, timezone
import json
from pathlib import Path

import pyvisa

from nv_lab.core.odmr import StationConfig
from nv_lab.hardware.qcodes_drivers import SwabianPulseStreamer, instrument_name
from nv_lab.hardware.hmp4040 import CoilSettings, discover_hmp, open_hmp


def read_queries(manager, address, commands):
    results = {}
    with manager.open_resource(address, open_timeout=2000) as resource:
        resource.timeout = 2000
        resource.read_termination = resource.write_termination = "\n"
        for command in commands:
            try:
                results[command] = resource.query(command).strip()
            except Exception as exc:
                results[command] = {"error": str(exc)}
    return results


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--hardware", action="store_true", required=True)
    parser.add_argument("--station-config", type=Path, default=Path("dist/local_config.json"))
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    settings = json.loads(args.station_config.read_text(encoding="utf-8-sig"))
    station = StationConfig(**settings["station"])
    coils = CoilSettings(**settings.get("magnetics", {}))
    snapshot = {"read_only": True, "time_utc": datetime.now(timezone.utc).isoformat(),
                "station": asdict(station), "errors": {}}
    manager = pyvisa.ResourceManager(station.backend)
    try:
        snapshot["visa_resources"] = list(manager.list_resources())
        scope_queries = ["*IDN?", ":TIM:MODE?", ":TIM:RANG?", ":TIM:REF?", ":TIM:DEL?",
                         ":TRIG:MODE?", ":TRIG:SWE?", ":TRIG:EDGE:SOUR?", ":TRIG:EDGE:SLOP?",
                         f":TRIG:EDGE:LEV? CHAN{station.scope_trigger_channel}", ":ACQ:TYPE?", ":ACQ:COUN?",
                         ":WAV:SOUR?", ":WAV:FORM?", ":WAV:BYT?", ":WAV:COUN?", ":WAV:PRE?"]
        scope_queries += [f":CHAN{ch}:{query}?" for ch in range(1, 5)
                          for query in ("DISP", "SCAL", "RANG", "OFFS", "PROB", "COUP", "IMP")]
        try:
            snapshot["scope"] = read_queries(manager, station.scope_address, scope_queries)
        except Exception as exc:
            snapshot["errors"]["scope"] = str(exc)
        try:
            snapshot["sg386"] = read_queries(manager, station.sg_address,
                                             ["*IDN?", "FREQ?", "AMPR?", "ENBR?", "MODL?", "TYPE?",
                                              "QFNC?", "SFNC?", "SRAT?", "SDEV?"])
        except Exception as exc:
            snapshot["errors"]["sg386"] = str(exc)
        try:
            device = SwabianPulseStreamer(instrument_name("pulse_streamer"), station.pulse_address)
            try:
                snapshot["pulse_streamer"] = {"serial": device.serial(), "firmware": device.firmware_version(),
                                               "streaming": device.is_streaming(), "finished": device.has_finished()}
            finally:
                device.close()
        except Exception as exc:
            snapshot["errors"]["pulse_streamer"] = str(exc)
        try:
            found = discover_hmp(manager, coils, (station.scope_address, station.sg_address))
            snapshot["hmp4040"] = [{"address": address, "identity": identity} for address, identity in found]
            for entry in snapshot["hmp4040"]:
                controller, _ = open_hmp(manager, replace(coils, address=entry["address"]), station.timeout_s)
                try:
                    entry["channels"] = [asdict(controller.read_state(channel)) for channel in range(1, 5)]
                finally:
                    controller.close()
        except Exception as exc:
            snapshot["errors"]["hmp4040"] = str(exc)
    finally:
        manager.close()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(snapshot, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"sg386_rf": snapshot.get("sg386", {}).get("ENBR?"),
                      "pulse_streamer": snapshot.get("pulse_streamer"), "hmp4040": snapshot.get("hmp4040"),
                      "errors": snapshot["errors"]}, ensure_ascii=False))
    return 0 if not snapshot["errors"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
