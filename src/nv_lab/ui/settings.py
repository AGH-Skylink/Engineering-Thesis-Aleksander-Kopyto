"""Explicit connection and channel settings; opening this dialog never contacts hardware."""
from dataclasses import replace
from pathlib import Path

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox,
    QDoubleSpinBox, QFormLayout, QLabel, QLineEdit, QMessageBox, QSpinBox,
    QTabWidget, QVBoxLayout, QWidget, QAbstractSpinBox, QTableWidget, QHeaderView)

from nv_lab.hardware.hmp4040 import CoilSettings, MAX_COIL_SETPOINT_A


class SettingsPanel(QWidget):
    saved = Signal(object, object, object)
    cancelled = Signal()

    def __init__(self, config, output_dir, coil_settings=None, parent=None):
        super().__init__(parent)
        self.config = config
        self.output_dir = output_dir
        self.coil_settings = coil_settings or CoilSettings()
        layout = QVBoxLayout(self)
        tabs = QTabWidget()
        self.tabs = tabs
        layout.addWidget(tabs)
        connections = QWidget()
        form = QFormLayout(connections)
        self.backend = QComboBox()
        self.backend.addItem("Python VISA (@py) — TCP/IP, USB przez libusb", "@py")
        self.backend.addItem("NI / Keysight VISA — systemowy", "")
        self.backend.setCurrentIndex(0 if config.backend else 1)
        form.addRow("Biblioteka VISA", self.backend)
        self.sg = QLineEdit(config.sg_address)
        self.scope = QLineEdit(config.scope_address)
        self.scope.setPlaceholderText("USB0::…::INSTR lub TCPIP0::…::INSTR")
        self.pulse = QLineEdit(config.pulse_address)
        form.addRow("SRS SG386", self.sg)
        form.addRow("Oscyloskop DSO-X3034 (MY53160630)", self.scope)
        form.addRow("Pulse Streamer — IP", self.pulse)
        self.timeout = QDoubleSpinBox()
        self.timeout.setRange(0.5, 30)
        self.timeout.setValue(config.timeout_s)
        self.timeout.setSuffix(" s")
        form.addRow("Timeout VISA", self.timeout)
        self.directory = QLineEdit(str(output_dir))
        form.addRow("Katalog automatycznego zapisu", self.directory)
        note = QLabel("USB: jeśli używasz sterownika NI/Keysight, wybierz backend systemowy. "
                      "Backend @py wymaga PyUSB/libusb i zgodnego sterownika urządzenia. "
                      "Klient Pulse Streamera ma własny timeout HTTP 10 s. "
                      "Adres zasilacza i mapowanie cewek znajdziesz w zakładce Cewki / HMP4040.")
        note.setWordWrap(True)
        form.addRow(note)
        tabs.addTab(connections, "Połączenia i dane")

        mapping = QWidget()
        form = QFormLayout(mapping)
        self.channel = QSpinBox()
        self.channel.setRange(1, 4)
        self.channel.setValue(config.scope_channel)
        form.addRow("Fotodetektor — CH", self.channel)
        self.trigger_channel=QSpinBox();self.trigger_channel.setRange(1,4)
        self.trigger_channel.setValue(config.scope_trigger_channel)
        form.addRow("Trigger oscyloskopu — CH",self.trigger_channel)
        self.trigger_digital=QSpinBox();self.trigger_digital.setRange(0,7)
        self.trigger_digital.setValue(config.trigger_channel)
        form.addRow("Trigger z Pulse Streamera — D",self.trigger_digital)
        self.photodiode_polarity = QComboBox()
        self.photodiode_polarity.addItem("Napięcie rośnie przy oświetleniu", False)
        self.photodiode_polarity.addItem("Napięcie maleje przy oświetleniu", True)
        self.photodiode_polarity.setCurrentIndex(int(config.photodiode_inverted))
        form.addRow("Odpowiedź fotodiody", self.photodiode_polarity)
        self.laser = QSpinBox()
        self.laser.setRange(0, 7)
        self.laser.setValue(config.laser_channel)
        self.mw = QSpinBox()
        self.mw.setRange(0, 7)
        self.mw.setValue(config.mw_channel)
        form.addRow("AOM TB-3000 — kanał D", self.laser)
        form.addRow("Bramka MW — kanał D", self.mw)
        self.laser_high = QCheckBox("AOM: tor optyczny pomiaru otwarty przy HIGH")
        self.laser_high.setChecked(config.laser_active_high)
        self.mw_high = QCheckBox("Bramka MW ON = HIGH")
        self.mw_high.setChecked(config.mw_active_high)
        self.iq = QCheckBox("Zewnętrzne I/Q: A0 = 0,5 V przy MW ON, A1 = 0 V")
        self.iq.setChecked(config.sg_iq)
        form.addRow(self.laser_high)
        form.addRow(self.mw_high)
        form.addRow(self.iq)
        note = QLabel("Okablowanie stanowiska: D3 → AOM, D1 → przełącznik RF, D2 wolne. "
                      "D0 → CH1 (trigger), fotodioda → CH2, antena → CH3, MODULATION OUT generatora → CH4. "
                      "CW korzysta z AUTO trigger, bez impulsu D0. "
                      "Nieużywane wyjścia cyfrowe i Q są zerowane. "
                      "Przy STOP laser dostaje poziom OFF, RF jest wyłączane. "
                      "Nie zmieniamy prądu nieustalonego kontrolera lasera.")
        note.setWordWrap(True)
        form.addRow(note)
        tabs.addTab(mapping, "Kanały / I/Q")

        simulation = QWidget()
        form = QFormLayout(simulation)
        self.seed = QSpinBox()
        self.seed.setRange(0, 2_000_000_000)
        self.seed.setValue(config.simulation_seed)
        self.noise = QDoubleSpinBox()
        self.noise.setDecimals(4)
        self.noise.setRange(0, 100)
        self.noise.setSuffix(" mV")
        self.noise.setValue(config.simulation_noise_v * 1000)
        self.failure = QSpinBox()
        self.failure.setRange(0, 1000000)
        self.failure.setSpecialValueText("Bez awarii")
        self.failure.setValue(config.simulation_fail_after)
        form.addRow("Ziarno losowania", self.seed)
        form.addRow("Szum pojedynczej próbki", self.noise)
        form.addRow("Awaria od odczytu nr", self.failure)
        note = QLabel("Symulatory zachowują stan RF, bramki lasera, wyjść Pulse Streamera "
                      "i oscyloskopu. Awaria sprawdza STOP, zapis częściowy oraz cleanup. "
                      "Krzywa jest syntetyczna, nie stanowi modelu skalibrowanego stanowiska.")
        note.setWordWrap(True)
        form.addRow(note)
        tabs.addTab(simulation, "Symulator / awarie")

        coils = QWidget()
        form = QFormLayout(coils)
        self.hmp_address = QLineEdit()
        self.hmp_address.setPlaceholderText("FTDI::numer::INSTR, adres VISA lub IP HMP4040")
        form.addRow("Adres HMP4040", self.hmp_address)
        self.hmp_baud = QComboBox()
        for rate in (4800, 9600, 19200, 38400, 57600, 115200):
            self.hmp_baud.addItem(str(rate), rate)
        form.addRow("Baud (RS-232 / COM)", self.hmp_baud)
        self.hmp_handshake = QCheckBox("RS-232: RTS/CTS")
        form.addRow(self.hmp_handshake)
        self.coil_channels, self.coil_connected = [], []
        for axis in "XYZ":
            channel = QSpinBox()
            channel.setRange(1, 4)
            self.coil_channels.append(channel)
            form.addRow(f"Cewka {axis} — kanał HMP", channel)
            connected = QCheckBox(f"Cewka {axis} fizycznie podłączona")
            self.coil_connected.append(connected)
            form.addRow(connected)
        self.coil_max_current = QDoubleSpinBox()
        self.coil_max_current.setRange(.01, MAX_COIL_SETPOINT_A)
        self.coil_max_current.setDecimals(3)
        self.coil_max_current.setSuffix(" A")
        form.addRow("Maksymalny prąd cewek", self.coil_max_current)
        self.use_coil_calibration = QCheckBox("Użyj zmierzonej macierzy kalibracji pola cewek (mT/A)")
        form.addRow(self.use_coil_calibration)
        self.coil_matrix_table = QTableWidget(3, 3)
        self.coil_matrix_table.setHorizontalHeaderLabels(["Cewka X", "Cewka Y", "Cewka Z"])
        self.coil_matrix_table.setVerticalHeaderLabels(["Bx", "By", "Bz"])
        self.coil_matrix_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.coil_matrix_table.verticalHeader().setDefaultSectionSize(38)
        self.coil_matrix_table.setFixedHeight(148)
        self.coil_matrix = []
        for row in range(3):
            fields = []
            for col in range(3):
                box = QDoubleSpinBox()
                box.setDecimals(6)
                box.setRange(-1e6, 1e6)
                box.setKeyboardTracking(False)
                self.coil_matrix_table.setCellWidget(row, col, box)
                fields.append(box)
            self.coil_matrix.append(fields)
        form.addRow(self.coil_matrix_table)
        self.use_coil_calibration.toggled.connect(self.coil_matrix_table.setEnabled)
        note = QLabel("Kolumny macierzy określają pole w mT wytwarzane przez 1 A w danej cewce, "
                      "z uwzględnieniem kierunku podłączenia. Prądy i napięcia ustawiasz w widoku Magnetyka.")
        note.setWordWrap(True)
        form.addRow(note)
        tabs.addTab(coils, "Cewki / HMP4040")
        self.load_coils(self.coil_settings)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        self.save_button = buttons.button(QDialogButtonBox.StandardButton.Save)
        self.save_button.setText("Zapisz ustawienia")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("Anuluj zmiany")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.discard)
        layout.addWidget(buttons)
        for spin in self.findChildren(QAbstractSpinBox):
            spin.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)

    def accept(self):
        config = replace(self.config, backend=self.backend.currentData(), sg_address=self.sg.text().strip(),
            scope_address=self.scope.text().strip(), pulse_address=self.pulse.text().strip(),
            timeout_s=self.timeout.value(), scope_channel=self.channel.value(),
            scope_trigger_channel=self.trigger_channel.value(),trigger_channel=self.trigger_digital.value(),
            laser_channel=self.laser.value(), mw_channel=self.mw.value(),
            laser_active_high=self.laser_high.isChecked(), mw_active_high=self.mw_high.isChecked(),
            sg_iq=self.iq.isChecked(), photodiode_inverted=self.photodiode_polarity.currentData(),
            simulation_seed=self.seed.value(), simulation_noise_v=self.noise.value() / 1000,
            simulation_fail_after=self.failure.value())
        try:
            config.validate()
            if not self.directory.text().strip():
                raise ValueError("Podaj katalog zapisu danych.")
            matrix = tuple(tuple(box.value() for box in row) for row in self.coil_matrix) if self.use_coil_calibration.isChecked() else None
            channels = tuple(box.value() for box in self.coil_channels)
            active = tuple(channel for channel, checkbox in zip(channels, self.coil_connected) if checkbox.isChecked())
            coils = replace(self.coil_settings, address=self.hmp_address.text().strip(), channels=channels,
                            baud_rate=self.hmp_baud.currentData(), handshake=self.hmp_handshake.isChecked(),
                            calibration_mt_per_a=matrix, connected_channels=active,
                            max_current_a=self.coil_max_current.value())
        except ValueError as exc:
            QMessageBox.warning(self, "Niepoprawne ustawienia", str(exc))
            return
        self.config = config
        self.output_dir = Path(self.directory.text()).expanduser().resolve()
        self.coil_settings = coils
        self.saved.emit(config, self.output_dir, coils)

    def load_coils(self, settings):
        self.coil_settings = settings
        self.hmp_address.setText(settings.address)
        self.hmp_baud.setCurrentIndex(self.hmp_baud.findData(settings.baud_rate))
        self.hmp_handshake.setChecked(settings.handshake)
        for box, channel in zip(self.coil_channels, settings.channels):
            box.setValue(channel)
        for box, channel in zip(self.coil_connected, settings.channels):
            box.setChecked(channel in settings.active_channels)
        self.coil_max_current.setValue(settings.safe_current_limit_a)
        matrix = settings.calibration_mt_per_a
        self.use_coil_calibration.setChecked(matrix is not None)
        self.coil_matrix_table.setEnabled(matrix is not None)
        for row, fields in enumerate(self.coil_matrix):
            for col, box in enumerate(fields):
                box.setValue(matrix[row][col] if matrix is not None else 0)

    def discard(self):
        config = self.config
        self.backend.setCurrentIndex(0 if config.backend else 1)
        self.sg.setText(config.sg_address)
        self.scope.setText(config.scope_address)
        self.pulse.setText(config.pulse_address)
        self.timeout.setValue(config.timeout_s)
        self.directory.setText(str(self.output_dir))
        self.channel.setValue(config.scope_channel)
        self.trigger_channel.setValue(config.scope_trigger_channel)
        self.trigger_digital.setValue(config.trigger_channel)
        self.photodiode_polarity.setCurrentIndex(int(config.photodiode_inverted))
        self.laser.setValue(config.laser_channel)
        self.mw.setValue(config.mw_channel)
        self.laser_high.setChecked(config.laser_active_high)
        self.mw_high.setChecked(config.mw_active_high)
        self.iq.setChecked(config.sg_iq)
        self.seed.setValue(config.simulation_seed)
        self.noise.setValue(config.simulation_noise_v * 1000)
        self.failure.setValue(config.simulation_fail_after)
        self.load_coils(self.coil_settings)
        self.cancelled.emit()


class SettingsDialog(QDialog):
    """Standalone dialog retained for callers that prefer a modal settings window."""

    def __init__(self, config, output_dir, parent=None):
        super().__init__(parent)
        self.config, self.output_dir = config, output_dir
        self.setWindowTitle("Ustawienia stanowiska NV Lab")
        self.resize(700, 640)
        layout = QVBoxLayout(self)
        panel = SettingsPanel(config, output_dir, parent=self)
        layout.addWidget(panel)
        panel.saved.connect(self._saved)
        panel.cancelled.connect(self.reject)

    def _saved(self, config, directory, _coils):
        self.config, self.output_dir = config, directory
        self.accept()
