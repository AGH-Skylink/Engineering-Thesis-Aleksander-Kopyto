"""Check that the QCoDeS drivers send exactly the commands the adapters sent before them.

The same procedures run on recording test doubles twice: once through the
adapters of an earlier revision (taken from git) and once through the current
code. Every write, query, binary transfer and vendor-client call is compared.
No instrument is contacted.

    python scripts/Compare-DriverTranscripts.py --revision f8dd1df
"""
import argparse
from dataclasses import replace
import importlib.util
from pathlib import Path
import subprocess
import sys
import tempfile
from threading import Event

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from nv_lab.core.odmr import StationConfig  # noqa: E402
from nv_lab.core.pulsed import PulsedConfig, compile_echo, compile_pulsed  # noqa: E402
import nv_lab.hardware.dsox2014a as new_scope  # noqa: E402
import nv_lab.hardware.hmp4040 as new_hmp  # noqa: E402
import nv_lab.hardware.station as new_station  # noqa: E402

ADAPTERS = ("dsox2014a", "hmp4040", "station")


def load_revision(revision, directory):
    modules = {}
    for name in ADAPTERS:
        source = subprocess.run(["git", "show", f"{revision}:src/nv_lab/hardware/{name}.py"], cwd=ROOT,
                                check=True, capture_output=True).stdout
        path = Path(directory) / f"{name}.py"
        path.write_bytes(source)
        spec = importlib.util.spec_from_file_location(f"revision_{name}", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        modules[name] = module
    return modules


class Recorder:
    def __init__(self):
        object.__setattr__(self, "calls", [])
        object.__setattr__(self, "attributes", [])

    def __setattr__(self, name, value):
        self.attributes.append((name, value))
        object.__setattr__(self, name, value)


class FakeScope(Recorder):
    def __init__(self):
        super().__init__()
        object.__setattr__(self, "state", {"form": "BYTE", "type": "NORM", "count": 1, "level": 0.4,
                                           "points": 1000, "source": 2})
        self.timeout = 5000

    def write(self, command):
        self.calls.append(("write", command))
        s = self.state
        if command.startswith(":WAV:FORM "):
            s["form"] = command.split()[1]
        elif command.startswith(":ACQ:TYPE "):
            s["type"] = command.split()[1]
        elif command.startswith(":ACQ:COUN "):
            s["count"] = int(command.split()[1])
        elif command.startswith(":TRIG:EDGE:LEV ") and "," in command:
            s["level"] = float(command.split()[1].split(",")[0])
        elif command.startswith(":WAV:POIN "):
            s["points"] = int(command.split()[1])

    def query(self, command):
        self.calls.append(("query", command))
        s = self.state
        replies = {"*IDN?": "AGILENT TECHNOLOGIES,DSO-X 3034A,SN,1", ":SYST:ERR?": '0,"No error"', "*OPC?": "1",
                   ":TER?": "1", ":WAV:COUN?": str(max(s["count"], 4096)), ":TIM:RANG?": "0.001",
                   ":TRIG:EDGE:LEV? CHAN1": str(s["level"])}
        if command in replies:
            return replies[command]
        if command == ":WAV:PRE?":
            word = s["form"] == "WORD"
            kind = 2 if s["type"] == "AVER" else 0
            n = min(s["points"], 100)
            return f"{int(word)},{kind},{n},1,1e-6,0,0,0.001,0,{32768 if word else 128}"
        if command.endswith("?"):
            return "0.5"
        raise AssertionError(command)

    def query_binary_values(self, command, **kwargs):
        self.calls.append(("query_binary_values", command, tuple(sorted(kwargs.items(), key=str))))
        word = kwargs["datatype"] == "H"
        return [32768 + 100] * min(self.state["points"], 100) if word else [130] * min(self.state["points"], 100)

    def query_ascii_values(self, command, **kwargs):
        self.calls.append(("query_ascii_values", command))
        return [0.1] * min(self.state["points"], 100)

    def clear(self):
        self.calls.append(("clear",))

    def close(self):
        self.calls.append(("close",))


def scope_session(module):
    resource = FakeScope()
    scope = module.InfiniiVisionScope(resource, 2, monitor_channels=(3, 4))
    station = StationConfig()
    pulsed = replace(PulsedConfig(), average_count=4096, scope_scale_v_div=.05, scope_offset_v=.01,
                     timings_verified=True)
    results = [scope.identify()]
    scope.configure(1000)
    results.append(scope.capture().samples_v[:3])
    scope.configure(1000, vertical=(.05, .01), average_count=4096)
    results.append(scope.capture().metadata["waveform_count"])
    results.append(scope.read_monitor(3).metadata["channel"])
    scope.set_vertical_scale(.02, -.015)
    scope.configure_ramp_preview(100, 5)
    scope.cw_average_count = 1
    results.append(len(scope.read_waveform().samples_v))
    scope.configure_pulsed(pulsed, station)
    scope.arm_pulsed(Event(), 1.)
    results.append(scope.read_pulsed().metadata["waveform_points_transferred"])
    results.append(scope.read_monitor(4, word=True).metadata["channel"])
    results.append(scope.verify_word_ascii()["samples"])
    scope.recover_transport()
    results.append(dict(scope.setup))
    scope.close()
    return resource.calls, results, resource.attributes


class FakeSupply(Recorder):
    def __init__(self):
        super().__init__()
        object.__setattr__(self, "selected", 4)
        object.__setattr__(self, "settings", {i: (3., .15) for i in range(1, 5)})
        object.__setattr__(self, "enabled", {i: i == 4 for i in range(1, 5)})
        object.__setattr__(self, "error", '0,"No error"')
        object.__setattr__(self, "fail_enable", False)

    def write(self, command):
        self.calls.append(("write", command))
        if command.startswith("INST OUT"):
            object.__setattr__(self, "selected", int(command[-1]))
        elif command.startswith("APPL "):
            voltage, current = map(float, command[5:].split(","))
            self.settings[self.selected] = (voltage, current)
        elif command in ("OUTP 0", "OUTP 1"):
            if command == "OUTP 1" and self.fail_enable:
                object.__setattr__(self, "error", '-222,"Data out of range"')
            self.enabled[self.selected] = command.endswith("1")

    def query(self, command):
        self.calls.append(("query", command))
        if command == "*IDN?":
            return "Rohde&Schwarz,HMP4040,SN,1"
        if command == "INST?":
            return f"OUTP{self.selected}"
        if command == "APPL?":
            return "{:.3f},{:.4f}".format(*self.settings[self.selected])
        if command == "OUTP?":
            return str(int(self.enabled[self.selected]))
        if command == "OUTP:SEL?":
            return "0"
        if command == "MEAS:VOLT?":
            return "1.5" if self.enabled[self.selected] else "0"
        if command == "MEAS:CURR?":
            return "0.015" if self.enabled[self.selected] else "0"
        if command == "SYST:ERR?":
            response = self.error
            object.__setattr__(self, "error", '0,"No error"')
            return response
        raise AssertionError(command)

    def close(self):
        self.calls.append(("close",))


def supply_session(module):
    # One adapter per transport: a QCoDeS driver owns its transport and closes it when collected.
    monitor_resource = FakeSupply()
    monitor = module.HMP4040Monitor(monitor_resource)
    results = [monitor.read_channel(1)]
    monitor.close()
    resource = FakeSupply()
    supply = module.HMP4040Controller(resource)
    results.append(supply.identify())
    results.append(supply.read_state(2))
    results.append(supply.apply(2, .075, 8.))
    results.append(supply.set_output(2, True))
    for other in (1, 3):
        if hasattr(supply, "output_selected"):
            results.append(supply.output_selected(other))
        else:  # before the QCoDeS driver: raw query inside the selection
            with supply.selected_channel(other):
                selected = supply.resource.query("OUTP:SEL?").strip()
            results.append(selected not in ("0", "+0", "OFF"))
    supply.disable_coils((1, 2, 3))
    object.__setattr__(resource, "fail_enable", True)
    try:
        supply.set_output(1, True)
    except RuntimeError as exc:
        results.append(str(exc))
    supply.close()
    return monitor_resource.calls + resource.calls, results, monitor_resource.attributes + resource.attributes


def plain(value):
    if hasattr(value, "tolist"):
        return value.tolist()
    if isinstance(value, dict):
        return {key: plain(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [plain(item) for item in value]
    return value


class FakeClient:
    def __init__(self):
        self.calls = []

    def __getattr__(self, name):
        if name.startswith("_"):
            raise AttributeError(name)

        def method(*args, **kwargs):
            if name == "createSequence":
                from pulsestreamer import Sequence
                self.calls.append((name,))
                return Sequence()
            if name == "stream":
                sequence = args[0]
                self.calls.append((name, plain(sequence.getDigital()), plain(sequence.getAnalog()), args[1:], plain(kwargs)))
                return None
            self.calls.append((name, args, kwargs))
            return True if name == "hasFinished" else None
        return method


def gate_session(module):
    client = FakeClient()
    gate = module.PulseStreamerGate(client, StationConfig())
    gate.constant(True, True)
    gate.constant(True, False)
    gate.constant(False, False)
    return client.calls


def gate_stream_session(module, sequence, repeats):
    client = FakeClient()
    gate = module.PulseStreamerGate(client, StationConfig())
    gate.stream_pulsed(sequence, repeats)
    gate.has_finished()
    return client.calls


def compare(label, old, new):
    if old == new:
        print(f"{label}: identyczne ({len(old)} wywołań)")
        return True
    print(f"{label}: RÓŻNICA")
    for index, (a, b) in enumerate(zip(old, new)):
        if a != b:
            print("  pierwsza różnica przy", index, "\n   stare:", a, "\n   nowe: ", b)
            break
    else:
        print("  długości", len(old), len(new))
    return False


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--revision", default="f8dd1df",
                        help="git revision with the adapters before the QCoDeS drivers (default: f8dd1df)")
    args = parser.parse_args(argv)
    with tempfile.TemporaryDirectory() as directory:
        old = load_revision(args.revision, directory)
        ok = True
        old_calls, old_results, _ = scope_session(old["dsox2014a"])
        new_calls, new_results, _ = scope_session(new_scope)
        ok &= compare("Oscyloskop: komendy", old_calls, new_calls)
        ok &= compare("Oscyloskop: wyniki", old_results, new_results)
        old_calls, old_results, _ = supply_session(old["hmp4040"])
        new_calls, new_results, _ = supply_session(new_hmp)
        ok &= compare("HMP4040: komendy", old_calls, new_calls)
        ok &= compare("HMP4040: wyniki", [str(r) for r in old_results], [str(r) for r in new_results])
        ok &= compare("Pulse Streamer: stałe stany", gate_session(old["station"]), gate_session(new_station))
        cases = (("RABI", dict(start=500, stop=1500), lambda c: compile_pulsed(c, 1000, True)),
                 ("PULSED_ODMR", dict(start=2.86e9, stop=2.88e9), lambda c: compile_pulsed(c, c.start, True)),
                 ("T1", {}, lambda c: compile_pulsed(c, c.start, False)),
                 ("T2", dict(start=5000, stop=200000), lambda c: compile_echo(c, 20000, -1)))
        for mode, overrides, build in cases:
            sequence = build(replace(PulsedConfig(), mode=mode, points=2, timings_verified=True, **overrides))
            for repeats in (1, 3):
                ok &= compare(f"Pulse Streamer: strumień {mode} x{repeats}",
                              gate_stream_session(old["station"], sequence, repeats),
                              gate_stream_session(new_station, sequence, repeats))
    print("WYNIK:", "transkrypty zgodne" if ok else "są różnice")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
