"""Continuously acquire the selected scope channel outside the GUI thread."""

from contextlib import ExitStack, closing
from dataclasses import replace
from threading import Event
from time import monotonic

from PySide6.QtCore import QThread, Signal

from nv_lab.hardware.dsox2014a import InfiniiVisionScope
from nv_lab.hardware.simulators import SimStation


class LiveScopeWorker(QThread):
    frame = Signal(object)
    failed = Signal(str)

    def __init__(self, config, simulated, points, parent=None, *, vertical=None, ramp_rate=None,
                 ramp_power=None, average_count=1):
        super().__init__(parent)
        self.config = config
        self.simulated = simulated
        self.points = points
        self.vertical = vertical
        self.ramp_rate = ramp_rate
        self.ramp_power = ramp_power
        self.average_count = average_count
        self.stop_requested = Event()

    def run(self):
        try:
            if self.simulated:
                station = SimStation(self.config)
                try:
                    station.open()
                    station.scope.configure(self.points)
                    self.acquire(station.scope.capture)
                finally:
                    station.shutdown()
                return

            import pyvisa

            with ExitStack() as stack:
                manager = stack.enter_context(closing(pyvisa.ResourceManager(self.config.backend)))
                timeout_ms = round(self.config.timeout_s * 1000)
                resource = stack.enter_context(closing(
                    manager.open_resource(self.config.scope_address, open_timeout=timeout_ms)
                ))
                resource.timeout = timeout_ms
                scope = InfiniiVisionScope(resource, self.config.scope_channel)
                scope.identify()
                if self.ramp_rate is None:
                    scope.configure(self.points, vertical=self.vertical, average_count=self.average_count)
                else:
                    from nv_lab.hardware.sg386 import open_sg386

                    rf, _ = open_sg386(manager, self.config.sg_address, self.config.timeout_s)
                    stack.callback(rf.close)
                    stack.enter_context(rf.modulation_ramp(self.ramp_rate))
                    scope.configure_ramp_preview(self.points, self.ramp_rate)
                    if self.ramp_power is not None and not self.stop_requested.is_set():
                        from pulsestreamer import PulseStreamer
                        from nv_lab.hardware.station import PulseStreamerGate

                        gate = PulseStreamerGate(PulseStreamer(self.config.pulse_address.strip()),
                                                 replace(self.config, sg_iq=False))
                        stack.callback(gate.close)
                        stack.callback(rf.power.set, rf.power.get())
                        stack.callback(rf.disable_output)
                        rf.power.set(self.ramp_power)
                        gate.constant(False, True)
                        if not self.stop_requested.is_set():
                            rf.set_output(True)
                resource.write(":RUN")
                if self.ramp_rate is not None and self.stop_requested.wait(2 / self.ramp_rate):
                    return
                if self.average_count > 1:
                    deadline = monotonic() + scope.cw_completion_timeout_ms / 1000
                    while int(resource.query(":WAV:COUN?")) < self.average_count:
                        if self.stop_requested.wait(0.05):
                            return
                        if monotonic() >= deadline:
                            raise TimeoutError(f"Oscyloskop nie ukończył uśredniania {self.average_count}×.")
                channel = f":CHAN{scope.channel}"

                def capture():
                    trace = scope.read_waveform()
                    trace.metadata["vertical"] = (
                        float(resource.query(f"{channel}:SCAL?")),
                        float(resource.query(f"{channel}:OFFS?")),
                    )
                    return trace

                self.acquire(capture)
        except Exception as exc:
            self.failed.emit(str(exc))

    def acquire(self, capture):
        while not self.stop_requested.is_set():
            self.frame.emit(capture())
            self.stop_requested.wait(0.25)
