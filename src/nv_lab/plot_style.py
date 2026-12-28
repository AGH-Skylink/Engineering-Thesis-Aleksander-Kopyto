"""OriginLab-like matplotlib styling for the measurement reports.

Closed black frame, inward major and minor ticks on all four sides, Arial,
no grid, framed legend and the classic Origin colour and symbol order.
Series keep a fixed colour and symbol, so they stay distinguishable in
greyscale print and for colour-vision deficiencies.
"""

from matplotlib.ticker import AutoMinorLocator, FixedLocator


# Origin "Classic" increment list: black, red, blue, magenta, olive, navy, violet, wine, dark cyan, orange.
ORIGIN_COLORS = ("#000000", "#FF0000", "#0000FF", "#FF00FF", "#808000",
                 "#000080", "#8000FF", "#800000", "#008080", "#FF8000")
# Origin symbol increment: square, circle, up/down triangle, diamond, left/right triangle, hexagon, star, pentagon.
ORIGIN_MARKERS = ("s", "o", "^", "v", "D", "<", ">", "h", "*", "p")
BLACK, RED, BLUE, MAGENTA, OLIVE, NAVY = ORIGIN_COLORS[:6]
FRAME_WIDTH = 1.1


def origin_rc():
    from cycler import cycler
    return {
        "font.family": ["Arial", "Liberation Sans", "DejaVu Sans"],
        "font.size": 10, "mathtext.fontset": "custom", "mathtext.rm": "Arial", "mathtext.it": "Arial:italic",
        "mathtext.bf": "Arial:bold", "pdf.fonttype": 42, "svg.fonttype": "none",
        "axes.linewidth": FRAME_WIDTH, "axes.edgecolor": "black", "axes.labelcolor": "black",
        "axes.labelsize": 10.5, "axes.titlesize": 10, "axes.grid": False, "axes.facecolor": "white",
        "axes.prop_cycle": cycler(color=ORIGIN_COLORS), "axes.spines.top": True, "axes.spines.right": True,
        "axes.formatter.use_mathtext": True, "axes.xmargin": .03, "axes.ymargin": .05,
        "xtick.direction": "in", "ytick.direction": "in", "xtick.top": True, "ytick.right": True,
        "xtick.minor.visible": True, "ytick.minor.visible": True,
        "xtick.major.size": 5.5, "ytick.major.size": 5.5, "xtick.minor.size": 3, "ytick.minor.size": 3,
        "xtick.major.width": FRAME_WIDTH, "ytick.major.width": FRAME_WIDTH,
        "xtick.minor.width": .8, "ytick.minor.width": .8, "xtick.labelsize": 9.5, "ytick.labelsize": 9.5,
        "xtick.color": "black", "ytick.color": "black", "xtick.major.pad": 4.5, "ytick.major.pad": 4.5,
        "lines.linewidth": 1.5, "lines.markersize": 4.5, "lines.markeredgewidth": .8, "scatter.marker": "s",
        "errorbar.capsize": 3, "legend.frameon": True, "legend.fancybox": False, "legend.edgecolor": "black",
        "legend.framealpha": 1., "legend.shadow": False, "legend.fontsize": 8.5, "legend.borderpad": .45,
        "legend.handlelength": 1.8, "legend.labelspacing": .35, "patch.linewidth": .8,
        "savefig.facecolor": "white", "figure.facecolor": "white",
    }


def apply_origin_style(plt=None):
    """Set the Origin-like defaults on matplotlib (pyplot or its rcParams)."""
    if plt is None:
        import matplotlib
        params = matplotlib.rcParams
    else:
        params = plt.rcParams
    params.update(origin_rc())


def origin_axes(axis):
    """Restyle one axes: closed frame, inward ticks on four sides and a framed legend."""
    axis.grid(False)
    for spine in axis.spines.values():
        spine.set_visible(True)
        spine.set_linewidth(FRAME_WIDTH)
        spine.set_color("black")
    axis.tick_params(which="both", direction="in", top=True, right=True, colors="black")
    axis.tick_params(which="major", length=5.5, width=FRAME_WIDTH, labelsize=9.5)
    axis.tick_params(which="minor", length=3, width=.8)
    for name, scale in (("x", axis.get_xscale()), ("y", axis.get_yscale())):
        ticks = axis.xaxis if name == "x" else axis.yaxis
        # Origin places one minor tick between linear majors; categorical or fixed axes keep none.
        if scale == "linear":
            if isinstance(ticks.get_major_locator(), FixedLocator):
                ticks.set_minor_locator(FixedLocator([]))
            else:
                ticks.set_minor_locator(AutoMinorLocator(2))
    legend = axis.get_legend()
    if legend is not None:
        legend.set_frame_on(True)
        frame = legend.get_frame()
        frame.set_edgecolor("black")
        frame.set_linewidth(.8)
        frame.set_facecolor("white")
        frame.set_alpha(1.)
        frame.set_boxstyle("square", pad=0.)
        for text in legend.get_texts():
            text.set_color("black")
    axis.title.set_color("black")
    axis.xaxis.label.set_color("black")
    axis.yaxis.label.set_color("black")
    return axis


def symbol(index):
    """Fixed colour and marker for the series at `index`."""
    return ORIGIN_COLORS[index % len(ORIGIN_COLORS)], ORIGIN_MARKERS[index % len(ORIGIN_MARKERS)]
