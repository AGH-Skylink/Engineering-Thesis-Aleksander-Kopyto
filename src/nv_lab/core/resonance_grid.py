"""Frequency grids for field scans. Frequencies are always stored in Hz."""
import math

import numpy as np

from nv_lab.core.field_calibration import spin1_transitions


def validate_grid(grid, start, stop, points):
    if not isinstance(grid, (tuple, list)) or len(grid) != points or any(
            type(x) not in (int, float) or not math.isfinite(x) for x in grid):
        raise ValueError("Niepoprawna lista częstotliwości.")
    if grid[0] != start or grid[-1] != stop or any(b <= a for a, b in zip(grid, grid[1:])):
        raise ValueError("Oś częstotliwości musi rosnąć od start do stop.")


def resonance_grid(profile, current_a, step_mhz):
    """Split coarse intervals touching any predicted line window into four.

    The margins retain baseline samples on both sides. A union of windows
    prevents overlapping NV groups from multiplying the density again.
    """
    model = (profile.get("calibration") or {}).get("joint_spin1") or {}
    factor = model.get("magnitude_mt_per_a")
    if not factor or not math.isfinite(factor) or factor <= 0:
        raise ValueError("Zagęszczenie wymaga kalibracji pola ODMR.")
    projections = np.asarray(model.get("projection_factors_mt_per_a"), dtype=float) / factor
    if projections.shape != (4,) or not np.all(np.isfinite(projections)) or np.any(abs(projections) > 1.00001):
        raise ValueError("Brak czterech poprawnych projekcji kalibracyjnych NV.")
    center = float(np.median(model["D_mhz"]))
    expected = spin1_transitions([current_a], factor, projections, [center],
                                 model.get("strain_mhz", 0.), hyperfine=True)
    centers = expected.ravel()
    if not all(math.isfinite(x) for x in centers) or not math.isfinite(step_mhz) or step_mhz <= 0:
        raise ValueError("Niepoprawne częstotliwości lub krok siatki.")
    # Keep a symmetric span and an exact coarse step on either side of D.
    half = math.ceil(max(30., max(abs(x-center) for x in centers)+15.) / step_mhz)
    if half > 2500 or step_mhz > 1.:
        raise ValueError("Wybierz krok tła do 1 MHz i maksymalnie 5000 punktów CW.")
    result = []
    for i in range(-half, half):
        left = center + i*step_mhz
        dense = any(left-4. <= f <= left+step_mhz+4. for f in centers)
        parts = 4 if dense else 1
        result.extend(round((left + j*step_mhz/parts)*1e6) for j in range(parts))
    result.append(round((center+half*step_mhz)*1e6))
    return tuple(result)
