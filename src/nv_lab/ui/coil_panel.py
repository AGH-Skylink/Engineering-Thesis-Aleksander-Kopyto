"""Three independent HMP4040 coil controls with measured voltage and current."""

from contextlib import closing
from dataclasses import asdict, replace
from datetime import datetime, timezone
import math

from PySide6.QtCore import QThread, QTimer, Signal
from PySide6.QtWidgets import (QComboBox, QDoubleSpinBox, QFrame, QGridLayout, QHBoxLayout,
                               QLabel, QMessageBox, QPushButton, QScrollArea, QVBoxLayout, QWidget)

from nv_lab.core.magnetics import coil_field_mt
from nv_lab.hardware.hmp4040 import (MAX_COIL_CURRENT_A, MAX_COIL_RESISTANCE_OHM,
                                    discover_hmp, open_hmp, resistance_limit_reached)
from nv_lab.hardware.simulators import SimHMP4040


class SupplyWorker(QThread):
    completed = Signal(object)
    failed = Signal(str)

    def __init__(self, station, settings, simulated, simulator, action, targets, parent=None):
        super().__init__(parent)
        self.station, self.settings, self.simulated = station, settings, simulated
        self.simulator, self.action, self.targets = simulator, action, targets

    def _operate(self, supply, identity):
        error = None
        try:
            if self.action == "apply":
                for channel, current, voltage in self.targets:
                    if channel not in self.settings.active_channels or current > self.settings.safe_current_limit_a or voltage > self.settings.max_voltage_v:
                        raise ValueError("Kanał, prąd lub napięcie wykracza poza ustawienia podłączonej cewki.")
                    supply.apply(channel, current, voltage)
            elif self.action == "enable":
                channel, current, voltage = self.targets[0]
                if channel not in self.settings.active_channels or current > self.settings.safe_current_limit_a or voltage > self.settings.max_voltage_v:
                    raise ValueError("Kanał, prąd lub napięcie wykracza poza ustawienia podłączonej cewki.")
                setting = supply.apply(channel, current, voltage)
                if setting.current_limit_a > self.settings.safe_current_limit_a or setting.voltage_limit_v > self.settings.max_voltage_v:
                    raise RuntimeError("HMP4040: nastawa przekracza limit cewki.")
                state = supply.set_output(channel, True)
                if abs(state.current_a) > MAX_COIL_CURRENT_A or state.current_limit_a > self.settings.safe_current_limit_a or state.voltage_limit_v > self.settings.max_voltage_v:
                    supply.set_output(channel, False)
                    raise RuntimeError("HMP4040: przekroczono limit prądu. Cewka wyłączona.")
            elif self.action == "disable":
                supply.set_output(self.targets[0], False)
            elif self.action == "off":
                supply.disable_coils(self.settings.active_channels)
        except Exception as exc:
            error = str(exc)
        try:
            states = [supply.read_state(channel) for channel in self.settings.channels]
            for index, state in enumerate(states):
                if not state.enabled or state.channel not in self.settings.active_channels:
                    continue
                if (state.channel == 4 or self.settings.resistance_ohm is not None) and resistance_limit_reached(state):
                    states[index] = supply.set_output(state.channel, False)
                    error = f"CH{state.channel}: osiągnięto próg {MAX_COIL_RESISTANCE_OHM:.3f} Ω. Cewka wyłączona."
                elif (abs(state.current_a) > MAX_COIL_CURRENT_A or state.current_limit_a > self.settings.safe_current_limit_a or state.voltage_limit_v > self.settings.max_voltage_v):
                    states[index] = supply.set_output(state.channel, False)
                    error = f"CH{state.channel}: przekroczono limit prądu. Cewka wyłączona."
        except Exception as exc:
            raise RuntimeError(f"{error + ' | ' if error else ''}Odczyt HMP4040: {exc}") from exc
        return {"identity": identity, "states": states, "error": error}

    def run(self):
        try:
            if self.simulated:
                result = self._operate(self.simulator, self.simulator.identify())
            else:
                import pyvisa
                with closing(pyvisa.ResourceManager(self.station.backend)) as manager:
                    if self.action == "discover":
                        result = {"devices": discover_hmp(manager, self.settings,
                                                           (self.station.scope_address, self.station.sg_address))}
                    else:
                        supply, identity = open_hmp(manager, self.settings, self.station.timeout_s)
                        with closing(supply):
                            result = self._operate(supply, identity)
            self.completed.emit(result)
        except Exception as exc:
            self.failed.emit(str(exc))


def _setpoint(maximum, decimals, step, unit):
    box = QDoubleSpinBox()
    box.setRange(0, maximum)
    box.setDecimals(decimals)
    box.setSingleStep(step)
    box.setSuffix(f" {unit}")
    box.setKeyboardTracking(False)
    box.setProperty("keepArrows", True)
    return box


class CoilsPanel(QWidget):
    settings_changed = Signal(object)
    busy_changed = Signal(bool)

    def __init__(self, station, settings, simulated, parent=None):
        super().__init__(parent)
        self.station, self.settings, self.simulated = station, settings, simulated
        self.simulator = SimHMP4040(settings.resistance_ohm or (.81 if 4 in settings.active_channels else 100.))
        self.worker = None
        self.connected = False
        self.readings = []
        self.hardware_readings = []
        self.read_at = None
        self.measurement_running = False
        self.closing = False
        self.disconnect_after_off = False
        self.poll = QTimer(self)
        self.poll.setInterval(3000)
        self.poll.timeout.connect(self._poll)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        body = QWidget()
        column = QVBoxLayout(body)
        column.setContentsMargins(0, 0, 2, 0)
        title = QLabel("Zasilacz cewek · HMP4040")
        title.setStyleSheet("font-size: 15px; font-weight: 600; color: #24395b;")
        layout.addWidget(title)
        self.status = QLabel()
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.address = QComboBox()
        self.address.setEditable(True)
        self.address.lineEdit().setPlaceholderText("Adres VISA / IP HMP4040")
        self.address.setEditText("SIM::HMP4040" if simulated else settings.address)
        layout.addWidget(self.address)
        controls = QHBoxLayout()
        self.discover_button = QPushButton("Wykryj")
        self.connect_button = QPushButton("Połącz")
        self.refresh_button = QPushButton("Odczytaj")
        controls.addWidget(self.discover_button)
        controls.addWidget(self.connect_button)
        controls.addWidget(self.refresh_button)
        layout.addLayout(controls)
        self.axis_labels, self.current_fields, self.voltage_fields = [], [], []
        self.readback_labels, self.output_buttons = [], []
        for i, axis in enumerate("XYZ"):
            card = QFrame()
            card.setObjectName("coilCard")
            card.setStyleSheet("QFrame#coilCard { background:white; border: 1px solid #d5deeb; border-radius: 6px; }"
                               "QFrame#coilCard QLabel { background: white; }"
                               "QFrame#coilCard QPushButton { padding: 6px 12px; }"
                               "QFrame#coilCard QDoubleSpinBox { min-height: 28px; }")
            grid = QGridLayout(card)
            grid.setContentsMargins(10, 6, 10, 6)
            grid.setHorizontalSpacing(8)
            grid.setVerticalSpacing(4)
            label = QLabel(f"Cewka {axis} · CH{settings.channels[i]}")
            label.setStyleSheet("font-weight:600; color:#24395b; background:white;")
            output = QPushButton("Włącz")
            output.setMinimumWidth(84)
            grid.addWidget(label, 0, 0)
            grid.addWidget(output, 0, 1)
            grid.addWidget(QLabel("Prąd zadany / limit"), 1, 0)
            grid.addWidget(QLabel("Limit napięcia"), 1, 1)
            current, voltage = _setpoint(settings.safe_current_limit_a, 4, .01, "A"), _setpoint(settings.max_voltage_v, 3, .1, "V")
            grid.addWidget(current, 2, 0)
            grid.addWidget(voltage, 2, 1)
            readback = QLabel("Odczyt — A · — V")
            readback.setStyleSheet("background:white; color:#405577;")
            grid.addWidget(readback, 3, 0, 1, 2)
            column.addWidget(card)
            self.axis_labels.append(label)
            self.current_fields.append(current)
            self.voltage_fields.append(voltage)
            self.readback_labels.append(readback)
            self.output_buttons.append(output)
            output.clicked.connect(lambda checked=False, index=i: self.toggle_coil(index))
        column.addStretch()
        scroll.setWidget(body)
        layout.addWidget(scroll, 1)
        actions = QHBoxLayout()
        self.apply_button = QPushButton("Ustaw prądy")
        self.all_off_button = QPushButton("Wyłącz cewki")
        self.all_off_button.setObjectName("stop")
        actions.addWidget(self.apply_button)
        actions.addWidget(self.all_off_button)
        layout.addLayout(actions)
        self.field_label = QLabel()
        self.field_label.setWordWrap(True)
        layout.addWidget(self.field_label)
        self.discover_button.clicked.connect(lambda: self._start("discover"))
        self.connect_button.clicked.connect(self.toggle_connection)
        self.refresh_button.clicked.connect(lambda: self._start("read"))
        self.apply_button.clicked.connect(self.apply_targets)
        self.all_off_button.clicked.connect(lambda: self._start("off"))
        self.address.currentTextChanged.connect(self._address_edited)
        self._reset_display()

    @property
    def busy(self):
        return self.worker is not None

    def configure(self, station, settings, simulated):
        changed = (settings != self.settings or station.backend != self.station.backend or simulated != self.simulated)
        self.station, self.settings, self.simulated = station, settings, simulated
        if not changed:
            return
        self.address.blockSignals(True)
        self.address.setEditText("SIM::HMP4040" if simulated else settings.address)
        self.address.blockSignals(False)
        for index, label in enumerate(self.axis_labels):
            label.setText(f"Cewka {'XYZ'[index]} · CH{settings.channels[index]}")
            self.current_fields[index].setMaximum(settings.safe_current_limit_a)
            self.voltage_fields[index].setMaximum(settings.max_voltage_v)
        self._reset_display()

    def _reset_display(self):
        self.connected = False
        self.readings = []
        self.read_at = None
        self.poll.stop()
        self.connect_button.setText("Połącz")
        text = "Symulator HMP4040" if self.simulated else "Zasilacz: brak połączenia"
        if any(state.enabled for state in self.hardware_readings):
            text += " · ostatni odczyt sprzętu wskazywał aktywne wyjścia"
        self.status.setText(text)
        for label in self.readback_labels:
            label.setText("Odczyt — A · — V")
            label.setStyleSheet("background:white; color:#405577;")
        for button in self.output_buttons:
            button.setText("Włącz")
        self._show_field()
        self._refresh_controls()

    def _address_edited(self, *_):
        if self.connected and not self.simulated and self.address.currentText().strip() != self.settings.address:
            self._reset_display()
        self._refresh_controls()

    def _refresh_controls(self):
        free = not self.busy
        ready = free and self.connected
        mutable = ready and not self.measurement_running
        has_address = self.simulated or bool(self.address.currentText().strip())
        self.address.setEnabled(free and not self.simulated and not self.connected)
        self.connect_button.setEnabled(free and has_address and not self.measurement_running)
        self.discover_button.setEnabled(free and not self.simulated and not self.connected and not self.measurement_running)
        self.refresh_button.setEnabled(ready and not self.measurement_running)
        self.apply_button.setEnabled(mutable)
        self.all_off_button.setEnabled(free and has_address and not self.measurement_running)
        for index, channel in enumerate(self.settings.channels):
            active = channel in self.settings.active_channels
            for field in (self.current_fields[index], self.voltage_fields[index], self.output_buttons[index]):
                field.setEnabled(mutable and active)

    def set_measurement_running(self, running):
        self.measurement_running = running
        if running:
            self.poll.stop()
        elif self.connected and (self.isVisible() or self._active_output()):
            self.poll.start()
        self._refresh_controls()

    def toggle_connection(self):
        if self.connected:
            if any(state.enabled and state.channel in self.settings.active_channels for state in self.readings):
                self.disconnect_after_off = True
                self._start("off")
            else:
                self._reset_display()
        else:
            self._start("connect")

    def apply_targets(self):
        targets = [(channel, current.value(), voltage.value()) for channel, current, voltage in
                   zip(self.settings.channels, self.current_fields, self.voltage_fields) if channel in self.settings.active_channels]
        self._start("apply", targets)

    def toggle_coil(self, index):
        if not self.connected or len(self.readings) != 3:
            return
        channel = self.settings.channels[index]
        if channel not in self.settings.active_channels:
            return
        if self.readings[index].enabled:
            self._start("disable", [channel])
        else:
            self._start("enable", [(channel, self.current_fields[index].value(), self.voltage_fields[index].value())])

    def _start(self, action, targets=()):
        if self.busy or self.measurement_running or (action in ("enable", "apply", "disable") and
                         (self.measurement_running or not self.connected)):
            return
        address = self.address.currentText().strip()
        settings = self.settings if self.simulated else replace(self.settings, address=address)
        self.worker = SupplyWorker(self.station, settings, self.simulated, self.simulator, action, targets, self)
        self.worker.completed.connect(self._completed)
        self.worker.failed.connect(self._failed)
        self.worker.finished.connect(self._finished)
        self._refresh_controls()
        self.busy_changed.emit(True)
        self.worker.start()

    def _completed(self, result):
        if "devices" in result:
            devices = result["devices"]
            self.address.blockSignals(True)
            old_address = self.address.currentText()
            self.address.clear()
            self.address.addItems([address for address, _ in devices])
            self.address.setEditText(devices[0][0] if devices else old_address)
            self.address.blockSignals(False)
            self.status.setText(f"Wykryto {len(devices)} HMP4040. Wybierz adres i połącz." if devices
                                else "Nie znaleziono HMP4040 przez VISA ani HO720. Podaj adres FTDI, LAN lub COM.")
            return
        self.readings = result["states"]
        if not self.simulated:
            self.hardware_readings = self.readings
        self.read_at = datetime.now(timezone.utc).isoformat()
        new_connection = not self.connected
        self.connected = True
        self.connect_button.setText("Rozłącz")
        if new_connection and not self.simulated:
            self.settings = self.worker.settings
            self.settings_changed.emit(self.settings)
        for index, state in enumerate(self.readings):
            if new_connection or self.worker.action in ("apply", "enable"):
                self.current_fields[index].setValue(state.current_limit_a)
                self.voltage_fields[index].setValue(state.voltage_limit_v)
            mode = "WŁ" if state.enabled else "WYŁ"
            if state.channel not in self.settings.active_channels:
                mode += " · nieprzypisana cewka"
            self.readback_labels[index].setText(f"{mode} · odczyt {state.current_a:.4f} A · {state.voltage_v:.3f} V")
            self.readback_labels[index].setStyleSheet(f"background:white; color:{'#147751' if state.enabled else '#405577'};")
            self.output_buttons[index].setText("Wyłącz" if state.enabled else "Włącz")
        message = result.get("error")
        self.status.setText(f"Błąd nastawy — {message}" if message else result["identity"])
        self._show_field()
        if self.closing and any(state.enabled and state.channel in self.settings.active_channels for state in self.readings):
            self.closing = False
            QMessageBox.warning(self,"HMP4040", "Cewka nadal jest włączona. Wyłącz ją i ponownie zamknij program.")
        if self.disconnect_after_off:
            self.disconnect_after_off = False
            if not message and all(not state.enabled for state in self.readings if state.channel in self.settings.active_channels):
                self._reset_display()
                return
        if self.isVisible() or self._active_output():
            self.poll.start()

    def _failed(self, message):
        self.disconnect_after_off = False
        if self.closing:
            self.closing = False
            QMessageBox.warning(self,"HMP4040", f"Brak potwierdzenia OFF cewki. {message}")
        self._reset_display()
        active = " · ostatni odczyt sprzętu wskazywał aktywne wyjścia" if any(state.enabled for state in self.hardware_readings) else ""
        self.status.setText(f"HMP4040: {message}{active}")

    def _finished(self):
        worker, self.worker = self.worker, None
        worker.deleteLater()
        self._refresh_controls()
        self.busy_changed.emit(False)
        if self.closing:
            QTimer.singleShot(0, self.window().close)

    def _active_output(self):
        return any(s.enabled and s.channel in self.settings.active_channels for s in self.readings)

    def _poll(self):
        if self.connected and (self.isVisible() or self._active_output()) and not self.measurement_running:
            self._start("read")

    def _show_field(self):
        matrix = self.settings.calibration_mt_per_a
        if matrix is None and self.settings.geometry_factor_mt_per_a is not None and len(self.settings.active_channels) == 1:
            channel = self.settings.active_channels[0]
            factor = self.settings.geometry_factor_mt_per_a
            text = f"Model cewki CH{channel} · {factor:.4f} mT/A"
            if self.settings.resistance_ohm is not None:
                text += f" · R odn. {self.settings.resistance_ohm:.3f} Ω · odcięcie {MAX_COIL_RESISTANCE_OHM:.3f} Ω"
            reading = next((state for state in self.readings if state.channel == channel), None)
            if reading is not None:
                text += f"\nPole w środku cewki ≈ {reading.current_a*factor:.4f} mT"
            method=self.settings.odmr_magnitude_method or "ODMR"
            for name, measured in (("Przyrost projekcji B∥ (ODMR)",self.settings.odmr_projection_factor_mt_per_a),
                                   (f"Przyrost modułu |B| ({method})",self.settings.odmr_magnitude_factor_mt_per_a)):
                if measured is not None:
                    text += f"\n{name}: {measured:.4f} mT/A"
                    if reading is not None:
                        text += f" · {reading.current_a*measured:.4f} mT"
            self.field_label.setText(text)
        elif matrix is None:
            self.field_label.setText("Macierz mT/A — kalibracja w Ustawieniach.")
        elif len(self.readings) == 3:
            field = coil_field_mt(matrix, [r.current_a for r in self.readings])
            self.field_label.setText("Pole cewek z kalibracji\n" + " · ".join(f"B{a} {b:+.4f} mT" for a,b in zip("xyz", field))
                                     + f"\n|B| {math.sqrt(sum(b*b for b in field)):.4f} mT")
        else:
            self.field_label.setText("Oczekiwanie na odczyt trzech prądów.")

    def snapshot(self):
        if not self.connected or not self.readings:
            return None
        return {"read_at_utc": self.read_at, "simulated": self.simulated,
                "settings": asdict(self.settings), "channels": [asdict(state) for state in self.readings]}

    def showEvent(self, event):
        super().showEvent(event)
        if self.connected and not self.measurement_running:
            self.poll.start()

    def hideEvent(self, event):
        if not self._active_output():
            self.poll.stop()
        super().hideEvent(event)

    def request_close(self):
        self.poll.stop()
        if self.busy:
            self.closing = True
            return False
        if self.simulated:
            self.simulator.disable_coils(self.settings.active_channels)
        elif not self.closing and any(state.enabled and state.channel in self.settings.active_channels for state in self.hardware_readings):
            self.closing = True
            self._start("off")
            return False
        return True
