"""Open a brief from its paper surface while retaining child-widget gestures."""
from __future__ import annotations

import re

from PySide6.QtCore import QEvent, Qt
from PySide6.QtWidgets import (
    QAbstractButton, QAbstractSlider, QAbstractSpinBox, QApplication, QComboBox,
    QFrame, QLabel, QLineEdit, QMenu, QPlainTextEdit, QTextEdit, QWidget,
)


class ClickableBriefFrame(QFrame):
    """A click target shared by newspaper and compact cards.

    Labels still receive press/move events so their native selection and copy
    behavior works. Only a completed, stationary primary click is consumed.
    Child controls keep their normal events and never activate the card.
    """

    def __init__(self, open_reader, parent=None):
        super().__init__(parent)
        self.open_reader = open_reader
        self._card_press = None
        self._card_dragged = False
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def enable_card_clicks(self):
        """Call once after the card's content and action controls are built."""
        self.installEventFilter(self)
        for child in self.findChildren(QWidget):
            child.installEventFilter(self)

    def activate_at(self, point):
        if getattr(self, "summary_label", None) and self.summary_label.geometry().contains(point):
            self.read_button.click()
        else:
            self.open_reader()

    def _is_action(self, widget):
        while widget is not None and widget is not self:
            if isinstance(widget, (QAbstractButton, QAbstractSlider, QAbstractSpinBox,
                                   QComboBox, QLineEdit, QTextEdit, QPlainTextEdit, QMenu)):
                return True
            # Link labels own their clicks, including ordinary Qt link handling.
            if (isinstance(widget, QLabel)
                    and widget.textFormat() != Qt.TextFormat.PlainText
                    and widget.textInteractionFlags() & Qt.TextInteractionFlag.LinksAccessibleByMouse
                    and re.search(r"<a\b[^>]*\bhref\s*=", widget.text(), re.IGNORECASE)):
                return True
            widget = widget.parentWidget()
        return False

    def eventFilter(self, watched, event):
        kind = event.type()
        if kind in (QEvent.Type.Wheel, QEvent.Type.Hide, QEvent.Type.MouseButtonDblClick):
            self._card_press = None
        elif kind == QEvent.Type.MouseButtonPress:
            if event.button() != Qt.MouseButton.LeftButton or self._is_action(watched):
                self._card_press = None
            elif self._card_press is None:
                # The same ignored event may propagate from a label through its
                # enclosing frames. Keep the first press instead of rearming it.
                self._card_press = event.globalPosition().toPoint()
                self._card_dragged = False
        elif kind == QEvent.Type.MouseMove and self._card_press is not None:
            if (event.globalPosition().toPoint() - self._card_press).manhattanLength() >= QApplication.startDragDistance():
                self._card_dragged = True
        elif kind == QEvent.Type.MouseButtonRelease:
            start = self._card_press
            self._card_press = None
            if start is not None and event.button() == Qt.MouseButton.LeftButton:
                position = event.globalPosition().toPoint()
                local = self.mapFromGlobal(position)
                target = self.childAt(local) or self
                if (not self._card_dragged
                        and (position - start).manhattanLength() < QApplication.startDragDistance()
                        and self.rect().contains(local)
                        and not self._is_action(watched) and not self._is_action(target)):
                    self.activate_at(local)
                    return True
        return super().eventFilter(watched, event)

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
            self.open_reader()
            event.accept()
        else:
            super().keyPressEvent(event)
