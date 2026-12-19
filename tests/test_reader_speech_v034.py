"""Speech control tests use a silent engine and an isolated clipboard."""
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from PySide6.QtCore import QCoreApplication, QEvent, QLocale, QObject, Signal
from PySide6.QtGui import QTextCursor
from PySide6.QtWidgets import QApplication, QTextBrowser, QWidget

from zhigeng import reader_speech
from zhigeng.reader_speech import ReaderSpeech, copy_selection, selected_text, _utterances


class SilentVoice(QObject):
    State = SimpleNamespace(Ready=0, Speaking=1, Error=2)
    BoundaryHint = SimpleNamespace(Immediate=42)
    stateChanged = Signal(int)

    def __init__(self, parent):
        super().__init__(parent)
        self.locales = [QLocale("zh_CN"), QLocale("en_US")]
        self.current = self.locales[0]
        self.spoken = []
        self.stops = []
        self.status = self.State.Ready

    def availableLocales(self):
        return self.locales

    def locale(self):
        return self.current

    def setLocale(self, current):
        self.current = current

    def state(self):
        return self.status

    def transition(self, state):
        self.status = state
        self.stateChanged.emit(state)

    def say(self, text):
        self.spoken.append((self.current.name(), text))
        self.transition(self.State.Speaking)

    def stop(self, hint):
        self.stops.append(hint)
        self.transition(self.State.Ready)


class ReaderSpeechTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)

    def setUp(self):
        self.parent = QWidget()
        self.speech = ReaderSpeech(self.parent)
        self.states, self.errors = [], []
        self.speech.changed.connect(self.states.append)
        self.speech.error.connect(self.errors.append)
        self.voice = SilentVoice(self.parent)
        self.factory = self.enterContext(patch.object(reader_speech, "_system_engine", return_value=self.voice))

    def tearDown(self):
        self.parent.deleteLater()
        QCoreApplication.sendPostedEvents(self.parent, QEvent.Type.DeferredDelete)

    def test_copy_plain_selection_and_avoid_overwriting_clipboard_when_empty(self):
        browser = QTextBrowser(self.parent)
        text = "Day one.\n第二天。\nA < B"
        browser.setPlainText(text)
        with patch.object(reader_speech, "QApplication") as qt:
            self.assertFalse(copy_selection(browser))
            qt.clipboard.assert_not_called()
            cursor = browser.textCursor()
            cursor.setPosition(4)
            cursor.movePosition(QTextCursor.MoveOperation.End, QTextCursor.MoveMode.KeepAnchor)
            browser.setTextCursor(cursor)
            self.assertEqual(selected_text(browser), text[4:])
            self.assertTrue(copy_selection(browser))
            qt.clipboard.return_value.setText.assert_called_once_with(text[4:])
        self.factory.assert_not_called()

    def test_long_selection_exhausted_without_dropping_a_word_or_cjk_character(self):
        long_text = ("The night sky is clear. " * 8000 + "\n" + "星光落在水面。" * 21000
                     + "\n" + "x" * 3001 + "\nThe last sentence.")
        groups = list(_utterances(long_text))
        self.assertGreater(len(groups), 200)
        self.assertTrue(all(0 < len(part) <= reader_speech._CHUNK for _, part in groups))
        self.assertEqual("".join(long_text.split()), "".join("".join(part.split()) for _, part in groups))
        self.assertEqual(groups[-1][0], "en_US")
        self.assertIn(("zh_CN", "星光落在水面。"), list(_utterances("星光落在水面。")))
        self.assertNotIn("<", next(_utterances('<voice name="foo">Hello</voice>'))[1])

    def test_language_switches_and_completion(self):
        self.assertFalse(self.speech.speak(" \n "))
        self.assertTrue(self.speech.speak("Meet me near the pier.\n在码头附近见面。"))
        self.assertTrue(self.speech.is_speaking())
        self.factory.assert_not_called()
        self.app.processEvents()
        self.assertEqual(self.voice.spoken, [("en_US", "Meet me near the pier.")])
        self.voice.transition(self.voice.State.Ready)
        self.app.processEvents()
        self.assertEqual(self.voice.spoken[-1], ("zh_CN", "在码头附近见面。"))
        self.voice.transition(self.voice.State.Ready)
        self.app.processEvents()
        self.assertEqual(self.states, [True, False])
        self.assertFalse(self.speech.is_speaking())
        self.assertEqual(self.errors, [])

    def test_stop_cancels_pending_parts_and_is_idempotent(self):
        self.speech.speak("One.\n第二段。")
        self.app.processEvents()
        self.voice.transition(self.voice.State.Ready)
        self.speech.stop()
        self.speech.stop()
        self.app.processEvents()
        self.assertEqual(self.states, [True, False])
        self.assertEqual(self.voice.stops, [self.voice.BoundaryHint.Immediate])
        self.assertEqual(self.voice.spoken, [("en_US", "One.")])

    def test_hide_reader_stops_the_active_engine(self):
        self.parent.show()
        self.speech.speak("The train has left.")
        self.app.processEvents()
        self.parent.hide()
        self.assertEqual(self.states, [True, False])
        self.assertEqual(self.voice.stops, [self.voice.BoundaryHint.Immediate])

    def test_replacement_ignores_retired_engine_callbacks(self):
        new_voice = SilentVoice(self.parent)
        self.factory.side_effect = [self.voice, new_voice]
        self.speech.speak("Old.")
        self.app.processEvents()
        self.speech.speak("New.")
        self.app.processEvents()
        self.voice.transition(self.voice.State.Ready)
        self.app.processEvents()
        self.assertEqual(new_voice.spoken, [("en_US", "New.")])
        self.assertTrue(self.speech.is_speaking())
        self.assertEqual(self.voice.stops, [self.voice.BoundaryHint.Immediate])

    def test_missing_voice_and_playback_error_both_reset_state(self):
        self.voice.locales = [QLocale("zh_CN")]
        self.speech.speak("This is an English sentence.")
        self.app.processEvents()
        self.assertIn("英语", self.errors[-1])
        self.assertFalse(self.speech.is_speaking())
        self.assertEqual(self.voice.spoken, [])
        self.factory.return_value = second = SilentVoice(self.parent)
        self.speech.speak("新的一段。")
        self.app.processEvents()
        second.transition(second.State.Error)
        self.assertEqual(len(self.errors), 2)
        self.assertEqual(self.states, [True, False, True, False])

    def test_unavailable_component_is_nonfatal(self):
        self.factory.side_effect = ImportError()
        self.speech.speak("Test.")
        self.app.processEvents()
        self.assertEqual(self.states, [True, False])
        self.assertIn("组件", self.errors[-1])


if __name__ == "__main__":
    unittest.main()
