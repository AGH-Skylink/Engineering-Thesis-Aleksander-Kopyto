"""Biot–Savart estimate and electrical parameters of a square winding."""

from dataclasses import dataclass
import math

import numpy as np


MU0 = 4 * math.pi * 1e-7
COPPER_RESISTIVITY_20C = 1.7241e-8  # Ohm m, standard annealed copper
COPPER_TEMPERATURE_COEFFICIENT = .00393  # per kelvin near 20 °C


def logarithmic_field_currents(low_mt, high_mt, count, factor_mt_per_a, limit_a):
    """Convert positive log-spaced field targets to distinct milliamperes."""
    if not all(math.isfinite(value) for value in (low_mt,high_mt,factor_mt_per_a,limit_a)):
        raise ValueError("Pole, współczynnik kalibracji i limit muszą być skończone.")
    if not 0 < low_mt < high_mt or factor_mt_per_a<=0 or limit_a<=0 or type(count) is not int or count<2:
        raise ValueError("Wymagany dodatni zakres pola i co najmniej dwa punkty.")
    if high_mt/factor_mt_per_a > limit_a+.0005:
        raise ValueError("Pole końcowe przekracza dopuszczalny prąd cewki.")
    step=math.log(high_mt/low_mt)/(count-1)
    currents=[min(limit_a,round(low_mt*math.exp(step*index)/factor_mt_per_a,3)) for index in range(count)]
    if currents[0]<=0 or len(set(currents))!=count:
        raise ValueError("Pola są zbyt blisko dla rozdzielczości nastaw prądu.")
    return currents


@dataclass(frozen=True)
class SquareCoil:
    turns: int = 100
    inner_side_m: float = .08
    outer_side_m: float = .09
    axial_thickness_m: float = .02

    def __post_init__(self):
        if type(self.turns) is not int or self.turns < 1:
            raise ValueError("Liczba zwojów musi być dodatnia.")
        dimensions = (self.inner_side_m, self.outer_side_m, self.axial_thickness_m)
        if not all(math.isfinite(x) and x > 0 for x in dimensions) or self.inner_side_m >= self.outer_side_m:
            raise ValueError("Niepoprawne wymiary cewki kwadratowej.")

    @property
    def wire_length_m(self):
        return 2 * self.turns * (self.inner_side_m + self.outer_side_m)

    def field_factor_mt_per_a(self, axial_position_m=0.):
        """Uniform winding density over the given side-length and axial ranges."""
        if not math.isfinite(axial_position_m):
            raise ValueError("Położenie próbki musi być skończone.")
        nodes, weights = np.polynomial.legendre.leggauss(16)
        sides = (self.inner_side_m + self.outer_side_m) / 2 + nodes * (self.outer_side_m - self.inner_side_m) / 2
        z = axial_position_m - nodes * self.axial_thickness_m / 2
        a = sides[:, None]
        distance = z[None, :] ** 2
        # Sum the axial contributions of the four finite straight sides.
        field_t_per_a = MU0*a**2 / (2*math.pi*(distance + a**2/4)*np.sqrt(distance + a**2/2))
        mean = (weights/2) @ field_t_per_a @ (weights/2)
        return float(self.turns * mean * 1000)

    def wire_estimate(self, resistance_ohm):
        if not math.isfinite(resistance_ohm) or resistance_ohm <= 0:
            raise ValueError("Rezystancja musi być dodatnia.")
        section_m2 = COPPER_RESISTIVITY_20C*self.wire_length_m/resistance_ohm
        return {"wire_length_m": self.wire_length_m, "copper_section_mm2": section_m2*1e6,
                "copper_diameter_mm": math.sqrt(4*section_m2/math.pi)*1000}
