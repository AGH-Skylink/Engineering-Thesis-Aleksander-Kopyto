"""Summarize saved CW ODMR runs and optionally watch for new results."""

import argparse
from datetime import datetime
import json
from pathlib import Path
from statistics import median, stdev
from time import sleep


def describe(doc, center_mhz):
    config = doc["config"]
    points = doc["points"]
    origin = "SYM" if doc["simulated"] else "SPRZĘT"
    setup = f"{config['power_dbm']:g} dBm, AVER ×{config.get('scope_average_count', 1)}"
    result = f"{origin} | {doc['state']} | {len(points)}/{config['points']} | {setup}"
    if doc.get("error"):
        result += f" | {doc['error']}"
    if doc.get("cleanup_errors"):
        result += " | Błędy wyłączenia: " + ", ".join(doc["cleanup_errors"])
    points = [point for point in points if point.get("contrast") is not None]
    center = [point for point in points if abs(point["frequency_hz"] / 1e6 - center_mhz) <= 5]
    outside = [100 * point["contrast"] for point in points if abs(point["frequency_hz"] / 1e6 - center_mhz) > 10]
    if not center or len(outside) < 2:
        return result
    peak = max(center, key=lambda point: point["contrast"])
    delta_mv = 1000 * (peak["reference_v"] - peak["signal_v"])
    trace = peak["rf_on"][0]["metadata"]
    actual = trace.get("waveform_count", trace.get("preamble", [0, 0, 0, 1])[3])
    return (f"{result}\n"
            f"  Maksimum w oknie ±5 MHz: {peak['frequency_hz'] / 1e6:g} MHz, "
            f"{100 * peak['contrast']:+.3f}%, OFF−ON {delta_mv:+.3f} mV, "
            f"odczytane uśrednienie ×{actual:g}.\n"
            f"  Poza ±10 MHz: mediana {median(outside):+.3f}%, rozrzut {stdev(outside):.3f} p.p.")


def scan(directory, cache):
    seen = set()
    for path in sorted(directory.glob("*.json")):
        try:
            stat = path.stat()
            revision = (stat.st_mtime_ns, stat.st_size)
            if path not in cache or cache[path][0] != revision:
                doc = json.loads(path.read_text(encoding="utf-8-sig"))
                if "start_hz" not in doc.get("config", {}) or "run_id" not in doc:
                    continue
                cache[path] = revision, doc
            doc = cache[path][1]
        except (OSError, ValueError):
            continue
        if doc["run_id"] not in seen:
            seen.add(doc["run_id"])
            yield path, doc


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--notes", type=Path, help="Prepend a UTF-8 session note")
    parser.add_argument("--until", type=datetime.fromisoformat, help="ISO timestamp including UTC offset")
    parser.add_argument("--interval", type=float, default=60)
    parser.add_argument("--center-mhz", type=float, default=2870)
    args = parser.parse_args(argv)
    if not args.directory.is_dir() or args.interval <= 0 or (args.until and args.until.utcoffset() is None):
        parser.error("Provide an existing directory, positive interval and timezone-aware deadline.")
    args.report.parent.mkdir(parents=True, exist_ok=True)
    cache = {}
    while True:
        now = datetime.now().astimezone()
        final = args.until is None or now >= args.until
        lines = ["RAPORT CW ODMR", f"{'Raport końcowy' if final else 'Aktualizacja'} {now:%Y-%m-%d %H:%M:%S %z}",
                 "Analiza zapisanych danych. Pomiary symulowane oznaczono jako SYM.",
                 "Maksimum i rozrzut to statystyki opisowe. Rezonans wymaga niezależnego powtórzenia.", ""]
        if args.notes:
            lines.extend((args.notes.read_text(encoding="utf-8-sig").rstrip(), "", "WYNIKI Z KATALOGU", ""))
        for path, doc in scan(args.directory, cache):
            lines.extend((path.name, describe(doc, args.center_mhz), ""))
        temporary = args.report.with_suffix(args.report.suffix + ".tmp")
        temporary.write_text("\n".join(lines), encoding="utf-8")
        temporary.replace(args.report)
        if final:
            return 0
        sleep(min(args.interval, max(0, (args.until - datetime.now().astimezone()).total_seconds())))


if __name__ == "__main__":
    raise SystemExit(main())
