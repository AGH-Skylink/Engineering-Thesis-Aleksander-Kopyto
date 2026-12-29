"""Explicit pulsed ODMR/T1 timing, windows and raw records.

Defaults from legacy code are starting values, not a station calibration.
"""
from dataclasses import asdict, dataclass, field, replace
import math
from statistics import fmean
from nv_lab.core.sequences import CompiledSequence, _pattern_from_intervals
from nv_lab.core.odmr import SCOPE_AVERAGES, Waveform

FIXED_DARK_MODES = ("PULSED_ODMR", "RABI")


def paired_contrast(reference_ratio, signal_ratio):
    """Return the relative loss in the readout compared with the no-MW phase."""
    if not math.isfinite(reference_ratio) or not math.isfinite(signal_ratio) or reference_ratio <= 1e-9:
        return None
    return (reference_ratio - signal_ratio) / reference_ratio


@dataclass(frozen=True)
class PulsedConfig:
    mode: str = "T1"
    start: float = 100_000  # ns for T1, Hz for pulsed ODMR
    stop: float = 1_000_000
    points: int = 31
    frequency_hz: float = 2.87e9
    power_dbm: float = -10
    pi_ns: int | None = None
    pi2_ns: int = 50
    initialization_ns: int | None = None
    readout_ns: int = 2_000_000
    guard_ns: int = 500
    trigger_lead_ns: int | None = None
    trigger_ns: int = 300
    average_count: int = 16
    waveform_points: int = 1000
    capture_ns: int = 20_000
    baseline_start_ns: int | None = None  # relative to the scope trigger
    baseline_stop_ns: int | None = None
    signal_start_ns: int | None = None  # relative to laser readout ON, not trigger
    signal_stop_ns: int | None = None
    reference_start_ns: int | None = None
    reference_stop_ns: int | None = None
    settling_s: float = 0.02
    timings_verified: bool = False
    dark_ns: int | None = None
    mw_delay_ns: int = 1_000  # from laser OFF to the first microwave pulse
    reference_origin: str | None = None
    scope_scale_v_div: float | None = None
    scope_offset_v: float = 0.0
    axis_spacing: str = "linear"
    frequency_grid_hz: tuple[float, ...] | None = None

    def __post_init__(self):
        fixed_dark = self.mode in FIXED_DARK_MODES
        dark = self.dark_ns
        if fixed_dark and dark is None:
            dark = 5_000 if self.mode == "RABI" else 3_000
            object.__setattr__(self, "dark_ns", dark)
        # Older profiles specify both reference offsets relative to the readout.
        explicit_reference = self.reference_start_ns is not None or self.reference_stop_ns is not None
        late_reference = self.reference_origin == "readout" or (self.reference_origin is None and explicit_reference)
        capture_end = (self.reference_stop_ns or 10000) if late_reference else (self.signal_stop_ns or 1050)
        lead = self.trigger_lead_ns
        if lead is None:
            # Start acquisition before laser OFF when the whole dark interval
            # and subsequent readout can fit in the oscilloscope record.
            lead = 500
            if fixed_dark and type(dark) is int and type(self.capture_ns) is int and type(capture_end) is int:
                if 400 + dark + capture_end <= 0.9 * self.capture_ns:
                    lead = dark + 400
            object.__setattr__(self, "trigger_lead_ns", lead)
        origin = self.reference_origin
        if origin is None:
            early = fixed_dark and not late_reference and type(lead) is int and type(dark) is int and lead >= dark
            origin = "laser_off" if early else "readout"
            object.__setattr__(self, "reference_origin", origin)
        reference = (-1400, -600) if origin == "laser_off" else (5000, 10000)
        baseline = (lead - 400, lead - 100) if fixed_dark and type(lead) is int and lead >= 500 else (0, 200)
        for name, value in (("pi_ns", 1000 if self.mode == "PULSED_ODMR" else 100),
                            ("initialization_ns", 3_000_000 if fixed_dark else 2_000_000),
                            ("baseline_start_ns", baseline[0]), ("baseline_stop_ns", baseline[1]),
                            ("signal_start_ns", 700), ("signal_stop_ns", 1050),
                            ("reference_start_ns", reference[0]), ("reference_stop_ns", reference[1])):
            if getattr(self, name) is None:
                object.__setattr__(self, name, value)
        if fixed_dark:
            object.__setattr__(self, "readout_ns", self.initialization_ns)

    def validate(self):
        if any(type(getattr(self,key)) is not int for key in ('points','average_count','waveform_points')):
            raise ValueError("Punkty, uśrednienia i liczba próbek muszą być całkowite.")
        if self.mode not in ("T1", "T2", "PULSED_ODMR", "RABI"):
            raise ValueError("Nieznany tryb impulsowy.")
        if self.axis_spacing not in ("linear","log") or (self.axis_spacing=="log" and self.mode not in ("T1","T2")):
            raise ValueError("Logarytmiczna oś czasu jest dostępna dla T1 i T2.")
        if any(not math.isfinite(v) for v in (self.start, self.stop, self.frequency_hz, self.power_dbm,self.settling_s)):
            raise ValueError("Parametry muszą być skończonymi liczbami.")
        if not 2e9 <= self.frequency_hz <= 3e9 or not -50 <= self.power_dbm <= -10:
            raise ValueError("Przekroczono limity częstotliwości/mocy toru.")
        if self.scope_scale_v_div is not None and (not math.isfinite(self.scope_scale_v_div) or self.scope_scale_v_div <= 0):
            raise ValueError("Skala pionowa oscyloskopu musi być skończona i dodatnia.")
        if not math.isfinite(self.scope_offset_v):
            raise ValueError("Pozycja pionowa oscyloskopu musi być skończona.")
        if not self.start < self.stop or self.points < 2 or self.points > 1001:
            raise ValueError("Start musi być mniejszy od Stop; wymagane 2…1001 punktów.")
        if self.frequency_grid_hz is not None:
            from nv_lab.core.resonance_grid import validate_grid
            if self.mode != "PULSED_ODMR":
                raise ValueError("Siatka częstotliwości dotyczy tylko Pulsed ODMR.")
            validate_grid(self.frequency_grid_hz, self.start, self.stop, self.points)
        if self.mode == "PULSED_ODMR" and not 2e9 <= self.start < self.stop <= 3e9:
            raise ValueError("Zakres Pulsed ODMR: 2000…3000 MHz.")
        if self.mode == "RABI" and not 3 <= self.start < self.stop <= 1_000_000:
            raise ValueError("Szerokość impulsu Rabi musi rosnąć w zakresie 3…1000000 ns.")
        if self.mode in ("T1","T2") and self.start < max(self.guard_ns,self.trigger_lead_ns):
            raise ValueError("τ musi być co najmniej tak duże jak czas ochronny/wyprzedzenie triggera.")
        if self.mode=="T2" and (self.start<4*self.guard_ns+32 or self.guard_ns<self.trigger_lead_ns):
            raise ValueError("T2: czas ewolucji ≥4×guard+32 ns; guard przed laserem ≥wyprzedzenie triggera.")
        names = ("pi_ns","pi2_ns","initialization_ns","readout_ns","guard_ns","mw_delay_ns","trigger_lead_ns","trigger_ns",
                 "capture_ns","baseline_stop_ns","signal_stop_ns")
        if any(type(getattr(self,n)) is not int or getattr(self,n)<=0 for n in names):
            raise ValueError("Czasy muszą być dodatnimi całkowitymi ns.")
        if self.pi_ns < 3 or self.pi2_ns<3 or self.trigger_ns < 3 or self.guard_ns < 100:
            raise ValueError("π/trigger ≥3 ns, ochrona I/Q ≥100 ns; wymagana weryfikacja na sprzęcie.")
        if self.trigger_ns > self.trigger_lead_ns+self.readout_ns:
            raise ValueError("Trigger nie mieści się w cyklu odczytu.")
        if self.mw_delay_ns < self.guard_ns:
            raise ValueError("Odstęp od wyłączenia lasera do MW musi objąć czas przygotowania I/Q.")
        if self.mode in FIXED_DARK_MODES:
            if type(self.dark_ns) is not int or self.dark_ns <= 0:
                raise ValueError("Ciemna przerwa musi być dodatnią całkowitą liczbą ns.")
            if self.initialization_ns % 8 or self.dark_ns % 8:
                raise ValueError("Czasy lasera ON i ciemnej przerwy muszą być wielokrotnością 8 ns.")
            longest_pulse = round(self.stop) if self.mode == "RABI" else self.pi_ns
            if self.mw_delay_ns + longest_pulse + self.guard_ns > self.dark_ns:
                raise ValueError("Impuls MW z odstępami ochronnymi musi mieścić się w ciemnej przerwie.")
            if self.trigger_lead_ns > self.initialization_ns + self.dark_ns:
                raise ValueError("Trigger wypada przed początkiem sekwencji.")
            end_of_iq = ((self.mw_delay_ns + longest_pulse + self.guard_ns + 7) // 8) * 8
            baseline_from_laser_off = self.dark_ns - self.trigger_lead_ns + self.baseline_start_ns
            if baseline_from_laser_off < end_of_iq:
                raise ValueError("Okno tła musi przypadać po impulsie MW, przed ponownym włączeniem lasera.")
        if self.average_count not in SCOPE_AVERAGES:
            raise ValueError(f"Uśrednienia muszą być potęgą 2, z zakresu 1…{SCOPE_AVERAGES[-1]}.")
        if not 100 <= self.waveform_points <= 1000 or not 0 <= self.settling_s <= 10:
            raise ValueError("Niepoprawna liczba próbek/czas ustalania.")
        if not 0 <= self.baseline_start_ns < self.baseline_stop_ns < self.trigger_lead_ns:
            raise ValueError("Okno tła musi kończyć się przed laserem ON.")
        if not 0 <= self.signal_start_ns < self.signal_stop_ns <= self.readout_ns:
            raise ValueError("Okno sygnału musi mieścić się w odczycie lasera.")
        if self.reference_origin == "laser_off" and self.mode in FIXED_DARK_MODES:
            if not -self.initialization_ns <= self.reference_start_ns < self.reference_stop_ns <= 0:
                raise ValueError("Referencja przed laser OFF musi mieścić się w pompowaniu optycznym.")
        elif self.reference_origin == "readout":
            if not self.signal_stop_ns <= self.reference_start_ns < self.reference_stop_ns <= self.readout_ns:
                raise ValueError("Późna referencja musi przypadać po oknie sygnałowym w czasie odczytu.")
        else:
            raise ValueError("Referencja przed laser OFF wymaga Pulsed ODMR lub Rabi.")
        windows = self.integration_windows_ns()
        if any(start < -0.1*self.capture_ns or end > 0.9*self.capture_ns for start, end in windows.values()):
            raise ValueError("Okna integracji nie mieszczą się w odczycie/przebiegu.")
        if self.points*self.waveform_points*2 > 10_000_000:
            raise ValueError("Za dużo surowych próbek.")
        if self.mode in ('T1','T2','RABI') and self.stop-self.start < (self.points-1)*(2 if self.mode=='T2' else 1):
            raise ValueError("Za gęsty sweep dla rozdzielczości ns — punkty powtarzałyby się.")
        if self.axis_spacing=="log":
            values=self._axis_values()
            if any(a>=b for a,b in zip(values,values[1:])):
                raise ValueError("Za gęsta oś logarytmiczna dla rozdzielczości czasu.")

    def _axis_values(self):
        if self.frequency_grid_hz is not None:
            return list(self.frequency_grid_hz)
        if self.axis_spacing=="log":
            ratio=math.log(self.stop/self.start)
            values=[self.start*math.exp(ratio*i/(self.points-1)) for i in range(self.points)]
            values[-1]=self.stop
        else:
            values=[self.start+(self.stop-self.start)*i/(self.points-1) for i in range(self.points)]
        if self.mode=="T2":
            return [round(v/2)*2 for v in values]
        return [round(v) for v in values] if self.mode in ("T1", "RABI") else values

    def axis(self):
        self.validate()
        return self._axis_values()

    def integration_windows_ns(self):
        """Window endpoints on the scope's time axis, relative to D0."""
        lead = self.trigger_lead_ns
        reference_origin = lead - self.dark_ns if self.reference_origin == "laser_off" else lead
        return {"baseline": (self.baseline_start_ns, self.baseline_stop_ns),
                "signal": (lead+self.signal_start_ns, lead+self.signal_stop_ns),
                "reference": (reference_origin+self.reference_start_ns, reference_origin+self.reference_stop_ns)}

    def with_mw_near_readout(self):
        """Place the fixed π slot as late as the I/Q guard and dark baseline allow."""
        if self.mode != "PULSED_ODMR":
            raise ValueError("Ustawienie położenia stałego π dotyczy Pulsed ODMR.")
        baseline = self.dark_ns - self.trigger_lead_ns + self.baseline_start_ns
        latest_end = (baseline // 8) * 8
        candidate = replace(self, mw_delay_ns=latest_end - self.pi_ns - self.guard_ns)
        candidate.validate()
        return candidate


def compile_pulsed(config, x, with_pi, laser_active_high=False):
    config.validate()
    if config.mode=="T2":
        return compile_echo(config,x,with_pi,laser_active_high)
    fixed_dark = config.mode in FIXED_DARK_MODES
    pi_start = config.initialization_ns + config.mw_delay_ns
    mw_duration = round(x) if config.mode == "RABI" else config.pi_ns
    pi_end=pi_start+mw_duration
    if fixed_dark:
        readout_start = config.initialization_ns + config.dark_ns
    else:
        if int(x) < max(config.guard_ns, config.trigger_lead_ns):
            raise ValueError("Za krótkie τ/przerwa przed odczytem.")
        readout_start = pi_end + int(x)
    trigger_start=readout_start-config.trigger_lead_ns
    # Explicitly pad with safe OFF levels to the hardware's 8 ns cycle boundary.
    unpadded=readout_start+config.readout_ns
    duration=((unpadded+7)//8)*8
    laser_on=int(laser_active_high)
    channels={
        "laser":_pattern_from_intervals(duration,[(0,config.initialization_ns),(readout_start,unpadded)],1-laser_on,laser_on),
        "mw_gate":_pattern_from_intervals(duration,[(pi_start,pi_end)] if with_pi else [],0,1),
        "scope_trigger":_pattern_from_intervals(duration,[(trigger_start,trigger_start+config.trigger_ns)],0,1),
    }
    # I/Q guard copied in intent from legacy: prepare analog I before the digital MW gate.
    i_start=((pi_start-config.guard_ns)//8)*8
    i_end=min(((pi_end+config.guard_ns+7)//8)*8,(readout_start//8)*8)
    analog=_pattern_from_intervals(duration,[(i_start,i_end)] if with_pi else [],0,1)
    channels["iq_i"]=[(dt,0.5*level) for dt,level in analog]
    channels["iq_q"]=[(duration,0.0)]
    return CompiledSequence(duration,channels,{"mode":config.mode,"x":x,"with_pi":with_pi,
        "tau_ns":readout_start-pi_end,"pi_start_ns":pi_start,"pi_end_ns":pi_end,"readout_start_ns":readout_start,
        "trigger_start_ns":trigger_start,"padding_ns":duration-unpadded,
        "laser_active_high":laser_active_high,
        "laser_off_ns":config.initialization_ns,
        "dark_ns":readout_start-config.initialization_ns,
        "timing_origin":"fixed laser-off interval" if fixed_dark else "explicit init → guard → π slot → τ → readout"},
        initial_prefix_ns=min(trigger_start, config.initialization_ns)//8*8 if fixed_dark else 0,
        repeat_period_ns=readout_start if fixed_dark else None)


def compile_echo(config,x,signal_phase,laser_active_high=False):
    """Hahn echo; x=total free evolution, final π/2 phase cycle 0°/180°."""
    half=round(x/2)
    first=config.initialization_ns+config.mw_delay_ns
    middle=first+config.pi2_ns+half
    last=middle+config.pi_ns+half
    end=last+config.pi2_ns
    readout=end+config.guard_ns
    unpadded=readout+config.readout_ns
    duration=((unpadded+7)//8)*8
    on=int(laser_active_high)
    early_end=((middle+config.pi_ns+config.guard_ns+7)//8)*8
    final_start=((last-config.guard_ns)//8)*8
    if early_end>final_start:
        raise ValueError("T2: za mała przerwa na zmianę fazy I/Q.")
    final_end=min(((end+config.guard_ns+7)//8)*8,(readout//8)*8)
    analog=[];cursor=0
    for start,stop,level in (((first-config.guard_ns)//8*8,early_end,.5),
        (final_start,final_end,.5 if signal_phase else -.5)):
        if start>cursor:analog.append((start-cursor,0.0))
        if stop>start:analog.append((stop-start,level))
        cursor=stop
    if cursor<duration:analog.append((duration-cursor,0.0))
    channels={
        "laser":_pattern_from_intervals(duration,[(0,config.initialization_ns),(readout,unpadded)],1-on,on),
        "mw_gate":_pattern_from_intervals(duration,[(first,first+config.pi2_ns),
            (middle,middle+config.pi_ns),(last,end)],0,1),
        "scope_trigger":_pattern_from_intervals(duration,[(readout-config.trigger_lead_ns,
            readout-config.trigger_lead_ns+config.trigger_ns)],0,1),
        "iq_i":analog,"iq_q":[(duration,0.0)]}
    return CompiledSequence(duration,channels,{"mode":"T2","x":2*half,"tau_ns":2*half,
        "half_evolution_ns":half,"final_phase_deg":0 if signal_phase else 180,
        "readout_start_ns":readout,"trigger_start_ns":readout-config.trigger_lead_ns,
        "mw_intervals_ns":[[first,first+config.pi2_ns],[middle,middle+config.pi_ns],[last,end]],
        "padding_ns":duration-unpadded,"laser_active_high":laser_active_high,
        "timing_origin":"Hahn echo; x=total free evolution excluding pulses"})


def window_means(trace: Waveform, config):
    trace.validate()
    def mean_in(start_ns,stop_ns):
        end_s = trace.t0_s + (len(trace.samples_v) - 0.5) * trace.dt_s
        if start_ns*1e-9 < trace.t0_s - 0.5*trace.dt_s or stop_ns*1e-9 > end_s:
            raise ValueError("Brakuje próbek z całego okna integracji. Sprawdź położenie triggera i zakres czasu.")
        values=[v for i,v in enumerate(trace.samples_v)
                if start_ns*1e-9 <= trace.t0_s+i*trace.dt_s < stop_ns*1e-9]
        if len(values)<3:
            raise ValueError("Za mało próbek w oknie integracji. Skróć zakres czasu lub zwiększ próbkowanie.")
        return fmean(values)
    windows = config.integration_windows_ns()
    baseline=mean_in(*windows['baseline'])
    signal=mean_in(*windows['signal'])
    reference=mean_in(*windows['reference'])
    if abs(reference-baseline)<1e-9:
        raise ValueError("Referencja po odjęciu tła jest bliska zeru.")
    return {"baseline_v":baseline,"signal_v":signal,"reference_v":reference,
            "signal_area_v_s":(signal-baseline)*(config.signal_stop_ns-config.signal_start_ns)*1e-9,
            "ratio":(signal-baseline)/(reference-baseline)}


@dataclass
class PulsedPoint:
    index: int
    x: float
    frequency_hz: float
    reference_ratio: float
    signal_ratio: float
    difference: float
    reference_windows: dict
    signal_windows: dict
    reference_trace: Waveform
    signal_trace: Waveform
    sequences: dict

    @property
    def contrast(self):
        return paired_contrast(self.reference_ratio, self.signal_ratio)


@dataclass
class PulsedRun:
    run_id: str
    simulated: bool
    config: dict
    station: dict
    started_utc: str
    state: str="RUNNING"
    ended_utc: str | None=None
    error: str | None=None
    identities: dict=field(default_factory=dict)
    cleanup_errors: list[str]=field(default_factory=list)
    storage_errors: list[str]=field(default_factory=list)
    points: list[PulsedPoint]=field(default_factory=list)
    coil_snapshot: dict | None = None

    def document(self):
        document = {"schema":"nv-lab.pulsed.v1","provenance":"SYNTHETIC SIMULATION — NOT AN EXPERIMENT"
                if self.simulated else "HARDWARE ACQUISITION — REQUIRES LAB VALIDATION",
                "units":{"x":"Hz" if self.config["mode"]=="PULSED_ODMR" else "ns","voltage":"V","time":"s"},**asdict(self)}
        if self.config["mode"] in FIXED_DARK_MODES:
            document["units"]["contrast"] = "fraction"
            for record, point in zip(document["points"], self.points):
                record["contrast_fraction"] = point.contrast
        return document
