"""Paper, ink and readable book typography for the native desktop interface.

Paper grain is drawn locally; bundled OFL fonts are registered per process.
TypesetLabel accepts plain text only, including when its text is updated later.
"""
from __future__ import annotations

import html
import math
import random
from pathlib import Path
import sys

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QColor, QFont, QFontDatabase, QFontMetricsF, QGuiApplication, QPainter, QPixmap
from PySide6.QtWidgets import QLabel, QSizePolicy, QWidget


PAPER = "#fcf8f1"
INK = "#292a28"
ACCENT = "#a04033"
MUTED = "#77766e"
LINE = "#d9d2c7"
PANEL = "#f3eee6"
SIDEBAR = "#f0ebe2"
READING_FAMILY = "LXGW WenKai GB Screen"
SERIF_FAMILIES = [READING_FAMILY, "Noto Serif CJK SC", "SimSun", "宋体", "serif"]
SANS_FAMILIES = ["Microsoft YaHei UI", "Microsoft YaHei", "Noto Sans CJK SC", "sans-serif"]
_registered_fonts: tuple[str, ...] | None = None


def ensure_fonts() -> tuple[str, ...]:
    """Register the bundled OFL reading font in this process."""
    global _registered_fonts
    if QGuiApplication.instance() is None:
        return ()
    if _registered_fonts is None:
        root = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
        path = root / "assets" / "fonts" / "LXGWWenKaiGBScreen.ttf"
        font_id = QFontDatabase.addApplicationFont(str(path)) if path.is_file() else -1
        _registered_fonts = tuple(QFontDatabase.applicationFontFamilies(font_id)) if font_id >= 0 else ()
    return _registered_fonts


def book_font(size: int, *, bold: bool = False, serif: bool = True) -> QFont:
    """Use natural tracking for readable Chinese and Latin text."""
    ensure_fonts()
    font = QFont()
    font.setFamilies(SERIF_FAMILIES if serif else SANS_FAMILIES)
    font.setPixelSize(int(size))
    font.setWeight(QFont.Weight.DemiBold if bold and not serif else QFont.Weight.Normal)
    font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 0)
    font.setStyleHint(QFont.StyleHint.Serif if serif else QFont.StyleHint.SansSerif)
    return font

STYLE = """
QWidget { font-family: 'Microsoft YaHei UI', 'Microsoft YaHei'; font-size: 13px; color: #292a28; }
QMainWindow, QDialog { background: #fcf8f1; }
QWidget#content, QStackedWidget, PaperSurface { background: transparent; }
QFrame#sidebar { background: #f0ebe2; border: 0; border-right: 1px solid #d9d2c7; }
QFrame#sidebar QLabel { background: transparent; }
QLabel#brand { font-family: 'LXGW WenKai GB Screen', 'SimSun'; font-size: 22px; font-weight: 400; letter-spacing: 0px; }
QLabel#sidebarNote { color: #77766e; font-size: 11px; }
QPushButton#nav { border: 0; border-left: 2px solid transparent; border-radius: 3px; padding: 12px 9px; text-align: left; color: #66655e; background: transparent; font-size: 13px; }
QPushButton#nav:hover { background: #e9e2d8; color: #292a28; }
QPushButton#nav:checked { background: #e7dfd4; border-left-color: #a04033; color: #813c32; font-weight: 600; }
QLabel { background: transparent; }
QLabel#eyebrow, QLabel#mastheadEyebrow { color: #77766e; font-size: 11px; letter-spacing: 1px; }
QLabel#heading { font-family: 'LXGW WenKai GB Screen', 'SimSun'; font-size: 29px; font-weight: 400; color: #292a28; }
QLabel#newspaperMasthead { font-family: 'LXGW WenKai GB Screen', 'SimSun'; font-size: 39px; font-weight: 400; letter-spacing: 0px; color: #292a28; padding: 3px 0; }
QLabel#smallSeal { font-family: 'LXGW WenKai GB Screen', 'SimSun'; font-size: 13px; color: #a04033; border: 1px solid #a04033; padding: 5px; }
QLabel#editionMeta, QLabel#readerMeta, QLabel#folio, QLabel#briefReadTime { font-size: 11px; color: #77766e; }
QLabel#subheading { font-family: 'LXGW WenKai GB Screen', 'SimSun'; font-size: 16px; color: #66655e; }
QLabel#muted, QLabel#byline { color: #77766e; font-size: 11px; }
QLabel#body { font-family: 'LXGW WenKai GB Screen', 'SimSun'; color: #292a28; font-size: 16px; letter-spacing: 0px; }
QFrame#card { background: transparent; border: 0; border-bottom: 1px solid #d9d2c7; border-radius: 0; }
QFrame#panel { background: #f9f5ee; border: 1px solid #dfd8ce; border-radius: 6px; }
QFrame#scheduleStrip { background: transparent; border: 0; border-top: 1px solid #d9d2c7; border-bottom: 1px solid #d9d2c7; border-radius: 0; }
QFrame#paperRule { background: #d9d2c7; border: 0; min-height: 1px; max-height: 1px; }
QFrame#mastheadRule { background: transparent; border: 0; border-top: 2px solid #292a28; border-bottom: 1px solid #292a28; }
QLabel#sectionDivider { font-family: 'LXGW WenKai GB Screen', 'SimSun'; font-size: 14px; font-weight: 500; letter-spacing: 0px; color: #77766e; border-top: 1px solid #d9d2c7; padding-top: 16px; padding-bottom: 8px; }
QLabel#cardTitle, QLabel#articleHeadline { font-family: 'LXGW WenKai GB Screen', 'SimSun'; font-size: 22px; font-weight: 400; letter-spacing: 0px; color: #292a28; }
QLabel#compactHeadline { font-family: 'LXGW WenKai GB Screen', 'SimSun'; font-size: 20px; font-weight: 400; letter-spacing: 0px; color: #292a28; }
QLabel#leadHeadline { font-family: 'LXGW WenKai GB Screen', 'SimSun'; font-size: 29px; font-weight: 400; letter-spacing: 0px; color: #292a28; }
QLabel#readerTitle { font-family: 'LXGW WenKai GB Screen', 'SimSun'; font-size: 29px; font-weight: 400; letter-spacing: 0px; color: #292a28; }
QLabel#articleSection, QLabel#readerSection, QLabel#sectionKicker { font-family: 'Microsoft YaHei UI', 'Microsoft YaHei'; color: #a04033; font-size: 11px; font-weight: 500; letter-spacing: 0px; }
QLabel#badge { background: transparent; color: #77766e; border: 0; border-radius: 0; padding: 1px 3px; font-size: 11px; }
QLabel#evidence { color: #77766e; font-size: 11px; }
QFrame#articleOpinion, QWidget#articleOpinion { background: #f0ebe2; border: 0; border-left: 2px solid #b56758; border-radius: 0; }
QLabel#opinionHeading { color: #a04033; font-size: 11px; font-weight: 500; letter-spacing: 0px; }
QLabel#banner { background: #f5eddd; color: #705b3a; border: 1px solid #e5d8be; border-radius: 4px; padding: 10px 13px; }
QPushButton { background: #fcf9f4; border: 1px solid #d9d2c7; border-radius: 5px; padding: 7px 11px; color: #514e47; }
QPushButton:hover { background: #eee8df; border-color: #c6bcae; }
QPushButton:pressed { background: #e6ddd2; }
QPushButton:focus { border-color: #a04033; }
QPushButton:disabled { color: #a29d94; background: #f1ede6; border-color: #e4ddd3; }
QPushButton#primary { background: #a04033; color: #fffaf4; border: 1px solid #a04033; font-weight: 600; }
QPushButton#primary:hover { background: #84372d; border-color: #84372d; }
QPushButton#primary:disabled { background: #c49c91; border-color: #c49c91; color: #fff6ef; }
QPushButton#chip { border: 0; border-bottom: 2px solid transparent; background: transparent; color: #77766e; padding: 8px 11px; border-radius: 0; }
QPushButton#chip:hover { background: #f0ebe2; color: #292a28; }
QPushButton#chip:checked { background: transparent; border-bottom-color: #a04033; color: #a04033; font-weight: 600; }
QPushButton#link { border: 0; background: transparent; padding: 4px 6px; color: #a04033; }
QPushButton#link:hover { background: #eee8df; }
QPushButton#viewMode { border: 1px solid #d9d2c7; border-radius: 4px; padding: 5px 9px; color: #77766e; background: transparent; }
QPushButton#viewMode:checked { background: #e9e2d8; color: #292a28; border-color: #c6bcae; }
QWidget#articleActions QPushButton { border: 0; border-bottom: 1px solid transparent; border-radius: 3px; background: transparent; padding: 5px 6px; color: #77766e; font-size: 12px; }
QWidget#articleActions QPushButton:hover { background: #eee8df; color: #a04033; }
QWidget#articleActions QPushButton#readArticle { color: #a04033; font-weight: 500; }
QLineEdit, QTextEdit, QPlainTextEdit, QTextBrowser, QComboBox, QSpinBox, QTimeEdit { background: #fdfbf7; border: 1px solid #d9d2c7; border-radius: 5px; padding: 7px; selection-background-color: #e4c8bd; selection-color: #292a28; }
QLineEdit, QTextEdit, QPlainTextEdit { placeholder-text-color: #77766e; }
QLineEdit:focus, QTextEdit:focus, QPlainTextEdit:focus, QComboBox:focus { border-color: #a04033; }
QTextBrowser#readerBody { background: transparent; border: 0; padding: 0; }
QComboBox::drop-down { border: 0; width: 24px; }
QComboBox QAbstractItemView { background: #fdfbf7; selection-background-color: #e9e2d8; selection-color: #292a28; padding: 4px; border: 1px solid #d9d2c7; }
QToolButton#modelDropdown { border: 0; border-left: 1px solid #e3dbcf; background: #f3eee6; color: #77766e; border-radius: 0; font-size: 18px; }
QToolButton#modelDropdown:hover { background: #e9e2d8; }
QCheckBox { spacing: 8px; padding: 4px 0; }
QCheckBox::indicator { width: 16px; height: 16px; border: 1px solid #b8aa99; border-radius: 3px; background: #fdfbf7; }
QCheckBox::indicator:checked { background: #a04033; border: 3px solid #ead3c9; }
QScrollArea { border: 0; background: transparent; }
QScrollArea > QWidget { background: transparent; }
QScrollBar:vertical { background: transparent; width: 9px; margin: 2px; }
QScrollBar::handle:vertical { background: #c9c0b2; border-radius: 3px; min-height: 35px; }
QScrollBar::handle:vertical:hover { background: #afa18e; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: none; }
QScrollBar:horizontal { background: transparent; height: 9px; margin: 2px; }
QScrollBar::handle:horizontal { background: #c9c0b2; border-radius: 3px; min-width: 35px; }
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal { width: 0; }
QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal { background: none; }
QSplitter::handle { background: #e7dfd4; }
QSplitter::handle:hover { background: #c8b7a5; }
QSlider#readingZoom::groove:horizontal { height: 3px; background: #d9cfbb; border-radius: 1px; }
QSlider#readingZoom::sub-page:horizontal { background: #934b37; border-radius: 1px; }
QSlider#readingZoom::handle:horizontal { width: 10px; margin: -5px 0; border-radius: 6px; background: #934b37; border: 2px solid #fcf8f1; }
QListWidget#readerIndex { background: #f3eee6; border: 0; border-right: 1px solid #d9d2c7; outline: 0; }
QListWidget#readerIndex::item { padding: 12px 10px; border: 0; border-bottom: 1px solid #e4ddd3; color: #66655e; }
QListWidget#readerIndex::item:selected { background: #e7dfd4; color: #292a28; border-left: 2px solid #a04033; }
QListWidget#readerIndex::item:hover { background: #eee8df; }
QToolTip { background: #35352f; color: #fcf8f1; border: 0; padding: 7px; }
QMenu { background: #fdfbf7; border: 1px solid #d9d2c7; padding: 5px; }
QMenu::item { padding: 8px 18px; }
QMenu::item:selected { background: #e9e2d8; }
QStatusBar { background: #f3eee6; color: #77766e; border-top: 1px solid #d9d2c7; font-size: 11px; }
"""


class PaperSurface(QWidget):
    """A quiet ivory paper surface with cached, deterministic local grain."""

    _tiles: dict[str, QPixmap] = {}

    def __init__(self, parent=None, *, base_color: str = PAPER):
        super().__init__(parent)
        self._paper_color = QColor(base_color).name()
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent, True)
        self.setAutoFillBackground(False)

    @classmethod
    def _tile(cls, color: str) -> QPixmap:
        if color not in cls._tiles:
            tile = QPixmap(192, 192)
            tile.fill(QColor(color))
            rng = random.Random(19351127)
            painter = QPainter(tile)
            for index in range(900):
                x, y = rng.randrange(192), rng.randrange(192)
                if index % 3:
                    painter.setPen(QColor(100, 89, 70, rng.randrange(2, 5)))
                else:
                    painter.setPen(QColor(255, 255, 251, rng.randrange(4, 9)))
                painter.drawPoint(x, y)
            painter.end()
            cls._tiles[color] = tile
        return cls._tiles[color]

    def paintEvent(self, event):
        painter = QPainter(self)
        if getattr(self, "_paper_theme_id", "desk") == "desk":
            painter.drawTiledPixmap(event.rect(), self._tile(self._paper_color), event.rect().topLeft())
        else:
            painter.fillRect(event.rect(), QColor(self._paper_color))
        painter.end()


class TypesetLabel(QLabel):
    """Selectable plain text rendered as book paragraphs without a scroll area.

    ``text()`` always returns the original plain text, while QLabel's internal
    rich text consists only of escaped paragraphs and local typography.
    Normal Qt height-for-width calculation keeps long and narrow columns whole.
    """

    def __init__(self, text: str = "", parent=None, *, font_size: int = 16,
                 line_height: int = 175, indent: bool = False):
        super().__init__(parent)
        self._plain_text = ""
        self._font_size = max(12, min(int(font_size), 32))
        self._line_height = max(125, min(int(line_height), 220))
        self._indent = bool(indent)
        self.setObjectName("body")
        self.setWordWrap(True)
        self.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        self.setTextFormat(Qt.TextFormat.RichText)
        self.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse | Qt.TextInteractionFlag.TextSelectableByKeyboard)
        self.setOpenExternalLinks(False)
        self.setMargin(0)
        self.setIndent(0)
        self.setMinimumWidth(0)
        font = book_font(self._font_size)
        self.setFont(font)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.setText(text)

    def setText(self, text: str):
        self._plain_text = str(text)
        indent = self._font_size * 2 if self._indent else 0
        # Qt's percentage line-height multiplies the font's built-in line box,
        # not its pixel size. Fonts with generous leading otherwise add too
        # much space. Explicit px values give the requested baseline
        # distance while QLabel retains its own wrapping and height-for-width.
        # Never squeeze the selected font below its intrinsic glyph height.
        line_pixels = max(math.ceil(self._font_size * self._line_height / 100),
                          math.ceil(QFontMetricsF(book_font(self._font_size)).height()))
        parts = self._plain_text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
        family = html.escape(self.font().family(), quote=True)
        paragraphs = []
        for part in parts:
            if not part.strip():
                continue
            paragraphs.append(
                f'<p style="font-family:&#39;{family}&#39;; font-size:{self._font_size}px; '
                f'line-height:{line_pixels}px; margin-top:0px; margin-bottom:10px; '
                f'text-indent:{indent}px;">{html.escape(part)}</p>'
            )
        super().setText("".join(paragraphs))
        self.updateGeometry()

    def text(self) -> str:
        return self._plain_text

    def set_font_size(self, value: int):
        self._font_size = max(12, min(int(value), 32))
        self.setFont(book_font(self._font_size))
        self.setText(self._plain_text)

    def minimumSizeHint(self) -> QSize:
        # A long word or URL should wrap, not expand a newspaper column.
        return QSize(48, self.fontMetrics().height())


# Descriptive alias for callers implementing the expanded book reader.
BookText = TypesetLabel


FOCUS_STYLE = """
QMainWindow, QDialog, QWidget#focusRoot, QWidget#focusFeed, QWidget#readerPaper { background: #ffffff; }
QFrame#focusToolbar { background: #ffffff; border: 0; border-bottom: 1px solid #f0f2f5; }
QFrame#focusToolbar QPushButton { background: transparent; border: 1px solid transparent; padding: 5px 6px; border-radius: 4px; color: #514e47; font-size: 13px; }
QFrame#focusToolbar QPushButton:hover { background: #f5f8fc; color: #056de8; }
QFrame#focusToolbar QPushButton:checked { color: #84372d; background: #f5f8fc; font-weight: 600; }
QFrame#focusToolbar QPushButton#fetchBriefs { color: #84372d; background: #e4c8bd; font-weight: 600; }
QFrame#focusToolbar QPushButton#fetchBriefs:hover { background: #f5f8fc; border-color: #84372d; }
QFrame#focusToolbar QPushButton#shuffleFeed:disabled { color: #8590a6; }
QPushButton#readingMenu { font-size: 17px; }
QFrame#feedTools { background: #ffffff; border-bottom: 1px solid #ebebeb; }
QFrame#card { background: #ffffff; border: 0; border-bottom: 1px solid #f0f2f5; }
QScrollArea, QScrollArea > QWidget, QWidget#scrollContents { background: #ffffff; }
QScrollBar::handle:vertical { background: #d8dde5; }
QSplitter::handle { background: #f0f2f5; }
QStatusBar { background: #ffffff; color: #8590a6; border-top: 1px solid #f0f2f5; font-size: 10px; }
QMenu { background: #ffffff; color: #121212; border: 1px solid #ebebeb; }
QMenu::item:selected { background: #eaf3ff; color: #056de8; }
"""
