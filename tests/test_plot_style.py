"""Origin-like report figures: closed frame, inward ticks and a framed legend."""

import unittest

import matplotlib
matplotlib.use("Agg")
from matplotlib import pyplot as plt

from nv_lab.campaign_analysis import _plot_style
from nv_lab.plot_style import ORIGIN_COLORS, ORIGIN_MARKERS, apply_origin_style, symbol


class OriginStyleTests(unittest.TestCase):
    def test_axes_use_closed_frame_inward_ticks_and_framed_legend(self):
        apply_origin_style(plt)
        figure, axis = plt.subplots()
        try:
            axis.plot([0, 1, 2], [1, 3, 2], label="seria")
            axis.legend(frameon=False)
            _plot_style(axis)
            self.assertTrue(all(spine.get_visible() for spine in axis.spines.values()))
            ticks = axis.xaxis.get_major_ticks()[0]
            self.assertEqual(ticks.tick1line.get_marker(), 2)  # TICKUP: inward on the bottom axis
            self.assertTrue(ticks.tick2line.get_visible())
            self.assertGreater(len(axis.xaxis.get_minorticklocs()), 0)
            self.assertTrue(axis.get_legend().get_frame_on())
            self.assertFalse(axis.xaxis.get_gridlines()[0].get_visible())
            self.assertEqual(plt.rcParams["font.family"][0], "Arial")
        finally:
            plt.close(figure)

    def test_series_keep_fixed_origin_order(self):
        self.assertEqual(symbol(0), (ORIGIN_COLORS[0], ORIGIN_MARKERS[0]))
        self.assertEqual(symbol(1), ("#FF0000", "o"))
        self.assertEqual(symbol(len(ORIGIN_COLORS)), symbol(0))


if __name__ == "__main__":
    unittest.main()
