"""Copy the existing report figures, screenshots and photos into the LaTeX thesis tree (praca/rysunki).

Field-campaign plots are exported separately by Create-FieldReport.py --figures praca/rysunki/pole.
Photos are downscaled so the thesis folder stays small enough for Overleaf.
"""

import argparse
from pathlib import Path
import shutil

from PIL import Image


ROOT = Path(__file__).resolve().parents[1]
REPORT = ROOT/"dist/raport_pomiarowy"
# (source, destination directory inside praca/rysunki, new name or None)
SOURCES = [
    *[(REPORT/"figures"/f"{name}.pdf", "kampania_20261220", None) for name in (
        "cw_porownanie", "pulsed_odmr_porownanie", "rabi_porownanie", "rabi_moc", "t1_porownanie",
        "t2_porownanie", "kontrole_poza_rezonansem", "ksztalty_linii", "usrednianie_snr",
        "widma_pole_magnetyczne", "sekwencja_pulsed_odmr", "sekwencja_rabi", "sekwencja_t1", "sekwencja_t2")],
    (REPORT/"wysoka_rozdzielczosc_20261221/figures/pulsed_odmr_8x.pdf", "wysoka_rozdzielczosc", None),
    (REPORT/"wysoka_rozdzielczosc_20261221/figures/rabi_8x.pdf", "wysoka_rozdzielczosc", None),
    (REPORT/"magnetyka_20261222_log8_hires/model_dubletow/porownanie_modeli.pdf", "model_linii", None),
    *[(ROOT/"docs/images"/f"{name}.png", "gui", None) for name in (
        "cw-odmr-simulator", "pulsed-scope-simulator", "t1-simulator", "t2-sequence", "help-equipment", "audyt-cw-odmr")],
    (ROOT/"stanowiskoStol.jpg", "stanowisko", "stanowisko_stol.jpg"),
    (ROOT/"oscyloskopODMRCW.jpg", "stanowisko", "oscyloskop_odmr_cw.jpg"),
]
PHOTO_EDGE_PX = 1800


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT/"praca/rysunki")
    args = parser.parse_args(argv)
    missing = []
    for source, folder, name in SOURCES:
        target = args.output/folder/(name or source.name)
        if not source.exists():
            missing.append(source)
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        if source.suffix.lower() in (".jpg", ".jpeg"):
            with Image.open(source) as photo:
                photo.thumbnail((PHOTO_EDGE_PX, PHOTO_EDGE_PX))
                photo.save(target, quality=88, optimize=True)
        else:
            shutil.copy2(source, target)
        print(target.relative_to(ROOT))
    for source in missing:
        print(f"Brak pliku: {source.relative_to(ROOT)}")
    return 1 if missing else 0


if __name__ == "__main__":
    raise SystemExit(main())
