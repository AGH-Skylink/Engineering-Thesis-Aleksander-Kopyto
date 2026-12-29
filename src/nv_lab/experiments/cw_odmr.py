"""Paired RF OFF/ON CW ODMR, identical orchestration for real and simulated devices."""
from contextlib import nullcontext
from dataclasses import asdict
from datetime import datetime, timezone
import logging
from statistics import fmean, stdev
from threading import Event
from uuid import uuid4

from nv_lab.core.odmr import CWConfig, ODMRPoint, ODMRRun
from nv_lab.core.ports import CWStation

logger = logging.getLogger(__name__)


def utc_now():
    return datetime.now(timezone.utc).isoformat()


class Cancelled(Exception):
    pass


def _mean_and_sem(values):
    return fmean(values), stdev(values) / len(values) ** 0.5 if len(values) > 1 else 0.0


def _validate_trace(trace, phase):
    trace.validate()
    metadata = trace.metadata
    if not metadata.get("clipped"):
        return
    edges = [edge for key, edge in (("clipped_low", "dolna"), ("clipped_high", "górna"))
             if metadata.get(key)]
    setup = metadata.get("setup")
    message = f"Przebieg RF {phase} jest obcięty."
    if setup:
        message += (f" CH{metadata['channel']}, zakres pionowy {setup['range_v']} V,"
                    f" środek {setup['offset_v']} V, krawędź: {' i '.join(edges)}.")
    raise ValueError(f"{message} Zwiększ V/div lub przesuń środek zakresu.")


def run_cw(station: CWStation, config: CWConfig, stop: Event | None = None,
           on_point=None, on_status=None, on_start=None, on_devices=None, point_context=None) -> ODMRRun:
    """Always attempts all output-off/close actions, including partial-open failures."""
    config.validate()
    station.config.validate(station.simulated)
    stop = stop or Event()
    result = ODMRRun(str(uuid4()), station.simulated, asdict(config), asdict(station.config), utc_now())
    label = "SIM" if station.simulated else "HW"
    opened = False

    def checkpoint(delay=0):
        if stop.wait(delay):
            raise Cancelled()

    def status(message):
        logger.info("%s | %s", label, message)
        if on_status:
            on_status(message)

    def measure_point(index, frequency):
        with point_context(index, frequency) if point_context else nullcontext():
            station.rf.disable_output()
            station.rf.configure(frequency, config.power_dbm)
            off, on = [], []
            for repetition in range(config.averages):
                if config.reference:
                    station.rf.disable_output()
                    station.pulse.constant(True, False)
                    checkpoint(config.settling_s)
                    trace = station.scope.capture()
                    _validate_trace(trace, "OFF")
                    off.append(trace)
                checkpoint()
                station.pulse.constant(True, True)
                station.rf.set_output(True)
                checkpoint(config.settling_s)
                trace = station.scope.capture()
                _validate_trace(trace, "ON")
                on.append(trace)
            station.rf.disable_output()
            signal, signal_sem = _mean_and_sem([fmean(trace.samples_v) for trace in on])
            reference, reference_sem, contrast = None, None, None
            if off:
                reference, reference_sem = _mean_and_sem([fmean(trace.samples_v) for trace in off])
                if abs(reference) < 1e-9:
                    raise ValueError("Sygnał referencyjny bliski zeru; nie można obliczyć kontrastu.")
                contrast = (reference - signal) / reference
            return ODMRPoint(index, frequency, signal, reference, contrast,
                             signal_sem, reference_sem, on, off)

    try:
        if on_start:
            on_start(result)
        checkpoint()
        status("Łączenie z urządzeniami…")
        station.open()
        opened = True
        result.identities = dict(station.identities)
        if on_devices:
            on_devices(result.identities)
        station.rf.disable_output()
        station.pulse.constant(False, False)
        scope_options = {}
        if not station.simulated:
            if config.scope_scale_v_div is not None:
                scope_options["vertical"] = (config.scope_scale_v_div, config.scope_offset_v)
            if config.scope_average_count > 1:
                scope_options["average_count"] = config.scope_average_count
        station.scope.configure(config.waveform_points, **scope_options)
        station.rf.configure(config.start_hz, config.power_dbm)
        checkpoint()
        phases = "parowane odczyty RF OFF/ON" if config.reference else "odczyty RF ON"
        average = f", AVER oscyloskopu {config.scope_average_count}×" if not station.simulated else ""
        status(f"CW ODMR: laser ciągły, {phases}{average}.")
        station.pulse.constant(True, False)
        for index, frequency in enumerate(config.frequencies()):
            checkpoint()
            for attempt in range(2):
                try:
                    point = measure_point(index, frequency)
                    break
                except Exception as exc:
                    from nv_lab.hardware.dsox2014a import recoverable_visa_error
                    if station.simulated or attempt or not recoverable_visa_error(exc):
                        raise
                    station.rf.disable_output()
                    station.pulse.constant(False, False)
                    status(f"Punkt {index+1}: błąd transportu VISA. Oczyszczam sesję i powtarzam parę RF OFF/ON.")
                    checkpoint()
                    station.scope.recover_transport()
                    station.scope.configure(config.waveform_points, **scope_options)
                    station.pulse.constant(True, False)
            result.points.append(point)
            logger.info("%s | %d/%d %.6f MHz: ON=%.6g V OFF=%s V", label,
                        index + 1, config.points, frequency / 1e6, point.signal_v,
                        f"{point.reference_v:.6g}" if point.reference_v is not None else "—")
            if on_point:
                on_point(point)
        checkpoint()
        result.state = "COMPLETED"
    except Cancelled as exc:
        result.state = "STOPPED"
        result.error = str(exc) or None
        status(result.error or "Przerwano na żądanie. Zachowano ukończone punkty.")
    except Exception as exc:
        result.state, result.error = "ERROR", f"{type(exc).__name__}: {exc}"
        logger.exception("%s | Błąd CW ODMR", label)
    finally:
        result.identities = dict(station.identities)
        try:
            result.cleanup_errors = station.shutdown()
        except Exception as exc:
            result.cleanup_errors = [str(exc)]
        if result.cleanup_errors:
            result.state = "ERROR"
            logger.error("%s | Nie potwierdzono wyłączenia wyjść: %s", label, result.cleanup_errors)
        result.ended_utc = utc_now()
        status(f"{result.state}: {len(result.points)}/{config.points} punktów; "
               + (("procedura OFF zakończona; sesje zamknięte." if opened else
                   "bez rozpoczętej akwizycji; zakończono dostępne sesje.") if not result.cleanup_errors
                  else "BŁĄD wyłączenia wyjść — sprawdź stanowisko."))
    return result
