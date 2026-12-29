"""Independent HMP4040 owner with bounded current windows and OFF verification."""

from contextlib import ExitStack, closing
from dataclasses import asdict
from datetime import datetime, timezone
import math
import multiprocessing
import signal
import time

from nv_lab.hardware.hmp4040 import (MAX_COIL_CURRENT_A, MAX_COIL_SETPOINT_A,
                                     MAX_COIL_RESISTANCE_OHM, open_hmp, resistance_limit_reached)


def _off(supply, channel):
    state = supply.set_output(channel, False)
    deadline = time.monotonic() + 3.
    while state.enabled or abs(state.current_a) > .01:
        if time.monotonic() >= deadline:
            raise RuntimeError(f"HMP4040 CH{channel}: brak potwierdzenia OFF i zerowego prądu.")
        time.sleep(.15)
        state = supply.read_state(channel)
    return state


def emergency_off(settings, backend, channel):
    """Reconnect to the one previously owned coil if its worker has failed."""
    import pyvisa
    with closing(pyvisa.ResourceManager(backend)) as manager:
        supply, _ = open_hmp(manager, settings, 2.)
        with closing(supply):
            return asdict(_off(supply, channel))


def _within_current(state, target):
    return state.enabled and abs(state.current_a-target) <= max(.003, target*.015)


class _CurrentWindow:
    def __init__(self, supply, channel, resistance, limit, voltage_limit=5.):
        self.supply, self.channel, self.resistance, self.limit = supply, channel, resistance, limit
        self.voltage_limit = min(voltage_limit,5.)
        self.target = 0.
        self.expires = None
        self.fault = None
        self.limit_fault = False
        self.last = None
        self.statistics = {"readbacks":0,"max_abs_current_a":0.,"max_voltage_v":0.,"max_active_setpoint_a":0.}

    def _observe(self, state):
        self.statistics["readbacks"] += 1
        self.statistics["max_abs_current_a"] = max(self.statistics["max_abs_current_a"],abs(state.current_a))
        self.statistics["max_voltage_v"] = max(self.statistics["max_voltage_v"],abs(state.voltage_v))
        if state.enabled:
            self.statistics["max_active_setpoint_a"] = max(self.statistics["max_active_setpoint_a"],state.current_limit_a)

    def _state(self, state):
        return {**asdict(state),"read_at_utc":datetime.now(timezone.utc).isoformat(),"monitoring":dict(self.statistics)}

    def disable(self):
        self.expires = None
        self.target = 0.
        self.last = _off(self.supply, self.channel)
        self._observe(self.last)
        return self._state(self.last)

    def _result(self, state):
        values = self._state(state)
        values["resistance_ohm"] = state.voltage_v/state.current_a if state.current_a > .01 else None
        values["power_w"] = state.voltage_v*state.current_a
        values["remaining_s"] = max(0., self.expires-time.monotonic()) if self.expires is not None else 0.
        return values

    def _check_current_limit(self, state):
        self._observe(state)
        if abs(state.current_a) > MAX_COIL_CURRENT_A or state.current_limit_a > min(self.limit, MAX_COIL_SETPOINT_A):
            self.limit_fault = True
            self.fault = (f"HMP4040: przekroczony dopuszczalny prąd lub nastawa cewki "
                          f"(odczyt {state.current_a:.4f} A, nastawa {state.current_limit_a:.4f} A).")
            raise RuntimeError(self.fault)

    def _check_resistance(self, state):
        if resistance_limit_reached(state):
            self.limit_fault = True
            self.fault = (f"Rezystancja obwodu cewki {abs(state.voltage_v/state.current_a):.4f} Ω "
                          f"osiągnęła próg {MAX_COIL_RESISTANCE_OHM:.3f} Ω. Wyłączam cewkę.")
            raise RuntimeError(self.fault)

    def enable(self, current, seconds):
        if self.limit_fault:
            raise RuntimeError(self.fault)
        if not math.isfinite(current) or not 0 < current <= min(self.limit, MAX_COIL_SETPOINT_A) or not math.isfinite(seconds) or not 3 <= seconds <= 60:
            raise ValueError("Niepoprawny prąd lub czas okna zasilania cewki.")
        self.disable()
        self.fault = None
        # Compliance voltage is based on the measured cold resistance, allowing
        # the small resistance rise permitted during a measurement.
        voltage = min(self.voltage_limit,max(.5, self.resistance*current*1.25+.15))
        setting = self.supply.apply(self.channel, current, voltage)
        self._check_current_limit(setting)
        self.target = current
        self.expires = time.monotonic() + seconds
        try:
            self._check_current_limit(self.supply.set_output(self.channel, True))
            deadline = min(self.expires, time.monotonic()+5.)
            consecutive = 0
            while time.monotonic() < deadline:
                time.sleep(.25)
                state = self.supply.read_state(self.channel)
                self._check_current_limit(state)
                self._check_resistance(state)
                consecutive = consecutive+1 if _within_current(state, current) else 0
                if consecutive >= 2:
                    self.last = state
                    result = self._result(state)
                    return {**result, "warm": False}
            raise RuntimeError(f"HMP4040: nie ustalił się prąd {current:g} A.")
        except Exception:
            self.disable()
            raise

    def monitor(self):
        if self.expires is None:
            return
        if time.monotonic() >= self.expires:
            self.fault = "Upłynął czas okna zasilania cewki."
        else:
            self.last = self.supply.read_state(self.channel)
            try:
                self._check_current_limit(self.last)
                self._check_resistance(self.last)
            except RuntimeError:
                pass
            else:
                if not _within_current(self.last, self.target):
                    self.fault = "Prąd cewki zmienił się w czasie pomiaru."
        if self.fault:
            self.disable()

    def status(self):
        self.monitor()
        if self.fault:
            raise RuntimeError(self.fault)
        if self.expires is not None:
            return self._result(self.last)
        state = self.supply.read_state(self.channel)
        if state.enabled or abs(state.current_a) > .01:
            try:
                self._check_current_limit(state)
            finally:
                self.disable()
            raise RuntimeError("HMP4040: nieoczekiwany prąd poza oknem zasilania.")
        self._observe(state)
        return self._result(state)


def _guard_process(pipe, settings, backend, channel, resistance, limit, simulated):
    # Ctrl+C is handled by the acquisition process; this owner must reach OFF.
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    owned = None
    original = None
    try:
        with ExitStack() as stack:
            if simulated:
                from nv_lab.hardware.simulators import SimHMP4040
                supply = stack.enter_context(closing(SimHMP4040(resistance)))
                identity = supply.identify()
            else:
                import pyvisa
                manager = stack.enter_context(closing(pyvisa.ResourceManager(backend)))
                supply, identity = open_hmp(manager, settings, 2.)
                stack.enter_context(closing(supply))
            original = supply.read_state(channel)
            if original.enabled:
                raise RuntimeError(f"CH{channel} jest już włączony. Zakończ poprzedni pomiar.")
            if not simulated:
                for other in range(1, 5):
                    if other != channel and supply.output_selected(other):
                        raise RuntimeError(f"CH{other} jest zaznaczony do wspólnego włączenia wyjść HMP4040.")
            owned = _CurrentWindow(supply, channel, resistance, limit, settings.max_voltage_v)
            restore_voltage = min(original.voltage_limit_v, owned.voltage_limit)
            try:
                pipe.send({"ok": True, "identity": identity, "state": asdict(original)})
                next_check = time.monotonic()
                while True:
                    if owned.expires is not None and time.monotonic() >= next_check:
                        owned.monitor()
                        next_check = time.monotonic()+.35
                    if not pipe.poll(.1):
                        continue
                    try:
                        operation, arguments = pipe.recv()
                    except EOFError:
                        break
                    try:
                        if operation == "enable":
                            state = owned.enable(*arguments)
                        elif operation == "status":
                            state = owned.status()
                        elif operation == "off":
                            state = owned.disable()
                            if not owned.limit_fault:
                                owned.fault = None
                        elif operation == "close":
                            state = owned.disable()
                            supply.apply(channel, min(original.current_limit_a, limit), restore_voltage)
                            final = supply.read_state(channel)
                            owned._observe(final)
                            pipe.send({"ok": True, "state": owned._state(final), "limit_fault": owned.limit_fault})
                            return
                        else:
                            raise ValueError("Nieznana operacja nadzorcy cewki.")
                        pipe.send({"ok": True, "state": state, "limit_fault": owned.limit_fault})
                    except Exception as exc:
                        owned.disable()
                        pipe.send({"ok": False, "error": str(exc), "limit_fault": owned.limit_fault})
            finally:
                owned.disable()
                supply.apply(channel, min(original.current_limit_a, limit), restore_voltage)
    except Exception as exc:
        if owned is not None and not simulated:
            try:
                emergency_off(settings, backend, channel)
            except Exception as failure:
                exc = RuntimeError(f"{exc}. Ponowne połączenie OFF: {failure}")
        try:
            pipe.send({"ok": False, "error": str(exc)})
        except (BrokenPipeError, OSError):
            pass
    finally:
        pipe.close()


class CoilGuard:
    """A separate process owns the coil, even if the acquisition process exits."""
    def __init__(self, settings, backend, channel, resistance_ohm, max_current_a=MAX_COIL_SETPOINT_A, simulated=False):
        if channel not in range(1, 5) or not math.isfinite(resistance_ohm) or resistance_ohm <= 0:
            raise ValueError("Niepoprawny kanał lub zmierzona rezystancja cewki.")
        if not math.isfinite(max_current_a) or not 0 < max_current_a <= MAX_COIL_CURRENT_A:
            raise ValueError("Maksymalny prąd podłączonej cewki wynosi 0,300 A.")
        max_current_a = min(max_current_a, MAX_COIL_SETPOINT_A, settings.safe_current_limit_a)
        self.settings, self.backend, self.channel, self.simulated = settings, backend, channel, simulated
        self.resistance_ohm = resistance_ohm
        self.limit_fault = False
        context = multiprocessing.get_context("spawn")
        self.pipe, worker_pipe = context.Pipe()
        self.process = context.Process(target=_guard_process, args=(worker_pipe, settings, backend, channel,
                                       resistance_ohm, max_current_a, simulated), name="NVLab-CoilGuard")
        self.process.start()
        worker_pipe.close()
        try:
            ready = self._receive(15.)
            self.identity, self.initial = ready["identity"], ready["state"]
        except Exception:
            self.pipe.close()
            self.process.join(8.)
            raise

    def _receive(self, timeout=12.):
        if not self.pipe.poll(timeout):
            raise TimeoutError("Brak odpowiedzi niezależnego nadzorcy HMP4040.")
        try:
            response = self.pipe.recv()
        except (EOFError, OSError) as exc:
            raise RuntimeError("Nadzorca HMP4040 zakończył pracę.") from exc
        self.limit_fault |= bool(response.get("limit_fault"))
        if not response["ok"]:
            raise RuntimeError(response["error"])
        return response

    def request(self, operation, *arguments):
        self.pipe.send((operation, arguments))
        return self._receive()["state"]

    def close(self):
        result = None
        try:
            result = self.request("close")
        finally:
            self.pipe.close()
            self.process.join(10.)
            if result is None:
                if self.process.is_alive():
                    self.process.join(8.)
                if not self.simulated and not self.process.is_alive():
                    result = emergency_off(self.settings, self.backend, self.channel)
                if self.process.is_alive():
                    raise RuntimeError("Nadzorca HMP4040 nadal pracuje; brak końcowego potwierdzenia OFF.")
        return result
