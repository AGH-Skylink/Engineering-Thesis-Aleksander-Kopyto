"""Render the Markdown thesis outline as an A4 PDF using the existing Qt runtime."""

import argparse
from html import escape
import os
from pathlib import Path
import re
from tempfile import TemporaryDirectory

from PySide6.QtCore import QMarginsF
from PySide6.QtGui import QFont, QFontDatabase, QPageLayout, QPageSize, QTextDocument
from PySide6.QtPrintSupport import QPrinter
from PySide6.QtWidgets import QApplication


def inline(text):
    text = escape(text)
    text = re.sub(r"\[([^\]]+)\]\((https?://[^)]+)\)", r'<a href="\2">\1</a>', text)
    text = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", text)
    text = re.sub(r"`([^`]+)`", r'<span style="font-family: Consolas; color:#165491">\1</span>', text)
    return text


def html_outline(markdown):
    blocks = []
    for line in markdown.splitlines():
        if not line.strip():
            continue
        if line.startswith("# "):
            blocks.append(f"<h1>{inline(line[2:])}</h1>")
        elif line.startswith("## "):
            blocks.append(f'<h2 style="page-break-before:always">{inline(line[3:])}</h2>')
        elif line.startswith("### "):
            blocks.append(f"<h3>{inline(line[4:])}</h3>")
        elif line.startswith("- "):
            blocks.append(f'<p style="margin-left:10px">• {inline(line[2:])}</p>')
        else:
            blocks.append(f"<p>{inline(line)}</p>")
    return """<!DOCTYPE html><html><head><meta charset="utf-8"><style>
        body { font-family: 'Segoe UI'; font-size: 10pt; color:#20334f; }
        h1 { font-size: 25pt; color:#152743; margin-bottom:18px; }
        h2 { font-size: 19pt; color:#152743; margin-top:5px; margin-bottom:14px; }
        h3 { font-size: 12pt; color:#2468ad; margin-top:12px; margin-bottom:5px; }
        p { line-height:125%; margin-top:3px; margin-bottom:8px; }
        a { color:#165491; }
        </style></head><body>""" + "\n".join(blocks) + "</body></html>"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=Path("docs/SCHEMAT_PRACY_INZYNIERSKIEJ.md"))
    parser.add_argument("--output", type=Path, default=Path("docs/SCHEMAT_PRACY_INZYNIERSKIEJ.pdf"))
    args = parser.parse_args()
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QApplication([])
    if not QFontDatabase.families() and os.name == "nt":
        for font in ("segoeui.ttf", "segoeuib.ttf", "consola.ttf"):
            QFontDatabase.addApplicationFont(str(Path(os.environ["WINDIR"])/"Fonts"/font))
    output = args.output.resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix="outline-", dir=output.parent) as directory:
        temporary = Path(directory) / output.name
        printer = QPrinter(QPrinter.PrinterMode.HighResolution)
        printer.setOutputFormat(QPrinter.OutputFormat.PdfFormat)
        printer.setOutputFileName(str(temporary))
        printer.setDocName("Schemat pracy inżynierskiej NV Lab")
        printer.setPageLayout(QPageLayout(QPageSize(QPageSize.PageSizeId.A4), QPageLayout.Orientation.Portrait,
                                          QMarginsF(16, 16, 16, 16)))
        document = QTextDocument()
        document.setDefaultFont(QFont("Segoe UI", 10))
        document.setHtml(html_outline(args.source.read_text(encoding="utf-8")))
        document.print_(printer)
        if not temporary.is_file() or temporary.stat().st_size == 0:
            raise RuntimeError("Nie udało się wygenerować pliku PDF.")
        temporary.replace(output)
    print(args.output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
