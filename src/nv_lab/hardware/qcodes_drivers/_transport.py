"""Hand an already opened connection to a QCoDeS ``VisaInstrument``.

PyVISA resources are passed unchanged. Other transports with the same
``write``/``query``/``close`` methods (the HAMEG HO720 FTDI link, test doubles)
get a thin wrapper that supplies the attributes QCoDeS reads and closes the
transport exactly once.

As documented for ``VisaInstrument(resource=...)``, the driver owns the
transport: it is closed with the driver or when the driver is garbage-collected.
Wrap each transport in one driver only.
"""
from itertools import count
import math

_numbers = count(1)


def instrument_name(prefix):
    """A QCoDeS instrument name that is unique for the lifetime of this process."""
    return f"{prefix}_{next(_numbers)}"


class OwnedTransport:
    def __init__(self, transport):
        object.__setattr__(self, "_transport", transport)
        object.__setattr__(self, "_open", True)

    @property
    def session(self):
        # The QCoDeS finaliser closes a handle only while its session is not None.
        return 1 if self._open else None

    @property
    def resource_name(self):
        name = getattr(self._transport, "resource_name", None)
        return name if isinstance(name, str) else type(self._transport).__name__

    @property
    def visalib(self):
        # QCoDeS reads the library class to skip device_clear() for pyvisa-sim only.
        return getattr(self._transport, "visalib", None)

    def close(self):
        if self._open:
            object.__setattr__(self, "_open", False)
            self._transport.close()

    def __getattr__(self, name):
        return getattr(self._transport, name)

    def __setattr__(self, name, value):
        setattr(self._transport, name, value)


def visa_resource(transport):
    import pyvisa.resources

    if isinstance(transport, (pyvisa.resources.MessageBasedResource, OwnedTransport)):
        return transport
    return OwnedTransport(transport)


def transport_timeout_s(transport, default=5.0):
    """The transport's current timeout in seconds, so QCoDeS keeps it unchanged."""
    value = getattr(transport, "timeout", None)
    if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and value > 0:
        return value / 1000
    return default
