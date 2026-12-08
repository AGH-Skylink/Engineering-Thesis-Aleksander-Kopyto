from contextlib import redirect_stdout, redirect_stderr
from dataclasses import asdict, replace
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from nv_lab.analyze_runs import main as analyze
from nv_lab.core.odmr import CWConfig, StationConfig
from nv_lab.measurement import main as measure


class MeasurementCLITests(unittest.TestCase):
    def test_completed_profile_retains_scope_settings_but_requires_fresh_wiring_confirmation(self):
        profile = {"simulated": False, "state": "COMPLETED",
                   "config": asdict(replace(CWConfig(), scope_average_count=16, scope_scale_v_div=0.05)),
                   "station": asdict(replace(StationConfig(), backend="", wiring_verified=True))}
        with TemporaryDirectory() as directory:
            path = Path(directory) / "profile.json"
            path.write_text(json.dumps(profile), encoding="utf-8")
            args = ["--profile-run", str(path), "--hardware", "--validate-only"]
            with redirect_stderr(StringIO()), self.assertRaises(SystemExit) as failure:
                measure(args)
            self.assertEqual(failure.exception.code, 2)
            with patch("nv_lab.hardware.station.RealStation") as hardware, redirect_stdout(StringIO()) as output:
                self.assertEqual(measure([*args, "--wiring-verified"]), 0)
                hardware.assert_not_called()
            settings = json.loads(output.getvalue())
            self.assertEqual(settings["config"]["scope_average_count"], 16)
            self.assertEqual(settings["config"]["scope_scale_v_div"], 0.05)
            self.assertEqual(settings["station"]["backend"], "")

    def test_analysis_ignores_partial_json_and_deduplicates_saved_copies(self):
        with TemporaryDirectory() as directory:
            folder = Path(directory)
            doc = {"run_id": "test", "state": "COMPLETED", "simulated": True,
                   "config": asdict(CWConfig()), "points": []}
            for name in ("saved.json", "copy.json"):
                (folder / name).write_text(json.dumps(doc), encoding="utf-8")
            (folder / "writing.json").write_text("{", encoding="utf-8")
            report = folder / "report.txt"
            self.assertEqual(analyze([str(folder), "--report", str(report)]), 0)
            text = report.read_text(encoding="utf-8")
            self.assertEqual(text.count("SYM | COMPLETED"), 1)
            self.assertIn("Raport końcowy", text)
