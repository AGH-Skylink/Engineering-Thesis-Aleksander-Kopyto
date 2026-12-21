"""Read NVLab JSON and CSV records for offline analysis."""

import csv
from dataclasses import dataclass
import json
from pathlib import Path
import re

import numpy as np

from nv_lab.core.fitting import MeasurementSeries, measurement_series
from nv_lab.core.pulsed import paired_contrast


@dataclass(frozen=True)
class MeasurementRecord:
    series: MeasurementSeries
    source: str
    simulated: bool | None = None
    config: dict | None = None
    state: str | None = None
    control: bool = False


def load_measurement(path):
    path = Path(path)
    control = any(part in ("control-off-resonance", "control-mw-off") for part in path.parts)
    if path.suffix.lower() == ".json":
        document = json.loads(path.read_text(encoding="utf-8-sig"))
        return MeasurementRecord(measurement_series(document["config"], document["points"]), str(path),
                                 document.get("simulated"), document["config"], document.get("state"), control)

    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        rows = list(reader)
        columns = set(reader.fieldnames or ())
    if not rows:
        raise ValueError("Plik CSV jest pusty.")
    provenance = rows[0].get("simulated", "").lower()
    simulated = provenance in ("true", "1") if provenance in ("true", "1", "false", "0") else None
    state = rows[0].get("state")
    config = None
    companion = path.with_suffix(".json")
    if companion.exists():
        try:
            document = json.loads(companion.read_text(encoding="utf-8-sig"))
            config = document.get("config") if document.get("run_id") == rows[0].get("run_id") else None
        except (OSError, ValueError):
            pass
    if {"reference_ratio", "signal_ratio"} <= columns and ("sweep_frequency_hz" in columns or "mw_pulse_ns" in columns):
        mode = "PULSED_ODMR" if "sweep_frequency_hz" in columns else "RABI"
        key, scale = ("sweep_frequency_hz", 1.) if mode == "PULSED_ODMR" else ("mw_pulse_ns", 1e-9)
        x = np.asarray([float(row[key]) for row in rows])*scale
        y = 100*np.asarray([paired_contrast(float(row["reference_ratio"]), float(row["signal_ratio"])) for row in rows], dtype=float)
        series = MeasurementSeries(mode, x, y, "%")
    elif {"time_ns", "difference"} <= columns:
        match = re.search(r"(?:^|_)(T1|T2)(?:_|$)", path.stem, re.IGNORECASE)
        mode = config.get("mode") if config else match.group(1).upper() if match else None
        if mode not in ("T1", "T2"):
            raise ValueError("Ustal tryb T1/T2 z odpowiadającego pliku JSON tego pomiaru.")
        series = MeasurementSeries(mode, np.asarray([float(row["time_ns"])*1e-9 for row in rows]),
                                   np.asarray([float(row["difference"]) for row in rows]), "")
    elif {"frequency_hz", "contrast_fraction", "signal_v"} <= columns:
        x = np.asarray([float(row["frequency_hz"]) for row in rows])
        referenced = any(row["contrast_fraction"].strip() for row in rows)
        if referenced:
            y = np.asarray([float(row["contrast_fraction"]) if row["contrast_fraction"].strip() else np.nan for row in rows])*100
        else:
            y = np.asarray([float(row["signal_v"]) for row in rows])
        series = MeasurementSeries("CW_ODMR", x, y, "%" if referenced else "V")
    else:
        raise ValueError("Plik CSV nie zawiera rozpoznawalnych punktów pomiaru NVLab.")
    return MeasurementRecord(series, str(path), simulated, config, state, control)
