"""SCPI transport for HAMEG HO720 over the installed Windows FTDI D2XX driver."""

import ctypes
from ctypes import wintypes
import os
from pathlib import Path
import time


DWORD = wintypes.DWORD
HANDLE = wintypes.HANDLE
BYTE = ctypes.c_ubyte
DWORD_POINTER = ctypes.POINTER(DWORD)
HO720_ID = 0x0403ED72


class D2XX:
    def __init__(self):
        if os.name != "nt":
            raise OSError("Interfejs HO720 wymaga sterownika FTDI D2XX dla Windows.")
        path = Path(os.environ["WINDIR"]) / "System32" / "ftd2xx.dll"
        self.library = ctypes.WinDLL(str(path))

    def call(self, name, argtypes, *args):
        function = getattr(self.library, name)
        function.argtypes = argtypes
        function.restype = DWORD
        status = function(*args)
        if status != 0:
            raise OSError(f"FTDI {name}: kod {status}.")

    def devices(self):
        count = DWORD()
        self.call("FT_CreateDeviceInfoList", [DWORD_POINTER], ctypes.byref(count))
        devices = []
        for index in range(count.value):
            flags, kind, identity, location = DWORD(), DWORD(), DWORD(), DWORD()
            serial = ctypes.create_string_buffer(16)
            description = ctypes.create_string_buffer(64)
            handle = HANDLE()
            self.call("FT_GetDeviceInfoDetail", [DWORD, DWORD_POINTER, DWORD_POINTER, DWORD_POINTER,
                      DWORD_POINTER, ctypes.c_char_p, ctypes.c_char_p, ctypes.POINTER(HANDLE)],
                      index, ctypes.byref(flags), ctypes.byref(kind), ctypes.byref(identity),
                      ctypes.byref(location), serial, description, ctypes.byref(handle))
            if identity.value == HO720_ID and serial.value:
                devices.append((serial.value.decode("ascii"), description.value.decode("ascii", errors="replace")))
        return devices


def hameg_usb_addresses():
    try:
        return [f"FTDI::{serial}::INSTR" for serial, _ in D2XX().devices()]
    except OSError:
        return []


class HamegUSBResource:
    """Minimal resource with the write/query/close interface and the attributes QCoDeS reads."""

    def __init__(self, serial, timeout_ms):
        self.driver = D2XX()
        if serial not in {device[0] for device in self.driver.devices()}:
            raise ValueError(f"Nie znaleziono HAMEG HO720 o numerze {serial}.")
        self.handle = HANDLE()
        self.resource_name = f"FTDI::{serial}::INSTR"
        self.timeout_ms = int(timeout_ms)
        self.read_termination = self.write_termination = "\n"
        self.buffer = b""
        self.driver.call("FT_OpenEx", [ctypes.c_void_p, DWORD, ctypes.POINTER(HANDLE)],
                         ctypes.cast(ctypes.c_char_p(serial.encode("ascii")), ctypes.c_void_p),
                         1, ctypes.byref(self.handle))
        try:
            # HO720's USB serial link on the HMP4040 uses 115200 baud, 8N1.
            self.driver.call("FT_SetBaudRate", [HANDLE, DWORD], self.handle, 115200)
            self.driver.call("FT_SetDataCharacteristics", [HANDLE, BYTE, BYTE, BYTE], self.handle, 8, 0, 0)
            self.driver.call("FT_SetFlowControl", [HANDLE, ctypes.c_ushort, BYTE, BYTE], self.handle, 0, 0, 0)
            self.driver.call("FT_SetTimeouts", [HANDLE, DWORD, DWORD], self.handle, self.timeout_ms, self.timeout_ms)
        except Exception:
            self.close()
            raise

    @property
    def timeout(self):
        """Read and write timeout in milliseconds, as for a PyVISA resource."""
        return self.timeout_ms

    @timeout.setter
    def timeout(self, value):
        self.timeout_ms = int(value)
        if self.handle:
            self.driver.call("FT_SetTimeouts", [HANDLE, DWORD, DWORD], self.handle, self.timeout_ms, self.timeout_ms)

    def write(self, command):
        data = (command + self.write_termination).encode("ascii")
        written = DWORD()
        self.driver.call("FT_Write", [HANDLE, ctypes.c_void_p, DWORD, DWORD_POINTER],
                         self.handle, data, len(data), ctypes.byref(written))
        if written.value != len(data):
            raise TimeoutError(f"HO720: niepełna transmisja polecenia {command!r}.")
        return written.value

    def query(self, command):
        self.write(command)
        termination = self.read_termination.encode("ascii")
        deadline = time.monotonic() + self.timeout_ms / 1000
        while termination not in self.buffer:
            if time.monotonic() >= deadline:
                self.buffer = b""
                raise TimeoutError(f"HO720: brak odpowiedzi na {command!r}.")
            pending = DWORD()
            self.driver.call("FT_GetQueueStatus", [HANDLE, DWORD_POINTER], self.handle, ctypes.byref(pending))
            if not pending.value:
                time.sleep(.005)
                continue
            data = ctypes.create_string_buffer(min(pending.value, 4096))
            received = DWORD()
            self.driver.call("FT_Read", [HANDLE, ctypes.c_void_p, DWORD, DWORD_POINTER],
                             self.handle, data, len(data), ctypes.byref(received))
            self.buffer += data.raw[:received.value]
            if len(self.buffer) > 65536:
                raise ValueError("HO720: niepoprawna długość odpowiedzi SCPI.")
        line, self.buffer = self.buffer.split(termination, 1)
        return line.decode("ascii").rstrip("\r")

    def close(self):
        if self.handle:
            handle, self.handle = self.handle, HANDLE()
            self.driver.call("FT_Close", [HANDLE], handle)
