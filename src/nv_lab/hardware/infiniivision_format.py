"""InfiniiVision identity, SCPI error replies and waveform preamble decoding.

Pure functions without QCoDeS or PyVISA imports, shared by the QCoDeS driver
and by the acquisition procedures. Keysight 2000 X-Series Programmer's Guide:
pp. 177, 737, 744–745, 755.
"""
import math

from nv_lab.core.odmr import Waveform

SUPPORTED_MODELS = {'DSOX2014A': 'DSO-X 2014A', 'DSOX3034': 'DSO-X3034', 'DSOX3034A': 'DSO-X 3034A'}


def scope_model(identity):
    fields = identity.strip().split(',')
    model = fields[1].replace(' ', '').replace('-', '').upper() if len(fields) > 1 else ''
    if model not in SUPPORTED_MODELS:
        raise ValueError('Urządzenie nie identyfikuje się jako obsługiwany oscyloskop. '
                         f'Oczekiwano DSO-X3034, DSO-X 3034A lub DSO-X 2014A, otrzymano: {identity}')
    return model


def error_code(reply):
    """Numeric code of a ``:SYST:ERR?`` reply such as ``-222,"Data out of range"``."""
    return int(reply.split(",", 1)[0])


def scpi_exponent(value):
    """Shortest mantissa with a plain exponent: 0.25 -> ``2.5E-1``."""
    mantissa, exponent = f"{value:.12E}".split("E")
    if "." in mantissa:
        mantissa = mantissa.rstrip("0").rstrip(".")
    return f"{mantissa}E{int(exponent)}"


def decode_waveform(preamble: str, codes, channel=1, word=False, averaged=False):
    fields = [float(v) for v in preamble.strip().split(",")]
    if len(fields) != 10 or not all(math.isfinite(v) for v in fields):
        raise ValueError("Oscyloskop: niepoprawna preambuła (oczekiwano 10 liczb).")
    form, kind, count, avg, dx, x0, xr, dy, y0, yr = fields
    if form != int(word) or kind not in ((0, 2, 3) if averaged else (0,)):
        raise ValueError("Oscyloskop: format/typ preambuły nie odpowiada żądanej akwizycji.")
    if len(codes) != int(count) or not codes or not 0 < dx or not 0 < dy:
        raise ValueError("Oscyloskop: niezgodna liczba próbek lub skala.")
    if any(type(v) is not int or not 0 <= v <= (65535 if word else 255) for v in codes):
        raise ValueError("Niepoprawne próbki unsigned BYTE/WORD.")
    # Per manual, 0 is a hole, 1 clipped low, 255 clipped high. Never average holes.
    if 0 in codes:
        raise ValueError("Oscyloskop zwrócił dziury (kod 0). Sprawdź akwizycję i konfigurację czasu.")
    low, high = (256, 65280) if word else (1, 255)
    clipped_low, clipped_high = low in codes, high in codes
    trace = Waveform([(v - yr) * dy + y0 for v in codes], dx, x0 - xr * dx,
                     {"preamble": fields, "channel": channel,
                      "clipped": clipped_low or clipped_high,
                      "clipped_low": clipped_low, "clipped_high": clipped_high,
                      "simulated": False})
    trace.validate()
    return trace
