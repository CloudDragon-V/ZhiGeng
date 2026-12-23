"""Native, finite-feed desktop interface. Network work never runs on the GUI thread."""
from __future__ import annotations

from collections import deque
from datetime import datetime
import html
import json
import time
import uuid
from typing import Callable

from PySide6.QtCore import Qt, QThread, Signal, Slot, QObject, QTimer, QTime, QUrl, QEvent, QPropertyAnimation
from PySide6.QtGui import QIcon, QPixmap, QPainter, QColor, QDesktopServices
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QFrame, QLabel, QPushButton, QVBoxLayout,
    QHBoxLayout, QStackedWidget, QScrollArea, QDialog, QLineEdit,
    QTextEdit, QComboBox, QCheckBox, QSpinBox, QTimeEdit,
    QFormLayout, QDialogButtonBox, QMessageBox, QSystemTrayIcon, QMenu,
    QButtonGroup, QSizePolicy, QToolButton, QSplitter, QSlider, QGraphicsOpacityEffect,
)

from .credentials import get_secret, set_secret, delete_secret
from .schedule import due_slot, next_run, now_shanghai
from .platform_support import ensure_window_visible, set_autostart
from .inline_comments import InlineCommentsPanel
from .inline_reading import ExpandedBriefCard, FloatingCollapse
from .reading_policy import short_material
from .comment_count import comment_count
from .store import READING_LABELS, SOURCE_EDITION, reading_group

CATEGORIES = ["全部", "时事", "个人发展", "生活见闻", "兴趣探索"]
FEEDBACK_LABELS = {"useful": "值得看", "less": "少推此类", "unreliable": "不可信"}
PROVIDER_NAMES = {"openai": "OpenAI", "deepseek": "DeepSeek"}
DEFAULT_MODELS = {"openai": "gpt-6.2-sol", "deepseek": "deepseek-flash"}
SUGGESTED_MODELS = {"openai": ["gpt-6.2-sol", "gpt-6.2-astra"], "deepseek": ["deepseek-flash", "deepseek-v4-pro"]}

from .paper_theme import STYLE, FOCUS_STYLE, PaperSurface, TypesetLabel, ensure_fonts
from .newspaper_layout import NewspaperLayout
from .compact_card import CompactBriefCard
from .reading_theme import (THEME_LABELS, ThemeSurface, normalize_theme, apply_theme_tree,
                            feedback_style, quiet_feedback, palette)
from .card_interaction import ClickableBriefFrame
from .appraisal import clean_appraisal
from .content_quality import content_issue
from .brief_presentation import display_summary
from .impact import impact_label, valid_impact
from .reader_view import ArticleReaderDialog
from .article_content import has_readable_content, needs_article_content
from .reading_position import capture_position, restore_position



def make_icon() -> QIcon:
    pix = QPixmap(64, 64)
    pix.fill(Qt.GlobalColor.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setBrush(QColor("#713e32"))
    p.setPen(Qt.PenStyle.NoPen)
    p.drawRoundedRect(2, 2, 60, 60, 4, 4)
    p.setBrush(QColor("#f5ebd1"))
    p.drawEllipse(20, 15, 24, 24)
    p.setPen(QColor("#713e32"))
    p.setBrush(QColor("#713e32"))
    p.drawRect(11, 33, 42, 20)
    p.setPen(QColor("#f5ebd1"))
    p.drawLine(15, 38, 49, 38)
    p.drawLine(22, 45, 42, 45)
    p.end()
    return QIcon(pix)


def label(text: str, name: str = "", wrap: bool = False) -> QLabel:
    w = QLabel(str(text))
    w.setTextFormat(Qt.TextFormat.PlainText)
    if name:
        w.setObjectName(name)
    w.setWordWrap(wrap)
    return w


def button(text: str, callback: Callable | None = None, primary: bool = False) -> QPushButton:
    w = QPushButton(text)
    w.setCursor(Qt.CursorShape.PointingHandCursor)
    if primary:
        w.setObjectName("primary")
    if callback:
        w.clicked.connect(callback)
    return w


def clear_layout(layout):
    while layout.count():
        child = layout.takeAt(0)
        if child.widget():
            child.widget().hide()
            child.widget().deleteLater()
        elif child.layout():
            clear_layout(child.layout())


def pretty_time(value) -> str:
    if not value:
        return "时间未提供"
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        if dt.tzinfo:
            dt = dt.astimezone(now_shanghai().tzinfo)
        return dt.strftime("%m-%d %H:%M" if dt.year == now_shanghai().year else "%Y-%m-%d %H:%M")
    except (ValueError, TypeError):
        return str(value)[:38]


def open_url(url: str) -> bool:
    qurl = QUrl(str(url))
    if qurl.scheme() not in ("http", "https") or not qurl.host():
        return False
    return QDesktopServices.openUrl(qurl)


def evidence_text(item):
    if short_material(item):
        text = "来源原文"
    elif item.get("ai_summary"):
        text = "AI 整理"
    else:
        text = "正文摘录" if item.get("article_content") else "仅标题" if item.get("content_scope") == "title_only" else "个人摘录" if item.get("content_scope") == "user_import" else "来源摘要"
        if item.get("content_scope") == "video_description":
            text = "视频简介"
    check = item.get("verification")
    if isinstance(check, dict):
        text += " · 核查：" + str(check.get("verdict", "待核实"))
    return text


class Worker(QThread):
    done = Signal(object)
    failed = Signal(str)
    progress = Signal(str)

    def __init__(self, function: Callable):
        super().__init__()
        self.function = function

    def run(self):
        try:
            self.done.emit(self.function(self.progress.emit))
        except Exception as exc:
            # Credentials never enter UI errors; service layer should use safe errors.
            message = str(exc)
            for keyname in ("openai", "deepseek"):
                try:
                    secret = get_secret(keyname)
                    if secret:
                        message = message.replace(secret, "[已隐藏密钥]")
                except Exception:
                    pass
            self.failed.emit(message[:500] or "操作失败，请稍后重试。")


class RefreshDelivery(QObject):
    """Display committed entries immediately, spacing only simultaneous arrivals."""
    published = Signal(object)

    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.epoch = window._feed_input_epoch
        self.current = self.result = self.error = None
        self.finished = False
        self.pending = deque()
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.advance)
        self.published.connect(self.enqueue, Qt.ConnectionType.QueuedConnection)

    @Slot(object)
    def enqueue(self, snapshot):
        self.pending.append(snapshot)
        if not self.timer.isActive():
            self.advance()

    def advance(self):
        if not self.pending:
            return
        first = self.current is None
        self.current = self.pending.popleft()
        self.timer.start(150)
        self.window._present_arrival(self.current, first, self.epoch)
        if self.finished and not self.pending:
            self.complete()

    @Slot(object)
    def done(self, result):
        self.result = result

    @Slot(str)
    def failed(self, error):
        self.error = error

    @Slot()
    def complete(self):
        self.finished = True
        if self.pending:
            return
        self.timer.stop()
        try:
            if self.error:
                self.window._worker_failed(self.error)
            else:
                self.window._worker_done(self.result)
        finally:
            self.window._delivery = None
            self.window._worker_finished()
            self.deleteLater()


class ModelCombo(QComboBox):
    """Editable provider model list with the old text-field interface retained."""
    def __init__(self, editable=True):
        super().__init__()
        self.setEditable(editable)
        self.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setMinimumContentsLength(18)
        self.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.setMaxVisibleItems(12)
        self.dropdown_button = QToolButton(self)
        self.dropdown_button.setObjectName("modelDropdown")
        self.dropdown_button.setArrowType(Qt.ArrowType.DownArrow)
        self.dropdown_button.setToolTip("展开可选模型")
        self.dropdown_button.setAccessibleName("展开可选模型")
        self.dropdown_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.dropdown_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.dropdown_button.clicked.connect(self.showPopup)
        if self.lineEdit():
            self.lineEdit().setTextMargins(0, 0, 18, 0)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.dropdown_button.setGeometry(self.width() - 34, 2, 32, self.height() - 4)
        self.dropdown_button.raise_()

    def text(self):
        return self.currentText()

    def setText(self, value):
        self.setEditText(str(value))

    def setPlaceholderText(self, value):
        self.lineEdit().setPlaceholderText(value)


class SourceDialog(QDialog):
    def __init__(self, source=None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("编辑信息源" if source else "添加信息源")
        self.setMinimumWidth(520)
        self.source = source or {}
        box = QVBoxLayout(self)
        box.setContentsMargins(24, 24, 24, 24)
        box.setSpacing(15)
        box.addWidget(label("选择你愿意长期阅读的来源", "cardTitle"))
        form = QFormLayout()
        form.setSpacing(12)
        self.name = QLineEdit(self.source.get("name", ""))
        self.kind = QComboBox()
        self.kind.addItem("RSS / Atom 订阅", "rss")
        self.kind.addItem("B站热门视频（免费）", "bilibili")
        self.kind.addItem("GitHub 近期高星项目", "github")
        self.kind.setCurrentIndex(max(0, self.kind.findData(self.source.get("kind", "rss"))))
        self.url = QLineEdit(self.source.get("url", ""))
        self.url.setPlaceholderText("RSS 或 Atom 订阅地址")
        self.url.setReadOnly(self.kind.currentData() != "rss")
        self.kind.currentIndexChanged.connect(self.kind_changed)
        self.category = QComboBox()
        self.category.addItems(CATEGORIES[1:])
        self.category.setCurrentText(self.source.get("category", "时事"))
        self.enabled = QCheckBox("启用这个来源")
        self.enabled.setChecked(bool(self.source.get("enabled", True)))
        form.addRow("名称", self.name)
        form.addRow("类型", self.kind)
        form.addRow("订阅地址", self.url)
        form.addRow("内容分类", self.category)
        form.addRow("", self.enabled)
        box.addLayout(form)
        actions = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        actions.button(QDialogButtonBox.StandardButton.Save).setText("保存信息源")
        actions.button(QDialogButtonBox.StandardButton.Cancel).setText("取消")
        actions.accepted.connect(self.validate)
        actions.rejected.connect(self.reject)
        box.addWidget(actions)
        apply_theme_tree(self, getattr(parent, "reading_theme_id", "desk"))

    def kind_changed(self, index):
        presets = {"bilibili": ("B站 · 热门视频", "https://www.bilibili.com/v/popular/all", "兴趣探索"),
                   "github": ("GitHub · 近期高星项目", "https://github.com/trending", "个人发展")}
        kind = self.kind.itemData(index)
        self.url.setReadOnly(kind in presets)
        if kind in presets:
            name, url, category = presets[kind]
            self.url.setText(url)
            self.name.setText(name)
            self.category.setCurrentText(category)
        else:
            self.name.setText(self.source.get("name", "") if self.source.get("kind") == "rss" else "")
            self.url.setText(self.source.get("url", "") if self.source.get("kind") == "rss" else "")

    def validate(self):
        if not self.name.text().strip() or not self.url.text().strip():
            QMessageBox.warning(self, "还差一点", "请填写名称和订阅地址。")
            return
        if self.kind.currentData() == "rss":
            url = QUrl(self.url.text().strip())
            if url.scheme() not in ("http", "https") or not url.host():
                QMessageBox.warning(self, "地址格式", "RSS 地址应以 http:// 或 https:// 开头。")
                return
        self.accept()

    def result_source(self):
        value = dict(self.source)
        value.update(name=self.name.text().strip(), kind=self.kind.currentData(), url=self.url.text().strip(), category=self.category.currentText(), enabled=self.enabled.isChecked())
        return value


class ImportDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("保存一篇文章")
        self.resize(660, 560)
        box = QVBoxLayout(self)
        box.setContentsMargins(24, 24, 24, 24)
        box.setSpacing(12)
        box.addWidget(label("把值得留住的内容放进来", "cardTitle"))
        box.addWidget(label("粘贴你已获得的正文或摘录。这里不会自动读取登录后的网页。", "muted", True))
        self.title_edit = QLineEdit()
        self.title_edit.setPlaceholderText("文章标题")
        self.url_edit = QLineEdit()
        self.url_edit.setPlaceholderText("原文链接（可选，http / https）")
        self.body_edit = QTextEdit()
        self.body_edit.setAcceptRichText(False)
        self.body_edit.setPlaceholderText("粘贴正文或摘录…")
        self.category = QComboBox()
        self.category.addItems(CATEGORIES[1:])
        self.category.setCurrentText("兴趣探索")
        for w in (self.title_edit, self.url_edit, self.category, self.body_edit):
            box.addWidget(w)
        box.addWidget(button("保存到收藏", self.validate, True))
        apply_theme_tree(self, getattr(parent, "reading_theme_id", "desk"))

    def validate(self):
        if not self.title_edit.text().strip() or not self.body_edit.toPlainText().strip():
            QMessageBox.warning(self, "内容还不完整", "请填写标题，并粘贴正文或摘录。")
            return
        url = self.url_edit.text().strip()
        if url and (QUrl(url).scheme() not in ("http", "https") or not QUrl(url).host()):
            QMessageBox.warning(self, "链接格式", "原文链接仅支持 http / https。")
            return
        self.accept()


class MainWindow(QMainWindow):
    def __init__(self, store, engine, auto_start: bool = True):
        super().__init__()
        ensure_fonts()
        self.store = store
        self.engine = engine
        self.worker = None
        self.busy = False
        self.pending_quit = False
        self.current_category = "全部"
        self.selected_digest_id = None
        self._feed_ids = []
        self._feed_limit = 60
        seed = self.store.get_ui_state("feed_shuffle_seed_v015", "")
        self._feed_shuffle_seed = seed[:128] if isinstance(seed, str) else ""
        self._feed_scroll_pending = False
        self._feed_scroll_epoch = 0
        self._feed_scroll_direction = 0
        self._feed_input_epoch = 0
        self._feed_last_wheel = float('-inf')
        self._feed_wheel_burst = 0
        self._feed_auto_burst = -1
        self._feed_auto_after = 0.0
        self._feed_refresh_context = None
        self._delivery = None
        self._feed_new_ids = set()
        self._task_kind = ""
        self._task_slot = ""
        self._notify = False
        self._last_deleted = None
        self._inline_workers = {}
        self._import_origins = {}
        self._inline_open = set()
        self._expanded_articles = {}
        self._title_translations = {}
        self._translation_reader = None
        self._inline_panels = {}
        self._inline_bookmarks = {}
        self._inline_messages = {}
        self._reader_dialog = None
        self._assistant_context_id = None
        self._assistant_undo = {}
        self._assistant_task = None
        self._assistant_jobs = []
        self._reader_return_index = 0
        self._reader_queue = []
        self._task_summary_id = None
        self._pending_summary_id = None
        self._pending_summary_force = False
        self._reading_bookmarks = {}
        self._position_pending = {}
        self._position_generation = {}
        self._position_input_surfaces = {}
        self._model_provider = "openai"
        self._model_drafts = dict(DEFAULT_MODELS)
        self._model_lists = {"openai": [], "deepseek": []}
        self._model_list_origins = {}
        self._stored_key_state = {}
        self._feed_zoom = max(70, min(130, int(self.store.get_ui_state("feed_zoom", 100))))
        self._fitting_feed = False
        self._load_model_catalog()
        self._task_model_provider = None
        self._allow_system_changes = auto_start
        self.setWindowTitle("知更简报 · 按自己的节奏了解世界")
        self.setWindowIcon(make_icon())
        available = QApplication.primaryScreen().availableGeometry()
        self.resize(min(1040, available.width() - 40), min(860, available.height() - 65))
        self.setMinimumSize(700, 560)
        self.reading_theme_id = normalize_theme(self.store.get_ui_state("reading_theme_v019", "desk"))
        self.setStyleSheet(STYLE + FOCUS_STYLE)
        self._build_shell()
        self._build_feed()
        self._build_saved()
        self._build_sources()
        self._build_settings()
        self._build_assistant()
        for name in ("feed", "saved"):
            area = getattr(self, name + "_scroll")
            for surface in (area, area.viewport(), area.verticalScrollBar()):
                self._position_input_surfaces[surface] = name
                surface.installEventFilter(self)
        self._setup_tray()
        self.feed_new_button = button("查看新简报", self._show_new_briefs)
        self.feed_new_button.setObjectName("viewNewBriefs")
        self.feed_new_button.hide()
        self.statusBar().addPermanentWidget(self.feed_new_button)
        self.set_reading_theme(self.reading_theme_id, remember=False)
        self.reload_all()
        self.timer = QTimer(self)
        self.timer.setInterval(30_000)
        self.timer.timeout.connect(self.check_schedule)
        if auto_start:
            self.timer.start()
            QTimer.singleShot(1000, self._startup)
        from .context_menu import AppContextMenuFilter
        self._context_filter = AppContextMenuFilter(self)
        QApplication.instance().installEventFilter(self._context_filter)

    def build_context_menu(self, target=None, global_pos=None, native_menu=None):
        from .context_menu import build_context_menu
        return build_context_menu(self, target, global_pos, native_menu)

    def context_toggle_saved(self, item_id):
        self.toggle_saved(item_id)
        self._chat_article_changed(item_id)

    def context_regenerate(self, item_id):
        if not self.busy:
            self.open_article(item_id, load_summary=False)
            self.fetch_article_summary(item_id, force=True)

    def _build_shell(self):
        self.reading_focus = True
        root = ThemeSurface(self.reading_theme_id)
        root.setObjectName("focusRoot")
        self.setCentralWidget(root)
        shell = QVBoxLayout(root)
        shell.setContentsMargins(0, 0, 0, 0)
        shell.setSpacing(0)
        self.focus_toolbar = QFrame()
        self.focus_toolbar.setObjectName("focusToolbar")
        toolbar = QHBoxLayout(self.focus_toolbar)
        toolbar.setContentsMargins(10, 4, 10, 4)
        toolbar.setSpacing(5)
        self.reading_menu_button = button("☰", None)
        self.reading_menu_button.setObjectName("readingMenu")
        self.reading_menu_button.setAccessibleName("阅读菜单")
        self.reading_menu = QMenu(self.reading_menu_button)
        self.reading_menu_button.setMenu(self.reading_menu)
        toolbar.addWidget(self.reading_menu_button)
        self.nav_group = QButtonGroup(self)
        self.nav_buttons = []
        for index, title in enumerate(("我的简报", "我的收藏", "信息来源", "偏好与推送")):
            nav = button(title.removeprefix("我的"), lambda checked=False, i=index: self.navigate(i))
            nav.setAccessibleName(title)
            nav.setObjectName("sectionTab")
            nav.setCheckable(True)
            self.nav_group.addButton(nav, index)
            self.nav_buttons.append(nav)
            toolbar.addWidget(nav)
            self.reading_menu.addAction(title, nav.click)
        self.home_button = self.nav_buttons[0]
        self.home_button.setChecked(True)
        self.reading_menu.addAction("AI 设置", self.show_ai_settings)
        self.reading_menu.addSeparator()
        self.reading_menu.addAction("刷新排序", self.shuffle_feed_order)
        self.fetch_action = self.reading_menu.addAction("获取 10 条简报", lambda: self.fetch_briefs())
        self.reading_menu.addSeparator()
        self.feed_tools_action = self.reading_menu.addAction("筛选、历史与阅读设置")
        self.feed_tools_action.setCheckable(True)
        self.feed_tools_action.triggered.connect(self.set_feed_tools_visible)
        self.filter_button = button("筛选", self.feed_tools_action.trigger)
        self.filter_button.setToolTip("分类、历史、缩放与阅读设置")
        self.filter_button.setCheckable(True)
        self.feed_tools_action.toggled.connect(self.filter_button.setChecked)
        toolbar.addWidget(self.filter_button)
        self.reading_menu.addAction("阅读秘书", lambda: self.set_assistant_visible(True))
        theme_menu = self.reading_menu.addMenu("阅读风格")
        self.theme_actions = {}
        for theme_id, title in THEME_LABELS.items():
            action = theme_menu.addAction(title)
            action.setCheckable(True)
            action.triggered.connect(lambda checked=False, theme_id=theme_id: self.set_reading_theme(theme_id))
            self.theme_actions[theme_id] = action
        toolbar.addStretch()
        self.focus_refresh_button = button("刷新", self.shuffle_feed_order)
        self.focus_refresh_button.setObjectName("shuffleFeed")
        self.focus_refresh_button.setAccessibleName("刷新排序")
        self.focus_refresh_button.setToolTip("随机调整当前简报的顺序，不联网")
        toolbar.addWidget(self.focus_refresh_button)
        self.focus_fetch_button = button("获取 10 条", lambda: self.fetch_briefs())
        self.focus_fetch_button.setObjectName("fetchBriefs")
        self.focus_fetch_button.setToolTip("获取 10 条新简报，完成一条就置顶一条")
        toolbar.addWidget(self.focus_fetch_button)
        toolbar.addSpacing(6)
        self.focus_assistant_button = button("AI 对话", lambda: self.set_assistant_visible(not self.assistant_panel.isVisible()))
        toolbar.addWidget(self.focus_assistant_button)
        self.ai_settings_button = button("AI 设置", self.show_ai_settings)
        self.ai_settings_button.setObjectName("aiSettings")
        self.ai_settings_button.setToolTip("服务商、模型和 API 密钥")
        toolbar.addWidget(self.ai_settings_button)
        shell.addWidget(self.focus_toolbar)
        body = QWidget()
        row = QHBoxLayout(body)
        shell.addWidget(body, 1)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)
        self.stack = QStackedWidget()
        self.main_splitter = QSplitter(Qt.Orientation.Horizontal)
        self.main_splitter.setChildrenCollapsible(False)
        self.main_splitter.setHandleWidth(6)
        self.stack.setMinimumWidth(430)
        self.stack.setMaximumWidth(900)
        self.reading_host = QWidget()
        centered = QHBoxLayout(self.reading_host)
        centered.setContentsMargins(0, 0, 0, 0)
        centered.setSpacing(0)
        centered.addStretch()
        centered.addWidget(self.stack, 1)
        centered.addStretch()
        self.main_splitter.addWidget(self.reading_host)
        row.addWidget(self.main_splitter, 1)
        self.assistant_rail = QFrame()
        self.assistant_rail.setFixedWidth(42)
        rail = QVBoxLayout(self.assistant_rail)
        rail.setContentsMargins(2, 20, 2, 10)
        self.assistant_open_button = button("‹\n阅\n读\n秘\n书", lambda: self.set_assistant_visible(True))
        self.assistant_open_button.setToolTip("展开阅读秘书")
        self.assistant_open_button.setObjectName("openReadingAssistant")
        rail.addWidget(self.assistant_open_button)
        rail.addStretch()
        row.addWidget(self.assistant_rail)
        self.assistant_rail.hide()
        self.statusBar().clearMessage()
        self.undo_delete_button = button("撤销删除", self.undo_last_delete)
        self.undo_delete_button.setObjectName("undoDeletion")
        self.statusBar().addPermanentWidget(self.undo_delete_button)
        self.undo_delete_button.hide()

    def set_reading_theme(self, theme_id, remember=True):
        """Repaint in place: open readers, drafts and streaming cursors stay alive."""
        theme_id = normalize_theme(theme_id)
        self.reading_theme_id = theme_id
        if remember:
            self.store.set_ui_state("reading_theme_v019", theme_id)
        bars = [(area.verticalScrollBar(), area.verticalScrollBar().value())
                for area in self.findChildren(QScrollArea)]
        apply_theme_tree(self, theme_id)
        self.setStyleSheet(self.styleSheet() + feedback_style(theme_id) +
                          "QWidget#focusRoot { background: transparent; } QMenu::item:disabled { color: " +
                          palette(theme_id)['muted'] + "; }")
        for card in self.findChildren(CompactBriefCard):
            card.set_reading_theme(theme_id)
        for action_id, action in self.theme_actions.items():
            action.setChecked(action_id == theme_id)
        if self._reader_dialog and self._reader_dialog.comments_panel is not None:
            self._reader_dialog.comments_panel.set_reading_theme(theme_id)
        for bar, value in bars:
            bar.setValue(value)
        self.statusBar().clearMessage()

    def _quiet_task_feedback(self, state):
        self.statusBar().clearMessage()
        kind = self._task_kind
        refreshing = kind in ("refresh", "scroll_refresh") or (
            kind == "assistant_operation" and self._assistant_task and self._assistant_task["action"]["type"] == "fetch_briefs")
        controls = (self.focus_fetch_button,) if refreshing else (
            self.list_models_button,) if kind == "models" else (self.test_ai_button,) if kind == "test_ai" else ()
        if kind == "article_summary" and self._reader_dialog:
            controls = (self._reader_dialog.summary_button,)
        for control in controls:
            quiet_feedback(control, state, animate=refreshing)

    def _article_action_feedback(self, item_id, action, state):
        self.statusBar().clearMessage()
        for card in self.findChildren(CompactBriefCard):
            if card.item.get("id") == item_id:
                quiet_feedback(getattr(card, action + "_button", None), state)
        for card in self._expanded_articles.values():
            if card.item_id == item_id:
                quiet_feedback(getattr(card, action + "_button", None), state)

    def _build_assistant(self):
        from .assistant_panel import AssistantPanel
        from .assistant_actions import AssistantActionExecutor
        self.assistant_executor = AssistantActionExecutor(self.store)
        self.assistant_panel = AssistantPanel(self.store, self._assistant_context, self)
        self.main_splitter.addWidget(self.assistant_panel)
        self.main_splitter.setStretchFactor(0, 1)
        self.main_splitter.setStretchFactor(1, 0)
        self.assistant_panel.collapse_requested.connect(lambda: self.set_assistant_visible(False))
        self.assistant_panel.context_cleared.connect(self._clear_assistant_context)
        self.assistant_panel.plan_ready.connect(self._assistant_plan_ready)
        self.assistant_panel.undo_requested.connect(self._assistant_undo_requested)
        self.assistant_panel.busy_changed.connect(self._assistant_busy_changed)
        self.main_splitter.splitterMoved.connect(self._assistant_width_changed)
        self.set_assistant_visible(bool(self.store.get_ui_state("focus_assistant_expanded_v018", False)), remember=False)

    def set_assistant_visible(self, visible, remember=True):
        if not hasattr(self, "assistant_panel"):
            return
        bookmarks = {name: self._capture_view(name) for name in ("feed", "saved")}
        if not visible and self.assistant_panel.isVisible():
            self.store.set_ui_state("assistant_width", self.assistant_panel.width())
        self.assistant_panel.setVisible(visible)
        self.assistant_rail.hide()
        if visible:
            width = max(280, min(520, int(self.store.get_ui_state("assistant_width", 340))))
            self.main_splitter.setSizes([max(430, self.main_splitter.width() - width), width])
        if remember:
            self.store.set_ui_state("focus_assistant_expanded_v018", bool(visible))
        for name, bookmark in bookmarks.items():
            self._restore_view(name, bookmark)

    def _assistant_width_changed(self, *_):
        if self.assistant_panel.isVisible():
            self.store.set_ui_state("assistant_width", self.assistant_panel.width())

    def _clear_assistant_context(self):
        self._assistant_context_id = None

    def _assistant_busy_changed(self, busy):
        if not busy and self.pending_quit:
            QTimer.singleShot(0, self.quit_app)

    def _assistant_context(self):
        settings = self.store.get_settings()
        allowed = ("profile", "blocked_terms", "blocked_authors", "morning_time", "evening_time", "schedule_enabled", "max_items", *self.reading_checks)
        page = ("feed", "saved", "sources", "settings")[min(self.stack.currentIndex(), 3)] if not self._reader_dialog else "reader"
        rows = self.store.list_items(limit=60, saved_only=True) if page == "saved" else self.store.list_brief_items(limit=60, category="" if self.current_category == "全部" else self.current_category, digest_id=self.selected_digest_id, shuffle_seed=self._feed_shuffle_seed, content_only=self._feed_content_only())
        fields = ("id", "title", "source_name", "category", "published_at", "read", "saved", "dismissed", "feedback")
        items = [dict({key: row.get(key) for key in fields}, summary=display_summary(row)[:400]) for row in rows]
        selected = self.store.get_item(self._assistant_context_id) if self._assistant_context_id else None
        if selected:
            selected = {key: selected.get(key) for key in (*fields, "summary", "ai_summary", "ai_appraisal", "article_summary", "article_content", "content", "source_content", "content_scope", "url", "author", "author_id", "author_profile_url", "platform", "source_content_trimmed")}
            selected["ai_appraisal"] = clean_appraisal(selected.get("ai_appraisal"))
        return {"settings": {key: settings[key] for key in allowed}, "sources": [{key: source.get(key) for key in ("id", "name", "enabled", "kind", "category", "url", "author_id", "author_profile_url")} for source in self.store.list_sources()], "items": items,
                "selected_article": selected, "current_page": page, "current_category": self.current_category,
                "statistics": self.store.stats(), "operation_busy": self.busy}

    def _assistant_plan_ready(self, plan):
        if self.pending_quit:
            return
        session_id = plan["session_id"]
        result, context = plan["result"], plan["context"]
        actions = result.get("actions") or []
        if any(action["type"] == "undo_last" for action in actions) and len(actions) != 1:
            self.assistant_panel.complete_actions(["这次操作未执行：请把撤销与新的修改分开安排。"], session_id=session_id)
            return
        changes = [a for a in actions if a["type"] in ("update_preferences", "update_schedule", "set_source_enabled", "set_item_state")]
        setting_fields = {key for action in changes if action["type"] in ("update_preferences", "update_schedule") for key in action["changes"]}
        messages = []
        if changes:
            drafts = self._assistant_setting_drafts()
            if any(drafts[key] != context["settings"][key] for key in setting_fields):
                self.assistant_panel.complete_actions(["本次操作未执行：偏好页中这些设置有尚未保存的修改，请先保存后再安排。"], session_id=session_id)
                return
            try:
                applied = self.assistant_executor.apply(changes, context)
            except ValueError as error:
                self.assistant_panel.complete_actions(["本次操作未执行：" + str(error)], session_id=session_id)
                return
            messages.extend(applied["messages"])
            if applied.get("undo"):
                self._assistant_undo[session_id] = applied["undo"]
            self._chat_preferences_changed(setting_fields)
            self._render_lists()
            self.render_sources()
            self._sync_reader_flags()
        for action in actions:
            kind = action["type"]
            if kind in ("update_preferences", "update_schedule", "set_source_enabled", "set_item_state"):
                continue
            if kind == "undo_last":
                self._assistant_undo_requested(session_id)
            elif kind == "navigate":
                self.navigate(("feed", "saved", "sources", "settings").index(action["page"]))
                if action["page"] == "feed":
                    category = action.get("category", "全部")
                    for control in self.category_group.buttons():
                        control.setChecked(control.text() == category)
                    self.change_category(category)
                messages.append("已打开" + {"feed": action.get("category", "全部") + "简报", "saved": "我的收藏", "sources": "信息来源", "settings": "偏好与推送"}[action["page"]] + "。")
            elif kind == "open_article":
                self.open_article(action["target_id"])
                title = (self.store.get_item(action["target_id"]) or {}).get("title", "文章")
                messages.append("已打开阅读：" + title)
            elif kind == "refresh":
                messages.append("已重新排列当前简报。" if self.shuffle_feed_order() else "当前简报不足两条。")
            elif kind in ("fetch_briefs", "generate_topic_digest", "appraise", "fetch_summary", "find_commentary"):
                self._assistant_jobs.append({"session_id": session_id, "action": action})
                messages.append("开始整理「" + action["topic"] + "」主题简报。完成后会保存为独立一期。" if kind == "generate_topic_digest" else
                                {"fetch_briefs": "正在获取 10 条新简报。", "appraise": "已安排生成这篇的 AI 评议。", "fetch_summary": "已安排补全这篇摘要。", "find_commentary": "已安排查找这篇的各界评论。"}[kind])
        if messages:
            self.assistant_panel.complete_actions(messages, session_id=session_id, undo_available=bool(self._assistant_undo.get(session_id)))
        self._start_next_assistant_job()

    def _assistant_undo_requested(self, session_id):
        token = self._assistant_undo.get(session_id)
        if not token:
            self.assistant_panel.complete_actions(["这段对话目前没有可撤销的修改。"], session_id=session_id, undo_available=False)
            return
        setting_fields = {key for entity in token.get("entities", []) if entity["kind"] == "settings" for key in entity["before"]}
        settings, drafts = self.store.get_settings(), self._assistant_setting_drafts()
        if any(drafts[key] != settings[key] for key in setting_fields):
            self.assistant_panel.complete_actions(["未能撤销：偏好页中这些设置有尚未保存的修改，请先保存。"], session_id=session_id)
            return
        try:
            result = self.assistant_executor.undo(token)
        except ValueError as error:
            self.assistant_panel.complete_actions(["未能撤销：" + str(error)], session_id=session_id)
            return
        self._assistant_undo.pop(session_id, None)
        self._chat_preferences_changed(setting_fields)
        self._render_lists()
        self.render_sources()
        self.assistant_panel.complete_actions(result["messages"], session_id=session_id, undo_available=False)
        self._sync_reader_flags()

    def _sync_reader_flags(self):
        if self._reader_dialog:
            item = self.store.get_item(self._reader_dialog.item_id)
            if item:
                self._reader_dialog.save_button.setText("已收藏" if item.get("saved") else "收藏这篇")
            self._update_reader_navigation()

    def _start_next_assistant_job(self):
        if self.busy or self.pending_quit or not self._assistant_jobs:
            return
        job = self._assistant_jobs.pop(0)
        action = job["action"]
        kind, item_id = action["type"], action.get("target_id")
        self._assistant_task = job
        self._task_kind = "assistant_operation"
        self._task_slot = ""
        self._notify = False
        if kind == "fetch_briefs":
            self._start_manual_fetch()
            return

        def work(progress):
            if kind == "generate_topic_digest":
                return self.engine.generate_topic_digest(action["topic"], max_items=action.get("max_items"), progress=progress)
            if kind == "fetch_summary":
                return self.engine.ensure_article_summary(item_id, force=True, progress=progress)
            if kind == "find_commentary":
                return self.engine.find_commentary(item_id, force=True, progress=progress)
            from .discussion import DiscussionService
            item = self.store.get_item(item_id)
            if not item:
                raise ValueError("文章已不存在。")
            value = DiscussionService(self.store).appraise(item)
            self.store.save_appraisal(item_id, value, expected_item=item)
            return {"item_id": item_id, "appraisal": value}
        self._start_worker(work)

    def _assistant_operation_done(self, result):
        job = self._assistant_task
        if not job:
            return
        action = job["action"]
        kind = action["type"]
        show_new_digest = False
        if kind == "fetch_briefs":
            self.render_digest_choices()
            self._quiet_task_feedback("success" if result.get("status") in ("ready", "partial") else "failed")
            message = (f"本期新增 {len(result.get('item_ids') or [])} 条简报。" if result.get("status") in ("ready", "partial") else "这次未取得新简报，已有内容仍可阅读。")
            if result.get("errors"):
                message += "\n本次来源状态：" + "；".join(map(str, result["errors"]))[:600]
        elif kind == "generate_topic_digest":
            count = len(result.get("item_ids") or [])
            success = result.get("status") in ("ready", "partial") and count > 0
            if success:
                message = f"「{action['topic']}」主题简报已保存，共 {count} 条。可在简报期数中选择「{result.get('title', action['topic'])}」阅读。"
                requested = result.get("requested_count")
                if isinstance(requested, int) and count < requested:
                    message += f"本次相关材料不足 {requested} 条，已保留可用的 {count} 条。"
                for item_id in result["item_ids"]:
                    item = self.store.get_item(item_id)
                    if item:
                        message += "\n• " + str(item.get("title") or "未命名简报")[:200]
                # Background work must not interrupt an article or another conversation.
                if (self.assistant_panel.current_session_id == job["session_id"]
                        and not self._reader_dialog
                        and self.stack.currentIndex() in (0, 1)):
                    self.selected_digest_id = result["id"]
                    show_new_digest = True
                    self.current_category = "全部"
                    for control in self.category_group.buttons():
                        control.setChecked(control.text() == "全部")
                    self.navigate(0)
            else:
                message = "这次未能生成「" + action["topic"] + "」主题简报。" + str(result.get("message") or "没有取得足够的相关材料。")
            if result.get("errors"):
                message += "\n" + "；".join(map(str, result["errors"]))[:600]
            self.render_digest_choices()
        elif kind == "appraise":
            appraisal = clean_appraisal(result.get("appraisal"))
            message = "AI 评议已保存：\n" + appraisal if appraisal else "本次评议没有可展示的内容，请重新生成。"
        elif kind == "fetch_summary":
            item = result.get("item") or {}
            message = str(result.get("message") or "摘要处理完成。")
            content = display_summary(item)
            if content:
                message += "\n" + str(content)[:2000]
        else:
            entries = result.get("entries") or []
            message = f"已找到 {len(entries)} 条相关评论与解读。"
            for entry in entries[:6]:
                message += "\n\n" + str(entry.get("author") or entry.get("source") or "来源") + "：" + str(entry.get("summary") or entry.get("title") or "")[:500]
                if entry.get("url"):
                    message += "\n" + str(entry["url"])
        self.assistant_panel.complete_actions([message], session_id=job["session_id"])
        self.render_feed(reset_position=show_new_digest)
        self.render_saved()
        self.render_sources()
        if action.get("target_id"):
            self._chat_article_changed(action["target_id"])
        self.statusBar().clearMessage()
        if kind == "generate_topic_digest" and not success:
            self.statusBar().showMessage("主题简报未生成，原因见右侧对话。", 10000)

    def _page(self, title, subtitle=""):
        page = PaperSurface()
        page.setObjectName("content")
        box = QVBoxLayout(page)
        box.setContentsMargins(30, 24, 30, 14)
        box.setSpacing(14)
        if subtitle:
            box.addWidget(label("知 更 书 房  /  ZHIGENG", "eyebrow"))
        box.addWidget(label(title, "heading"))
        if subtitle:
            box.addWidget(label(subtitle, "subheading", True))
        self.stack.addWidget(page)
        return page, box

    def _scroll(self, newspaper=False):
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        contents = QWidget()
        contents.setObjectName("scrollContents")
        contents.setStyleSheet("QWidget#scrollContents { background: transparent; }")
        layout = NewspaperLayout(contents, editorial=True, breakpoint=760) if newspaper else QVBoxLayout(contents)
        layout.setContentsMargins(0, 0, 8, 0)
        layout.setSpacing(24 if newspaper else 14)
        scroll.setWidget(contents)
        return scroll, layout

    def _build_feed(self):
        page = QWidget()
        page.setObjectName("focusFeed")
        outer = QVBoxLayout(page)
        outer.setContentsMargins(13, 0, 7, 0)
        outer.setSpacing(0)
        self.feed_tools = QFrame()
        self.feed_tools.setObjectName("feedTools")
        box = QVBoxLayout(self.feed_tools)
        box.setContentsMargins(0, 8, 0, 8)
        box.setSpacing(6)
        outer.addWidget(self.feed_tools)
        self.feed_tools.hide()
        self.stack.addWidget(page)
        masthead = QHBoxLayout()
        title_box = QVBoxLayout()
        title_box.setSpacing(3)
        title_box.addWidget(label("THE ZHIGENG JOURNAL  /  朝夕刊", "mastheadEyebrow"))
        title = label("知更简报", "newspaperMasthead")
        title.setStyleSheet("font-size: 30px; padding: 0;")
        title_box.addWidget(title)
        masthead.addLayout(title_box, 2)
        self.edition_date = label("", "editionMeta", True)
        self.edition_date.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        masthead.addWidget(self.edition_date, 1)
        box.addLayout(masthead)
        rule = QFrame()
        rule.setObjectName("mastheadRule")
        rule.setFixedHeight(5)
        box.addWidget(rule)
        strip = QFrame()
        strip.setObjectName("scheduleStrip")
        stripbox = QHBoxLayout(strip)
        stripbox.setContentsMargins(0, 3, 0, 5)
        self.schedule_label = label("早报 08:00    ·    晚报 20:00", "editionMeta", True)
        stripbox.addWidget(self.schedule_label)
        stripbox.addStretch()
        box.addWidget(strip)
        selectors = QHBoxLayout()
        selectors.setSpacing(4)
        self.category_group = QButtonGroup(self)
        for cat in (*CATEGORIES, *READING_LABELS.values()):
            b = button(cat)
            b.setObjectName("chip")
            b.setCheckable(True)
            b.setChecked(cat == "全部")
            b.clicked.connect(lambda checked=False, c=cat: self.change_category(c))
            self.category_group.addButton(b)
            selectors.addWidget(b)
        box.addLayout(selectors)
        edition_selector = QHBoxLayout()
        edition_selector.setSpacing(8)
        edition_selector.addWidget(label("阅览", "editionMeta"))
        self.digest_combo = ModelCombo(editable=False)
        self.digest_combo.dropdown_button.setToolTip("查看全部或指定一期简报")
        self.digest_combo.dropdown_button.setAccessibleName("选择简报期数")
        self.digest_combo.setMinimumContentsLength(10)
        self.digest_combo.setMinimumWidth(156)
        self.digest_combo.setMaximumWidth(200)
        self.digest_combo.currentIndexChanged.connect(self.digest_changed)
        edition_selector.addWidget(self.digest_combo)
        self.delete_digest_button = button("删除本期", self.delete_current_digest)
        self.delete_digest_button.setObjectName("deleteDigest")
        edition_selector.addWidget(self.delete_digest_button)
        self.show_pending_content = QCheckBox("显示待补全")
        self.show_pending_content.setObjectName("showPendingContent")
        self.show_pending_content.setToolTip("查看保留的历史合集、标题索引和摘要不足条目")
        self.show_pending_content.setChecked(bool(self.store.get_ui_state("show_pending_content_v015", False)))
        self.show_pending_content.toggled.connect(self._toggle_pending_content)
        edition_selector.addWidget(self.show_pending_content)
        edition_selector.addStretch()
        self.view_mode = QComboBox()
        self.view_mode.setObjectName("viewMode")
        self.view_mode.setAccessibleName("简报版式")
        self.view_mode.addItem("5条 / 屏", "fitfive")
        self.view_mode.addItem("自由报刊", "newspaper")
        self.view_mode.addItem("单栏阅读", "single")
        mode = self.store.get_ui_state("feed_view_mode_v018", "fitfive")
        self.view_mode.setCurrentIndex(max(0, self.view_mode.findData(mode)))
        self.view_mode.currentIndexChanged.connect(self._change_feed_view)
        edition_selector.addWidget(self.view_mode)
        box.addLayout(edition_selector)
        zoom_row = QHBoxLayout()
        zoom_row.setSpacing(6)
        zoom_row.addWidget(label("阅读缩放", "editionMeta"))
        self.zoom_out_button = button("A−", lambda: self.set_reading_zoom(self._feed_zoom - 5))
        self.zoom_in_button = button("A＋", lambda: self.set_reading_zoom(self._feed_zoom + 5))
        for control in (self.zoom_out_button, self.zoom_in_button):
            control.setFixedSize(35, 26)
            control.setStyleSheet("padding: 2px; border: 0; font-size: 14px;")
        self.reading_zoom = QSlider(Qt.Orientation.Horizontal)
        self.reading_zoom.setObjectName("readingZoom")
        self.reading_zoom.setRange(70, 130)
        self.reading_zoom.setSingleStep(5)
        self.reading_zoom.setMaximumWidth(150)
        self.reading_zoom.setValue(self._feed_zoom)
        self.reading_zoom.valueChanged.connect(self.set_reading_zoom)
        self.reading_zoom_label = label(str(self._feed_zoom) + "%", "editionMeta")
        zoom_row.addWidget(self.zoom_out_button)
        zoom_row.addWidget(self.reading_zoom)
        zoom_row.addWidget(self.zoom_in_button)
        zoom_row.addWidget(self.reading_zoom_label)
        zoom_row.addStretch()
        zoom_row.addWidget(label("点开读全文", "editionMeta"))
        box.addLayout(zoom_row)
        self.feed_meta = label("尚未生成简报", "muted", False)
        self.feed_meta.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.feed_meta.setMaximumHeight(18)
        box.addWidget(self.feed_meta)
        self.feed_banner = label("", "banner", False)
        self.feed_banner.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.feed_banner.hide()
        self.feed_banner.setMaximumHeight(42)
        box.addWidget(self.feed_banner)
        self.feed_scroll, self.feed_layout = self._scroll(newspaper=True)
        self.feed_scroll.collapse_button = FloatingCollapse(self, self.feed_scroll)
        if mode in ("single", "fitfive"):
            self.feed_layout.breakpoint = 100000
        if mode == "fitfive":
            self.feed_layout.setSpacing(0)
        outer.addWidget(self.feed_scroll, 1)

    def set_feed_tools_visible(self, visible):
        if not hasattr(self, "feed_tools"):
            return
        self.navigate(0)
        bookmark = self._capture_view("feed")
        self.feed_tools.setVisible(bool(visible))
        self.feed_tools_action.setChecked(bool(visible))
        self._fit_feed_cards()
        self._restore_view("feed", bookmark)

    def _change_feed_view(self):
        self.store.set_ui_state("feed_view_mode_v018", self.view_mode.currentData())
        self.feed_layout.breakpoint = 760 if self.view_mode.currentData() == "newspaper" else 100000
        self.feed_layout.setSpacing(0 if self.view_mode.currentData() == "fitfive" else 24)
        self.render_feed()

    def set_reading_zoom(self, percent):
        self._feed_zoom = max(70, min(130, int(percent)))
        self.reading_zoom.blockSignals(True)
        self.reading_zoom.setValue(self._feed_zoom)
        self.reading_zoom.blockSignals(False)
        self.reading_zoom_label.setText(str(self._feed_zoom) + "%")
        self.zoom_out_button.setEnabled(self._feed_zoom > 70)
        self.zoom_in_button.setEnabled(self._feed_zoom < 130)
        self.store.set_ui_state("feed_zoom", self._feed_zoom)
        if self.view_mode.currentData() == "fitfive":
            self._fit_feed_cards()
        else:
            self.render_feed()

    def _fit_feed_cards(self):
        if not hasattr(self, "feed_scroll") or self._fitting_feed:
            return
        self._fitting_feed = True
        try:
            locked = self.view_mode.currentData() == "fitfive"
            height = max(1, self.feed_scroll.viewport().height() // 5)
            self.feed_layout.compact_height = height if locked else None
            for index in range(self.feed_layout.count()):
                widget = self.feed_layout.itemAt(index).widget()
                if isinstance(widget, CompactBriefCard):
                    widget.configure(height, self._feed_zoom)
            self.feed_layout.invalidate()
            self.feed_scroll.widget().updateGeometry()
        finally:
            self._fitting_feed = False

    def feed_metrics(self):
        from PySide6.QtCore import QPoint
        viewport = self.feed_scroll.viewport()
        cards = []
        for index in range(self.feed_layout.count()):
            widget = self.feed_layout.itemAt(index).widget()
            if widget is None or not widget.property("articleId"):
                continue
            top = widget.mapTo(viewport, QPoint()).y()
            cards.append({"id": str(widget.property("articleId")), "top": top,
                          "bottom": top + widget.height(), "height": widget.height(),
                          "title_size": getattr(widget, "title_size", 0),
                          "summary_size": getattr(widget, "summary_size", 0),
                          "summary_lines": getattr(widget, "summary_lines", 0),
                          "content_height": getattr(widget, "content_height", 0),
                          "summary": getattr(widget, "summary", ""), "source": getattr(widget, "source", "")})
        count = sum(1 for row in cards if row["top"] >= 0 and row["bottom"] <= viewport.height())
        return {"zoom": self._feed_zoom, "fit_five": self.view_mode.currentData() == "fitfive",
                "viewport": {"width": viewport.width(), "height": viewport.height()},
                "cards": cards, "fully_visible": count}

    def _build_saved(self):
        _, box = self._page("我的收藏", "留住有价值的文章，需要的时候再回来。")
        row = QHBoxLayout()
        self.saved_meta = label("", "muted")
        row.addWidget(self.saved_meta)
        row.addStretch()
        row.addWidget(button("＋ 保存文章 / 摘录", self.import_article))
        box.addLayout(row)
        scroll, self.saved_layout = self._scroll()
        self.saved_scroll = scroll
        scroll.collapse_button = FloatingCollapse(self, scroll)
        box.addWidget(scroll, 1)

    def _build_sources(self):
        _, box = self._page("信息来源", "来源由你选择。每次获取的结果与异常，都会留在这里。")
        row = QHBoxLayout()
        self.source_search = QLineEdit()
        self.source_search.setPlaceholderText("搜索名称、网站或类型")
        self.source_search.setClearButtonEnabled(True)
        row.addWidget(self.source_search, 1)
        self.source_category = QComboBox()
        self.source_category.addItems(["全部分类", *CATEGORIES[1:], *READING_LABELS.values()])
        row.addWidget(self.source_category)
        self.source_state = QComboBox()
        self.source_state.addItems(["全部状态", "已启用", "已暂停", "获取失败", "本次新增"])
        row.addWidget(self.source_state)
        self.add_source_button = button("＋ 添加信息源", self.add_source, True)
        row.addWidget(self.add_source_button)
        box.addLayout(row)
        self.source_count = label("", "muted")
        box.addWidget(self.source_count)
        self.source_scroll, self.source_layout = self._scroll()
        box.addWidget(self.source_scroll, 1)
        self._source_limit = 16
        self.source_search.textChanged.connect(self._filter_sources)
        self.source_category.currentIndexChanged.connect(self._filter_sources)
        self.source_state.currentIndexChanged.connect(self._filter_sources)













    def _panel(self, title, subtitle=""):
        p = QFrame()
        p.setObjectName("panel")
        v = QVBoxLayout(p)
        v.setContentsMargins(20, 18, 20, 20)
        v.setSpacing(12)
        v.addWidget(label(title, "cardTitle"))
        if subtitle:
            v.addWidget(label(subtitle, "muted", True))
        return p, v

    def _build_settings(self):
        _, box = self._page("偏好与推送")
        scroll, content = self._scroll()
        self.settings_scroll = scroll
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        box.addWidget(scroll, 1)
        panel, v = self._panel("早晚推送", "使用北京时间（Asia/Shanghai）。可在下方修改默认时间。")
        self.schedule_enabled = QCheckBox("开启每天两次定时简报")
        self.schedule_enabled.setObjectName("scheduleEnabled")
        v.addWidget(self.schedule_enabled)
        times = QHBoxLayout()
        times.addWidget(label("早报"))
        self.morning_time = QTimeEdit()
        self.morning_time.setDisplayFormat("HH:mm")
        self.morning_time.setObjectName("morningTime")
        times.addWidget(self.morning_time)
        times.addSpacing(20)
        times.addWidget(label("晚报"))
        self.evening_time = QTimeEdit()
        self.evening_time.setDisplayFormat("HH:mm")
        self.evening_time.setObjectName("eveningTime")
        times.addWidget(self.evening_time)
        times.addStretch()
        self.notification_button = button("测试系统通知", self.test_notification)
        times.addWidget(self.notification_button)
        v.addLayout(times)
        self.autostart = QCheckBox("登录 Windows 后自动启动并在托盘运行")
        self.close_to_tray = QCheckBox("关闭窗口时留在托盘，继续接收早晚简报")
        v.addWidget(self.autostart)
        v.addWidget(self.close_to_tray)
        v.addWidget(label("保持软件在托盘运行即可接收推送；电脑恢复运行后补当天最近一期。", "muted", True))
        form = QFormLayout()
        self.max_items = QSpinBox()
        self.max_items.setRange(3, 20)
        self.max_items.setSuffix(" 条 / 期")
        form.addRow("定时简报条数", self.max_items)
        v.addLayout(form)
        content.addWidget(panel)

        panel, v = self._panel("AI 设置")
        self.ai_panel = panel
        v.setSpacing(8)
        self.ai_enabled = QCheckBox("使用 AI 整理简报")
        v.addWidget(self.ai_enabled)
        form = QFormLayout()
        form.setHorizontalSpacing(12)
        form.setVerticalSpacing(7)
        self.provider_combo = ModelCombo(editable=False)
        self.provider_combo.dropdown_button.setToolTip("选择 AI 服务商")
        self.provider_combo.dropdown_button.setAccessibleName("选择 AI 服务商")
        self.provider_combo.setObjectName("aiProvider")
        for provider, name in PROVIDER_NAMES.items():
            self.provider_combo.addItem(name, provider)
        self.provider_combo.currentIndexChanged.connect(self.provider_changed)
        self.model_edit = ModelCombo()
        self.model_edit.setObjectName("modelSelector")
        self.model_edit.setPlaceholderText("下拉选择，或直接输入任意模型 ID")
        model_row = QHBoxLayout()
        model_row.addWidget(self.model_edit, 1)
        self.list_models_button = button("读取模型列表", self.fetch_models)
        self.list_models_button.setToolTip("读取账户可用的模型并展开选择；填入的新密钥会先保存。")
        self.list_models_button.setEnabled(hasattr(self.engine, "list_models"))
        model_row.addWidget(self.list_models_button)
        self.openai_key = QLineEdit()
        self.openai_key.setEchoMode(QLineEdit.EchoMode.Password)
        self.openai_key.setObjectName("openaiKey")
        self.deepseek_key = QLineEdit()
        self.deepseek_key.setEchoMode(QLineEdit.EchoMode.Password)
        self.deepseek_key.setObjectName("deepseekKey")
        form.addRow("AI 服务商", self.provider_combo)
        form.addRow("模型", model_row)
        self.model_status = label("", "muted", True)
        form.addRow("", self.model_status)
        self.delete_openai_button = button("删除", lambda: self.remove_key("openai"))
        self.delete_deepseek_button = button("删除", lambda: self.remove_key("deepseek"))
        self.key_fields = {"openai": self.openai_key, "deepseek": self.deepseek_key}
        self.key_save_buttons = {}
        self.key_reveal_buttons = {}
        self.key_state_labels = {}
        for name, title, field, delete in (("openai", "OpenAI API Key", self.openai_key, self.delete_openai_button), ("deepseek", "DeepSeek API Key", self.deepseek_key, self.delete_deepseek_button)):
            key_group = QVBoxLayout()
            key_group.setSpacing(3)
            key_row = QHBoxLayout()
            key_row.addWidget(field, 1)
            reveal = button("显示", lambda checked=False, key=name: self.toggle_key_visibility(key))
            reveal.setToolTip("显示或隐藏当前输入")
            save = button("保存", lambda checked=False, key=name: self.save_key(key), True)
            save.setObjectName("saveKey_" + name)
            key_row.addWidget(reveal)
            key_row.addWidget(save)
            key_row.addWidget(delete)
            key_group.addLayout(key_row)
            state = label("", "muted")
            key_group.addWidget(state)
            self.key_save_buttons[name] = save
            self.key_reveal_buttons[name] = reveal
            self.key_state_labels[name] = state
            field.textChanged.connect(lambda text, key=name: self.key_draft_changed(key))
            field.returnPressed.connect(lambda key=name: self.save_key(key))
            form.addRow(title, key_group)
        form.addRow("AI 调用", label("不限制调用次数", "muted"))
        v.addLayout(form)
        self.provider_hint = label("", "muted", True)
        v.addWidget(self.provider_hint)
        self.key_status = label("", "muted", True)
        v.addWidget(self.key_status)
        row = QHBoxLayout()
        self.test_ai_button = button("测试 AI 连接（可能产生费用）", self.test_ai)
        self.test_ai_button.setEnabled(hasattr(self.engine, "test_ai"))
        row.addWidget(self.test_ai_button)
        row.addStretch()
        v.addLayout(row)
        v.addWidget(label("密钥保存在 Windows 凭据管理器；输入框留空会保留已有密钥。", "muted", True))
        content.addWidget(panel)

        panel, v = self._panel("我的阅读偏好", "勾选后，每期 10 条优先各选一篇。有合适的内容就加入，其余位置留给其他主题。")
        self.reading_checks = {}
        for key, title in READING_LABELS.items():
            description = "分级阅读、日常表达和英文写作" if key == "english" else "中英文故事、科幻、悬疑和生活随笔"
            check = QCheckBox(f"{title}　·　{description}")
            check.setAccessibleName(title)
            check.setToolTip("取消勾选后按普通来源参与选稿。如需停用，请在“信息来源”中选择相应分类。")
            self.reading_checks["prefer_" + key] = check
            v.addWidget(check)
        self.profile_edit = QTextEdit()
        self.profile_edit.setAcceptRichText(False)
        self.profile_edit.setMinimumHeight(140)
        self.profile_edit.setMaximumHeight(200)
        v.addWidget(self.profile_edit)
        v.addWidget(label("AI 按这里的个人情况分别估计现实影响与阅读影响。前者看事情怎样改变你的生活，后者看读完后判断、行动或情绪的变化。两项都是 0–5 分。", "muted", True))
        v.addWidget(label("在“信息来源”中按阅读分类筛选，可以单独启用或暂停每个来源。", "muted", True))
        content.addWidget(panel)

        panel, v = self._panel("内容过滤", "按关键词和作者过滤新简报。")
        form = QFormLayout()
        self.blocked_terms = QTextEdit()
        self.blocked_terms.setAcceptRichText(False)
        self.blocked_terms.setMaximumHeight(90)
        self.blocked_terms.setPlaceholderText("一行一个关键词或短语；宽泛词可能误伤正常内容")
        self.blocked_authors = QTextEdit()
        self.blocked_authors.setAcceptRichText(False)
        self.blocked_authors.setMaximumHeight(75)
        self.blocked_authors.setPlaceholderText("一行一个作者名称")
        form.addRow("不想看到的表达", self.blocked_terms)
        form.addRow("屏蔽作者", self.blocked_authors)
        v.addLayout(form)
        content.addWidget(panel)
        self.save_settings_button = button("保存全部设置", lambda: self.save_preferences(), True)
        box.addWidget(self.save_settings_button)
        content.addStretch()

    def show_ai_settings(self):
        self.navigate(3)
        if self.assistant_panel.isVisible() and self.settings_scroll.horizontalScrollBar().maximum():
            self.set_assistant_visible(False, remember=False)
        self.settings_scroll.horizontalScrollBar().setValue(0)
        self.provider_combo.setFocus(Qt.FocusReason.ShortcutFocusReason)
        self.settings_scroll.verticalScrollBar().setValue(self.ai_panel.y())

    def _setup_tray(self):
        self.tray = QSystemTrayIcon(make_icon(), self)
        self.tray.setToolTip("知更简报 · 早晚各一份")
        menu = QMenu(self)
        menu.addAction("打开知更简报", self.show_from_tray)
        menu.addAction("获取 10 条简报", lambda: self.fetch_briefs(notify=True))
        menu.addSeparator()
        menu.addAction("退出知更简报", self.quit_app)
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(lambda reason: self.show_from_tray() if reason in (QSystemTrayIcon.ActivationReason.Trigger, QSystemTrayIcon.ActivationReason.DoubleClick) else None)
        self.tray.messageClicked.connect(self.show_from_tray)
        if QSystemTrayIcon.isSystemTrayAvailable():
            self.tray.show()

    def show_from_tray(self):
        if self.isMinimized():
            self.setWindowState(self.windowState() & ~Qt.WindowState.WindowMinimized)
        self.show()
        visible = ensure_window_visible(self)
        self.raise_()
        self.activateWindow()
        return visible

    def navigate(self, index):
        self._feed_input_epoch += 1
        if self._reader_dialog:
            self._close_reader()
        self.stack.setCurrentIndex(index)
        self.nav_buttons[index].setChecked(True)
        if index == 1:
            self.render_saved()
        elif index == 2:
            self.render_sources()

    def _render_lists(self):
        self.render_feed()
        self.render_saved()

    def reload_all(self):
        self.render_digest_choices()
        self._render_lists()
        self.render_sources()
        self.load_preferences()
        self.update_schedule_label()

    def render_digest_choices(self):
        digests = self.store.list_digests(limit=None)
        self.digest_combo.blockSignals(True)
        self.digest_combo.clear()
        self.digest_combo.addItem("全部简报", None)
        for d in digests:
            self.digest_combo.addItem(f"{d.get('title', '简报')} · {pretty_time(d.get('created_at'))}", d["id"])
        index = self.digest_combo.findData(self.selected_digest_id)
        self.digest_combo.setCurrentIndex(index if index >= 0 else 0)
        self.selected_digest_id = self.digest_combo.currentData()
        self.digest_combo.blockSignals(False)
        self.delete_digest_button.setEnabled(bool(self.selected_digest_id))
        self.delete_digest_button.setToolTip("先选择一期简报再删除" if not self.selected_digest_id else "删除当前这一期，收藏保留")

    def _reset_feed_scope(self):
        self._feed_input_epoch += 1
        self._feed_limit = 60
        self.render_feed(reset_position=True)

    def digest_changed(self, index):
        self.selected_digest_id = self.digest_combo.itemData(index)
        self._reset_feed_scope()

    def change_category(self, category):
        self.current_category = category
        self._reset_feed_scope()

    def _feed_content_only(self):
        return not self.show_pending_content.isChecked()

    def _toggle_pending_content(self, checked):
        self.store.set_ui_state("show_pending_content_v015", bool(checked))
        self._reset_feed_scope()

    def shuffle_feed_order(self):
        """Only an explicit shuffle changes existing articles' relative order."""
        if len(self._feed_ids) < 2:
            return False
        if not self._reader_dialog and self.stack.currentIndex() != 0:
            self.navigate(0)
        boundary = self.store.shuffle_boundary(self._delivery.current if self._delivery else None)
        for _ in range(16):
            seed = f"{boundary}:{uuid.uuid4().hex}"
            ids = self.store.shuffled_ids(self._feed_ids, seed)
            if ids[0] != self._feed_ids[0]:
                break
        self._feed_shuffle_seed = seed
        self.store.set_ui_state("feed_shuffle_seed_v015", seed)
        self._feed_input_epoch += 1
        if not self._reader_dialog and not self._inline_open and not self._expanded_articles and self.feed_layout.reorder_cards(ids):
            self._feed_ids = ids
            self._restore_view("feed", None)
            self.feed_scroll.verticalScrollBar().setValue(0)
        else:
            self.render_feed(reset_position=not self._reader_dialog)
        self.statusBar().clearMessage()
        quiet_feedback(self.focus_refresh_button, "success", timeout=650)
        return True

    def _empty(self, layout, title, description, action=None, action_text="获取 10 条"):
        frame, v = self._panel(title)
        v.setContentsMargins(28, 30, 28, 30)
        v.addWidget(label(description, "body", True))
        if action:
            b = button(action_text, action, True)
            b.setMaximumWidth(190)
            v.addWidget(b)
        layout.addWidget(frame)
        layout.addStretch()

    def _capture_view(self, name, reset=False):
        scroll, layout = getattr(self, name + "_scroll"), getattr(self, name + "_layout")
        if reset:
            self._reading_bookmarks.pop(name, None)
            self._position_pending.pop(name, None)
            return None
        return self._reading_bookmarks.get(name) or self._position_pending.get(name) or capture_position(scroll, layout)

    def eventFilter(self, watched, event):
        name = self._position_input_surfaces.get(watched)
        if name == "feed" and event.type() == QEvent.Type.Resize and watched is self.feed_scroll.viewport():
            QTimer.singleShot(0, self._fit_feed_cards)
        if name and event.type() in (QEvent.Type.Wheel, QEvent.Type.MouseButtonPress, QEvent.Type.KeyPress):
            # An explicit new reading gesture wins over an earlier queued restore.
            self._position_generation[name] = self._position_generation.get(name, 0) + 1
            self._position_pending.pop(name, None)
            if name == "feed":
                continuing_at_end = False
                if self._feed_refresh_context and event.type() == QEvent.Type.Wheel:
                    delta = event.pixelDelta().y() or event.angleDelta().y()
                    bar = self.feed_scroll.verticalScrollBar()
                    continuing_at_end = delta < 0 and bar.maximum() - bar.value() <= 2
                # More downward ticks while waiting at the same boundary are
                # one reading gesture, not a request to stay in old content.
                if not continuing_at_end:
                    self._feed_input_epoch += 1
        if name == "feed" and event.type() == QEvent.Type.Wheel:
            self._queue_feed_wheel(event)
        return super().eventFilter(watched, event)

    def _queue_feed_wheel(self, event):
        """Only an explicit vertical wheel gesture can request more content."""
        delta = event.pixelDelta().y() or event.angleDelta().y()
        if not delta:
            return
        now = time.monotonic()
        if now - self._feed_last_wheel > .7:
            self._feed_wheel_burst += 1
        self._feed_last_wheel = now
        self._feed_scroll_direction = -1 if delta < 0 else 1
        self._feed_scroll_epoch = self._feed_input_epoch
        if delta > 0 or self._feed_scroll_pending:
            return
        self._feed_scroll_pending = True
        # Run after QScrollArea has applied this wheel event. Range/layout
        # changes and position restoration never schedule this callback.
        QTimer.singleShot(0, self, self._continue_feed_scroll)

    def _continue_feed_scroll(self):
        self._feed_scroll_pending = False
        if (self._feed_scroll_direction != -1 or self._feed_scroll_epoch != self._feed_input_epoch
                or self.pending_quit or not self.isVisible()
                or self.stack.currentIndex() != 0 or QApplication.activeModalWidget() is not None):
            return
        bar = self.feed_scroll.verticalScrollBar()
        distance = bar.maximum() - bar.value()
        if distance > max(48, self.feed_scroll.viewport().height() // 3):
            return
        if self._feed_limit < len(self._feed_ids):
            self.load_more_briefs()
            self.statusBar().clearMessage()
            return
        if distance > 2:
            return
        if self.selected_digest_id is not None or self.current_category != "全部":
            self.statusBar().showMessage("已到当前分类或本期末尾；切回全部简报可继续下滑获取新内容。", 7000)
            return
        if self.busy or self.assistant_panel.busy:
            return
        now = time.monotonic()
        if now < self._feed_auto_after or self._feed_auto_burst == self._feed_wheel_burst:
            return
        before = set(self._feed_ids)
        self._feed_auto_burst = self._feed_wheel_burst
        self._feed_refresh_context = {"epoch": self._feed_input_epoch, "before": before}
        self._task_kind = "scroll_refresh"
        self._task_slot = ""
        self._notify = False
        self._start_worker(lambda progress: self.engine.refresh(progress=progress, only_new=True))

    def _finish_scroll_refresh(self, result=None, error=""):
        context = self._feed_refresh_context
        if context is None:
            return
        self._feed_refresh_context = None
        result = result if isinstance(result, dict) else {}
        ready = result.get("status") in ("ready", "partial") and not error
        new_ids = set(result.get("item_ids") or ()) - context["before"] if ready else set()
        new_ids = {iid for iid in new_ids if (item := self.store.get_item(iid)) and not item.get("dismissed")}
        self._feed_auto_after = time.monotonic() + (10 if new_ids else 60)
        self._feed_auto_burst = self._feed_wheel_burst
        bar = self.feed_scroll.verticalScrollBar()
        show_new = bool(new_ids and self._feed_input_epoch == context["epoch"]
                        and self.stack.currentIndex() == 0 and self.current_category == "全部"
                        and self.selected_digest_id is None and not self._reader_dialog
                        and QApplication.activePopupWidget() is None
                        and QApplication.activeModalWidget() is None and bar.maximum() - bar.value() <= 2
                        and not self._feed_shuffle_seed)
        self.render_digest_choices()
        self.render_feed(reset_position=show_new)
        self.render_sources()
        if new_ids:
            if show_new:
                self._feed_new_ids.clear()
                self.feed_new_button.hide()
            else:
                self._offer_new_briefs(new_ids)
            self._quiet_task_feedback("success")
        elif error or not ready:
            self._quiet_task_feedback("failed")
            self.statusBar().showMessage("自动更新暂未完成，稍后下滑重试，或点击“获取 10 条”。" + (" " + error[:160] if error else ""), 18000)
        else:
            self._quiet_task_feedback("success")

    def _offer_new_briefs(self, ids):
        self._feed_new_ids.update(ids)
        self.feed_new_button.setText(f"查看新简报（{len(self._feed_new_ids)}）")
        self.feed_new_button.show()

    def _show_new_briefs(self):
        self.navigate(0)
        self._show_latest_feed()

    def _show_latest_feed(self):
        if self._feed_shuffle_seed and ":" not in self._feed_shuffle_seed:
            self._feed_shuffle_seed = ""
            self.store.set_ui_state("feed_shuffle_seed_v015", "")
        self.selected_digest_id = None
        self.current_category = "全部"
        for control in self.category_group.buttons():
            control.setChecked(control.text() == "全部")
        self.render_digest_choices()
        self.render_feed(reset_position=True)
        self._feed_new_ids.clear()
        self.feed_new_button.hide()

    def _present_arrival(self, snapshot, first, epoch):
        # Follow the first result of an explicit refresh. A gesture, a change of
        # scope or opening an article takes precedence over subsequent updates.
        following = self._feed_input_epoch == epoch and self.stack.currentIndex() == 0
        if first and following:
            self._show_latest_feed()
        else:
            if first:
                self.render_digest_choices()
            if not following and len(self._feed_ids) >= self._feed_limit:
                self._feed_limit += 1
            self.render_feed()
        if following and self._feed_ids and self._feed_ids[0] == snapshot["item_ids"][0]:
            card = self.feed_layout.itemAt(0).widget()
            effect = QGraphicsOpacityEffect(card)
            card.setGraphicsEffect(effect)
            fade = QPropertyAnimation(effect, b"opacity", effect)
            fade.setDuration(140)
            fade.setStartValue(0.45)
            fade.setEndValue(1.0)
            fade.finished.connect(lambda: card.setGraphicsEffect(None))
            fade.start()
        if not following and (self._reader_dialog or self.feed_scroll.verticalScrollBar().value()
                              or self.selected_digest_id or self._feed_shuffle_seed or self.current_category != "全部"):
            self._offer_new_briefs(snapshot["item_ids"][:1])

    def _restore_view(self, name, bookmark):
        generation = self._position_generation.get(name, 0) + 1
        self._position_generation[name] = generation
        self._position_pending[name] = bookmark
        scroll, layout = getattr(self, name + "_scroll"), getattr(self, name + "_layout")

        def restore(final=False):
            if self._position_generation.get(name) != generation:
                return
            if bookmark is None:
                scroll.verticalScrollBar().setValue(0)
            else:
                restore_position(scroll, layout, bookmark)
            if final:
                self._position_pending.pop(name, None)
            else:
                # Cancel both deferred passes if their scroll area is destroyed.
                QTimer.singleShot(0, scroll, lambda: restore(True))
        QTimer.singleShot(0, scroll, restore)

    def render_feed(self, reset_position=False):
        bookmark = self._capture_view("feed", reset_position)
        try:
            self._render_feed_content()
        finally:
            self.focus_refresh_button.setEnabled(len(self._feed_ids) > 1)
            self._restore_view("feed", bookmark)

    def _render_feed_content(self):
        digest = self.store.get_digest(self.selected_digest_id) if self.selected_digest_id else None
        latest = self.store.list_digests(limit=1)
        status_digest = digest or (latest[0] if latest else None)
        date = now_shanghai()
        self.edition_date.setText(date.strftime("%Y 年 %m 月 %d 日") + "\n" + "星期" + "一二三四五六日"[date.weekday()] + " · 按自己的节奏阅读")
        self.feed_banner.hide()
        self.delete_digest_button.setEnabled(bool(digest) and not digest.get("deleted", False))
        if not status_digest:
            self._feed_ids = []
            self._render_cards("feed", [])
            self.feed_meta.setText("接入真实信息源后，第一份简报会出现在这里")
            self._empty(self.feed_layout, "还没有简报", "点击右上角“获取 10 条”，新简报会逐条出现在这里。")
            return
        category = "" if self.current_category == "全部" else self.current_category
        items, self._feed_ids, all_count = self.store.brief_page(
            self._feed_limit, category=category, digest_id=self.selected_digest_id,
            shuffle_seed=self._feed_shuffle_seed, content_only=self._feed_content_only(),
            live_digest=self._delivery.current if self._delivery else None)
        total = len(self._feed_ids)
        errors = status_digest.get("errors") or []
        if isinstance(errors, str):
            errors = [errors]
        if errors:
            self.feed_banner.setText(f"本次有 {len(errors)} 项更新提示 · 悬停查看详情")
            self.feed_banner.setToolTip("<qt>" + "<br>".join(html.escape(str(e)) for e in errors) + "</qt>")
            self.feed_banner.show()
        ai_status = str(status_digest.get("ai_status") or "本地筛选")
        # Old digests retain their original result, not a current quota warning.
        if "次数已达上限" in ai_status:
            ai_status = "该期使用来源摘要 · 当前 AI 次数不限"
        state = f"{total} 条内容 · 读后保留原位 · {pretty_time(status_digest.get('created_at'))} 更新 · {ai_status}"
        if self._feed_content_only() and all_count > total:
            state += f" · {all_count - total} 条待补全"
        self.feed_meta.setText(state)
        self.feed_meta.setToolTip(state)
        self._render_cards("feed", items)
        if not items:
            self._empty(self.feed_layout, "暂时没有符合条件的内容", "可以切换分类或简报期数，也可以点“获取 10 条”查找新内容。")
            return
        if len(items) < total:
            more = button(f"加载更多（已显示 {len(items)} / {total} 条）", self.load_more_briefs)
            more.setObjectName("loadMoreBriefs")
            self.feed_layout.addWidget(more)
        end = label("继续向下滚动，自动接上更多历史简报。" if len(items) < total else
                    "继续向下滚动，自动获取新简报。" if self.selected_digest_id is None and self.current_category == "全部" else
                    "已到当前分类或本期末尾。", "muted", True)
        end.setAlignment(Qt.AlignmentFlag.AlignCenter)
        end.setContentsMargins(10, 15, 10, 24)
        self.feed_layout.addWidget(end)
        self.feed_layout.addStretch()
        self._fit_feed_cards()

    def _render_cards(self, page, items):
        """Keep unchanged widgets, including their keyboard focus and open discussions."""
        layout = getattr(self, page + "_layout")
        old = {}
        while layout.count():
            widget = layout.takeAt(layout.count() - 1).widget()
            if isinstance(widget, ClickableBriefFrame):
                old[widget.property("articleId")] = widget
            elif widget is not None and not isinstance(widget, InlineCommentsPanel):
                widget.hide()
                widget.deleteLater()
        compact = page == "feed" and self.view_mode.currentData() == "fitfive"
        active = set()
        for index, item in enumerate(items):
            iid = item["id"]
            variant = "saved" if page == "saved" else "compact" if compact else (min(index, 3), self._feed_zoom)
            card = old.get(iid)
            if isinstance(card, ExpandedBriefCard):
                old.pop(iid)
                if card._item != item:
                    card.show_content(item)
            elif card and card._render_key == (variant, item):
                old.pop(iid)
            else:
                card = self.article_card(item) if page == "saved" else self._feed_card(item, index, compact)
                card._render_key = (variant, item)
            layout.addWidget(card)
            key = (page, iid)
            if key in self._inline_open:
                active.add(key)
                if panel := self._inline_panels.get(key):
                    layout.addWidget(panel)
                    if iid in old:
                        self._update_inline_comments(iid)
                else:
                    self._add_inline_panel(page, item)
        for key in list(self._inline_panels):
            if key[0] == page and key not in active:
                old[key] = self._inline_panels.pop(key)
        for widget in old.values():
            if isinstance(widget, ExpandedBriefCard):
                self._expanded_articles.pop((page, widget.item_id), None)
            widget.hide()
            widget.deleteLater()
        getattr(self, page + "_scroll").collapse_button.sync()

    def _feed_card(self, item, index, compact):
        if compact:
            iid = item["id"]
            card = CompactBriefCard(item, lambda: self.open_article(iid), pretty_time, theme=self.reading_theme_id,
                                    height=max(1, self.feed_scroll.viewport().height() // 5), zoom=self._feed_zoom, callbacks={
                "expand": lambda: self.toggle_inline_reading(iid),
                "impact": lambda: self.toggle_inline_reading(iid, load_content=False, show_impact=True),
                "like": lambda: self.toggle_feed_feedback(iid, "useful"),
                "dislike": lambda: self.toggle_feed_feedback(iid, "less"),
                "comments": lambda: self.open_commentary(iid),
                "save": lambda: self.toggle_saved(iid),
                "share": lambda: self.copy_article_link(iid),
                "chat": lambda: self.open_discussion(iid),
            })
            menu = QMenu(card.more_button)
            menu.addAction("翻译标题", lambda: self.translate_title(iid))
            menu.addAction("独立阅读", lambda: self.open_article(iid))
            menu.addAction("已收藏 · 取消收藏" if item.get("saved") else "收藏", lambda: self.toggle_saved(iid))
            menu.addAction("各界评论", lambda: self.open_commentary(iid))
            menu.addAction("与 AI 聊聊", lambda: self.open_discussion(iid))
            menu.addSeparator()
            self._article_menu_actions(menu, item)
            card.more_button.setMenu(menu)
            return card
        card = self.article_card(item, lead=index == 0, compact=index in (1, 2))
        for title in card.findChildren(QLabel):
            base = {"leadHeadline": 29, "compactHeadline": 20, "articleHeadline": 22}.get(title.objectName())
            if base:
                title.setStyleSheet("font-size: " + str(round(base * self._feed_zoom / 100)) + "px;")
        for body in card.findChildren(TypesetLabel):
            body.set_font_size(round(body._font_size * self._feed_zoom / 100))
        return card

    def load_more_briefs(self):
        self._feed_limit += 60
        self.render_feed()

    def article_card(self, item, lead=False, compact=False):
        frame = ClickableBriefFrame(lambda: self.open_article(item["id"]))
        frame.setAccessibleName(str(item.get("title") or "未命名文章"))
        frame.setAccessibleDescription("点击摘要原位展开，点击标题独立阅读。")
        frame.setObjectName("card")
        frame.setProperty("newspaperLead", lead)
        frame.setProperty("articleId", item.get("id", ""))
        frame.setProperty("briefCompact", compact)
        v = QVBoxLayout(frame)
        v.setContentsMargins(0, 14, 0, 18)
        v.setSpacing(9)
        meta = QHBoxLayout()
        category = item.get("ai_category") or item.get("category") or "兴趣探索"
        kicker = ("本期头条 / " if lead else "短读 / " if compact else "") + category
        if item.get("content_kind") == "background":
            kicker += " · 背景阅读"
        meta.addWidget(label(kicker, "articleSection"))
        meta.addStretch()
        if impact := valid_impact(item.get("ai_impact")):
            score = button(impact_label(impact), lambda: self.toggle_inline_reading(
                item["id"], load_content=False, show_impact=True))
            score.setObjectName("briefImpact")
            score.setToolTip("展开影响说明")
            meta.addWidget(score)
        if item.get("read"):
            meta.addWidget(label("已读", "muted"))
        v.addLayout(meta)
        headline = label(item.get("title", "未命名文章"), "leadHeadline" if lead else "compactHeadline" if compact else "articleHeadline", True)
        frame.title_label = headline
        headline.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        v.addWidget(headline)
        byline = f"{item.get('source_name', '手动保存')}  ·  {pretty_time(item.get('published_at'))}"
        if item.get("platform") == "bilibili":
            byline += "  ·  视频 / " + str(item.get("author") or "B站")
        v.addWidget(label(byline, "byline", True))
        summary = display_summary(item)
        if not summary:
            summary = content_issue(item) or "正文摘要待补全"
        summary = str(summary)
        if item.get("ai_summary") and not short_material(item):
            v.addWidget(label("详读" if len(summary) >= 320 else "速读" if len(summary) <= 180 else "简报", "muted"))
        summary_limit = 220 if compact else 700
        frame.summary_label = TypesetLabel(summary[:summary_limit] + ("…" if len(summary) > summary_limit else ""), font_size=15 if compact else 17 if lead else 16)
        v.addWidget(frame.summary_label)
        actions = QFrame()
        actions.setObjectName("articleActions")
        controls = QVBoxLayout(actions)
        controls.setContentsMargins(0, 2, 0, 0)
        controls.setSpacing(5)
        primary_actions = QHBoxLayout()
        primary_actions.setSpacing(5)
        read_article = frame.read_button = button("展开阅读", lambda: self.toggle_inline_reading(item["id"]))
        read_article.setObjectName("readArticle")
        primary_actions.addWidget(read_article)
        comments = button(f"评论 {comment_count(item)}", lambda: self.open_commentary(item["id"]))
        comments.setObjectName("commentary_" + str(item["id"]))
        frame.comment_button = comments
        primary_actions.addWidget(comments)
        primary_actions.addStretch()
        controls.addLayout(primary_actions)
        secondary_actions = QHBoxLayout()
        secondary_actions.setSpacing(5)
        chat = button("与 AI 聊聊", lambda: self.open_discussion(item["id"]))
        chat.setObjectName("chat_" + str(item["id"]))
        secondary_actions.addWidget(chat)
        secondary_actions.addStretch()
        feedback = item.get("feedback")
        if feedback:
            v.addWidget(label("已反馈：" + FEEDBACK_LABELS.get(feedback, str(feedback)), "muted", True))
        save = button("已收藏" if item.get("saved") else "收藏", lambda: self.toggle_saved(item["id"]))
        secondary_actions.addWidget(save)
        more = button("更多")
        menu = QMenu(more)
        menu.addAction("翻译标题", lambda: self.translate_title(item["id"]))
        menu.addAction("独立阅读", lambda: self.open_article(item["id"]))
        if item.get("url"):
            menu.addAction("打开原文 ↗", lambda: self.open_original(item))
            menu.addSeparator()
        for value, title in FEEDBACK_LABELS.items():
            menu.addAction(title, lambda checked=False, key=value, iid=item["id"]: self.feedback(iid, key))
        menu.addSeparator()
        menu.addAction("撤销反馈", lambda: self.feedback(item["id"], ""))
        menu.addSeparator()
        self._article_menu_actions(menu, item)
        more.setMenu(menu)
        secondary_actions.addWidget(more)
        controls.addLayout(secondary_actions)
        v.addWidget(actions)
        frame.enable_card_clicks()
        return frame

    def _article_menu_actions(self, menu, item):
        iid = item["id"]
        read = menu.addAction("标为未读" if item.get("read") else "标为已读", lambda: self.toggle_read(iid))
        read.setObjectName("toggleRead_" + iid)
        if item.get("dismissed"):
            menu.addAction("已从简报删除").setEnabled(False)
        else:
            delete = menu.addAction("删除这条简报", lambda: self.delete_article(iid))
            delete.setObjectName("deleteArticle_" + iid)

    def render_saved(self):
        self.saved_meta.setText(f"已收藏 {self.store.saved_count()} 篇 · 随时回来，没有阅读倒计时")
        if self.stack.currentIndex() != 1:
            return
        bookmark = self._capture_view("saved")
        items = self.store.list_items(limit=300, saved_only=True)
        self._render_cards("saved", items)
        if items:
            self.saved_layout.addStretch()
        else:
            self._empty(self.saved_layout, "给好内容留一个位置", "在简报中点击收藏，或保存你从网页看到的文章摘录。", self.import_article, "保存一篇文章")
        self._restore_view("saved", bookmark)

    def _filter_sources(self):
        self._source_limit = 16
        self.source_scroll.verticalScrollBar().setValue(0)
        self.render_sources()

    def _more_sources(self):
        self._source_limit += 16
        self.render_sources()

    def render_sources(self):
        if self.stack.currentIndex() != 2:
            return
        clear_layout(self.source_layout)
        sources = self.store.list_sources()
        query = self.source_search.text().strip().casefold()
        category = self.source_category.currentText() if self.source_category.currentIndex() else ""
        state = self.source_state.currentIndex()
        matches = [s for s in sources
                   if (not category or category == s.get("category") or category == READING_LABELS.get(reading_group(s)))
                   and (not query or query in " ".join(s.get(k, "") for k in ("name", "kind", "url")).casefold())
                   and (not state or (state == 1 and s.get("enabled")) or (state == 2 and not s.get("enabled"))
                       or (state == 3 and str(s.get("status", "")).startswith("失败"))
                       or (state == 4 and s.get("added") == SOURCE_EDITION))]
        count = sum(bool(s.get("enabled")) for s in sources)
        self.source_count.setText(f"已启用 {count} / {len(sources)} 个来源    ·    符合筛选 {len(matches)} 个")
        for source in matches[:self._source_limit]:
            p, v = self._panel(source.get("name", "未命名信息源"))
            row = QHBoxLayout()
            enabled = QCheckBox("已启用" if source.get("enabled") else "已暂停")
            enabled.setChecked(bool(source.get("enabled")))
            enabled.toggled.connect(lambda checked, s=source: self.toggle_source(s, checked))
            row.addWidget(enabled)
            type_name = {"bilibili": "B站热门 · 免费", "github": "GitHub · 近30天新建 · 至少100星"}.get(source.get("kind"), "RSS / Atom · 免费")
            row.addWidget(label(f"{source.get('category', '时事')} · {type_name}", "muted"))
            row.addStretch()
            row.addWidget(button("编辑", lambda checked=False, s=source: self.edit_source(s)))
            row.addWidget(button("移除", lambda checked=False, s=source: self.remove_source(s)))
            v.addLayout(row)
            address = label(source.get("url", ""), "muted", True)
            address.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            v.addWidget(address)
            status = source.get("status") or "尚未获取"
            v.addWidget(label(f"获取状态：{status}\n最近检查：{pretty_time(source.get('last_checked'))}", "body", True))
            self.source_layout.addWidget(p)
        if len(matches) > self._source_limit:
            self.source_layout.addWidget(button("显示更多来源", self._more_sources))
        self.source_layout.addStretch()

    def toggle_source(self, source, enabled):
        source = dict(source)
        source["enabled"] = enabled
        self.store.upsert_source(source)
        QTimer.singleShot(0, self.render_sources)

    def add_source(self):
        self.edit_source(None)

    def edit_source(self, source):
        dialog = SourceDialog(source, self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            try:
                self.store.upsert_source(dialog.result_source())
                self.render_sources()
                self.statusBar().clearMessage()
                quiet_feedback(self.add_source_button, "success")
            except Exception as exc:
                QMessageBox.warning(self, "保存失败", str(exc))

    def remove_source(self, source):
        if QMessageBox.question(self, "移除信息源", f"移除“{source.get('name')}”？已获取的内容和收藏会保留。", QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No) == QMessageBox.StandardButton.Yes:
            self.store.delete_source(source["id"])
            self.render_sources()

    def copy_article_link(self, item_id):
        item = self.store.get_item(item_id) or {}
        url = QUrl(str(item.get("url") or ""))
        if url.scheme() in ("http", "https") and url.host():
            QApplication.clipboard().setText(url.toString())
            self._article_action_feedback(item_id, "share", "success")
        else:
            self._article_action_feedback(item_id, "share", "failed")
            self.statusBar().showMessage("这篇简报没有可分享的原文链接。", 5000)

    def toggle_saved(self, item_id):
        item = self.store.get_item(item_id)
        if item:
            try:
                self.store.set_item_flags(item_id, saved=not bool(item.get("saved")))
            except Exception as exc:
                self._article_action_feedback(item_id, "save", "failed")
                self.statusBar().showMessage("收藏未保存：" + str(exc)[:180], 10000)
                return
            self._render_lists()
            self.statusBar().clearMessage()

    def delete_article(self, item_id):
        item = self.store.get_item(item_id)
        if not item or item.get("dismissed"):
            return
        self.store.set_item_flags(item_id, dismissed=True)
        self._last_deleted = {"kind": "item", "id": item_id, "previous": bool(item.get("dismissed"))}
        self._render_lists()
        self.undo_delete_button.show()
        self.statusBar().clearMessage()

    def delete_current_digest(self):
        digest = self.store.get_digest(self.selected_digest_id) if self.selected_digest_id else None
        if not digest or digest.get("deleted"):
            return
        self.store.set_digest_deleted(digest["id"], True)
        self._last_deleted = {"kind": "digest", "id": digest["id"], "previous": bool(digest.get("deleted"))}
        self.render_digest_choices()
        self.render_feed()
        self.undo_delete_button.show()
        self.statusBar().clearMessage()

    def undo_last_delete(self):
        change = self._last_deleted
        if not change:
            return
        if change["kind"] == "item":
            self.store.set_item_flags(change["id"], dismissed=change["previous"])
        else:
            self.store.set_digest_deleted(change["id"], change["previous"])
            self.selected_digest_id = change["id"]
        self._last_deleted = None
        self.undo_delete_button.hide()
        self.render_digest_choices()
        self._render_lists()
        self.statusBar().clearMessage()

    def toggle_feed_feedback(self, item_id, value):
        item = self.store.get_item(item_id)
        if item:
            self.feedback(item_id, "" if item.get("feedback") == value else value)

    def feedback(self, item_id, value):
        try:
            self.store.set_item_flags(item_id, feedback=value)
        except Exception as exc:
            self._article_action_feedback(item_id, "dislike" if value == "less" else "like", "failed")
            self.statusBar().showMessage("反馈未保存：" + str(exc)[:180], 10000)
            return
        self._render_lists()
        self.statusBar().clearMessage()

    def toggle_read(self, item_id):
        item = self.store.get_item(item_id)
        if not item:
            return
        self.store.set_item_flags(item_id, read=not bool(item.get("read")))
        self._render_lists()

    def open_original(self, item):
        if open_url(item.get("url", "")):
            self.store.set_item_flags(item["id"], read=True)
            self.render_feed()

    def _current_reader(self, item_id):
        if self._reader_dialog is not None:
            return self._reader_dialog if self._reader_dialog.item_id == item_id else None
        index = self.stack.currentIndex()
        if index in (0, 1):
            return self._expanded_articles.get((("feed", "saved")[index], item_id))

    def toggle_inline_reading(self, item_id, *, load_content=True, show_impact=False):
        """Replace just the clicked row; the discussion and surrounding rows stay mounted."""
        page_index = self.stack.currentIndex()
        if page_index not in (0, 1):
            return
        page = ("feed", "saved")[page_index]
        key = (page, item_id)
        scroll, layout = getattr(self, page + "_scroll"), getattr(self, page + "_layout")
        index = next((i for i in range(layout.count()) if layout.itemAt(i).widget()
                      and layout.itemAt(i).widget().property("articleId") == item_id), None)
        item = self.store.get_item(item_id)
        if index is None or not item:
            return
        self._feed_input_epoch += 1
        old = layout.itemAt(index).widget()
        closing = isinstance(old, ExpandedBriefCard)
        if closing:
            self._expanded_articles.pop(key, None)
            bookmark = old.bookmark
            compact = page == "feed" and self.view_mode.currentData() == "fitfive"
            ordinal = sum(isinstance(layout.itemAt(i).widget(), ClickableBriefFrame) for i in range(index))
            variant = "saved" if page == "saved" else "compact" if compact else (min(ordinal, 3), self._feed_zoom)
            card = self.article_card(item) if page == "saved" else self._feed_card(item, ordinal, compact)
            card._render_key = (variant, item)
            if self._pending_summary_id == item_id:
                self._pending_summary_id = None
        else:
            bookmark = capture_position(scroll, layout, preferred_id=item_id)
            if not item.get("read"):
                self.store.set_item_flags(item_id, read=True)
                item["read"] = True
            byline = "  ·  ".join(filter(None, (item.get("source_name"), pretty_time(item.get("published_at")))))
            card = ExpandedBriefCard(self, page, item, bookmark, byline)
            if show_impact and not card.impact_button.isHidden():
                card.impact_button.setChecked(True)
            self._expanded_articles[key] = card
            self._assistant_context_id = item_id
            self.assistant_panel.set_context(item)
        layout.takeAt(index)
        old.hide()
        old.deleteLater()
        layout.insertWidget(index, card)
        card.show()
        scroll.collapse_button.sync()
        layout.activate()
        scroll.widget().updateGeometry()
        self._refresh_comment_buttons(item_id, item)
        self._restore_view(page, bookmark)
        if not closing:
            def reveal_start():
                if self._expanded_articles.get(key) is not card:
                    return
                bar = scroll.verticalScrollBar()
                offset = card.y() - bar.value()
                if offset < 0 or offset > scroll.viewport().height() - 210:
                    bar.setValue(max(0, card.y() - 12))
            QTimer.singleShot(0, card, lambda: QTimer.singleShot(0, card, reveal_start))
            if load_content and (needs_article_content(item) or not has_readable_content(item)):
                self.fetch_article_summary(item_id)
            return card

    def open_article(self, item_id, *, load_summary=True):
        self._feed_input_epoch += 1
        item = self.store.get_item(item_id)
        if not item:
            return
        continuing = self._reader_dialog is not None
        if self._reader_dialog and self._reader_dialog.item_id == item_id:
            self.stack.setCurrentWidget(self._reader_dialog)
            return
        if continuing:
            # An assistant may open a newly fetched article outside this issue.
            # Keep the original reading session/anchors rather than capturing
            # a feed whose deferred layout restoration has not run yet.
            if item_id not in self._reader_queue:
                self._reader_queue.append(item_id)
            old = self._reader_dialog
            self._reader_dialog = None
            if self._pending_summary_id == old.item_id:
                self._pending_summary_id = None
            self.stack.removeWidget(old)
            old.hide()
            old.deleteLater()
        else:
            origin = {1: "saved"}.get(self.stack.currentIndex(), "feed")
            self._reader_return_index = {"saved": 1}.get(origin, 0)
            layout = getattr(self, origin + "_layout")
            self._reader_queue = [str(widget.property("articleId"))
                                  for index in range(layout.count())
                                  if (widget := layout.itemAt(index).widget()) is not None and widget.property("articleId")]
            if item_id not in self._reader_queue:
                self._reader_queue.append(item_id)
            self._reading_bookmarks = {
                "feed": capture_position(self.feed_scroll, self.feed_layout, preferred_id=item_id if origin == "feed" else None),
                "saved": capture_position(self.saved_scroll, self.saved_layout, preferred_id=item_id if origin == "saved" else None),
            }
        if not item.get("read"):
            self.store.set_item_flags(item_id, read=True)
        dialog = ArticleReaderDialog(item, open_url, self, embedded=True,
                                     wheel_state=old.wheel_state if continuing else None)
        self._reader_dialog = dialog
        self.stack.addWidget(dialog)
        self.stack.setCurrentWidget(dialog)
        dialog.finished.connect(lambda _: self._close_reader() if self._reader_dialog is dialog else None)
        self._assistant_context_id = item_id
        self.assistant_panel.set_context(item)
        dialog.summary_requested.connect(lambda: self.fetch_article_summary(item_id, force=True))
        dialog.translation_requested.connect(lambda text: self.translate_article(item_id, text))
        dialog.title_translation_requested.connect(lambda: self.translate_title(item_id))
        dialog.original_requested.connect(lambda: self.open_original(item))
        dialog.commentary_requested.connect(lambda: self.open_commentary(item_id))
        dialog.comments_refresh_requested.connect(lambda: self.fetch_inline_comments(item_id))
        dialog.public_comments_requested.connect(lambda: self.fetch_inline_comments(item_id, public=True))
        dialog.chat_requested.connect(lambda: self.open_discussion(item_id))
        dialog.save_requested.connect(lambda: self._save_in_dialog(item_id, dialog))
        dialog.feedback_requested.connect(lambda value: self.feedback(item_id, value))
        dialog.previous_requested.connect(lambda: self._step_reader(-1))
        dialog.next_requested.connect(lambda: self._step_reader(1))
        dialog.article_requested.connect(self.open_article)
        self._update_reader_navigation()
        if load_summary and (needs_article_content(item) or not has_readable_content(item)):
            self.fetch_article_summary(item_id)
        dialog.show()

    def _reader_items(self):
        current_id = self._reader_dialog.item_id if self._reader_dialog else None
        return [item for item in self.store.items_by_ids(self._reader_queue)
                if self._reader_return_index == 1 or not item.get("dismissed") or item["id"] == current_id]

    def _update_reader_navigation(self):
        dialog = self._reader_dialog
        if not dialog:
            return
        rows = self._reader_items()
        ids = [item["id"] for item in rows]
        if dialog.item_id not in ids:
            rows.append(self.store.get_item(dialog.item_id) or {"id": dialog.item_id, "title": "当前文章"})
            ids.append(dialog.item_id)
        index = ids.index(dialog.item_id)
        dialog.set_navigation(rows[index - 1]["title"] if index else "",
                              rows[index + 1]["title"] if index + 1 < len(rows) else "", index + 1, len(rows))
        dialog.set_article_index(rows, dialog.item_id)

    def _step_reader(self, direction):
        dialog = self._reader_dialog
        if not dialog:
            return
        rows = self._reader_items()
        ids = [item["id"] for item in rows]
        if dialog.item_id in ids:
            index = ids.index(dialog.item_id) + direction
            if 0 <= index < len(ids):
                self.open_article(ids[index])

    def _close_reader(self):
        dialog = self._reader_dialog
        if not dialog:
            return
        self._reader_dialog = None
        if self._pending_summary_id == dialog.item_id:
            self._pending_summary_id = None
        self.stack.setCurrentIndex(self._reader_return_index)
        self.stack.removeWidget(dialog)
        dialog.hide()
        dialog.deleteLater()
        origin = {1: "saved"}.get(self._reader_return_index, "feed")
        getattr(self, origin + "_scroll").setFocus(Qt.FocusReason.OtherFocusReason)
        self._render_lists()
        self._reading_bookmarks.clear()
        self._reader_queue = []

    def open_discussion(self, item_id=None):
        item = self.store.get_item(item_id) if item_id else None
        if item_id and not item:
            return
        self._assistant_context_id = item_id
        self.assistant_panel.set_context(item)
        self.set_assistant_visible(True)
        self.assistant_panel.input.setFocus()

    def _assistant_setting_drafts(self):
        return {"profile": self.profile_edit.toPlainText().strip(),
                **{key: check.isChecked() for key, check in self.reading_checks.items()},
                "blocked_terms": [x.strip() for x in self.blocked_terms.toPlainText().splitlines() if x.strip()],
                "blocked_authors": [x.strip() for x in self.blocked_authors.toPlainText().splitlines() if x.strip()],
                "morning_time": self.morning_time.time().toString("HH:mm"), "evening_time": self.evening_time.time().toString("HH:mm"),
                "schedule_enabled": self.schedule_enabled.isChecked(), "max_items": self.max_items.value()}

    def _chat_preferences_changed(self, fields=None):
        settings = self.store.get_settings()
        fields = set(self._assistant_setting_drafts()) if fields is None else fields
        if "profile" in fields:
            self.profile_edit.setPlainText(settings["profile"])
        for key, check in self.reading_checks.items():
            if key in fields:
                check.setChecked(settings[key])
        if "blocked_terms" in fields:
            self.blocked_terms.setPlainText("\n".join(settings["blocked_terms"]))
        if "blocked_authors" in fields:
            self.blocked_authors.setPlainText("\n".join(settings["blocked_authors"]))
        for key, control in (("morning_time", self.morning_time), ("evening_time", self.evening_time)):
            if key in fields:
                control.setTime(QTime.fromString(settings[key], "HH:mm"))
        if "schedule_enabled" in fields:
            self.schedule_enabled.setChecked(settings["schedule_enabled"])
        if "max_items" in fields:
            self.max_items.setValue(settings["max_items"])
        self.update_schedule_label()
        self.statusBar().clearMessage()

    def _chat_article_changed(self, item_id):
        if self._reader_dialog and self._reader_dialog.item_id == item_id:
            item = self.store.get_item(item_id)
            if item:
                self._reader_dialog.show_content(item)

    def translate_title(self, item_id):
        item = self.store.get_item(item_id)
        title = (item or {}).get("title", "").strip()
        if not title:
            return
        dialog = self._current_reader(item_id) or self.toggle_inline_reading(item_id, load_content=False)
        if not dialog:
            return
        if isinstance(dialog, ExpandedBriefCard) and not dialog.title_translation.isHidden():
            dialog.show_title_translation("")
        elif item.get("ai_title_translation") or title in self._title_translations:
            dialog.show_title_translation(item.get("ai_title_translation") or self._title_translations[title])
        else:
            self.translate_article(item_id, title, target=dialog, title=True)

    def _take_translation_target(self):
        target, self._translation_reader = self._translation_reader, None
        if target is self._current_reader(self._task_summary_id):
            return target
        # The user switched tabs or opened a different article during translation.
        # Do not open a result popup there, or leave the background card busy.
        if isinstance(target, ExpandedBriefCard) and target in self._expanded_articles.values():
            target.reader_message("")

    def translate_article(self, item_id, selection="", *, target=None, title=False):
        dialog = self._current_reader(item_id)
        if not dialog or (target is not None and dialog is not target):
            return
        if self.busy:
            if self._task_kind != "translate":
                dialog.reader_message("当前任务完成后即可翻译")
            return
        self._task_kind = "translate"
        self._task_summary_id = item_id
        self._translation_reader = dialog
        self._translation_title = selection if title else ""
        self._task_slot = ""
        self._notify = False
        dialog.reader_message("翻译中…")
        self._start_worker(lambda _: self.engine.translate_article(item_id, selection))

    def fetch_article_summary(self, item_id, force=False):
        dialog = self._current_reader(item_id)
        if not dialog or dialog.item_id != item_id:
            return
        if self.busy:
            self._pending_summary_id = item_id
            self._pending_summary_force = force
            dialog.show_loading()
            dialog.summary_status.setText("正在完成当前任务，随后补全这篇摘要…")
            return
        self._pending_summary_id = None
        self._task_kind = "article_summary"
        self._task_summary_id = item_id
        self._task_slot = ""
        self._notify = False
        dialog.show_loading()
        self._start_worker(lambda progress: self.engine.ensure_article_summary(item_id, force=force, progress=progress))

    def _add_inline_panel(self, page, item, index=None):
        layout = getattr(self, page + "_layout")
        panel = InlineCommentsPanel(item, open_url)
        panel.collapse_requested.connect(lambda: self._toggle_card_comments(page, item["id"]))
        panel.refresh_requested.connect(lambda: self.fetch_inline_comments(item["id"]))
        panel.public_requested.connect(lambda: self.fetch_inline_comments(item["id"], public=True))
        if index is None:
            layout.addWidget(panel)
        else:
            layout.insertWidget(index, panel)
        self._inline_panels[(page, item["id"])] = panel
        apply_theme_tree(panel, self.reading_theme_id)
        panel.show()
        self._update_inline_comments(item["id"])
        return panel

    def _toggle_card_comments(self, page, item_id):
        if page == "feed":
            self._feed_input_epoch += 1
        key = (page, item_id)
        layout = getattr(self, page + "_layout")
        scroll = getattr(self, page + "_scroll")
        if key in self._inline_open:
            self._inline_open.discard(key)
            panel = self._inline_panels.pop(key, None)
            if panel:
                layout.removeWidget(panel)
                panel.hide()
                panel.deleteLater()
            layout.invalidate()
            self._restore_view(page, self._inline_bookmarks.pop(key, None))
            self._refresh_comment_buttons(item_id)
            return False
        item = self.store.get_item(item_id)
        index = next((i for i in range(layout.count()) if layout.itemAt(i).widget()
                      and layout.itemAt(i).widget().property("articleId") == item_id), None)
        if not item or index is None:
            return False
        self._inline_bookmarks[key] = capture_position(scroll, layout, preferred_id=item_id)
        self._inline_open.add(key)
        panel = self._add_inline_panel(page, item, index + 1)
        layout.activate()
        # Keep the clicked card in view. Reveal only a small beginning of the
        # discussion when its heading would otherwise be below the viewport.
        def reveal_heading():
            if self._inline_panels.get(key) is not panel:
                return
            bar = scroll.verticalScrollBar()
            viewport_height = scroll.viewport().height()
            if panel.y() + 12 - bar.value() >= viewport_height:
                bar.setValue(max(bar.value(), panel.y() - viewport_height + 160))
        QTimer.singleShot(0, self, reveal_heading)
        return True

    def open_commentary(self, item_id):
        item = self.store.get_item(item_id)
        if not item:
            return
        reader = self._reader_dialog
        if reader and reader.item_id == item_id:
            expanded = not reader.comments_expanded
            reader.set_comments_expanded(expanded)
        elif self.stack.currentIndex() in (0, 1):
            expanded = self._toggle_card_comments("saved" if self.stack.currentIndex() == 1 else "feed", item_id)
        else:
            self.open_article(item_id, load_summary=False)
            expanded = True
            self._reader_dialog.set_comments_expanded(True)
        # Opening is deliberately cache-only. Refresh controls are the sole
        # authorization for an AI or public-comment request from this UI.
        if expanded:
            self._update_inline_comments(item_id)

    def fetch_inline_comments(self, item_id, *, public=False):
        """An explicit refresh; opening either comment surface is cache-only."""
        if self.store.get_item(item_id):
            action = self.engine.find_commentary if public else self.engine.ensure_inline_comments
            self._start_comments(item_id, "public" if public else "ai", action, force=True)

    def prepare_import_comments(self, item_id):
        self._start_comments(item_id, "import_prepare", self.engine.prepare_import_comments)

    def _start_comments(self, item_id, kind, action, **options):
        key = (item_id, kind)
        if self.pending_quit or key in self._inline_workers:
            return
        self._inline_messages.pop(key, None)
        if kind == "import_prepare":
            self._import_origins[item_id] = self.stack.currentIndex()
        worker = Worker(lambda progress: action(item_id, progress=progress, **options))
        self._inline_workers[key] = worker
        worker.done.connect(lambda result: self._inline_comment_done(key, result))
        worker.failed.connect(lambda message: self._inline_comment_error(key, message))
        worker.finished.connect(lambda: self._inline_comment_finished(key))
        if kind != "import_prepare":
            self._update_inline_comments(item_id)
        worker.start()

    def _inline_comment_done(self, key, result):
        if isinstance(result, dict) and result.get("status") in ("failed", "missing", "busy"):
            self._inline_messages[key] = result.get("message") or "暂未补全，可以重试。"
        self._update_inline_comments(key[0])

    def _inline_comment_error(self, key, message):
        self._inline_messages[key] = str(message)[:180]
        self._update_inline_comments(key[0])

    def _inline_comment_finished(self, key):
        if key[1] == "import_prepare":
            origin = self._import_origins.pop(key[0], None)
            if not self.pending_quit:
                if message := self._inline_messages.get(key):
                    self.statusBar().showMessage(message, 8000)
                elif origin == self.stack.currentIndex() and self._reader_dialog is None:
                    self.navigate(1)
                elif self.stack.currentIndex() == 1:
                    self.render_saved()
        worker = self._inline_workers.pop(key, None)
        if worker:
            worker.deleteLater()
        self._update_inline_comments(key[0])
        if self.pending_quit:
            self.quit_app()

    def _refresh_comment_buttons(self, item_id, item=None):
        item = item or self.store.get_item(item_id)
        if not item:
            return
        count = comment_count(item)
        for page in ("feed", "saved"):
            layout = getattr(self, page + "_layout")
            for index in range(layout.count()):
                card = layout.itemAt(index).widget()
                if card is None or card.property("articleId") != item_id:
                    continue
                expanded = (page, item_id) in self._inline_open
                if isinstance(card, CompactBriefCard):
                    card.update_comment_count(item, expanded)
                elif hasattr(card, "comment_button"):
                    text = ("收起评论" if expanded else "评论") + f" {count}"
                    card.comment_button.setText(text)
                    card.comment_button.setAccessibleName(text)
        reader = self._reader_dialog
        if reader and reader.item_id == item_id:
            reader.update_comment_count(item)

    def _update_inline_comments(self, item_id):
        item = self.store.get_item(item_id)
        if not item:
            return
        self._refresh_comment_buttons(item_id, item)
        ai_busy = (item_id, "ai") in self._inline_workers
        public_busy = (item_id, "public") in self._inline_workers
        messages = [self._inline_messages.get((item_id, kind), "") for kind in ("ai", "public")]
        status = " · ".join(text for text in messages if text)
        if not status and (ai_busy or public_busy):
            status = "正在补充评论…"
        for (page, key), panel in self._inline_panels.items():
            if key == item_id:
                panel.show_item(item)
                panel.set_state(status, ai_busy=ai_busy, public_busy=public_busy)
        reader = self._reader_dialog
        if reader and reader.item_id == item_id:
            reader.set_comments_state(status, ai_busy=ai_busy, public_busy=public_busy)

    def _save_in_dialog(self, item_id, dialog):
        self.store.set_item_flags(item_id, saved=True)
        self.statusBar().clearMessage()
        for b in dialog.findChildren(QPushButton):
            if b.text() == "收藏这篇":
                b.setText("已收藏")

    def import_article(self):
        dialog = ImportDialog(self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            try:
                item_id = self.engine.import_article(dialog.title_edit.text().strip(), dialog.url_edit.text().strip(), dialog.body_edit.toPlainText().strip(), dialog.category.currentText())
                self.store.set_item_flags(item_id, saved=True)
                self.prepare_import_comments(item_id)
            except Exception as exc:
                QMessageBox.warning(self, "保存失败", str(exc))

    def load_preferences(self):
        s = self.store.get_settings()
        for widget, key in ((self.schedule_enabled, "schedule_enabled"), (self.autostart, "autostart"), (self.close_to_tray, "close_to_tray"), (self.ai_enabled, "ai_enabled")):
            widget.setChecked(bool(s.get(key, True)))
        self.morning_time.setTime(QTime.fromString(s.get("morning_time", "08:00"), "HH:mm"))
        self.evening_time.setTime(QTime.fromString(s.get("evening_time", "20:00"), "HH:mm"))
        self.max_items.setValue(int(s.get("max_items", 10)))
        self._model_drafts = {provider: s.get(provider + "_model", default) for provider, default in DEFAULT_MODELS.items()}
        self._model_provider = s.get("ai_provider", "openai")
        self.provider_combo.blockSignals(True)
        self.provider_combo.setCurrentIndex(max(0, self.provider_combo.findData(self._model_provider)))
        self.provider_combo.blockSignals(False)
        self.populate_model_choices(self._model_provider)
        self.profile_edit.setPlainText(s.get("profile", ""))
        for key, check in self.reading_checks.items():
            check.setChecked(s[key])
        self.blocked_terms.setPlainText("\n".join(s.get("blocked_terms", [])))
        self.blocked_authors.setPlainText("\n".join(s.get("blocked_authors", [])))
        self.update_key_status()

    def provider_changed(self, index):
        self._model_drafts[self._model_provider] = self.model_edit.text()
        self._model_provider = self.provider_combo.itemData(index) or "openai"
        self.populate_model_choices(self._model_provider)

    def _load_model_catalog(self):
        """The cache contains only public model IDs, never account credentials."""
        from .ai import is_text_model_candidate
        try:
            raw = (self.store.data_dir / "model-catalog.json").read_bytes()
            if len(raw) > 500_000:
                return
            data = json.loads(raw)
            if not isinstance(data, dict):
                return
            for provider in PROVIDER_NAMES:
                models = data.get(provider, [])
                if isinstance(models, list):
                    ids = list(dict.fromkeys(x for x in models[:2000] if is_text_model_candidate(x)))
                    if ids:
                        self._model_lists[provider] = ids
                        self._model_list_origins[provider] = "上次读取"
        except (OSError, ValueError, TypeError):
            pass

    def _save_model_catalog(self):
        try:
            target = self.store.data_dir / "model-catalog.json"
            temporary = target.with_suffix(".tmp")
            temporary.write_text(json.dumps(self._model_lists), encoding="utf-8")
            temporary.replace(target)
            return True
        except OSError:
            return False

    def populate_model_choices(self, provider):
        from .ai import is_text_model_candidate
        draft = self._model_drafts.get(provider, DEFAULT_MODELS[provider])
        account_models = [model for model in self._model_lists.get(provider, []) if is_text_model_candidate(model)]
        choices = list(account_models or SUGGESTED_MODELS[provider])
        if draft and draft not in choices:
            choices.insert(0, draft)
        self.model_edit.blockSignals(True)
        self.model_edit.clear()
        self.model_edit.addItems(choices)
        self.model_edit.setText(draft)
        self.model_edit.blockSignals(False)
        if account_models:
            origin = self._model_list_origins.get(provider, "账户模型")
            self.model_status.setText(f"{origin} · {len(account_models)} 个型号 · 点击下拉箭头选择，也可直接输入")
        else:
            self.model_status.setText("内置常用型号 · 保存密钥后可读取账户列表，也可直接输入")
        name = PROVIDER_NAMES[provider]
        self.test_ai_button.setText(f"测试 {name} 连接（可能产生费用）")
        self.provider_hint.setText("OpenAI · 摘要整理" if provider == "openai" else "DeepSeek · 摘要整理")

    def key_draft_changed(self, name):
        field = self.key_fields[name]
        draft = bool(field.text().strip())
        stored = self._stored_key_state.get(name, False)
        saved_text = "✓ 已保存"
        self.key_state_labels[name].setText("新密钥待保存" if draft else saved_text if stored else "未设置")
        self.key_save_buttons[name].setEnabled(draft and not self.busy)

    def toggle_key_visibility(self, name):
        field = self.key_fields[name]
        reveal = field.echoMode() == QLineEdit.EchoMode.Password
        field.setEchoMode(QLineEdit.EchoMode.Normal if reveal else QLineEdit.EchoMode.Password)
        self.key_reveal_buttons[name].setText("隐藏" if reveal else "显示")

    def save_key(self, name):
        """Persist one draft without applying unrelated settings or calling an API."""
        if self.busy:
            return False
        field = self.key_fields[name]
        value = field.text().strip()
        if not value:
            quiet_feedback(self.key_save_buttons[name], "failed")
            self.statusBar().showMessage("请先输入密钥。", 5000)
            return False
        try:
            set_secret(name, value)
        except Exception:
            quiet_feedback(self.key_save_buttons[name], "failed")
            QMessageBox.warning(self, "密钥未保存", "无法写入 Windows 凭据管理器，请重试。")
            return False
        self._stored_key_state[name] = True
        field.clear()
        field.setEchoMode(QLineEdit.EchoMode.Password)
        self.key_reveal_buttons[name].setText("显示")
        self.update_key_status()
        self.statusBar().clearMessage()
        quiet_feedback(self.key_save_buttons[name], "success")
        return True

    def update_key_status(self):
        try:
            self._stored_key_state = {name: bool(get_secret(name)) for name in self.key_fields}
            for name, field in self.key_fields.items():
                field.setPlaceholderText("已保存；输入新密钥可替换" if self._stored_key_state[name] else "粘贴密钥后点击右侧“保存”")
                self.key_draft_changed(name)
            self.key_status.setText("模型选择在点击“保存全部设置”后生效。")
            s = self.store.get_settings()
            provider = s.get("ai_provider", "openai")
            active_key = self._stored_key_state.get(provider)
            mode = PROVIDER_NAMES[provider] if active_key and s.get("ai_enabled") else "请保存 AI 密钥" if s.get("ai_enabled") else "本地筛选"
            self.ai_settings_button.setToolTip(f"{mode} · 设置服务商、模型和 API 密钥")
        except Exception:
            self.key_status.setText("暂时无法读取密钥状态。")

    def save_preferences(self, show_message=True):
        morning = self.morning_time.time().toString("HH:mm")
        evening = self.evening_time.time().toString("HH:mm")
        if morning >= evening:
            quiet_feedback(self.save_settings_button, "failed")
            QMessageBox.warning(self, "推送时间", "早报时间应早于晚报时间，且两次时间不能相同。")
            return False
        if not self.model_edit.text().strip():
            quiet_feedback(self.save_settings_button, "failed")
            QMessageBox.warning(self, "模型设置", "请保留一个模型名称；未开启 AI 时不会调用。")
            return False
        self._model_drafts[self._model_provider] = self.model_edit.text().strip()
        if any(not value.strip() for value in self._model_drafts.values()):
            quiet_feedback(self.save_settings_button, "failed")
            QMessageBox.warning(self, "模型设置", "请为两个服务商各保留一个模型名称；未选中的服务商不会被调用。")
            return False
        applied = []
        try:
            patch = {
                "morning_time": morning, "evening_time": evening,
                "schedule_enabled": self.schedule_enabled.isChecked(),
                "autostart": self.autostart.isChecked(), "close_to_tray": self.close_to_tray.isChecked(),
                "max_items": self.max_items.value(), "ai_enabled": self.ai_enabled.isChecked(),
                "ai_provider": self._model_provider,
                "openai_model": self._model_drafts["openai"].strip(),
                "deepseek_model": self._model_drafts["deepseek"].strip(),
                "profile": self.profile_edit.toPlainText().strip(),
                **{key: check.isChecked() for key, check in self.reading_checks.items()},
                "blocked_terms": [v.strip() for v in self.blocked_terms.toPlainText().splitlines() if v.strip()],
                "blocked_authors": [v.strip() for v in self.blocked_authors.toPlainText().splitlines() if v.strip()],
            }
            self.store.validate_settings(patch)
            for field, name in ((self.openai_key, "openai"), (self.deepseek_key, "deepseek")):
                value = field.text().strip()
                if value:
                    set_secret(name, value)
                    applied.append(f"{PROVIDER_NAMES.get(name, 'AI')} 密钥")
                    field.clear()
            if self._allow_system_changes:
                set_autostart(self.autostart.isChecked())
                applied.append("登录自启动选项")
            self.store.save_settings(patch)
            self.update_key_status()
            self.update_schedule_label()
            self.assistant_panel.refresh_model()
            if show_message:
                self.statusBar().clearMessage()
                quiet_feedback(self.save_settings_button, "success")
            return True
        except Exception as exc:
            quiet_feedback(self.save_settings_button, "failed")
            detail = str(exc)[:350]
            if applied:
                detail += "\n已更新：" + "、".join(applied) + "。其余设置未保存，请处理错误后重试。"
            QMessageBox.warning(self, "设置未全部保存" if applied else "设置未保存", detail)
            return False

    def remove_key(self, name):
        control = self.delete_openai_button if name == "openai" else self.delete_deepseek_button
        try:
            delete_secret(name)
        except Exception:
            quiet_feedback(control, "failed")
            self.statusBar().showMessage("密钥未移除，请重试。", 10000)
            return
        {"openai": self.openai_key, "deepseek": self.deepseek_key}[name].clear()
        self.update_key_status()
        self.statusBar().clearMessage()
        quiet_feedback(control, "success")

    def update_schedule_label(self):
        s = self.store.get_settings()
        if s.get("schedule_enabled", True):
            self.schedule_label.setText(f"早报 {s.get('morning_time', '08:00')}    ·    晚报 {s.get('evening_time', '20:00')}    北京时间")
            upcoming = next_run(now_shanghai(), s)
            if upcoming:
                self.schedule_label.setToolTip("下次计划：" + upcoming.strftime("%Y-%m-%d %H:%M"))
        else:
            self.schedule_label.setText("定时推送已暂停 · 可随时手动获取")

    def test_notification(self):
        self.tray.showMessage("知更简报 · 通知测试", "早晚简报准备好后，会从这里提醒你。点击通知可回到阅读。", QSystemTrayIcon.MessageIcon.Information, 8000)
        self.statusBar().clearMessage()
        sender = self.sender()
        if isinstance(sender, QPushButton):
            quiet_feedback(sender, "success")

    def _startup(self):
        self.check_schedule()

    def check_schedule(self):
        self.update_schedule_label()
        if self.busy or self.pending_quit:
            return
        try:
            slot = due_slot(now_shanghai(), self.store.get_settings(), self.store.attempted_slots())
            if slot:
                self.fetch_briefs(slot_key=slot, notify=True)
        except Exception as exc:
            self.statusBar().showMessage("定时检查遇到问题：" + str(exc)[:150], 15000)

    def _set_busy(self, busy):
        self.busy = busy
        self.focus_fetch_button.setEnabled(not busy)
        self.fetch_action.setEnabled(not busy)
        if busy:
            self._quiet_task_feedback("busy")
        if self._reader_dialog:
            self._reader_dialog.summary_button.setEnabled(not busy)
        self.save_settings_button.setEnabled(not busy)
        self.test_ai_button.setEnabled(not busy and hasattr(self.engine, "test_ai"))
        self.list_models_button.setEnabled(not busy and hasattr(self.engine, "list_models"))
        self.provider_combo.setEnabled(not busy)
        for name in self.key_fields:
            self.key_draft_changed(name)
        for control in (self.delete_openai_button, self.delete_deepseek_button):
            control.setEnabled(not busy)
        self.add_source_button.setEnabled(not busy)

    def fetch_briefs(self, slot_key="", notify=False):
        if self.busy:
            return
        self._task_kind = "refresh"
        self._task_slot = slot_key
        self._notify = notify
        if slot_key:
            self._start_worker(lambda progress: self.engine.refresh(slot_key=slot_key, progress=progress))
            return
        if not self._reader_dialog and self.stack.currentIndex() != 0 and not QApplication.activeModalWidget():
            self.navigate(0)
        self._start_manual_fetch()

    def _start_manual_fetch(self):
        self._delivery = RefreshDelivery(self)
        publish = self._delivery.published.emit
        self._start_worker(lambda progress: self.engine.refresh(slot_key="", progress=progress, on_item=publish))

    def test_ai(self):
        if self.busy or not hasattr(self.engine, "test_ai"):
            return
        if not self.save_preferences(show_message=False):
            return
        self._task_kind = "test_ai"
        self._task_slot = ""
        self._notify = False
        self._start_worker(lambda progress: self.engine.test_ai())

    def fetch_models(self):
        if self.busy or not hasattr(self.engine, "list_models"):
            return
        provider = self._model_provider
        field = self.deepseek_key if provider == "deepseek" else self.openai_key
        try:
            if field.text().strip():
                if not self.save_key(provider):
                    return
            if not get_secret(provider):
                self._model_drafts[provider] = self.model_edit.text()
                self.populate_model_choices(provider)
                self.model_edit.showPopup()
                self.statusBar().showMessage("先选择内置型号；保存密钥后可读取账户模型列表。", 12000)
                return
        except Exception:
            QMessageBox.warning(self, "密钥未保存", "无法保存当前服务商密钥，请检查 Windows 凭据管理器。")
            return
        self._task_kind = "models"
        self._task_slot = ""
        self._notify = False
        self._task_model_provider = provider
        self._start_worker(lambda progress: self.engine.list_models(provider=provider))

    def _start_worker(self, function):
        self._set_busy(True)
        self.worker = Worker(function)
        if self._task_kind in ("refresh", "scroll_refresh"):
            self.worker.progress.connect(self.focus_fetch_button.setToolTip)
        elif self._task_kind == "article_summary":
            self.worker.progress.connect(self._article_progress)
        delivery = self._delivery
        self.worker.done.connect(delivery.done if delivery else self._worker_done)
        self.worker.failed.connect(delivery.failed if delivery else self._worker_failed)
        self.worker.finished.connect(delivery.complete if delivery else self._worker_finished)
        self.worker.start()

    @Slot(str)
    def _article_progress(self, message):
        # The page can be read while the title and translation are still being prepared.
        if self.sender() is self.worker and message.startswith("已补齐："):
            dialog = self._current_reader(self._task_summary_id)
            item = self.store.get_item(self._task_summary_id)
            if dialog and item:
                dialog.show_content(item)

    def _worker_done(self, result):
        if self._task_kind == "scroll_refresh":
            self._finish_scroll_refresh(result)
            return
        if self._task_kind == "assistant_operation":
            self._assistant_operation_done(result)
            return
        if self._task_kind == "translate":
            dialog = self._take_translation_target()
            if dialog and dialog.item_id == result.get("item_id"):
                if result.get("needs_settings"):
                    dialog.reader_message("请在右上角 AI 设置中启用模型并保存密钥")
                elif self._translation_title:
                    title = self._translation_title
                    if title == dialog.title_label.text().strip():
                        self._title_translations[title] = result["selection_translation"]
                        dialog.show_title_translation(result["selection_translation"])
                elif "selection_translation" in result:
                    dialog.show_selection_translation(result["selection_translation"])
                else:
                    dialog.show_content(result["item"])
                    dialog.reveal_translation()
            self._quiet_task_feedback("failed" if result.get("needs_settings") else "success")
            return
        if self._task_kind == "article_summary":
            self._render_lists()
            dialog = self._current_reader(self._task_summary_id)
            if dialog and dialog.item_id == result.get("item_id"):
                item = result.get("item") or self.store.get_item(dialog.item_id)
                if item:
                    dialog.show_content(item)
                if result.get("status") in ("unavailable", "missing", "busy") or result.get("editing_status") == "failed":
                    dialog.show_content_error(result.get("message") or "暂未取得正文，可重新获取摘要。")
            ready = result.get("status") in ("ready", "partial") and result.get("editing_status") != "failed"
            self._quiet_task_feedback("success" if ready else "failed")
            if not ready:
                self.statusBar().showMessage(result.get("message") or "这篇摘要暂未补全，可稍后重试。", 12000)
            return
        if self._task_kind == "models":
            provider = self._task_model_provider
            from .ai import valid_model_id
            if provider not in PROVIDER_NAMES or not isinstance(result, list) or not result or any(not valid_model_id(model) for model in result):
                self._worker_failed("服务商返回的模型列表格式无效。")
                return
            self._model_lists[provider] = list(dict.fromkeys(result))
            self._model_list_origins[provider] = "账户模型"
            self._save_model_catalog()
            if self._model_provider == provider:
                self._model_drafts[provider] = self.model_edit.text()
                self.populate_model_choices(provider)
                self.model_edit.showPopup()
            self._quiet_task_feedback("success")
            return
        if self._task_kind == "test_ai":
            self._quiet_task_feedback("success")
            self.test_ai_button.setToolTip(str(result))
            return
        if not isinstance(result, dict):
            self._worker_failed("返回的简报格式无效。")
            return
        if result.get("already_attempted"):
            return
        preserve_position = bool(self._reader_dialog or self._task_slot or self._delivery)
        if not preserve_position:
            self.selected_digest_id = None
            self._feed_shuffle_seed = ""
            self.store.set_ui_state("feed_shuffle_seed_v015", "")
        self.render_digest_choices()
        self.render_feed(reset_position=not preserve_position)
        self.render_sources()
        success = result.get("status") in ("ready", "partial")
        count = len(result.get("item_ids") or [])
        self._quiet_task_feedback("success" if success else "failed")
        if not success:
            self.statusBar().showMessage("本期未完成，已停止自动重试。" if self._task_slot else
                                         "本次获取没有完成，已有简报仍可阅读。", 18000)
        if self._notify and success and not result.get("already_completed"):
            self.tray.showMessage("知更简报 · " + result.get("title", "新一期已就绪"), f"这期有 {count} 条内容。按自己的节奏，点开看看。", QSystemTrayIcon.MessageIcon.Information, 10000)

    def _worker_failed(self, message):
        self._quiet_task_feedback("failed")
        if self._task_kind == "translate":
            if dialog := self._take_translation_target():
                dialog.reader_message("翻译未完成 · " + message[:150])
            return
        if self._task_kind == "scroll_refresh":
            self._finish_scroll_refresh(error=message)
            return
        if self._task_kind == "assistant_operation":
            if self._assistant_task:
                self.assistant_panel.complete_actions(["这次操作未完成：" + message], session_id=self._assistant_task["session_id"])
            self.statusBar().showMessage("阅读秘书操作未完成，可在对话中重试。", 10000)
            return
        if self._task_kind == "article_summary":
            if dialog := self._current_reader(self._task_summary_id):
                dialog.show_content_error(message)
            self.statusBar().showMessage("摘要补全未完成，已有内容仍可阅读。", 12000)
            return
        self.statusBar().showMessage("操作未完成：" + message, 30000)
        self.feed_banner.setText("本次获取未完成：" + message)
        self.feed_banner.show()
        self.render_sources()
        if self._task_kind in ("test_ai", "models"):
            QMessageBox.warning(self, "操作未完成", message)

    def _worker_finished(self):
        self._set_busy(False)
        if self.worker:
            self.worker.deleteLater()
            self.worker = None
        self._assistant_task = None
        if self.pending_quit:
            self.quit_app()
        elif self._assistant_jobs:
            QTimer.singleShot(0, self._start_next_assistant_job)
        elif self._pending_summary_id and self._current_reader(self._pending_summary_id):
            item_id, force = self._pending_summary_id, self._pending_summary_force
            self._pending_summary_id = None
            QTimer.singleShot(0, lambda: self.fetch_article_summary(item_id, force=force))

    def closeEvent(self, event):
        if not self.pending_quit and self.store.get_settings().get("close_to_tray", True) and self.tray.isVisible():
            self.hide()
            event.ignore()
            return
        if self.assistant_panel.busy:
            event.ignore()
            self.quit_app()
            return
        if self._inline_workers:
            event.ignore()
            self.quit_app()
            return
        if self.pending_quit and not self.busy:
            event.accept()
            return
        if self.busy:
            event.ignore()
            self.quit_app()
            return
        self.timer.stop()
        self.tray.hide()
        event.accept()
        QApplication.instance().quit()

    def quit_app(self):
        self.timer.stop()
        self.pending_quit = True
        if self._assistant_jobs:
            for job in self._assistant_jobs:
                self.assistant_panel.complete_actions(["软件退出，尚未开始的操作已取消。"], session_id=job["session_id"])
            self._assistant_jobs.clear()
        if self._inline_workers:
            self.hide()
            return
        if self.assistant_panel.busy:
            self.assistant_panel.stop_generation()
            self.statusBar().showMessage("正在等待阅读秘书的请求安全结束，然后退出…")
            return
        if self.busy:
            self.statusBar().showMessage("正在等待当前任务安全结束，然后退出…")
            self.hide()
        else:
            self.tray.hide()
            QApplication.instance().quit()
