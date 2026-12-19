"""A typeset, paper-page reader for saved source material and brief summaries."""
from __future__ import annotations

from datetime import datetime
import re
import time

from PySide6.QtCore import Qt, Signal, QUrl, QPoint, QEvent
from PySide6.QtGui import QColor, QTextBlockFormat, QTextCharFormat, QTextCursor
from PySide6.QtWidgets import (
    QDialog, QFrame, QHBoxLayout, QLabel, QMenu, QPushButton, QTextBrowser,
    QVBoxLayout, QComboBox, QGridLayout, QSizePolicy, QWidget,
)

from .paper_theme import STYLE, FOCUS_STYLE, book_font
from .reading_theme import apply_theme_tree, palette

INK, ACCENT, MUTED, LINE, PANEL = "#121212", "#056de8", "#8590a6", "#f0f2f5", "#ffffff"
from .schedule import now_shanghai
from .content_quality import content_issue, is_roundup, source_material
from .article_content import rss_lead
from .brief_presentation import display_summary, editorial_text, english_original
from .reading_policy import (cached_translation, direct_source_text, short_material, reading_excerpt, source_length,
                             source_text as saved_source, translation_source, DIRECT_SOURCE_LIMIT)
from .reader_speech import selected_text
from .selection_toolbar import SelectionToolbar
from .material_cleaning import clean_material
from .comment_count import comment_count
from .impact import impact_label, valid_impact


class ImpactButton(QPushButton):
    """Compact impact scores with local, on-demand explanations."""
    def __init__(self):
        super().__init__()
        self.setObjectName("readerImpact")
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setProperty("inlineAction", True)
        self.setToolTip("展开影响说明。分数越高，影响越大。")
        self.details = _label("", "impactReasons")
        self.details.setStyleSheet("QLabel#impactReasons { font-size: 15px; color: #292a28; padding: 5px 9px; border-left: 2px solid #a04033; }")
        self.details.hide()
        self.toggled.connect(self._update_details)
        self.label = ""

    def show_item(self, item):
        impact = valid_impact(item.get("ai_impact"))
        self.setVisible(bool(impact))
        if not impact:
            self.setChecked(False)
            self.details.clear()
            self.details.hide()
            return
        self.label = impact_label(impact)
        self.details.setText("现实影响　" + impact["event_reason"] + "\n阅读影响　" + impact["reading_reason"])
        self._update_details(self.isChecked())

    def _update_details(self, expanded):
        self.setText(self.label + ("  ˄" if expanded else "  ˅"))
        self.details.setVisible(expanded)


def _label(text, name):
    widget = QLabel(str(text))
    widget.setObjectName(name)
    widget.setTextFormat(Qt.TextFormat.PlainText)
    widget.setWordWrap(True)
    widget.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    return widget


def _date(value):
    try:
        moment = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        if moment.tzinfo:
            moment = moment.astimezone(now_shanghai().tzinfo)
        return moment.strftime("%Y年%m月%d日  %H:%M")
    except (TypeError, ValueError):
        return str(value or "")[:40]


def _safe_url(value):
    url = QUrl(str(value or ""))
    return url.toString() if url.scheme() in ("http", "https") and url.host() else ""


def _font(size, *, bold=False, serif=True):
    return book_font(size, bold=bold, serif=serif)


def _rule():
    rule = QFrame()
    rule.setObjectName("paperRule")
    rule.setFrameShape(QFrame.Shape.HLine)
    rule.setFixedHeight(1)
    return rule


def _material(item, *keys):
    """Read article text; navigation placeholders are not useful paragraphs."""
    placeholders = {"查看原文", "点击查看原文", "阅读全文", "阅读原文", "点击阅读原文", "查看全文", "readmore", "continuereading"}
    for key in keys:
        value = str(item.get(key) or "").strip()
        if key in ("summary", "ai_summary", "article_summary", "article_content", "source_content", "content"):
            value = clean_material(value, item)
        if len(value) > 250:
            return value
        compact = re.sub(r"[\s>»›→…。.！!：:]+", "", value).lower()
        if value and compact not in placeholders:
            return value
    return ""


def _reading_parts(item):
    original = english_original(item)
    if original:
        if (cached_translation(item, original)
                or (item.get("source_kind") == "rss" and item.get("article_content_scope") in
                    ("source_full_text", "article_full_text") and not item.get("ai_translation"))):
            return original, "", True
        excerpt = reading_excerpt(original, english=True)
        return excerpt, original if excerpt != original else "", True
    direct = short_material(item)
    if direct:
        return direct, "", False
    summary = display_summary(item, include_body=False)
    body = saved_source(item) or _material(item, "content", "article_content", "source_content")
    return summary, body, False


class ReaderWheelState:
    """Keep one physical scroll gesture from stepping through several articles.

    This object belongs to the reading session, not an individual reader widget.
    A gesture must start at the matching edge; reaching it while scrolling is not intent
    to leave the article. Mouse wheels without phases are grouped by idle time.
    """
    IDLE_SECONDS = .32
    SWITCH_COOLDOWN = .60

    def __init__(self, clock=None):
        self.clock = clock or time.monotonic
        self.last_event_at = None
        self.last_stamp = 0
        self.last_switch_at = -float("inf")
        self.phased = False
        self.active = False
        self.eligible = False
        self.consumed = False
        self.distance = 0
        self.pixel = False
        self.direction = 0
        self.start_edges = {-1: False, 1: False}

    def observe(self, event, *, at_bottom, can_advance, at_top=False, can_previous=False):
        phase = event.phase()
        now = self.clock()
        stamp = event.timestamp()
        gap = now - self.last_event_at if self.last_event_at is not None else float("inf")
        if stamp and self.last_stamp and stamp >= self.last_stamp:
            gap = (stamp - self.last_stamp) / 1000
        explicit = phase != Qt.ScrollPhase.NoScrollPhase
        new = phase == Qt.ScrollPhase.ScrollBegin or (not explicit and (not self.active or self.phased or gap > self.IDLE_SECONDS))
        if explicit and not self.active:
            new = phase != Qt.ScrollPhase.ScrollMomentum
        if new:
            self.active = True
            self.phased = explicit
            self.eligible = now - self.last_switch_at >= self.SWITCH_COOLDOWN
            self.start_edges = {-1: at_top, 1: at_bottom}
            self.direction = 0
            self.consumed = False
            self.distance = 0
            self.pixel = not event.pixelDelta().isNull()
        self.last_event_at, self.last_stamp = now, stamp
        if phase == Qt.ScrollPhase.ScrollEnd:
            self.active = False
            return self.consumed, 0
        delta = event.pixelDelta() if not event.pixelDelta().isNull() else event.angleDelta()
        direction = 1 if delta.y() < 0 else -1 if delta.y() > 0 else self.direction
        at_edge = at_bottom if direction == 1 else at_top if direction == -1 else at_top or at_bottom
        if phase == Qt.ScrollPhase.ScrollMomentum:
            return self.consumed or at_edge, 0
        if self.consumed:
            return True, 0
        if delta.y() == 0:
            return at_edge, 0
        if not self.direction:
            self.direction = direction
            self.eligible = self.eligible and self.start_edges[direction]
        elif self.direction != direction:
            # Reversing inside one gesture is normal text scrolling, not a new
            # request to navigate. A fresh gesture can select either direction.
            self.eligible = False
            self.distance = 0
        if not at_edge:
            self.eligible = False
            return False, 0
        available = can_advance if direction == 1 else can_previous
        if self.eligible and available:
            pixel = not event.pixelDelta().isNull()
            if self.pixel != pixel:
                self.distance = 0
                self.pixel = pixel
            self.distance += abs(delta.y())
            if self.distance >= (48 if pixel else 120):
                self.consumed = True
                self.last_switch_at = now
                return True, direction
        # Absorb edge gestures rather than leaking them to the feed.
        return True, 0

    def switched(self):
        # Rebuilding the next reader can take a frame: keep queued wheel events
        # in the same burst even on slower machines without event timestamps.
        self.last_switch_at = self.last_event_at = self.clock()


class ReaderTextBrowser(QTextBrowser):
    def __init__(self, reader):
        super().__init__(reader)
        self.reader = reader

    def wheelEvent(self, event):
        if not self.reader._handle_reading_wheel(event):
            super().wheelEvent(event)
        # A boundary scroll in this reader must not reach a hidden feed.
        event.accept()


def _populate_document(browser, item, *, include_source=False, inline=False):
    """Insert source strings as text, never interpreting them as markup."""
    document = browser.document()
    colors = palette(browser.property("readingTheme"))
    document.clear()
    document.setDefaultFont(_font(18))
    document.setDocumentMargin(3)
    cursor = QTextCursor(document)
    first = True

    def paragraph(text, *, section=False, english=False, action=""):
        nonlocal first
        block = QTextBlockFormat()
        # CJK fonts include sizeable built-in leading. Multiplying their font
        # metrics by a percentage can create oversized rows for 18 px text.
        # Set the actual baseline distance for a comfortable screen measure.
        block.setLineHeight(22 if section else 34, QTextBlockFormat.LineHeightTypes.FixedHeight.value)
        block.setTopMargin(26 if section and not first else 0)
        block.setBottomMargin(12 if section else 17)
        block.setTextIndent(0 if section or english else 36)
        block.setAlignment(Qt.AlignmentFlag.AlignLeft)
        char = QTextCharFormat()
        char.setFont(_font(13 if section else 18, bold=section, serif=not section))
        char.setForeground(QColor(colors["accent" if section else "ink"]))
        if action:
            char.setAnchor(True)
            char.setAnchorHref("reader:" + action)
            char.setFontUnderline(True)
        if section and text.startswith("原文翻译"):
            char.setAnchor(True)
            char.setAnchorNames(["translation"])
        if first:
            cursor.setBlockFormat(block)
            cursor.setCharFormat(char)
            first = False
        else:
            cursor.insertBlock(block, char)
        cursor.insertText(str(text), char)

    reading = _reading_parts(item)
    summary, source_text, english = reading
    collection = is_roundup(item)
    parts = []
    if collection:
        # Old roundups remain available as original material, never masquerading
        # as one matching story through a stale model-generated summary.
        summary = ""
        source_text = clean_material(source_material(item), item)
        parts.append(("合集原始材料", source_text or "尚未保存这篇合集的具体内容。"))
    elif english:
        long_source = source_length(item) > DIRECT_SOURCE_LIMIT
        if not long_source:
            excerpt = not direct_source_text(item)
        elif item.get("article_content"):
            excerpt = item.get("article_content_scope") in ("source_excerpt", "source_summary")
        else:
            excerpt = (item.get("source_text_truncated") or item.get("source_content_trimmed")
                       or item.get("content_scope") in ("source_excerpt", "search_excerpt")
                       or not (item.get("source_content") or item.get("content")))
        expanded = (include_source or inline) and bool(source_text)
        parts.append(("来源节选" if rss_lead(item) else "英文原文" if expanded else "英文摘录" if excerpt or source_text else "",
                      source_text if expanded else summary))
        translation = cached_translation(item, summary)
        if translation:
            parts.append(("原文翻译 · 对应摘录" if expanded else "原文翻译", translation))
        if not translation or expanded:
            parts.append(("翻译全文" if source_text else "原文翻译", ""))
        if long_source:
            note = editorial_text(item).removeprefix(source_text or summary).strip()
            if note and note != translation and re.search(r"[\u3400-\u9fff]{3}", note):
                parts.append(("中文摘要", note))
        if source_text:
            parts.append(("收起全文" if expanded else "展开全文", ""))
    elif include_source and source_text and source_text != summary:
        parts.append(("保存的正文" if item.get("content") else "来源正文", source_text))
        parts.append(("收起全文", ""))
    elif summary:
        if short_material(item):
            parts.append(("来源节选" if rss_lead(item) else "", summary))
        elif source_text and source_text.startswith(summary) and source_text != summary:
            parts.append(("正文摘录", summary))
            parts.append(("展开全文", ""))
        else:
            parts.append(("本篇简报" if summary == editorial_text(item) else "内容摘要", summary))
            if source_text and source_text != summary:
                parts.append(("展开全文", ""))
    elif source_text:
        parts.append(("正文摘读", source_text if include_source else reading_excerpt(source_text)))
    else:
        # A recommendation is editorial metadata; it must never hide an empty
        # article. Keep the only known fact visible while content is retrieved.
        parts.append(("标题速览", str(item.get("title") or "暂无标题")))
    cursor.beginEditBlock()
    for heading, text in parts:
        if not text:
            action = "translate" if heading in ("原文翻译", "翻译全文") else "expand"
            if inline and action == "expand":
                continue
            paragraph(heading + "  ›", section=True, action=action)
            continue
        if heading:
            paragraph(heading, section=True)
        for line in str(text).replace("\r\n", "\n").split("\n"):
            if line.strip():
                paragraph(line.strip(), english=english and text in (summary, source_text))
    cursor.endEditBlock()
    browser.moveCursor(QTextCursor.MoveOperation.Start)
    return reading


class ArticleReaderDialog(QDialog):
    original_requested = Signal()
    commentary_requested = Signal()
    comments_refresh_requested = Signal()
    public_comments_requested = Signal()
    save_requested = Signal()
    feedback_requested = Signal(str)
    summary_requested = Signal()
    translation_requested = Signal(str)
    title_translation_requested = Signal()
    chat_requested = Signal()
    previous_requested = Signal()
    next_requested = Signal()
    article_requested = Signal(str)

    def __init__(self, item, open_link, parent=None, *, embedded=False, wheel_state=None):
        super().__init__(parent)
        self.wheel_state = wheel_state if wheel_state is not None else ReaderWheelState()
        self.item_id = item["id"]
        self.comments_panel = None
        self._comments_expanded = False
        self._comments_return_position = None
        self._item = dict(item)
        self._comment_count = comment_count(item)
        self._source_expanded = False
        self._compact = None
        self._article_rows = []
        self.setWindowTitle("阅读 · 知更简报")
        self.resize(900, 760)
        self.setMinimumSize(680, 500)
        if embedded:
            self.setWindowFlags(Qt.WindowType.Widget)
            self.setMinimumSize(0, 0)
        self.setStyleSheet(STYLE + FOCUS_STYLE + f"""
            QLabel#readerTitle {{ font-family: '{_font(29).family()}'; font-size: 29px; font-weight: 400; color: {INK}; }}
            QLabel#readerMeta, QLabel#summaryStatus {{ color: {MUTED}; font-size: 12px; }}
            QLabel#readerFolio {{ color: {ACCENT}; font-size: 12px; }}
            QLabel#readerPosition {{ color: {MUTED}; font-size: 12px; }}
            QFrame#readerNavigation {{ background: {PANEL}; border-bottom: 1px solid {LINE}; }}
            QComboBox#readerArticleIndex {{ background: transparent; border: 0; padding: 6px; font-size: 12px; }}
            QPushButton#readerPrevious, QPushButton#readerNext {{ padding: 6px 9px; border: 0; background: transparent; }}
            QPushButton#readerPrevious:hover, QPushButton#readerNext:hover {{ color: {ACCENT}; }}
            QPushButton {{ background: transparent; border: 0; color: #8590a6; padding: 5px 8px; }}
            QPushButton:hover {{ background: #f5f8fc; color: #056de8; }}
            QPushButton#primary {{ background: #e8f1ff; color: #056de8; border: 0; }}
            QPushButton#readerMore {{ padding: 6px 9px; }}
            QPushButton#readerBack {{ background: transparent; border: 0; padding: 6px; color: {MUTED}; }}
            QTextBrowser#readerBody, QTextBrowser#titleTranslationText {{ background: transparent; border: none; padding: 0; }}
            QTextBrowser#titleTranslationText {{ color: {MUTED}; font-size: 16px; }}
        """)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(12, 10, 12, 10)
        outer.setSpacing(10)
        navigation = QFrame()
        navigation.setObjectName("readerNavigation")
        nav = QVBoxLayout(navigation)
        nav.setContentsMargins(8, 4, 8, 5)
        nav.setSpacing(1)
        strip = QHBoxLayout()
        strip.setSpacing(8)
        self.back_button = QPushButton("‹ 返回简报")
        self.back_button.setObjectName("readerBack")
        self.back_button.clicked.connect(self.accept)
        strip.addWidget(self.back_button)
        strip.addStretch()
        self.directory_button = QPushButton("目录")
        self.directory_button.setAccessibleName("展开或收起文章目录")
        self.directory_button.clicked.connect(lambda: self.article_index.setVisible(self.article_index.isHidden()))
        strip.addWidget(self.directory_button)
        self.previous_button = QPushButton("‹ 上一篇")
        self.previous_button.setObjectName("readerPrevious")
        self.previous_button.clicked.connect(self.previous_requested.emit)
        self.position_label = _label("", "readerPosition")
        self.position_label.setWordWrap(False)
        self.next_button = QPushButton("下一篇 ›")
        self.next_button.setObjectName("readerNext")
        self.next_button.clicked.connect(self.next_requested.emit)
        for widget in (self.previous_button, self.position_label, self.next_button):
            strip.addWidget(widget)
        nav.addLayout(strip)
        self.article_index = QComboBox()
        self.article_index.setObjectName("readerArticleIndex")
        self.article_index.setAccessibleName("本期文章目录")
        self.article_index.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.article_index.setMinimumContentsLength(8)
        self.article_index.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.article_index.setMinimumWidth(0)
        self.article_index.setMaxVisibleItems(15)
        self.article_index.activated.connect(self._article_selected)
        nav.addWidget(self.article_index)
        self.article_index.hide()
        outer.addWidget(navigation)
        self.set_navigation()
        self.set_article_index([item], self.item_id)

        self.paper = QWidget()
        self.paper.setObjectName("readerPaper")
        self.paper.setMaximumWidth(870)
        page = QVBoxLayout(self.paper)
        self.page_layout = page
        page.setContentsMargins(32, 18, 32, 16)
        page.setSpacing(10)
        running = QHBoxLayout()
        running.addWidget(_label("知更 · 阅读", "readerFolio"))
        running.addStretch()
        running.addWidget(_label(str(item.get("ai_category") or item.get("category") or "阅读"), "readerMeta"))
        # Reading opens directly on the headline; decorative folios stay out of the way.
        while running.count():
            child = running.takeAt(0)
            if child.widget():
                child.widget().deleteLater()
        self.title_label = _label(item.get("title", ""), "readerTitle")
        self.title_label.setFont(_font(29, bold=True))
        self.title_label.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.title_label.customContextMenuRequested.connect(self._show_title_context_menu)
        page.addWidget(self.title_label)
        self.title_translation_panel = QFrame()
        self.title_translation_panel.setObjectName("titleTranslation")
        title_row = QHBoxLayout(self.title_translation_panel)
        title_row.setContentsMargins(0, 0, 0, 0)
        self.title_translation_text = QTextBrowser()
        self.title_translation_text.setObjectName("titleTranslationText")
        self.title_translation_text.setFont(_font(16))
        self.title_translation_text.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Ignored)
        self.title_translation_text.setFrameShape(QFrame.Shape.NoFrame)
        self.title_translation_text.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.title_translation_text.viewport().setAutoFillBackground(False)
        title_row.addWidget(self.title_translation_text)
        collapse_title = QPushButton("收起")
        collapse_title.setAccessibleName("收起标题翻译")
        collapse_title.clicked.connect(self.title_translation_panel.hide)
        title_row.addWidget(collapse_title, 0, Qt.AlignmentFlag.AlignTop)
        self.title_translation_panel.hide()
        page.addWidget(self.title_translation_panel)
        source = str(item.get("source_name") or "")
        author = str(item.get("author") or "").strip()
        identity = [source, author if author.casefold() != source.partition("·")[0].strip().casefold() else "",
                    _date(item.get("published_at"))]
        if item.get("content_kind") == "background":
            identity.append("背景阅读")
        self.meta_label = _label("  ·  ".join(dict.fromkeys(str(x) for x in identity if x)), "readerMeta")
        self.meta_label.setMinimumHeight(24)
        byline = QHBoxLayout()
        byline.addWidget(self.meta_label, 1)
        self.impact_button = ImpactButton()
        byline.addWidget(self.impact_button)
        page.addLayout(byline)
        page.addWidget(self.impact_button.details)
        self.impact_button.show_item(item)
        self.summary_status = _label("", "readerMeta")
        self.summary_status.setObjectName("summaryStatus")
        self.summary_status.hide()
        page.addWidget(self.summary_status)
        self.browser = ReaderTextBrowser(self)
        self.browser.setObjectName("readerBody")
        self.browser.setOpenExternalLinks(False)
        self.browser.setOpenLinks(False)
        self.browser.anchorClicked.connect(self._document_action)
        self.selection_toolbar = SelectionToolbar(self.browser)
        self.selection_toolbar.translation_requested.connect(self.translation_requested.emit)
        self.copy_button = self.selection_toolbar.copy_button
        self.translate_button = self.selection_toolbar.translate_button
        self.speech_button = self.selection_toolbar.speech_button
        self.speech = self.selection_toolbar.speech
        self.speech.error.connect(self.reader_message)
        self.browser.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.browser.setFrameShape(QFrame.Shape.NoFrame)
        self.browser.viewport().setAutoFillBackground(False)
        self.browser.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.browser.customContextMenuRequested.connect(self._show_body_context_menu)
        self._open_link = open_link
        reading = _populate_document(self.browser, item)
        page.addWidget(self.browser, 1)
        self.translation_panel = QFrame()
        self.translation_panel.setObjectName("selectionTranslation")
        result = QVBoxLayout(self.translation_panel)
        result.setContentsMargins(0, 0, 0, 0)
        result.setSpacing(1)
        controls = QHBoxLayout()
        controls.addWidget(_label("选段译文", "readerFolio"))
        controls.addStretch()
        self.copy_translation = QPushButton("复制译文")
        self.copy_translation.clicked.connect(self._copy_translation)
        controls.addWidget(self.copy_translation)
        close = QPushButton("收起")
        close.clicked.connect(self.translation_panel.hide)
        controls.addWidget(close)
        result.addLayout(controls)
        self.translation_text = QTextBrowser()
        self.translation_text.setFrameShape(QFrame.Shape.NoFrame)
        self.translation_text.setFont(_font(16))
        self.translation_text.setOpenLinks(False)
        self.translation_text.viewport().setAutoFillBackground(False)
        result.addWidget(self.translation_text)
        self.translation_panel.hide()
        page.addWidget(self.translation_panel)
        page.addWidget(_rule())
        foot = _label("知更简报 / 按自己的节奏，读完这一篇", "readerMeta")
        foot.setAlignment(Qt.AlignmentFlag.AlignCenter)
        foot.deleteLater()
        paper_row = QHBoxLayout()
        paper_row.setContentsMargins(0, 0, 0, 0)
        paper_row.addStretch()
        paper_row.addWidget(self.paper, 1)
        paper_row.addStretch()
        outer.addLayout(paper_row, 1)

        self.action_grid = QGridLayout()
        self.action_grid.setSpacing(8)
        self.more_button = QPushButton("更多")
        self.more_button.setObjectName("readerMore")
        more = QMenu(self.more_button)
        if _safe_url(item.get("url")):
            # Keep this signal-bearing control for callers; expose it in the
            # compact menu instead of crowding the reading toolbar.
            self.original_button = QPushButton("打开原文 ↗")
            self.original_button.clicked.connect(self.original_requested.emit)
            self.original_button.setParent(self)
            self.original_button.hide()
            more.addAction("打开原文 ↗", self.original_button.click)
            more.addSeparator()
        self.commentary_button = QPushButton(f"评论 {self._comment_count}")
        self.commentary_button.clicked.connect(self.commentary_requested.emit)
        self.chat_button = QPushButton("与 AI 聊聊")
        self.chat_button.setObjectName("discussArticle")
        self.chat_button.clicked.connect(self.chat_requested.emit)
        self.save_button = QPushButton("已收藏" if item.get("saved") else "收藏这篇")
        self.save_button.clicked.connect(self.save_requested.emit)
        feedback = more.addMenu("阅读反馈")
        for value, title in (("useful", "值得看"), ("less", "少推此类"), ("unreliable", "不可信")):
            feedback.addAction(title, lambda checked=False, key=value: self.feedback_requested.emit(key))
        self.more_button.setMenu(more)
        self.done_button = QPushButton("读完了")
        self.done_button.setObjectName("primary")
        self.done_button.clicked.connect(self.accept)
        more.addAction("与 AI 聊聊", self.chat_button.click)
        self.chat_button.hide()
        self._action_buttons = [self.commentary_button, self.save_button, self.more_button, self.done_button]
        self._layout_actions()
        outer.addLayout(self.action_grid)
        tools = QHBoxLayout()
        self.summary_button = QPushButton("获取摘要")
        self.summary_button.setObjectName("fetchArticleSummary")
        self.summary_button.clicked.connect(self.summary_requested.emit)
        tools.addWidget(self.summary_button)
        self.source_button = QPushButton("展开来源正文")
        self.source_button.setObjectName("toggleSourceMaterial")
        self.source_button.setToolTip("查看保留在本机的来源材料，不重新联网")
        self.source_button.clicked.connect(self._toggle_source)
        tools.addWidget(self.source_button)
        tools.addStretch()
        self.reader_tools = QWidget(self)
        self.reader_tools.setLayout(tools)
        self.reader_tools.hide()
        self.summary_action = more.addAction("AI 重新整理", self.summary_button.click)
        self.source_action = more.addAction("展开来源正文", self.source_button.click)
        more.aboutToShow.connect(lambda: self.source_action.setText(self.source_button.text()))
        more.aboutToShow.connect(lambda: self.summary_action.setText(self.summary_button.text()))
        more.aboutToShow.connect(lambda: self.summary_action.setEnabled(self.summary_button.isEnabled()))
        self._show_summary_state(reading)
        if item.get("ai_title_translation"):
            self.show_title_translation(item["ai_title_translation"])

        apply_theme_tree(self, getattr(parent, "reading_theme_id", "desk"))
        for surface in (self.paper, self.title_label, self.meta_label, self.summary_status):
            surface.installEventFilter(self)

    def _handle_reading_wheel(self, event):
        if self._comments_expanded and self.comments_panel is not None:
            self.comments_panel.browser.scroll_event(event)
            return True
        delta = event.pixelDelta() if not event.pixelDelta().isNull() else event.angleDelta()
        if (event.modifiers() != Qt.KeyboardModifier.NoModifier
                or event.buttons() != Qt.MouseButton.NoButton or delta.x()):
            return False
        if not delta.y() and event.phase() == Qt.ScrollPhase.NoScrollPhase:
            return False
        bar = self.browser.verticalScrollBar()
        hold, direction = self.wheel_state.observe(event, at_bottom=bar.value() >= bar.maximum() - 1,
                                                   at_top=bar.value() <= 1,
                                                   can_advance=self.next_button.isEnabled(),
                                                   can_previous=self.previous_button.isEnabled())
        if direction:
            (self.next_button if direction > 0 else self.previous_button).click()
            self.wheel_state.switched()
        if hold:
            event.accept()
        return hold

    def eventFilter(self, watched, event):
        if event.type() == QEvent.Type.Wheel:
            self._scroll_paper(event)
            return True
        return super().eventFilter(watched, event)

    def wheelEvent(self, event):
        target = self.childAt(self.mapFromGlobal(event.globalPosition().toPoint()))
        while target is not None and target is not self:
            if isinstance(target, (QPushButton, QComboBox)) or target in (self.browser.verticalScrollBar(), self.translation_text, self.title_translation_text):
                event.accept()
                return
            target = target.parentWidget()
        self._scroll_paper(event)

    def _scroll_paper(self, event):
        # Blank paper and text headers use the same reading scroll area.
        if not self._handle_reading_wheel(event):
            QTextBrowser.wheelEvent(self.browser, event)
        event.accept()

    def _document_action(self, url):
        if url.toString() == "reader:expand":
            self._toggle_source()
        elif url.toString() == "reader:translate":
            self.translation_requested.emit("")

    def show_title_translation(self, text):
        self.summary_status.hide()
        self.title_translation_text.setPlainText(text)
        self.title_translation_panel.show()
        self._fit_title_translation()

    def _fit_title_translation(self):
        height = int(self.title_translation_text.document().size().height()) + 4
        self.title_translation_panel.setFixedHeight(max(36, min(height, 92, self.height() // 7)))

    def add_title_translation_action(self, menu, before=None):
        if self.title_translation_text.document().isEmpty():
            action = menu.addAction("翻译标题", self.title_translation_requested.emit)
        elif self.title_translation_panel.isHidden():
            action = menu.addAction("查看标题翻译", self.title_translation_panel.show)
        else:
            action = menu.addAction("收起标题翻译", self.title_translation_panel.hide)
        action.setObjectName("readerTranslateTitle")
        if before:
            menu.insertAction(before, action)

    def _show_title_context_menu(self, point):
        menu = self._reading_context_menu()
        self.add_title_translation_action(menu)
        if self.title_label.hasSelectedText():
            from PySide6.QtWidgets import QApplication
            selection = self.title_label.selectedText()
            menu.addAction("复制选中文字", lambda: QApplication.clipboard().setText(selection))
        menu.popup(self.title_label.mapToGlobal(point))

    def show_selection_translation(self, text):
        self.summary_status.hide()
        self.copy_translation.setText("复制译文")
        self.translation_text.setPlainText(text)
        self.translation_panel.show()
        height = int(self.translation_text.document().size().height()) + 6
        self.translation_text.setFixedHeight(max(38, min(height, max(65, self.height() // 5))))

    def _copy_translation(self):
        from PySide6.QtWidgets import QApplication
        QApplication.clipboard().setText(self.translation_text.toPlainText())
        self.copy_translation.setText("✓")

    def reveal_translation(self):
        self.browser.scrollToAnchor("translation")

    def reader_message(self, message):
        self.summary_status.setText(message)
        self.summary_status.show()

    def add_reading_actions(self, menu, before=None):
        playing = self.speech.is_speaking()
        selection = selected_text(self.browser).strip()
        if selection:
            action = menu.addAction("翻译选中文字", lambda: self.translation_requested.emit(selection))
            action.setObjectName("readerTranslateSelection")
            if before:
                menu.insertAction(before, action)
        elif english_original(self._item):
            complete = cached_translation(self._item, english_original(self._item))
            cached = complete or cached_translation(self._item, translation_source(self._item))
            action = menu.addAction("查看原文翻译" if cached else "原文翻译",
                                    self.reveal_translation if cached else lambda: self.translation_requested.emit(""))
            action.setObjectName("readerTranslateOriginal")
            if before:
                menu.insertAction(before, action)
            if cached and not complete:
                action = menu.addAction("翻译全文", lambda: self.translation_requested.emit(""))
                action.setObjectName("readerTranslateFull")
                if before:
                    menu.insertAction(before, action)
        if playing or selection:
            action = menu.addAction("停止朗读" if playing else "朗读选中文字", self.selection_toolbar.speak_or_stop)
            action.setObjectName("readerSpeakSelection")
            if before:
                menu.insertAction(before, action)

    def _reading_context_menu(self, menu=None):
        """Put queue navigation before the text browser's native copy actions."""
        owner = self.parentWidget()
        if owner is not None and hasattr(owner, "build_context_menu"):
            return owner.build_context_menu(self.browser if menu is not None else self, native_menu=menu)
        menu = menu if menu is not None else QMenu(self)
        menu.setObjectName("readerContextMenu")
        first = menu.actions()[0] if menu.actions() else None
        refresh = menu.addAction("刷新排序")
        refresh.setObjectName("contextRefresh")
        refresh.setEnabled(False)  # Standalone readers have no refresh service.
        if first is not None:
            menu.insertAction(first, refresh)
        for text, name, control in (
            ("返回列表", "readerContextBack", self.back_button),
            ("上一篇", "readerContextPrevious", self.previous_button),
            ("下一篇", "readerContextNext", self.next_button),
        ):
            action = menu.addAction(text)
            if first is not None:
                menu.insertAction(first, action)
            action.setObjectName(name)
            action.setEnabled(control.isEnabled())
            action.setToolTip(control.toolTip())
            # Reuse the toolbar's signal path, including the current queue and
            # the main window's original-position restoration on return.
            action.triggered.connect(control.click)
        if first is not None:
            menu.insertSeparator(first)
        self.add_reading_actions(menu, first)
        menu.aboutToHide.connect(menu.deleteLater)
        return menu

    def _show_body_context_menu(self, point):
        # Keep standard selection/copy/select-all and link-copy behavior.
        menu = self._reading_context_menu(self.browser.createStandardContextMenu(point))
        menu.popup(self.browser.viewport().mapToGlobal(point))

    def contextMenuEvent(self, event):
        # Blank paper and margins propagate their context event to the reader.
        self._reading_context_menu().popup(event.globalPos())
        event.accept()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "action_grid"):
            self._layout_actions()
            if not self.title_translation_panel.isHidden():
                self._fit_title_translation()
        if self.comments_panel is not None:
            self.comments_panel.reposition()

    def _layout_actions(self):
        title_size = 25 if self.width() < 550 else 29
        if self.title_label.font().pixelSize() != title_size:
            self.title_label.setStyleSheet(f"font-size: {title_size}px;")
            self.title_label.setFont(_font(title_size))
        compact = self.width() < 610
        if compact == self._compact:
            return
        self._compact = compact
        for widget in self._action_buttons:
            self.action_grid.removeWidget(widget)
        for column in range(6):
            self.action_grid.setColumnStretch(column, 0)
        if compact:
            for index, widget in enumerate(self._action_buttons):
                self.action_grid.addWidget(widget, index // 3, index % 3)
            for column in range(3):
                self.action_grid.setColumnStretch(column, 1)
            self.page_layout.setContentsMargins(18, 14, 18, 12)
        else:
            for column, widget in zip((0, 1, 2, 4, 5), self._action_buttons):
                self.action_grid.addWidget(widget, 0, column)
            self.action_grid.setColumnStretch(3, 1)
            self.page_layout.setContentsMargins(32, 18, 32, 16)

    def set_navigation(self, previous_title="", next_title="", position=0, total=0):
        """Titles come from the frozen reading queue; positions are one-based."""
        self.previous_button.setEnabled(bool(previous_title))
        self.previous_button.setToolTip(str(previous_title) if previous_title else "已经是第一篇")
        self.next_button.setEnabled(bool(next_title))
        self.next_button.setToolTip(str(next_title) if next_title else "已经是最后一篇")
        self.position_label.setText(f"{position} / {total}" if total else "")

    def set_article_index(self, rows, current_id):
        """Update the directory without emitting navigation during refresh."""
        self.article_index.blockSignals(True)
        self.article_index.clear()
        self._article_rows = []
        seen = set()
        for row in rows:
            item_id = str(row.get("id") or "")
            if not item_id or item_id in seen:
                continue
            seen.add(item_id)
            title = str(row.get("title") or "未命名文章")
            self._article_rows.append({"id": item_id, "title": title})
            self.article_index.addItem(f"{len(self._article_rows):02d}  {title}", item_id)
            self.article_index.setItemData(self.article_index.count() - 1, title, Qt.ItemDataRole.ToolTipRole)
        index = self.article_index.findData(str(current_id))
        self.article_index.setCurrentIndex(index)
        self.article_index.setEnabled(len(self._article_rows) > 1)
        self.article_index.blockSignals(False)

    def _article_selected(self, index):
        target = self.article_index.itemData(index)
        if target and target != self.item_id:
            self.article_requested.emit(str(target))

    def _show_summary_state(self, reading):
        summary, body, _ = reading
        self.summary_button.setEnabled(True)
        expandable = bool(body and body != summary and not is_roundup(self._item))
        self.source_button.setVisible(expandable)
        self.source_action.setVisible(expandable)
        self.source_button.setText("收起来源正文" if self._source_expanded else "展开来源正文")
        issue = content_issue(self._item)
        direct = bool(short_material(self._item)) and not rss_lead(self._item) and not issue
        self.summary_action.setVisible(not direct)
        if direct:
            self.summary_status.hide()
            self.summary_button.hide()
            return
        if issue:
            self.summary_status.setText(issue)
            self.summary_status.show()
            self.summary_button.setText("获取摘要")
            self.summary_button.show()
        elif summary or body:
            self.summary_status.hide()
            self.summary_button.setText("重新整理" if self._item.get("ai_summary") else "AI 整理")
            self.summary_button.show()
        else:
            self.summary_status.setText("正文摘要待补全")
            self.summary_status.show()
            self.summary_button.setText("获取摘要")
            self.summary_button.show()

    def show_loading(self):
        self.summary_status.setText("正在读取正文并整理摘要…")
        self.summary_status.show()
        self.summary_button.setText("整理中…")
        self.summary_button.setEnabled(False)
        self.summary_button.show()

    @property
    def comments_expanded(self):
        return self._comments_expanded

    def set_comments_expanded(self, expanded):
        if expanded and not self._comments_expanded:
            self._comments_return_position = self._capture_text_position()
        self._comments_expanded = bool(expanded)
        self.update_comment_count(self._item)
        self.commentary_button.setProperty("selected", bool(expanded))
        if expanded:
            if self.comments_panel is None:
                from .inline_comments import ReaderCommentsOverlay
                self.comments_panel = ReaderCommentsOverlay(self._item, self._open_link, self)
                self.comments_panel.closed.connect(lambda: self.set_comments_expanded(False))
                self.comments_panel.refresh_requested.connect(self.comments_refresh_requested.emit)
                self.comments_panel.public_requested.connect(self.public_comments_requested.emit)
            self.comments_panel.reposition()
            self.comments_panel.show()
            self.comments_panel.raise_()
            self.comments_panel.browser.setFocus(Qt.FocusReason.OtherFocusReason)
        elif self.comments_panel is not None:
            self.comments_panel.hide()
            self._restore_text_position(self._comments_return_position)
            self.browser.setFocus(Qt.FocusReason.OtherFocusReason)
            self.wheel_state.switched()

    def set_comments_state(self, message, *, ai_busy=False, public_busy=False):
        self.commentary_button.setProperty("feedbackState", "busy" if ai_busy or public_busy else "")
        if self.comments_panel is not None:
            self.comments_panel.set_state(message, ai_busy=ai_busy, public_busy=public_busy)

    def update_comment_count(self, item):
        if item.get("id") != self.item_id:
            return
        self._item = dict(item)
        self._comment_count = comment_count(item)
        text = ("收起评论" if self._comments_expanded else "评论") + f" {self._comment_count}"
        self.commentary_button.setText(text)
        self.commentary_button.setAccessibleName(text)
        if self.comments_panel is not None:
            self.comments_panel.show_item(item)

    def _toggle_source(self):
        self._source_expanded = not self._source_expanded
        _populate_document(self.browser, self._item, include_source=self._source_expanded)
        self.source_button.setText("收起来源正文" if self._source_expanded else "展开来源正文")
        self.browser.verticalScrollBar().setValue(0)

    def show_content(self, item):
        """Update the same open article without duplicating its document."""
        if not isinstance(item, dict) or item.get("id") != self.item_id:
            return False
        bookmark = self._capture_text_position()
        self._item = dict(item)
        self.update_comment_count(item)
        self.impact_button.show_item(item)
        reading = _populate_document(self.browser, self._item, include_source=self._source_expanded)
        self.save_button.setText("已收藏" if item.get("saved") else "收藏这篇")
        self._show_summary_state(reading)
        if item.get("ai_title_translation") and self.title_translation_text.toPlainText() != item["ai_title_translation"]:
            self.show_title_translation(item["ai_title_translation"])
        self._restore_text_position(bookmark)
        return True

    def _capture_text_position(self):
        """Keep the visible passage stable when new AI text arrives above it."""
        bar = self.browser.verticalScrollBar()
        if bar.value() == 0:
            return None
        cursor = self.browser.cursorForPosition(QPoint(4, 4))
        text = cursor.block().text()
        occurrence = 0
        earlier = self.browser.document().begin()
        while earlier.isValid() and earlier.position() < cursor.block().position():
            occurrence += earlier.text() == text
            earlier = earlier.next()
        return (text, occurrence, cursor.positionInBlock(), self.browser.cursorRect(cursor).top(), bar.value())

    def _restore_text_position(self, bookmark):
        if not bookmark:
            return
        text, occurrence, position, offset, old_value = bookmark
        document = self.browser.document()
        document.documentLayout().documentSize()
        block = document.begin()
        while block.isValid():
            if block.text() == text:
                if occurrence == 0:
                    cursor = QTextCursor(block)
                    cursor.setPosition(block.position() + min(position, max(0, block.length() - 1)))
                    # cursorRect is viewport-relative. The document may still
                    # be scrolled when only an overlay was shown or hidden.
                    bar = self.browser.verticalScrollBar()
                    bar.setValue(bar.value() + self.browser.cursorRect(cursor).top() - offset)
                    return
                occurrence -= 1
            block = block.next()
        # Replaced summaries may no longer contain the original passage.
        self.browser.verticalScrollBar().setValue(old_value)

    def show_content_error(self, message):
        # Keep any excerpt/summary already on screen. Network details are
        # supplied by the engine as safe plain text, never rendered as markup.
        detail = str(message or "稍后可重新获取摘要。").strip()
        self.summary_status.setText("摘要暂未补全 · " + detail[:180])
        self.summary_status.show()
        self.summary_button.setText("重新获取摘要")
        self.summary_button.setEnabled(True)
        self.summary_button.show()
