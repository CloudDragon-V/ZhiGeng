"""A non-focusing selection palette shared by standalone and inline readers."""
from PySide6.QtCore import QEvent, QPoint, Qt, QTimer, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QApplication, QFrame, QGraphicsDropShadowEffect, QHBoxLayout,
                               QPushButton, QSizePolicy, QWidget)

from .reader_speech import ReaderSpeech, copy_selection, selected_text
from .reading_theme import themed_style


_STYLE = """
QFrame#selectionToolbar {
    background: #fffdf7; border: 1px solid #d9d0c3; border-radius: 8px;
}
QFrame#selectionToolbar QPushButton {
    padding: 0; margin: 0; border: none; border-radius: 5px;
    background: transparent; color: #292a28; font-size: 14px;
}
QFrame#selectionToolbar QPushButton:hover { background: #eee8df; color: #a04033; }
QFrame#selectionToolbar QPushButton:pressed { background: #e4c8bd; }
"""


class SelectionToolbar(QFrame):
    translation_requested = Signal(str)

    def __init__(self, browser, *, speech=None, avoid=None):
        super().__init__(browser.viewport())
        self.browser = browser
        self.speech = speech or ReaderSpeech(browser)
        self._view = browser.viewport()
        self._avoid = avoid
        self._anchor = QPoint()
        self._dragging = self._expanded = self._active = False
        self._release = QTimer(self)
        self._release.setSingleShot(True)
        self._release.timeout.connect(self._show_selection)
        self.setObjectName("selectionToolbar")
        self.setCursor(Qt.CursorShape.ArrowCursor)
        self._reading_original_style = _STYLE
        self.setStyleSheet(themed_style(_STYLE, browser.property("readingTheme")))
        shadow = QGraphicsDropShadowEffect(self)
        shadow.setOffset(0, 2)
        shadow.setBlurRadius(9)
        shadow.setColor(QColor(0, 0, 0, 46))
        self.setGraphicsEffect(shadow)
        row = QHBoxLayout(self)
        row.setContentsMargins(4, 4, 4, 4)
        row.setSpacing(1)
        self.copy_button = QPushButton("复制")
        self.translate_button = QPushButton("翻译")
        self.speech_button = QPushButton("▷ 朗读")
        self.translate_button.setToolTip("使用已选 AI 模型翻译选中文字")
        for button, width in ((self.copy_button, 3), (self.translate_button, 3), (self.speech_button, 4)):
            button.setAutoDefault(False)
            button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Expanding)
            row.addWidget(button, width)
            button.hide()
        self.hide()
        self.copy_button.clicked.connect(self._copy)
        self.translate_button.clicked.connect(self._translate)
        self.speech_button.clicked.connect(self.speak_or_stop)
        self.speech.changed.connect(self._render)
        self._view.installEventFilter(self)
        browser.selectionChanged.connect(self._selection_changed)
        browser.verticalScrollBar().valueChanged.connect(self.dismiss)
        browser.horizontalScrollBar().valueChanged.connect(self.dismiss)

    def _copy(self):
        if copy_selection(self.browser):
            self.copy_button.setText("✓")

    def _translate(self):
        value = selected_text(self.browser).strip()
        if value:
            self.dismiss()
            self.translation_requested.emit(value)

    def speak_or_stop(self):
        if self.speech.is_speaking():
            self.speech.stop()
        else:
            self.speech.speak(selected_text(self.browser))

    def _selection_changed(self):
        if not self.browser.textCursor().hasSelection():
            self.dismiss()
        elif not self._dragging and not self._release.isActive():
            # Keyboard selections and find() have no pointer release event.
            self._anchor = self.browser.cursorRect().center()
            self._show_selection()

    def _show_selection(self):
        self._expanded = self.browser.textCursor().hasSelection()
        self.copy_button.setText("复制")
        self._render()

    def dismiss(self):
        self._release.stop()
        self._expanded = False
        self._render()

    def _render(self):
        speaking = self.speech.is_speaking()
        # Observe outside clicks only while active. Keep tracking the feed during
        # narration even if it has momentarily scrolled this entire card away.
        active = self._expanded or speaking
        if active != self._active:
            self._active = active
            if active:
                QApplication.instance().installEventFilter(self)
            else:
                QApplication.instance().removeEventFilter(self)
        self.copy_button.setVisible(self._expanded)
        self.translate_button.setVisible(self._expanded)
        self.speech_button.setVisible(active)
        self.speech_button.setText("■ 停止" if speaking else "▷ 朗读")
        if not active:
            self.hide()
            return

        # A tall inline document is clipped by its outer feed's scroll area.
        area = self._view.visibleRegion().boundingRect().adjusted(4, 4, -4, -4)
        if area.width() < 80 or area.height() < 38:
            self.hide()
            return
        self.resize(min(186 if self._expanded else 80, area.width()), 38)
        right = area.right() - self.width() + 1
        if self._expanded:
            x = min(right, max(area.left(), self._anchor.x() - self.width() // 2))
            gap = 17
            y = self._anchor.y() - self.height() - gap
            if y < area.top():
                y = self._anchor.y() + gap
            y = max(area.top(), min(y, area.bottom() - self.height() + 1))
            self.move(x, y)
        else:
            # Cancelling a selection or scrolling must never hide the stop control.
            self.move(right, area.top())
        if self._avoid is not None and self._avoid.isVisible():
            button = self._avoid
            obstacle = button.rect().translated(self._view.mapFromGlobal(button.mapToGlobal(QPoint())))
            if self.geometry().intersects(obstacle.adjusted(-5, -5, 5, 5)):
                above = obstacle.top() - self.height() - 6
                if above >= area.top():
                    self.move(self.x(), above)
                else:
                    self.move(max(area.left(), obstacle.left() - self.width() - 6), self.y())
        self.show()
        self.raise_()

    def eventFilter(self, watched, event):
        kind = event.type()
        if watched is self._view:
            if kind in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonDblClick):
                self._dragging = event.button() == Qt.MouseButton.LeftButton
                self.dismiss()
            elif kind == QEvent.Type.MouseButtonRelease and event.button() == Qt.MouseButton.LeftButton:
                self._dragging = False
                self._anchor = event.position().toPoint()
                # QTextEdit finishes the selection in its own release handler.
                self._release.start(0)
            elif kind == QEvent.Type.Hide:
                self._dragging = False
                self.dismiss()
            elif kind == QEvent.Type.Resize:
                self.dismiss()
        elif kind == QEvent.Type.MouseButtonPress and isinstance(watched, QWidget):
            if watched is not self and not self.isAncestorOf(watched):
                self.dismiss()
        elif kind == QEvent.Type.Move and isinstance(watched, QWidget):
            if watched.isAncestorOf(self._view) and not watched.isWindow():
                self.dismiss()
        if kind in (QEvent.Type.Wheel, QEvent.Type.ContextMenu, QEvent.Type.ApplicationDeactivate):
            self.dismiss()
        return False
