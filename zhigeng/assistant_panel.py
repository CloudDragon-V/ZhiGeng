"""A persistent, collapsible reading assistant with a ChatGPT-style chat layout."""
from __future__ import annotations

from copy import deepcopy
import re

from PySide6.QtCore import QEvent, QThread, QTimer, Qt, Signal, Slot
from PySide6.QtWidgets import (
    QApplication, QComboBox, QFrame, QHBoxLayout, QLabel, QPlainTextEdit,
    QPushButton, QScrollArea, QSizePolicy, QToolButton, QVBoxLayout, QWidget,
)

from .assistant_service import ReadingAssistantService
from .ai import AIError
from .paper_theme import STYLE, PAPER, INK, ACCENT, MUTED, LINE, PANEL
from .reading_theme import quiet_feedback

_RUNNING = set()

_ASSISTANT_ERRORS = {
    "助手返回的操作数量或格式无效", "助手回复字段无效", "助手回复长度无效",
    "当前消息没有要求执行这项操作，未采用助手的改动", "助手返回的操作字段无效",
    "助手返回了不支持的操作", "助手返回的设置字段无效", "设置操作包含多余字段",
    "助手返回了不允许修改的设置", "推送时间格式无效", "每期简报数量应为3—20条",
    "推送开关格式无效", "早报时间应早于晚报时间", "助手引用了未知信息来源",
    "信息来源操作格式无效", "当前消息未指定这个信息来源", "助手引用了未知文章",
    "文章状态操作格式无效", "当前消息未指定这篇文章", "阅读反馈无效",
    "文章状态必须为开关", "导航目标无效", "导航分类无效", "当前消息未指定此分类",
    "助手操作包含多余字段", "全局操作不能指定文章", "助手返回了重复的设置改动",
    "助手返回了重复操作", "AI 返回的阅读偏好文字无效", "AI 返回的屏蔽规则无效",
}


def _safe_panel_error(error):
    """Never echo request bodies, credentials, or arbitrary exception text."""
    message = str(error)
    if isinstance(error, AIError) and message in _ASSISTANT_ERRORS:
        return message
    safe_messages = {
        "请选择可用于文字对话的模型", "请输入1—4000字的对话内容", "找不到可讨论的简报",
        "这条简报只有标题，请先补全摘要或正文再生成评议",
        "这条消息没有明确要求调整阅读偏好，AI 返回的设置改动未采用",
        "未提出屏蔽要求，AI 返回的屏蔽改动未采用",
        "AI 回复未完整生成，未采用部分结果", "AI 未返回有效文字回复",
        "AI 回复为空或超过长度限制", "AI 没有返回有效 JSON 回复",
        "AI 返回了未授权的工具操作", "AI 返回了不允许修改的设置字段",
        "这次评议只含套式或防御性句子，未采用；可重新生成",
        "评议没有可采用的具体内容",
    }
    if isinstance(error, (AIError, ValueError)) and message in safe_messages:
        return message
    missing = re.fullmatch(r"(?:未配置|请先保存) (OpenAI|DeepSeek) API Key", message)
    if missing:
        return message + "，请先在设置中保存密钥。"
    if re.search(r"\b(?:401|403)\b", message):
        return "服务商未接受本次请求，请检查 API 密钥和模型权限。"
    if re.search(r"\b429\b", message):
        return "服务商暂时限制请求，请稍后重试并检查账户额度。"
    return "本次请求未完成，请检查网络、模型与 API 设置后重试。"


def _label(text="", name="", selectable=False):
    value = QLabel(str(text))
    value.setTextFormat(Qt.TextFormat.PlainText)
    value.setWordWrap(True)
    value.setObjectName(name)
    if selectable:
        value.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    return value


class ChatInput(QPlainTextEdit):
    """Enter submits, Shift+Enter inserts a line; IME composition stays intact."""
    submitted = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._composing = False
        self._commit_guard = False
        self.textChanged.connect(self._fit_height)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        QTimer.singleShot(0, self, self._fit_height)

    def _fit_height(self):
        rows = max(1, self.document().documentLayout().documentSize().height())
        height = min(120, max(52, int(rows * self.fontMetrics().lineSpacing() + 16)))
        if self.height() != height:
            self.setFixedHeight(height)

    def inputMethodEvent(self, event):
        was_composing = self._composing
        self._composing = bool(event.preeditString())
        if was_composing and event.commitString():
            self._commit_guard = True
            QTimer.singleShot(0, self, self._release_commit_guard)
        super().inputMethodEvent(event)

    def _release_commit_guard(self):
        self._commit_guard = False

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            if self._composing or self._commit_guard:
                super().keyPressEvent(event)
                return
            if not event.modifiers() & Qt.KeyboardModifier.ShiftModifier:
                event.accept()
                if not event.isAutoRepeat():
                    self.submitted.emit()
                return
        super().keyPressEvent(event)


class _AssistantWorker(QThread):
    completed = Signal(object)
    failed = Signal(str)
    text_received = Signal(str)

    def __init__(self, function):
        super().__init__()
        self.function = function

    def run(self):
        try:
            result = self.function(self.text_received.emit)
        except Exception as error:
            self.failed.emit(_safe_panel_error(error))
        else:
            self.completed.emit(result)


class _SessionCombo(QComboBox):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.arrow = QToolButton(self)
        self.arrow.setArrowType(Qt.ArrowType.DownArrow)
        self.arrow.setStyleSheet("QToolButton { border: none; background: transparent; }")
        self.arrow.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.arrow.setToolTip("查看历史对话")
        self.arrow.setAccessibleName("查看历史对话")
        self.arrow.clicked.connect(self.showPopup)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.arrow.setGeometry(self.width() - 28, 3, 24, max(12, self.height() - 6))
        self.arrow.raise_()


class AssistantPanel(QWidget):
    collapse_requested = Signal()
    context_cleared = Signal()
    plan_ready = Signal(object)
    busy_changed = Signal(bool)
    undo_requested = Signal(str)

    def __init__(self, store, context_provider, parent=None):
        super().__init__(parent)
        self.store = store
        self.context_provider = context_provider
        self.service = ReadingAssistantService(store)
        self.busy = False
        self.current_session_id = ""
        self.context_item = None
        self._worker = None
        self._request = None
        self._cancelled = False
        self._response_received = False
        self._stream_body = None
        self._stream_text = ""
        self._undo_available = {}
        self._drafts = {}
        self._message_widgets = []
        self._message_frames = []
        self._scroll_epoch = 0
        self._thought_tick = 0
        self.setMinimumWidth(280)
        self.setObjectName("readingAssistant")
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setStyleSheet(STYLE + f"""
            QWidget#readingAssistant {{ background: {PANEL}; border-left: 1px solid {LINE}; }}
            QLabel#assistantHeading {{ font-family: 'Microsoft YaHei UI', 'Microsoft YaHei'; font-size: 16px; font-weight: 600; color: {INK}; }}
            QLabel#assistantModel, QLabel#assistantInputHint {{ font-size: 11px; color: {MUTED}; }}
            QFrame#assistantContextFrame {{ background: transparent; border: none; border-top: 1px solid {LINE}; border-bottom: 1px solid {LINE}; }}
            QLabel#assistantContext {{ color: {MUTED}; font-size: 12px; }}
            QLabel#assistantMessage {{ font-family: 'Microsoft YaHei UI', 'Microsoft YaHei'; font-size: 14px; color: {INK}; padding: 0; }}
            QLabel#assistantRole {{ font-size: 11px; color: {ACCENT}; }}
            QFrame#userMessage {{ background: #e9e2d8; border: none; border-radius: 12px; border-bottom-right-radius: 3px; }}
            QFrame#assistantMessageFrame {{ background: transparent; border: none; }}
            QFrame#assistantActionResult {{ background: {PAPER}; border: none; border-left: 2px solid {LINE}; border-radius: 0; }}
            QFrame#assistantComposer {{ background: {PAPER}; border: 1px solid {LINE}; border-radius: 12px; }}
            QPlainTextEdit#assistantInput {{ background: {PAPER}; border: none; padding: 4px; font-size: 14px; color: {INK}; }}
            QPlainTextEdit#assistantInput:focus {{ border: none; }}
            QScrollArea#assistantScroll, QWidget#assistantMessages {{ background: transparent; border: none; }}
            QPushButton#assistantSmall {{ border: none; background: transparent; padding: 4px 6px; font-size: 11px; color: {MUTED}; }}
            QPushButton#assistantSmall:hover {{ background: #e9e2d8; color: {INK}; }}
            QPushButton#assistantNewChat {{ background: transparent; border: 1px solid {LINE}; border-radius: 5px; padding: 6px 8px; font-size: 12px; }}
            QPushButton#assistantNewChat:hover {{ background: {PAPER}; }}
            QComboBox#assistantSessions {{ background: transparent; border: 1px solid {LINE}; border-radius: 5px; padding: 6px 25px 6px 8px; font-size: 12px; }}
            QComboBox#assistantSessions:hover {{ background: {PAPER}; }}
            QPushButton#assistantSuggestion {{ text-align: left; border: none; border-bottom: 1px solid {LINE}; border-radius: 0; padding: 11px 3px; background: transparent; font-size: 12px; color: {INK}; }}
            QPushButton#assistantSuggestion:hover {{ color: {ACCENT}; background: {PAPER}; }}
            QPushButton#assistantSend {{ background: {ACCENT}; border: none; color: {PAPER}; border-radius: 16px; padding: 3px; font-size: 18px; min-width: 26px; min-height: 26px; }}
            QPushButton#assistantSend:hover {{ background: #84382f; }}
            QPushButton#assistantSend:disabled {{ background: #b99b90; }}
            QPushButton#assistantStop {{ background: transparent; border: 1px solid {LINE}; border-radius: 5px; padding: 5px 10px; font-size: 12px; }}
        """)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(18, 22, 18, 16)
        outer.setSpacing(12)

        heading = QHBoxLayout()
        heading.addWidget(_label("阅读秘书", "assistantHeading"), 1)
        self.collapse_button = QPushButton("收起 ›")
        self.collapse_button.setObjectName("assistantSmall")
        self.collapse_button.setAccessibleName("收起阅读秘书")
        self.collapse_button.clicked.connect(self.collapse_requested.emit)
        heading.addWidget(self.collapse_button)
        outer.addLayout(heading)
        self.model_label = _label("", "assistantModel")
        self.selectedmodel_label = self.model_label
        outer.addWidget(self.model_label)

        sessions = QHBoxLayout()
        self.session_combo = _SessionCombo()
        self.session_combo.setObjectName("assistantSessions")
        self.session_combo.setAccessibleName("历史对话")
        self.session_combo.setMinimumWidth(0)
        self.session_combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.session_combo.setMinimumContentsLength(6)
        self.session_combo.currentIndexChanged.connect(self._session_changed)
        sessions.addWidget(self.session_combo, 1)
        self.new_chat_button = QPushButton("＋ 新对话")
        self.new_chat_button.setObjectName("assistantNewChat")
        self.new_chat_button.clicked.connect(self.new_chat)
        sessions.addWidget(self.new_chat_button)
        outer.addLayout(sessions)

        self.context_frame = QFrame()
        self.context_frame.setObjectName("assistantContextFrame")
        context_row = QHBoxLayout(self.context_frame)
        context_row.setContentsMargins(1, 8, 0, 8)
        context_row.setSpacing(4)
        self._context_full_text = "聊阅读，也可以安排日报"
        self.context_label = _label(self._context_full_text, "assistantContext")
        self.context_label.setWordWrap(False)
        self.context_label.setMinimumWidth(0)
        self.context_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        context_row.addWidget(self.context_label, 1)
        self.clear_context_button = QPushButton("×")
        self.clear_context_button.setObjectName("assistantSmall")
        self.clear_context_button.setToolTip("不再带入这篇文章")
        self.clear_context_button.setAccessibleName("清除文章上下文")
        self.clear_context_button.clicked.connect(self._clear_context)
        self.clear_context_button.hide()
        context_row.addWidget(self.clear_context_button)
        outer.addWidget(self.context_frame)

        self.scroll = QScrollArea()
        self.scroll.setObjectName("assistantScroll")
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.messages_widget = QWidget()
        self.messages_widget.setObjectName("assistantMessages")
        self.messages_layout = QVBoxLayout(self.messages_widget)
        self.messages_layout.setContentsMargins(0, 12, 3, 12)
        self.messages_layout.setSpacing(24)
        self.messages_layout.addStretch()
        self.scroll.setWidget(self.messages_widget)
        self.scroll.viewport().installEventFilter(self)
        self.scroll.verticalScrollBar().sliderPressed.connect(self._scroll_interrupted)
        self.scroll.verticalScrollBar().actionTriggered.connect(self._scroll_interrupted)
        outer.addWidget(self.scroll, 1)

        tools = QHBoxLayout()
        self.status = _label("", "assistantModel")
        tools.addWidget(self.status, 1)
        self.undo_button = QPushButton("撤销上次操作")
        self.undo_button.setObjectName("assistantSmall")
        self.undo_button.clicked.connect(lambda: self.undo_requested.emit(self.current_session_id))
        self.undo_button.hide()
        tools.addWidget(self.undo_button)
        outer.addLayout(tools)

        self.composer = QFrame()
        self.composer.setObjectName("assistantComposer")
        compose = QVBoxLayout(self.composer)
        compose.setContentsMargins(10, 9, 10, 10)
        compose.setSpacing(5)
        self.input = ChatInput()
        self.input.setObjectName("assistantInput")
        self.input.setPlaceholderText("问一问，或让我整理一份主题简报…")
        self.input.setAccessibleName("给阅读秘书发消息")
        self.input.submitted.connect(self.send_message)
        self.input.textChanged.connect(self._save_draft)
        compose.addWidget(self.input)
        send_row = QHBoxLayout()
        self.input_hint = _label("Enter 发送 · Shift+Enter 换行", "assistantInputHint")
        send_row.addWidget(self.input_hint, 1)
        self.stop_button = QPushButton("停止")
        self.stop_button.setObjectName("assistantStop")
        self.stop_button.clicked.connect(self.stop_generation)
        self.stop_button.hide()
        send_row.addWidget(self.stop_button)
        self.send_button = QPushButton("↑")
        self.send_button.setObjectName("assistantSend")
        self.send_button.setFixedSize(32, 32)
        self.send_button.setToolTip("发送 · Enter")
        self.send_button.setAccessibleName("发送消息")
        self.send_button.clicked.connect(self.send_message)
        send_row.addWidget(self.send_button)
        compose.addLayout(send_row)
        outer.addWidget(self.composer)

        self.thinking_timer = QTimer(self)
        self.thinking_timer.setInterval(450)
        self.thinking_timer.timeout.connect(self._thinking)
        self.refresh_model()
        self._initialize_session()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "input_hint"):
            self.input_hint.setText("Enter 发送 · ⇧ 换行" if self.width() < 350 else "Enter 发送 · Shift+Enter 换行")
            self.input_hint.setToolTip("Enter 发送；Shift+Enter 换行")
            self._fit_context()
            self._fit_message_widths()
            QTimer.singleShot(0, self, self._fit_context)
            QTimer.singleShot(0, self, self._fit_message_widths)

    def _fit_context(self):
        width = max(20, self.context_label.width())
        text = self.context_label.fontMetrics().elidedText(self._context_full_text, Qt.TextElideMode.ElideRight, width)
        self.context_label.setText(text)
        self.context_label.setAccessibleName(self._context_full_text)

    def _fit_message_widths(self):
        available = max(120, self.scroll.viewport().width() - 3)
        for role, frame in self._message_frames:
            if role == "user":
                body = frame.findChild(QLabel, "assistantMessage")
                margins = frame.layout().contentsMargins()
                natural = max((body.fontMetrics().horizontalAdvance(line) for line in body.text().splitlines()), default=0)
                natural += margins.left() + margins.right() + 2
                frame.setFixedWidth(max(48, min(natural, int(available * .88))))
            else:
                frame.setMaximumWidth(available)

    def _initialize_session(self):
        sessions = self.store.list_assistant_sessions()
        saved = self.store.get_ui_state("assistant_last_session", None)
        if not sessions:
            session = self.store.create_assistant_session()
            saved = session["id"]
        elif saved not in {item["id"] for item in sessions}:
            saved = sessions[0]["id"]
        self.current_session_id = str(saved)
        self._refresh_sessions()
        self._load_session()

    def _refresh_sessions(self):
        self.session_combo.blockSignals(True)
        self.session_combo.clear()
        for session in self.store.list_assistant_sessions():
            self.session_combo.addItem(session["title"], session["id"])
        index = self.session_combo.findData(self.current_session_id)
        self.session_combo.setCurrentIndex(max(0, index))
        self.session_combo.blockSignals(False)

    def _save_draft(self):
        if self.current_session_id:
            self._drafts[self.current_session_id] = self.input.toPlainText()

    def _session_changed(self, index):
        session_id = self.session_combo.itemData(index)
        if self.busy or not session_id or session_id == self.current_session_id:
            return
        self._save_draft()
        self.current_session_id = str(session_id)
        self._load_session()

    def new_chat(self):
        if self.busy:
            return
        self._save_draft()
        self.current_session_id = self.store.create_assistant_session()["id"]
        self._refresh_sessions()
        self._load_session()
        self.input.setFocus()

    def _load_session(self):
        self._scroll_epoch += 1
        self._stream_body = None
        while self.messages_layout.count() > 1:
            item = self.messages_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        self._message_widgets.clear()
        self._message_frames.clear()
        messages = self.store.list_assistant_messages(self.current_session_id)
        if messages:
            for message in messages:
                self._append_message(message["role"], message["content"], follow=False)
        else:
            self._add_welcome()
        self.input.setPlainText(self._drafts.get(self.current_session_id, ""))
        self.status.clear()
        if self.busy and self._request and self._request["session_id"] == self.current_session_id:
            self._show_reply(self._stream_text or "正在回复…")
        self.set_undo_available(self._undo_available.get(self.current_session_id, False))
        self.store.set_ui_state("assistant_last_session", self.current_session_id)
        self._follow_bottom()

    def _add_welcome(self):
        welcome = QWidget()
        welcome.setObjectName("assistantWelcome")
        box = QVBoxLayout(welcome)
        box.setContentsMargins(1, 32, 1, 8)
        box.setSpacing(16)
        box.addWidget(_label("今天，一起读点什么？", "assistantHeading"))
        box.addWidget(_label("聊聊正在读的文章，或把日报安排得更合心意。", "assistantContext"))
        for title, draft in (
            ("生成一份主题简报", "帮我整理一期关于 AI 大模型发展的简报，10 条。"),
            ("调整我的阅读偏好", "以后多推荐机器人实际应用，少推娱乐八卦，保留其他兴趣。"),
            ("安排早晚日报", "把早报改到每天 08:30，晚报改到 21:00。"),
            ("讨论正在读的文章", "这篇内容最值得关注的变化是什么？"),
        ):
            example = QPushButton(title)
            example.setObjectName("assistantSuggestion")
            example.clicked.connect(lambda checked=False, text=draft: self._fill_example(text))
            box.addWidget(example)
        self.messages_layout.insertWidget(0, welcome)

    def _fill_example(self, text):
        self.input.setPlainText(text)
        self.input.setFocus()

    def refresh_model(self):
        settings = self.store.get_settings()
        provider = settings.get("ai_provider", "openai")
        self.model_label.setText(f"{ {'openai': 'OpenAI', 'deepseek': 'DeepSeek'}.get(provider, 'AI') } · {settings.get(provider + '_model', '')}")

    def set_context(self, item=None):
        self.context_item = deepcopy(item) if item else None
        if self.context_item:
            title = str(self.context_item.get("title") or "当前文章")
            self._context_full_text = "正在读 · " + title
            self.context_label.setToolTip(title)
        else:
            self._context_full_text = "聊阅读，也可以安排日报"
            self.context_label.setToolTip("")
        self.clear_context_button.setVisible(bool(self.context_item))
        self._fit_context()
        QTimer.singleShot(0, self, self._fit_context)

    def _clear_context(self):
        self.set_context(None)
        self.context_cleared.emit()

    def eventFilter(self, watched, event):
        if watched is self.scroll.viewport() and event.type() in (QEvent.Type.Wheel, QEvent.Type.MouseButtonPress):
            self._scroll_interrupted()
        return super().eventFilter(watched, event)

    def _scroll_interrupted(self, *_):
        self._scroll_epoch += 1

    def _follow_bottom(self):
        epoch = self._scroll_epoch
        def move(final=False):
            if epoch != self._scroll_epoch:
                return
            bar = self.scroll.verticalScrollBar()
            bar.setValue(bar.maximum())
            if not final:
                QTimer.singleShot(0, self, lambda: move(True))
        # The panel owns both deferred passes. Destroying a chat panel must
        # cancel them before its scroll area is accessed again.
        QTimer.singleShot(0, self, move)

    def _append_message(self, role, text, follow=None):
        for index in range(self.messages_layout.count() - 1):
            existing = self.messages_layout.itemAt(index).widget()
            if existing and existing.objectName() == "assistantWelcome":
                self.messages_layout.takeAt(index)
                existing.deleteLater()
                break
        bar = self.scroll.verticalScrollBar()
        near_bottom = bar.maximum() - bar.value() <= 35 if follow is None else follow
        row = QWidget()
        row.setProperty("messageRole", role)
        row_layout = QHBoxLayout(row)
        row_layout.setContentsMargins(0, 0, 0, 0)
        row_layout.setSpacing(0)
        frame = QFrame()
        frame.setObjectName("userMessage" if role == "user" else "assistantActionResult" if role == "system" else "assistantMessageFrame")
        content = QVBoxLayout(frame)
        content.setContentsMargins(13 if role != "assistant" else 1, 12 if role == "user" else 6, 13 if role != "assistant" else 1, 12 if role == "user" else 6)
        content.setSpacing(10)
        if role != "user":
            content.addWidget(_label("操作记录" if role == "system" else "知更", "assistantRole"))
        full_text = str(text)
        # These records come from MainWindow._assistant_operation_done as a
        # single system result. Do not edit user text or ordinary chat replies.
        appraisal_prefix = "AI 评议已保存：\n"
        if role == "system" and full_text.startswith(appraisal_prefix):
            from .appraisal import clean_appraisal
            value = clean_appraisal(full_text[len(appraisal_prefix):])
            full_text = appraisal_prefix + value if value else "AI 评议已保存"
        collapsed_text = None
        if role == "system" and len(full_text) > 360:
            lines = [line.strip() for line in full_text.splitlines() if line.strip()]
            preview_lines = [line[:79] + "…" if len(line) > 80 else line for line in lines[:6]]
            if len(lines) > 6:
                preview_lines[-1] = preview_lines[-1][:79] + "…"
            collapsed_text = "\n".join(preview_lines)
        body = _label(collapsed_text if collapsed_text is not None else full_text, "assistantMessage", selectable=True)
        body.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        content.addWidget(body)
        if collapsed_text is not None:
            expand = QPushButton("展开完整记录")
            expand.setObjectName("assistantSmall")
            expand.setProperty("recordExpanded", False)
            expand.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
            def toggle_record():
                # Opening an old record must not pull the reader to a pending reply.
                self._scroll_interrupted()
                expanded = not expand.property("recordExpanded")
                expand.setProperty("recordExpanded", expanded)
                body.setText(full_text if expanded else collapsed_text)
                expand.setText("收起" if expanded else "展开完整记录")
            expand.clicked.connect(toggle_record)
            content.addWidget(expand)
        if role == "assistant":
            copy_row = QHBoxLayout()
            copy = QPushButton("复制")
            copy.setObjectName("assistantSmall")
            def copy_message(checked=False):
                QApplication.clipboard().setText(body.text())
                copy.setProperty("readingTheme", self.property("readingTheme"))
                quiet_feedback(copy, "success")
            copy.clicked.connect(copy_message)
            copy_row.addWidget(copy)
            copy_row.addStretch()
            content.addLayout(copy_row)
        if role == "user":
            frame.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Preferred)
            row_layout.addStretch(1)
            row_layout.addWidget(frame, 0, Qt.AlignmentFlag.AlignRight)
        else:
            row_layout.addWidget(frame, 1)
        self.messages_layout.insertWidget(self.messages_layout.count() - 1, row)
        self._message_widgets.append((role, body, row))
        self._message_frames.append((role, frame))
        self._fit_message_widths()
        QTimer.singleShot(0, self, self._fit_message_widths)
        if near_bottom:
            self._follow_bottom()
        return body

    def _show_reply(self, text, state="streaming"):
        """Update one literal-text bubble; previews are never durable history."""
        if not self._request or self._request["session_id"] != self.current_session_id:
            return
        if self._stream_body is None:
            self._stream_body = self._append_message("assistant", text)
        else:
            bar = self.scroll.verticalScrollBar()
            near_bottom = bar.maximum() - bar.value() <= 35
            self._stream_body.setText(text)
            if near_bottom:
                self._follow_bottom()
        self._stream_body.setProperty("streamState", state)

    @Slot(str)
    def _reply_text(self, text):
        if self.sender() is not self._worker or self._cancelled or not self._request:
            return
        self._stream_text = text
        self._show_reply(text)
        self.thinking_timer.stop()
        if self._request["session_id"] == self.current_session_id:
            self.status.setText("正在回复…")

    def _interrupt_reply(self, message="回复中断，未保存"):
        text = self._stream_text + "\n\n" if self._stream_text else ""
        self._show_reply(text + "（" + message + "）", "interrupted")

    def _set_busy(self, value):
        self.busy = bool(value)
        self.send_button.setVisible(not value)
        self.send_button.setEnabled(not value)
        self.stop_button.setVisible(value)
        self.stop_button.setEnabled(value and not self._cancelled)
        self.new_chat_button.setEnabled(not value)
        self.session_combo.setEnabled(not value)
        self.undo_button.setEnabled(not value)
        self.busy_changed.emit(self.busy)

    def _thinking(self):
        if self.busy and not self._cancelled:
            self._thought_tick = (self._thought_tick + 1) % 4
            self.status.setText("正在思考" + "·" * self._thought_tick)

    def send_message(self):
        if self.busy:
            return
        text = self.input.toPlainText().strip()
        if not text:
            return
        if len(text) > 4000:
            self.status.setText("每条消息最多 4000 字，请分段发送。")
            return
        try:
            context = deepcopy(self.context_provider() or {})
            history = self.store.list_assistant_messages(self.current_session_id)
            self.store.add_assistant_message(self.current_session_id, "user", text)
            self.refresh_model()
        except Exception:
            self.status.setText("这条消息尚未发送，请稍后重试。")
            return
        self._request = {"session_id": self.current_session_id, "user_text": text, "context": context}
        self._cancelled = False
        self._response_received = False
        self._stream_body = None
        self._stream_text = ""
        self._append_message("user", text, follow=True)
        self._show_reply("正在回复…")
        self.input.clear()
        self._refresh_sessions()
        self.status.setText("正在思考…")
        self._set_busy(True)
        self.thinking_timer.start()
        worker = _AssistantWorker(lambda on_text: self.service.reply(text, history=history, context=context, on_text=on_text))
        self._worker = worker
        _RUNNING.add(worker)
        worker.completed.connect(self._reply_ready)
        worker.text_received.connect(self._reply_text)
        worker.failed.connect(self._failed)
        worker.finished.connect(self._finished)
        worker.start()

    @Slot(object)
    def _reply_ready(self, result):
        if self._cancelled or not self._request:
            return
        if not isinstance(result, dict) or not isinstance(result.get("reply"), str) or not result["reply"].strip() or not isinstance(result.get("actions"), list):
            self._interrupt_reply()
            self.status.setText("本次回复格式异常，请重试。")
            return
        request = self._request
        self._response_received = True
        self.stop_button.hide()
        try:
            self.store.add_assistant_message(request["session_id"], "assistant", result["reply"])
        except Exception:
            self._show_reply(result["reply"], "unsaved")
            self.status.setText("回复未能保存，本次操作未执行。")
            return
        self._show_reply(result["reply"], "complete")
        if request["session_id"] == self.current_session_id:
            self.status.setText("" if not result["actions"] else "正在处理你的安排…")
        self.thinking_timer.stop()
        self.plan_ready.emit(dict(deepcopy(request), result=deepcopy(result)))

    @Slot(str)
    def _failed(self, message):
        if self._cancelled:
            return
        self._interrupt_reply()
        if self._request and self._request["session_id"] == self.current_session_id:
            self.status.setText(message)
        self.thinking_timer.stop()
        if self._request:
            self.complete_actions(["这次请求未完成：" + message], session_id=self._request["session_id"])

    @Slot()
    def _finished(self):
        self.thinking_timer.stop()
        worker = self._worker
        self._worker = None
        if worker is not None:
            _RUNNING.discard(worker)
            worker.deleteLater()
        cancelled = self._cancelled
        self._request = None
        self._set_busy(False)
        if cancelled:
            self.status.setText("已停止。")

    def stop_generation(self):
        if not self.busy or self._cancelled or self._response_received:
            return
        self._cancelled = True
        self._interrupt_reply("已停止，未保存")
        self.thinking_timer.stop()
        self.stop_button.setEnabled(False)
        self.status.setText("已停止接收，正在等待当前请求结束…")
        if self._request:
            self.complete_actions(["已停止本次回复，未执行操作。"], session_id=self._request["session_id"])

    def complete_actions(self, results, session_id=None, undo_available=None):
        session_id = session_id or self.current_session_id
        lines = [str(line).strip() for line in results if str(line).strip()]
        if lines:
            text = "\n".join(lines)
            try:
                self.store.add_assistant_message(session_id, "system", text)
            except Exception:
                if session_id == self.current_session_id:
                    self.status.setText("操作记录未能保存。")
                return
            if session_id == self.current_session_id:
                self._append_message("system", text)
        if undo_available is not None:
            self.set_undo_available(undo_available, session_id)
        self._refresh_sessions()

    def set_undo_available(self, available, session_id=None):
        session_id = session_id or self.current_session_id
        self._undo_available[session_id] = bool(available)
        if session_id == self.current_session_id:
            self.undo_button.setVisible(bool(available))
            self.undo_button.setEnabled(not self.busy)

    def closeEvent(self, event):
        event.ignore()
        self.collapse_requested.emit()
