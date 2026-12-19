"""Local reading ambiences and quiet, accessible action feedback."""
from __future__ import annotations

import random
import re
import time
from functools import lru_cache

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QIcon, QLinearGradient, QPainter, QPalette, QPen, QPixmap, QTextCursor
from PySide6.QtWidgets import QWidget, QTextBrowser

THEME_LABELS = {"desk": "书桌", "sky": "炫彩·蓝天白云", "stars": "炫彩·漫天群星", "plain": "简朴"}
PALETTES = {
    "desk": dict(paper="#fcf8f1", panel="#f3eee6", ink="#292a28", muted="#777166", accent="#914637", line="#d9d0c3", hover="#eee5d8", input="#fffdf8", select="#ead5c4", outer="#b49170", onaccent="#fffaf4", success="#26734c", error="#b33232"),
    "sky": dict(paper="#f8fcff", panel="#eaf4fc", ink="#163349", muted="#506d85", accent="#146aac", line="#c7ddea", hover="#dceefb", input="#ffffff", select="#c5e4fa", outer="#96cbed", onaccent="#ffffff", success="#20704a", error="#b32c3a"),
    "stars": dict(paper="#172439", panel="#203149", ink="#e8edf7", muted="#a7b8d1", accent="#a4c8ff", line="#3d506b", hover="#2c4261", input="#1c2d45", select="#385575", outer="#091426", onaccent="#14243c", success="#80d3a6", error="#ff9da2"),
    "plain": dict(paper="#ffffff", panel="#f5f5f5", ink="#202124", muted="#626970", accent="#345b80", line="#dddddd", hover="#eeeeee", input="#ffffff", select="#dce6ee", outer="#ffffff", onaccent="#ffffff", success="#26734c", error="#b33232"),
}

def normalize_theme(value):
    return value if value in PALETTES else "desk"

def palette(theme="desk"):
    return PALETTES[normalize_theme(theme)]

_ACCENTS = {"#056de8", "#005ac5", "#a04033", "#813c32", "#84372d", "#b56758", "#8a3f32", "#a9634b", "#3f6f9f"}
_INKS = {"#121212", "#292a28", "#302a23", "#514e47", "#36322c", "#29231d"}
_MUTED = {"#8590a6", "#77766e", "#66655e", "#777167", "#7d776e", "#8b8174", "#705b3a", "#a29d94"}
_SELECT = {"#d7e7ff", "#e4c8bd", "#e7dfd4", "#dce9ff", "#c49c91", "#eaf3ff"}
_HOVER = {"#f6f8fb", "#f5f8fc", "#eee8df", "#e9e2d8", "#e6ddd2", "#8bb8f4"}
_PAPER = {"#fff", "#ffffff", "#fcf8f1", "#fcf9f4", "#fdfbf7"}
_ON_ACCENT = {"#fffaf4", "#fff6ef"}

@lru_cache(maxsize=128)
def themed_style(style, theme):
    p = palette(theme)
    def replace(match):
        color = match.group().lower()
        if color in _ACCENTS: role = "accent"
        elif color in _INKS: role = "ink"
        elif color in _MUTED: role = "muted"
        elif color in _SELECT: role = "select"
        elif color in _HOVER: role = "hover"
        elif color in _PAPER: role = "paper"
        elif color in _ON_ACCENT: role = "onaccent"
        else:
            q = QColor(color)
            light = q.lightnessF()
            role = "panel" if light > .91 else "line" if light > .73 else "muted" if light > .38 else "ink"
        return p[role]
    return re.sub(r"#[0-9a-fA-F]{6}\b|#[0-9a-fA-F]{3}\b", replace, style)

@lru_cache(maxsize=4)
def feedback_style(theme):
    p = palette(theme)
    rules = []
    for state, role, line in (("success", "success", "solid"), ("busy", "accent", "dotted"), ("failed", "error", "solid")):
        selectors = ", ".join(f"{selector}[feedbackState='{state}']" for selector in
                              ("QPushButton", "QPushButton#primary", "QFrame#focusToolbar QPushButton"))
        rules.append(f"{selectors} {{ color: {p[role]}; border: 1px {line} {p[role]}; }}")
    return "\n".join(rules)

@lru_cache(maxsize=180)
def _spinner_icon(color, dpr, frame):
    side = round(18 * dpr)
    pix = QPixmap(side, side)
    pix.setDevicePixelRatio(dpr)
    pix.fill(Qt.GlobalColor.transparent)
    with QPainter(pix) as painter:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        pen = QPen(QColor(color), 2)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(pen)
        painter.drawArc(QRectF(2, 2, 14, 14), (90 - frame * 12) * 16, 270 * 16)
    icon = QIcon(pix)
    icon.addPixmap(pix, QIcon.Mode.Disabled)
    return icon

def _spin_frame(button):
    frame = int(time.monotonic() * 30) % 30
    button.setIcon(_spinner_icon(palette(button.property("readingTheme"))["accent"], button.devicePixelRatioF(), frame))

def quiet_feedback(button, state, *, timeout=2200, animate=False):
    """Only call success after the operation commits. Keep labels stable."""
    if button is None:
        return
    timer = getattr(button, "_feedback_timer", None)
    if timer is None:
        timer = button._feedback_timer = QTimer(button)
        timer.setSingleShot(True)
        timer.timeout.connect(lambda: quiet_feedback(button, ""))
        button._feedback_original_icon = button.icon()
        button._feedback_description = button.accessibleDescription()
    timer.stop()
    spinner = getattr(button, "_spinner_timer", None)
    if spinner is not None:
        spinner.stop()
    button.setProperty("feedbackState", state)
    descriptions = {"busy": "正在处理", "success": "操作已完成", "failed": "操作未完成"}
    button.setAccessibleDescription(descriptions.get(state, button._feedback_description))
    if state == "busy" and animate:
        if spinner is None:
            spinner = button._spinner_timer = QTimer(button)
            spinner.setTimerType(Qt.TimerType.PreciseTimer)
            spinner.timeout.connect(lambda: button.isVisible() and _spin_frame(button))
        _spin_frame(button)
        spinner.start(33)
    elif state:
        p = palette(button.property("readingTheme"))
        pix = QPixmap(18, 18)
        pix.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pix)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(QColor(p["success" if state == "success" else "error" if state == "failed" else "accent"]), 2))
        if state == "success":
            painter.drawLine(QPointF(3, 9), QPointF(7, 13))
            painter.drawLine(QPointF(7, 13), QPointF(15, 4))
        elif state == "failed":
            painter.drawEllipse(QRectF(2, 2, 14, 14))
            painter.drawLine(9, 5, 9, 10)
            painter.drawPoint(9, 13)
        else:
            painter.drawArc(QRectF(2, 2, 14, 14), 20 * 16, 270 * 16)
        painter.end()
        button.setIcon(QIcon(pix))
    else:
        button.setIcon(button._feedback_original_icon)
    button.style().unpolish(button)
    button.style().polish(button)
    button.update()
    if state == "success" and timeout:
        timer.start(timeout)

def recolor_document(browser, theme):
    """Keep text, cursor ranges and streaming positions; change only ink."""
    p = palette(theme)
    doc = browser.document()
    vertical = browser.verticalScrollBar().value()
    cursor = browser.textCursor()
    block = doc.begin()
    formats = []
    while block.isValid():
        iterator = block.begin()
        while not iterator.atEnd():
            fragment = iterator.fragment()
            if fragment.isValid():
                fmt = fragment.charFormat()
                formats.append((fragment.position(), fragment.length(), fmt.isAnchor() or fmt.fontWeight() >= 600))
            iterator += 1
        block = block.next()
    for start, length, emphasis in formats:
        edit = QTextCursor(doc)
        edit.setPosition(start)
        edit.setPosition(start + length, QTextCursor.MoveMode.KeepAnchor)
        fmt = edit.charFormat()
        fmt.setForeground(QColor(p["accent" if emphasis else "ink"]))
        edit.mergeCharFormat(fmt)
    browser.setTextCursor(cursor)
    browser.verticalScrollBar().setValue(vertical)

def apply_theme_tree(root, theme):
    theme = normalize_theme(theme)
    colors = palette(theme)
    for widget in [root] + root.findChildren(QWidget):
        if hasattr(widget, "_theme_icon") or hasattr(widget, "_configured"):
            continue  # Compact cards own their theme and child button styles.
        widget.setProperty("readingTheme", theme)
        native = widget.palette()
        for role, color in ((QPalette.ColorRole.WindowText, "ink"), (QPalette.ColorRole.Text, "ink"),
                            (QPalette.ColorRole.ButtonText, "ink"), (QPalette.ColorRole.PlaceholderText, "muted"),
                            (QPalette.ColorRole.Base, "input"), (QPalette.ColorRole.AlternateBase, "panel"),
                            (QPalette.ColorRole.Button, "panel"), (QPalette.ColorRole.Window, "paper"),
                            (QPalette.ColorRole.Highlight, "select"), (QPalette.ColorRole.HighlightedText, "ink"),
                            (QPalette.ColorRole.Link, "accent"), (QPalette.ColorRole.ToolTipBase, "panel"),
                            (QPalette.ColorRole.ToolTipText, "ink")):
            native.setColor(role, QColor(colors[color]))
        for role in (QPalette.ColorRole.Text, QPalette.ColorRole.ButtonText, QPalette.ColorRole.WindowText):
            native.setColor(QPalette.ColorGroup.Disabled, role, QColor(colors["muted"]))
        widget.setPalette(native)
        if isinstance(widget, ThemeSurface):
            widget.set_reading_theme(theme)
        elif hasattr(widget, "_paper_color"):
            widget._paper_color = palette(theme)["paper"]
            widget._paper_theme_id = theme
            widget.update()
        style = widget.styleSheet()
        original = getattr(widget, "_reading_original_style", None)
        if original is None and style:
            original = widget._reading_original_style = style
        if original:
            widget.setStyleSheet(themed_style(original, theme) + feedback_style(theme))
        if isinstance(widget, QTextBrowser):
            recolor_document(widget, theme)

class ThemeSurface(QWidget):
    """Native deterministic background: no downloads, animation or content overlays."""
    def __init__(self, theme="desk", parent=None):
        super().__init__(parent)
        self.theme_id = normalize_theme(theme)
        self.setProperty("readingTheme", self.theme_id)

    def set_reading_theme(self, theme):
        self.theme_id = normalize_theme(theme)
        self.setProperty("readingTheme", self.theme_id)
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        width, height = self.width(), self.height()
        theme = self.theme_id
        if theme == "plain":
            painter.fillRect(self.rect(), QColor("#ffffff"))
        elif theme == "desk":
            gradient = QLinearGradient(0, 0, width, height)
            gradient.setColorAt(0, QColor("#c9aa88"))
            gradient.setColorAt(1, QColor("#a98465"))
            painter.fillRect(self.rect(), gradient)
            for y in range(0, height, 11):
                painter.setPen(QColor(107, 70, 44, 18 if y % 33 else 28))
                painter.drawLine(0, y, width, y + 8)
        elif theme == "sky":
            gradient = QLinearGradient(0, 0, 0, height)
            gradient.setColorAt(0, QColor("#85c3ee"))
            gradient.setColorAt(1, QColor("#dfedf7"))
            painter.fillRect(self.rect(), gradient)
            painter.setPen(Qt.PenStyle.NoPen)
            for x, y, scale in ((-.02, .13, 1.1), (.87, .32, 1.2), (.02, .66, .8), (.89, .85, .9)):
                painter.setBrush(QColor(255, 255, 255, 195))
                for dx, dy, rw, rh in ((0, 18, 130, 38), (20, 0, 62, 63), (67, 10, 70, 48)):
                    painter.drawEllipse(QRectF(width * x + dx * scale, height * y + dy * scale, rw * scale, rh * scale))
        else:
            gradient = QLinearGradient(0, 0, width, height)
            gradient.setColorAt(0, QColor("#0c1830"))
            gradient.setColorAt(.65, QColor("#152541"))
            gradient.setColorAt(1, QColor("#282747"))
            painter.fillRect(self.rect(), gradient)
            rng = random.Random(191027)
            painter.setPen(Qt.PenStyle.NoPen)
            for index in range(190):
                x, y = rng.random() * width, rng.random() * height
                radius = .6 if index % 7 else 1.3
                painter.setBrush(QColor(221, 233, 255, rng.randrange(95, 235)))
                painter.drawEllipse(QPointF(x, y), radius, radius)
        painter.end()
