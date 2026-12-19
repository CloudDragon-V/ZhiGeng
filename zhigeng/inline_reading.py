"""An expanded article belongs to its feed, with one scroll surface."""
from math import ceil

from PySide6.QtCore import QEvent, Qt, Signal, QSize, QTimer
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen, QTextCursor
from PySide6.QtWidgets import (
    QApplication, QFrame, QGraphicsDropShadowEffect, QHBoxLayout, QLabel, QMenu, QPushButton, QSizePolicy,
    QTextBrowser, QVBoxLayout, QWidgetAction,
)

from .card_interaction import ClickableBriefFrame
from .comment_count import comment_count
from .reader_view import ImpactButton, _populate_document
from .reading_theme import apply_theme_tree
from .selection_toolbar import SelectionToolbar


class FloatingCollapse(QPushButton):
    """One control per viewport. Scrolling moves only the article underneath."""
    def __init__(self, owner, scroll):
        super().__init__("收起", scroll.viewport())
        self.owner, self.scroll = owner, scroll
        self.setObjectName("inlineCollapse")
        self.setAccessibleName("收起当前展开的文章")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedSize(84, 36)
        self.setStyleSheet("""
            QPushButton#inlineCollapse {
                color: #a04033; background: #fcf8f1; border: 1px solid #d9d0c3;
                border-radius: 18px; font-size: 14px; font-weight: 600; padding: 0 20px 0 0;
            }
            QPushButton#inlineCollapse:hover, QPushButton#inlineCollapse:focus {
                background: #eee8df; border-color: #a04033;
            }
            QPushButton#inlineCollapse:pressed { background: #e4c8bd; }
        """)
        shadow = QGraphicsDropShadowEffect(self)
        shadow.setColor(QColor(18, 27, 40, 42))
        shadow.setOffset(0, 2)
        shadow.setBlurRadius(12)
        self.setGraphicsEffect(shadow)
        self.hide()
        self.clicked.connect(self._collapse)
        scroll.viewport().installEventFilter(self)

    def paintEvent(self, event):
        super().paintEvent(event)
        with QPainter(self) as painter:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setPen(QPen(self.palette().buttonText().color(), 1.7, Qt.PenStyle.SolidLine,
                                Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
            arrow = QPainterPath()
            arrow.moveTo(54, 20)
            arrow.lineTo(59, 15)
            arrow.lineTo(64, 20)
            painter.drawPath(arrow)

    def eventFilter(self, view, event):
        if event.type() in (QEvent.Type.Resize, QEvent.Type.Show):
            self.move(max(0, view.width() - self.width() - 18), max(0, view.height() - self.height() - 12))
        return False

    def _cards(self):
        return (c for c in reversed(self.owner._expanded_articles.values()) if c.scroll is self.scroll)

    def sync(self):
        self.setVisible(any(self._cards()))

    def _collapse(self):
        # The greatest overlap wins. Past the article, prefer the closest one.
        top = -self.scroll.widget().y()
        bottom = top + self.scroll.viewport().height()

        def overlap(card):
            return min(bottom, card.y() + card.height()) - max(top, card.y())

        card = max(self._cards(), key=overlap, default=None)
        if card and self.isVisible():
            self.owner.toggle_inline_reading(card.item_id)


class InlineBody(QTextBrowser):
    """Let the containing scroll area own both the wheel and the page height."""
    def __init__(self, parent):
        super().__init__(parent)
        self.setObjectName("inlineBody")
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setOpenLinks(False)
        self.setOpenExternalLinks(False)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.viewport().setAutoFillBackground(False)
        policy = QSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        policy.setHeightForWidth(True)
        self.setSizePolicy(policy)

    def wheelEvent(self, event):
        event.ignore()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if event.oldSize().width() != event.size().width():
            # QTextEdit finalizes its wrap width after the first layout pass.
            QTimer.singleShot(0, self, self.updateGeometry)

    def heightForWidth(self, width):
        doc = self.document()
        width = max(1, width)
        # Qt probes several widths when deciding whether to show the feed
        # scrollbar. A probe must never leave a live document at that width.
        actual = max(1, self.viewport().width())
        if width == actual and doc.textWidth() == actual:
            return ceil(doc.size().height()) + 3
        key = (doc.revision(), width)
        if key != getattr(self, "_probe", None):
            doc.setTextWidth(width)
            self._measured = ceil(doc.size().height()) + 3
            doc.setTextWidth(actual)
            self._probe = key
        return self._measured

    def minimumSizeHint(self):
        return QSize(24, 85)

    def sizeHint(self):
        return QSize(500, ceil(self.document().size().height()) + 3)


class ExpandedBriefCard(ClickableBriefFrame):
    translation_requested = Signal(str)

    def __init__(self, owner, page, item, bookmark, byline):
        iid = item["id"]
        super().__init__(lambda: owner.open_article(iid))
        self.page, self.item_id, self.bookmark = page, iid, bookmark
        self.scroll = getattr(owner, page + "_scroll")
        self.setProperty("articleId", iid)
        self.setProperty("inlineExpanded", True)
        self.setObjectName("expandedBrief")
        self.setCursor(Qt.CursorShape.ArrowCursor)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.setStyleSheet("""
            QFrame#expandedBrief { background: #fcf8f1; border: none; border-bottom: 1px solid #d9d0c3; }
            QFrame#expandedBrief QLabel { background: transparent; border: none; padding: 0; }
            QLabel#inlineTitle { color: #292a28; font-size: 20px; font-weight: 600; }
            QLabel#inlineTitleTranslation { color: #a04033; font-size: 17px; }
            QLabel#inlineMeta, QLabel#inlineMessage { font-size: 13px; color: #77766e; }
            QTextBrowser#inlineBody { border: none; background: transparent; padding: 0; }
            QPushButton[inlineAction="true"] { color: #77766e; font-size: 14px; border: none;
                background: transparent; padding: 3px 6px; min-height: 20px; border-radius: 4px; }
            QPushButton[inlineAction="true"]:hover { color: #a04033; background: #eee8df; }
            QPushButton[inlineAction="true"]:checked, QPushButton#readArticle { color: #a04033; }
        """)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(14, 12, 14, 10)
        outer.setSpacing(6)

        def label(text, name):
            widget = QLabel(text)
            widget.setTextFormat(Qt.TextFormat.PlainText)
            widget.setObjectName(name)
            widget.setWordWrap(True)
            widget.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            outer.addWidget(widget)
            return widget

        def action(row, text, name, callback):
            button = QPushButton(text)
            button.setObjectName(name)
            button.setProperty("inlineAction", True)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.clicked.connect(lambda checked=False: callback())
            row.addWidget(button)
            return button

        self.title_label = label(item.get("title", ""), "inlineTitle")
        self.title_label.setCursor(Qt.CursorShape.PointingHandCursor)
        self.title_label.installEventFilter(self)
        self.title_translation = label("", "inlineTitleTranslation")
        self.title_translation.hide()
        meta = QHBoxLayout()
        meta.setSpacing(4)
        self.meta_label = QLabel(byline)
        self.meta_label.setTextFormat(Qt.TextFormat.PlainText)
        self.meta_label.setObjectName("inlineMeta")
        self.meta_label.setWordWrap(True)
        meta.addWidget(self.meta_label, 1)
        self.impact_button = ImpactButton()
        meta.addWidget(self.impact_button)
        self.title_button = action(meta, "译标题", "inlineTranslateTitle", lambda: owner.translate_title(iid))
        self.source_button = action(meta, "看原文", "inlineSource", self._render_body)
        self.source_button.setCheckable(True)
        self.source_button.setToolTip("切换本机已保存的简报和原文")
        collapse = lambda: owner.toggle_inline_reading(iid)
        self.read_button = action(meta, "收起 ˄", "readArticle", collapse)
        outer.addLayout(meta)
        outer.addWidget(self.impact_button.details)
        self.summary_status = label("", "inlineMessage")
        self.summary_status.hide()
        self.browser = InlineBody(self)
        self.browser.anchorClicked.connect(lambda url: self.translation_requested.emit("")
                                           if url.toString() == "reader:translate" else None)
        self.collapse_bottom = self.scroll.collapse_button
        self.selection_toolbar = SelectionToolbar(self.browser, avoid=self.collapse_bottom)
        self.selection_toolbar.translation_requested.connect(self.translation_requested)
        self.selection_toolbar.speech.error.connect(self.reader_message)
        self.translation_requested.connect(lambda text: owner.translate_article(iid, text, target=self))
        outer.addWidget(self.browser)
        footer = QHBoxLayout()
        footer.setSpacing(4)
        outer.addLayout(footer)
        self.like_button = action(footer, "▲ 赞同", "agreeArticle", lambda: owner.toggle_feed_feedback(iid, "useful"))
        self.like_button.setCheckable(True)
        self.comment_button = action(footer, "", "commentArticle", lambda: owner.open_commentary(iid))
        self.save_button = action(footer, "", "saveArticle", lambda: owner.toggle_saved(iid))
        self.save_button.setCheckable(True)
        self.share_button = action(footer, "分享", "shareArticle", lambda: owner.copy_article_link(iid))
        self.more_button = action(footer, "⋯", "briefMore", self._open_menu)
        footer.addStretch()
        footer.addSpacing(self.collapse_bottom.width())
        self._owner = owner
        self._item = {}
        self.browser.setProperty("readingTheme", owner.reading_theme_id)
        self.show_content(item)
        apply_theme_tree(self, owner.reading_theme_id)

    def _open_menu(self):
        menu = QMenu(self)
        menu.addAction("独立阅读", self.open_reader)
        menu.addAction("打开原文", lambda: self._owner.open_original(self._item)).setEnabled(bool(self._item.get("url")))
        menu.addAction("与 AI 聊聊", lambda: self._owner.open_discussion(self.item_id))
        menu.addAction("少推此类", lambda: self._owner.toggle_feed_feedback(self.item_id, "less"))
        self._owner._article_menu_actions(menu, self._item)
        menu.aboutToHide.connect(menu.deleteLater)
        menu.popup(self.more_button.mapToGlobal(self.more_button.rect().bottomLeft()))

    def show_content(self, item):
        if item["id"] != self.item_id:
            return
        self.impact_button.show_item(item)
        if self._item.get("title") != item["title"]:
            self.title_label.setText(item["title"])
            self.show_title_translation("")
        if item.get("ai_title_translation") and self._item.get("ai_title_translation") != item["ai_title_translation"]:
            self.show_title_translation(item["ai_title_translation"])
        self.save_button.setText("已收藏" if item.get("saved") else "收藏")
        self.save_button.setChecked(bool(item.get("saved")))
        self.like_button.setChecked(item.get("feedback") in ("useful", "like"))
        expanded = (self.page, self.item_id) in self._owner._inline_open
        self.comment_button.setText(("收起评论 " if expanded else "评论 ") + str(comment_count(item)))
        keys = ("title", "summary", "ai_summary", "ai_translation", "translation_hash", "article_content",
                "article_summary", "content", "source_content", "content_scope", "article_content_scope")
        if any(self._item.get(k) != item.get(k) for k in keys):
            self._render_body(item)
        self._item = dict(item)
        self.summary_status.hide()

    def _render_body(self, item=None):
        expanded = self.source_button.isChecked()
        self.selection_toolbar.dismiss()
        summary, body, english = _populate_document(
            self.browser, item or self._item, include_source=expanded, inline=True)
        self.source_button.setVisible(bool(not english and body and body != summary))
        self.source_button.setText(("看摘录" if body.startswith(summary) else "看简报")
                                   if expanded else "看原文")
        self.browser.updateGeometry()

    def reader_message(self, message):
        self.summary_status.setText(message)
        self.summary_status.setVisible(bool(message))

    def show_loading(self):
        self.reader_message("正在读取正文…")

    def show_content_error(self, message):
        self.reader_message(message)

    def show_title_translation(self, text):
        self.reader_message("")
        self.title_translation.setText(text)
        self.title_translation.setVisible(bool(text))
        self.title_button.setText("收起译文" if text else "译标题")

    def show_selection_translation(self, text):
        """Keep the result near the selection, even in a very long story."""
        self.reader_message("")
        self.selection_toolbar.dismiss()
        menu = QMenu(self)
        action = QWidgetAction(menu)
        result = QTextBrowser(menu)
        result.setObjectName("inlineTranslation")
        result.setPlainText(text)
        result.setFixedWidth(min(395, self.scroll.viewport().width() - 20))
        result.document().setTextWidth(result.width() - 18)
        result.setFixedHeight(min(220, max(60, ceil(result.document().size().height()) + 16)))
        action.setDefaultWidget(result)
        menu.addAction(action)
        menu.addAction("复制译文", lambda: QApplication.clipboard().setText(text))
        menu.aboutToHide.connect(menu.deleteLater)
        apply_theme_tree(menu, self.property("readingTheme"))
        menu.popup(self.browser.viewport().mapToGlobal(self.browser.cursorRect().bottomLeft()))

    def reveal_translation(self):
        cursor = self.browser.document().find("原文翻译")
        if not cursor.isNull():
            cursor.movePosition(QTextCursor.MoveOperation.StartOfBlock)
            point = self.browser.viewport().mapTo(self.scroll.widget(), self.browser.cursorRect(cursor).topLeft())
            QTimer.singleShot(0, self, lambda: self.scroll.verticalScrollBar().setValue(point.y() - 24))
