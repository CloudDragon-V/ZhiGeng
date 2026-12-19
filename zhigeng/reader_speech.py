"""Plain-text clipboard and on-device Windows narration for the article reader."""
import re

from PySide6.QtCore import QCoreApplication, QEvent, QLocale, QObject, QTimer, Signal, Slot
from PySide6.QtWidgets import QApplication


def selected_text(browser):
    return browser.textCursor().selectedText().replace("\u2029", "\n").replace("\u2028", "\n")


def copy_selection(browser):
    value = selected_text(browser)
    if not value:
        return False
    QApplication.clipboard().setText(value)
    return True


_CHUNK = 1200
_SENTENCE = re.compile(r"[。！？；]|[.!?;](?=\s)")


def _utterances(text):
    """Feed SAPI one sentence group at a time, switching voices between paragraphs."""
    pending, language = "", None
    for paragraph in re.finditer(r"[^\r\n\u2028\u2029]+", text):
        start, end = paragraph.span()
        while start < end:
            part = text[start:min(start + _CHUNK, end)]
            if start + len(part) < end:
                boundary = max((m.end() for m in _SENTENCE.finditer(part)), default=0)
                part = part[:boundary or part.rfind(" ") + 1 or len(part)]
            start += len(part)
            # A selection is prose. A leading '<' must never turn it into SAPI markup.
            part = part.strip().replace("<", "＜")
            if not part:
                continue
            han = len(re.findall(r"[\u3400-\u9fff]", part))
            words = len(re.findall(r"[A-Za-z]+", part))
            voice = "zh_CN" if han and han >= words else "en_US" if words else language
            if pending and (voice != language or len(pending) + len(part) >= _CHUNK):
                yield language, pending
                pending = ""
            language = voice
            pending = pending + "\n" + part if pending else part
    if pending:
        yield language, pending


def _system_engine(parent):
    # The WinRT default may expose only the Windows display language.
    from PySide6.QtTextToSpeech import QTextToSpeech
    return QTextToSpeech("sapi", parent)


class ReaderSpeech(QObject):
    changed = Signal(bool)
    error = Signal(str)

    def __init__(self, parent):
        super().__init__(parent)
        self._voice = self._parts = None
        self._next = QTimer(self)
        self._next.setSingleShot(True)
        self._next.timeout.connect(self._advance)
        parent.installEventFilter(self)
        parent.destroyed.connect(self.stop)
        QCoreApplication.instance().aboutToQuit.connect(self.stop)

    def eventFilter(self, watched, event):
        if event.type() in (QEvent.Type.Hide, QEvent.Type.Close):
            self.stop()
        return False

    def is_speaking(self):
        return self._parts is not None

    def speak(self, text):
        if not text or not text.strip():
            return False
        self.stop()
        self._parts = _utterances(text)
        self._next.start(0)
        self.changed.emit(True)
        return True

    @Slot()
    def stop(self):
        if not self.is_speaking():
            return
        self._parts = None
        self._next.stop()
        if self._voice is not None:
            voice, self._voice = self._voice, None
            voice.stop(voice.BoundaryHint.Immediate)
            voice.deleteLater()
        self.changed.emit(False)

    def _fail(self, message):
        self.stop()
        self.error.emit(message)

    def _advance(self):
        if not self.is_speaking():
            return
        locale, part = next(self._parts, (None, None))
        if part is None:
            self.stop()
            return
        if self._voice is None:
            try:
                self._voice = _system_engine(self)
            except (ImportError, RuntimeError):
                self._fail("本机朗读组件不可用")
                return
            self._voice.stateChanged.connect(self._state_changed)
            self._locales = self._voice.availableLocales()
        voice = self._voice
        if not self._locales or voice.state() == voice.State.Error:
            self._fail("请检查 Windows 语音包和声音输出设备")
            return
        if locale:
            wanted = QLocale(locale)
            available = [loc for loc in self._locales if loc.language() == wanted.language()]
            if not available:
                self._fail("请在 Windows 设置中安装" + ("中文" if locale == "zh_CN" else "英语") + "语音包")
                return
            chosen = wanted if wanted in available else available[0]
            if voice.locale() != chosen:
                voice.setLocale(chosen)
        if self.is_speaking():
            voice.say(part)

    def _state_changed(self, state):
        voice = self._voice
        if voice is None or self.sender() is not voice:
            return
        if state == voice.State.Error:
            self._fail("无法朗读，请检查 Windows 语音包和声音输出设备")
        elif state == voice.State.Ready:
            # Advance on the next event-loop turn, outside the SAPI callback.
            self._next.start(0)
