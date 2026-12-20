"""Real CW station; lazy dependencies, no hardware access at module import."""
from nv_lab.hardware.dsox2014a import InfiniiVisionScope


class PulseStreamerGate:
    def __init__(self, device, config):
        self.device, self.config = device, config

    def constant(self, laser_on, mw_on):
        levels = {
            self.config.laser_channel: self.config.laser_active_high if laser_on else not self.config.laser_active_high,
            self.config.mw_channel: self.config.mw_active_high if mw_on else not self.config.mw_active_high,
        }
        # Legacy path: external I/Q, I=A0=0.5 V when MW is ON, Q=A1=0 V.
        i_voltage = 0.5 if self.config.sg_iq and mw_on else 0.0
        self.device.constant(([channel for channel, high in levels.items() if high], i_voltage, 0.0))

    def close(self):
        self.constant(False, False)

    def stream_pulsed(self, sequence, repeats):
        from pulsestreamer import TriggerStart, TriggerRearm
        seq=self.device.createSequence()
        prefix = sequence.initial_prefix_ns
        period = sequence.repeat_period_ns

        def phase_pattern(pattern):
            if period is None or repeats == 1:
                return pattern
            head, body, tail = [], [], []
            boundaries = ((0, prefix, head), (prefix, prefix + period, body),
                          (prefix + period, sequence.duration_ns, tail))
            cursor = 0
            for duration, level in pattern:
                end = cursor + duration
                for start, stop, segment in boundaries:
                    overlap = min(end, stop) - max(cursor, start)
                    if overlap > 0:
                        segment.append((overlap, level))
                cursor = end
            return head + body * repeats + tail

        mapping={"laser":self.config.laser_channel,"mw_gate":self.config.mw_channel,
                 "scope_trigger":self.config.trigger_channel}
        for name,channel in mapping.items():
            pattern=sequence.channels[name]
            if name=="mw_gate" and not self.config.mw_active_high:
                pattern=[(dt,1-level) for dt,level in pattern]
            seq.setDigital(channel,phase_pattern(pattern))
        for channel,name in ((0,"iq_i"),(1,"iq_q")):
            pattern = sequence.channels[name] if self.config.sg_iq else [(sequence.duration_ns, 0)]
            seq.setAnalog(channel,phase_pattern(pattern))
        self.device.setTrigger(TriggerStart.IMMEDIATE,TriggerRearm.MANUAL)
        final_high=[]
        if not self.config.laser_active_high:final_high.append(self.config.laser_channel)
        if not self.config.mw_active_high:final_high.append(self.config.mw_channel)
        self.device.stream(seq,1 if period is not None else repeats,final=(final_high,0,0))

    def has_finished(self):
        return self.device.hasFinished()


class RealStation:
    simulated = False

    def __init__(self, config, *, monitor_channels=()):
        self.config = config
        self.monitor_channels = monitor_channels
        self.manager = self.rf = self.scope = self.pulse = None
        self.identities = {}
        self.open_attempted = False

    def open(self):
        self.config.validate(simulated=False)
        self.open_attempted = True
        import pyvisa
        from pulsestreamer import PulseStreamer
        from nv_lab.hardware.sg386 import open_sg386
        timeout_ms = round(self.config.timeout_s * 1000)
        self.manager = pyvisa.ResourceManager(self.config.backend)
        self.rf, identity = open_sg386(self.manager, self.config.sg_address, self.config.timeout_s)
        self.identities["sg386"] = identity
        self.rf.cw_iq_mode = self.config.sg_iq
        self.rf.disable_output()
        # Bind the gate before identification so shutdown can blank a partially opened PS.
        # Vendor 2.1 client has a fixed 10 s HTTP timeout; no timeout constructor argument.
        device = PulseStreamer(self.config.pulse_address.strip())
        self.pulse = PulseStreamerGate(device, self.config)
        device.setSquareWave125MHz([])
        self.pulse.constant(False, False)
        self.identities["pulse_streamer"] = {
            "serial": device.getSerial(), "firmware": device.getFirmwareVersion()}
        resource = self.manager.open_resource(self.config.scope_address.strip(), open_timeout=timeout_ms)
        resource.timeout = timeout_ms
        self.scope = InfiniiVisionScope(resource, self.config.scope_channel,
                                       monitor_channels=self.monitor_channels)
        self.identities["scope"] = self.scope.identify()
        self.identities["laser"] = "External TTL gate; model not identified, no laser-current API"

    def shutdown(self):
        errors = []
        if self.open_attempted:
            if self.rf is None:
                errors.append("Brak połączenia SG386 — nie potwierdzono RF OFF.")
            if self.pulse is None:
                errors.append("Brak połączenia Pulse Streamera — nie potwierdzono laser/MW OFF.")
        actions = []
        if self.rf is not None:
            actions.append(("SG386 RF OFF", self.rf.disable_output))
        if self.pulse is not None:
            actions.append(("Laser OFF / MW gate OFF", lambda: self.pulse.constant(False, False)))
        for name, device in (("scope", self.scope), ("SG386", self.rf), ("VISA", self.manager)):
            if device is not None:
                actions.append((f"close {name}", device.close))
        for name, action in actions:
            try:
                action()
            except Exception as exc:
                errors.append(f"{name}: {exc}")
        return errors
