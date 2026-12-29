"""Paired π/no-π T1 and pulsed ODMR using an externally triggered scope."""
from contextlib import nullcontext
from dataclasses import asdict
import logging
from statistics import fmean
import time
from threading import Event
from uuid import uuid4
from nv_lab.core.ports import PulsedAcquisitionIncomplete
from nv_lab.core.pulsed import compile_pulsed, window_means, PulsedPoint, PulsedRun
from nv_lab.experiments.cw_odmr import Cancelled, utc_now

logger=logging.getLogger(__name__)
MAX_PHASE_DURATION_S = 30


def run_pulsed(station,config,stop=None,on_point=None,on_status=None,on_start=None,on_devices=None,point_context=None):
    config.validate()
    station.config.validate(station.simulated)
    if config.mode=="T2" and not station.config.sg_iq:
        raise ValueError("T2 z cyklem fazy wymaga zewnętrznego I/Q.")
    if not station.simulated and not config.timings_verified:
        raise ValueError("Najpierw potwierdź kalibrację π, opóźnień i okien pomiarowych na stanowisku.")
    max_sequence=compile_pulsed(config,config.stop,True,station.config.laser_active_high)
    repeats = config.average_count + 2
    if max_sequence.duration_for_repeats_ns(repeats) * 1e-9 > MAX_PHASE_DURATION_S:
        raise ValueError(f"Seria impulsów przekracza {MAX_PHASE_DURATION_S} s na fazę. Zmniejsz uśrednienia lub τ.")
    stop=stop or Event()
    result=PulsedRun(str(uuid4()),station.simulated,asdict(config),asdict(station.config),utc_now())
    def check(delay=0):
        if stop.wait(delay):raise Cancelled()
    def status(message):
        logger.info("%s | %s", "SIM" if station.simulated else "HW",message)
        if on_status:on_status(message)

    def acquire_phase(sequence, index):
        for attempt in range(2):
            check()
            recover_transport=False
            try:
                station.scope.arm_pulsed(stop,station.config.timeout_s)
                station.rf.set_output(True)
                station.pulse.stream_pulsed(sequence,repeats)
                duration_s = sequence.duration_for_repeats_ns(repeats) * 1e-9
                deadline=time.monotonic()+duration_s+station.config.timeout_s
                while not station.pulse.has_finished():
                    check(0.005)
                    if time.monotonic()>deadline:
                        raise TimeoutError("Pulse Streamer nie zakończył sekwencji.")
                check()
                return station.scope.read_pulsed()
            except PulsedAcquisitionIncomplete as exc:
                if attempt:
                    raise
                status(f"Punkt {index+1}: {exc} Ponawiam tę samą fazę.")
            except Exception as exc:
                from nv_lab.hardware.dsox2014a import recoverable_visa_error
                if station.simulated or attempt or not recoverable_visa_error(exc):
                    raise
                recover_transport=True
                status(f"Punkt {index+1}: błąd transportu VISA. Oczyszczam sesję i ponawiam fazę.")
            finally:
                station.rf.disable_output()
                station.pulse.constant(False,False)
            if recover_transport:
                check()
                station.scope.recover_transport()
                station.scope.configure_pulsed(config,station.config)
    try:
        if on_start:on_start(result)
        check();station.open()
        result.identities=dict(station.identities)
        if on_devices:on_devices(result.identities)
        station.rf.disable_output();station.pulse.constant(False,False)
        station.scope.configure_pulsed(config,station.config)
        pair = {"T2": "fazy końcowego π/2: 180° / 0°", "RABI": "pary bez impulsu / z impulsem MW"}.get(
            config.mode, "pary bez π / z π"
        )
        status(f"{config.mode}: zewnętrzny trigger, {pair}, WORD/LSBF.")
        for index,x in enumerate(config.axis()):
            check()
            with point_context(index, x) if point_context else nullcontext():
                frequency=x if config.mode=="PULSED_ODMR" else config.frequency_hz
                station.rf.disable_output();station.rf.configure(frequency,config.power_dbm)
                check(config.settling_s)
                traces=[];windows=[];sequences={}
                for with_pi in (False,True):
                    sequence=compile_pulsed(config,x,with_pi,station.config.laser_active_high)
                    trace=acquire_phase(sequence,index)
                    means=window_means(trace,config)
                    optical_step=means['reference_v']-means['baseline_v']
                    if (optical_step < 0) != station.config.photodiode_inverted:
                        raise ValueError(f"CH{station.config.scope_channel}: napięcie przy odczycie zmienia się "
                                         f"o {optical_step*1000:+.2f} mV, w kierunku przeciwnym do ustawienia fotodiody. "
                                         f"Sprawdź polaryzację AOM na D{station.config.laser_channel} i wejście fotodiody.")
                    traces.append(trace);windows.append(means)
                    if config.mode == "T2":
                        key = "phase_0" if with_pi else "phase_180"
                    else:
                        key = ("mw_pulse" if config.mode == "RABI" else "pi") if with_pi else "reference"
                    sequences[key]=asdict(sequence)
                if config.reference_origin == "readout" and config.mode in ("T1", "T2"):
                    # Optical spin contrast can persist into the late window. Use a
                    # common scale so the late difference cannot divide it away.
                    shared = fmean(w['reference_v']-w['baseline_v'] for w in windows)
                    for w in windows:
                        w['ratio'] = (w['signal_v']-w['baseline_v'])/shared
                        w['normalization_v'] = shared
                point=PulsedPoint(index,x,frequency,windows[0]["ratio"],windows[1]["ratio"],
                    windows[0]["ratio"]-windows[1]["ratio"],windows[0],windows[1],traces[0],traces[1],sequences)
            result.points.append(point)
            status(f"{index+1}/{config.points}: x={x:g}, różnica={point.difference:.6g}")
            if on_point:on_point(point)
        check();result.state="COMPLETED"
    except Cancelled as exc:
        result.state = "STOPPED"
        result.error = str(exc) or None
        if result.error:
            logger.warning("%s", result.error)
    except Exception as exc:
        result.state="ERROR";result.error=f"{type(exc).__name__}: {exc}"
        logger.exception("Błąd pomiaru impulsowego")
    finally:
        result.identities=dict(station.identities)
        try:result.cleanup_errors=station.shutdown()
        except Exception as exc:result.cleanup_errors=[str(exc)]
        if result.cleanup_errors:result.state="ERROR"
        result.ended_utc=utc_now()
        status(f"{result.state}: {len(result.points)}/{config.points}, procedura OFF i zamknięcie sesji.")
    return result
