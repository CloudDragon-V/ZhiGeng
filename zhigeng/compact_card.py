"""Compact white feed rows with genuine local actions and an inline reader link."""
from __future__ import annotations

import math
from functools import lru_cache

from PySide6.QtCore import QPointF, QRect, QSize, Qt
from PySide6.QtGui import QColor, QFontMetrics, QIcon, QPainter, QPainterPath, QPixmap, QPolygonF
from PySide6.QtWidgets import QPushButton, QSizePolicy

from .card_interaction import ClickableBriefFrame
from .brief_presentation import display_summary
from .content_quality import content_issue
from .comment_count import comment_count
from .impact import impact_label, valid_impact
from .paper_theme import book_font, READING_FAMILY
from .reading_theme import palette, feedback_style


def _font(size, bold=False, sans=False):
    return book_font(size, bold=bold if sans else False, serif=not sans)


@lru_cache(maxsize=32)
def _icon(kind, color):
    """Small native vector shapes, without network assets or emoji fonts."""
    pixmap = QPixmap(32, 32)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.scale(2, 2)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(color))
    if kind == "comment":
        painter.drawEllipse(1, 1, 13, 11)
        painter.drawPolygon(QPolygonF([QPointF(9, 10), QPointF(14, 14), QPointF(13, 8)]))
    elif kind == "star":
        points = [QPointF(8 + (7 if i % 2 == 0 else 3.25) * math.sin(i * math.pi / 5),
                         8 - (7 if i % 2 == 0 else 3.25) * math.cos(i * math.pi / 5)) for i in range(10)]
        painter.drawPolygon(QPolygonF(points))
    elif kind == "share":
        path = QPainterPath(QPointF(1, 13))
        path.cubicTo(1, 7, 4, 5, 9, 5)
        path.lineTo(9, 1)
        path.lineTo(15, 7)
        path.lineTo(9, 12)
        path.lineTo(9, 8)
        path.cubicTo(5, 8, 3, 9, 1, 13)
        painter.drawPath(path)
    painter.end()
    return QIcon(pixmap)


@lru_cache(maxsize=128)
def _card_style(theme, summary_size, action_size):
    p = palette(theme)
    return f"""
        QFrame#card {{ background: transparent; border: 0; }}
        QPushButton {{ padding: 0; border: 0; border-radius: 3px; background: transparent; color: {p["muted"]};
            font-size: {action_size}px; font-family: 'Microsoft YaHei UI', 'Arial'; }}
        QPushButton#readArticle {{ font-size: {summary_size}px; font-family: '{READING_FAMILY}'; color: {p["accent"]}; }}
        QPushButton[saved="true"] {{ color: {p["accent"]}; }}
        QPushButton[vote="true"] {{ background: {p["panel"]}; color: {p["accent"]}; }}
        QPushButton:hover {{ background: {p["hover"]}; color: {p["accent"]}; }}
        QPushButton[selected="true"] {{ background: {p["select"]}; color: {p["accent"]}; }}
        QPushButton:focus {{ border: 1px solid {p["accent"]}; }}
        QPushButton::menu-indicator {{ image: none; width: 0; }}
    """ + feedback_style(theme)


class CompactBriefCard(ClickableBriefFrame):
    def __init__(self, item, open_reader, pretty_time, callbacks=None, *, theme="desk", height=144, zoom=100):
        super().__init__(open_reader)
        self.item = item
        self.comment_count = comment_count(item)
        self._comments_expanded = False
        self._keyboard_focus = False
        self.callbacks = callbacks or {}
        self.setObjectName("card")
        self.setProperty("articleId", item.get("id", ""))
        self.setProperty("briefCompact", True)
        self.title = str(item.get("title") or "未命名文章")
        self.source = str(item.get("source_name") or "手动保存")
        author = item.get("author_name") or item.get("author") or self.source
        if isinstance(author, dict):
            author = author.get("name") or author.get("display_name") or self.source
        self.author = " ".join(str(author).split())[:100]
        self.summary = " ".join((display_summary(item) or content_issue(item) or "正文摘要待补全").split())
        self.meta = " · ".join(str(value) for value in [self.source, pretty_time(item.get("published_at")), "已收藏" if item.get("saved") else "已读" if item.get("read") else "未读"])
        self.setToolTip(self.title)
        self.setAccessibleName(self.title)
        self.setAccessibleDescription(self.meta + "。" + self.summary[:300])
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.read_button = self._button("阅读全文 ˅", "readArticle", self.callbacks.get("expand", open_reader))
        self.read_button.setAccessibleName("阅读全文：" + self.title)
        self.like_button = self._button("▲ 赞同", "agreeArticle", self.callbacks.get("like"), vote=True)
        self.like_button.setToolTip("赞同：用于调整本地阅读偏好")
        self.dislike_button = self._button("▼", "disagreeArticle", self.callbacks.get("dislike"), vote=True)
        self.dislike_button.setAccessibleName("减少类似内容")
        self.dislike_button.setToolTip("减少类似内容")
        self.comment_button = self._button(f"评论 {self.comment_count}", "commentArticle", self.callbacks.get("comments"), icon="comment")
        self.save_button = self._button("已收藏" if item.get("saved") else "收藏", "saveArticle", self.callbacks.get("save"), icon="star")
        self.save_button.setProperty("saved", bool(item.get("saved")))
        self.share_button = self._button("分享", "shareArticle", self.callbacks.get("share"), icon="share")
        self.share_button.setToolTip("复制原文链接")
        self.more_button = self._button("⋯", "briefMore", lambda: None)
        self.impact_button = None
        impact = valid_impact(item.get("ai_impact"))
        if impact:
            self.impact_button = self._button(impact_label(impact), "briefImpact",
                                               self.callbacks.get("impact", self.callbacks.get("expand", open_reader)))
            self.impact_button.setToolTip("展开影响说明")
        self.more_button.setAccessibleName("简报更多操作")
        self.more_button.setToolTip("AI 对话、已读、删除与更多操作")
        self.like_button.setProperty("selected", item.get("feedback") in ("useful", "like"))
        self.dislike_button.setProperty("selected", item.get("feedback") in ("less", "dislike"))
        self.set_reading_theme(theme)
        self.configure(height, zoom)
        self.enable_card_clicks()

    def _button(self, text, name, callback, *, icon=None, vote=False):
        control = QPushButton(text, self)
        control.setObjectName(name)
        control.setCursor(Qt.CursorShape.PointingHandCursor)
        if vote:
            control.setProperty("vote", True)
        control._theme_icon = icon
        if icon:
            control.setIconSize(QSize(16, 16))
        if callback is not None:
            control.clicked.connect(lambda checked=False: callback())
        else:
            control.setEnabled(False)
        return control

    def set_reading_theme(self, theme):
        self.reading_theme_id = theme
        self.colors = palette(theme)
        self.setProperty("readingTheme", theme)
        for control in self.findChildren(QPushButton):
            control.setProperty("readingTheme", theme)
            if control._theme_icon:
                color = self.colors["accent" if control is self.save_button and self.item.get("saved") else "muted"]
                icon = _icon(control._theme_icon, color)
                if hasattr(control, "_feedback_original_icon"):
                    control._feedback_original_icon = icon
                if not control.property("feedbackState"):
                    control.setIcon(icon)
        if hasattr(self, "_configured"):
            self._apply_style()
            self.update()

    def _apply_style(self):
        style = _card_style(self.reading_theme_id, self.summary_size, self.action_font_size)
        if self.styleSheet() != style:
            self.setStyleSheet(style)

    def configure(self, height, zoom):
        if getattr(self, "_configured", None) == (height, zoom, self.title, self.summary):
            return
        self._configured = height, zoom, self.title, self.summary
        self.row_height = max(1, int(height))
        self.setFixedHeight(self.row_height)
        scale = max(70, min(130, int(zoom))) / 100
        self.pad = 13 if height >= 150 else 10 if height >= 130 else 8 if height >= 105 else 4 if height >= 75 else 2
        self.gap = 6 if height >= 150 else 4 if height >= 105 else 2
        self.action_height = 30 if height >= 115 else 24 if height >= 80 else 18
        self.action_font_size = 14 if height >= 105 else 12 if height >= 80 else 10
        self.base_summary_lines = 2 if height >= 130 else 1
        self.summary_lines = self.base_summary_lines
        max_summary = 18 if height >= 150 else 16 if height >= 125 else 14 if height >= 100 else 12
        self.summary_size = min(max_summary, max(10, round(14 * scale)))
        self.summary_font = _font(self.summary_size)
        self.summary_line_height = max(QFontMetrics(self.summary_font).height(), round(self.summary_size * 1.65))
        reserve_summary = max(QFontMetrics(_font(max_summary)).height(), round(max_summary * 1.65)) * self.summary_lines
        budget = height - self.pad * 2 - self.gap * 2 - self.action_height - 1 - reserve_summary
        cap = 22
        while cap > 9 and QFontMetrics(_font(cap, bold=True)).height() > budget:
            cap -= 1
        self.title_size = min(cap, max(10, round(18 * scale)))
        self.title_font = _font(self.title_size, bold=True)
        self._apply_style()
        self._layout_content()
        self.update()

    def sizeHint(self):
        return QSize(622, self.row_height)

    def activate_at(self, point):
        if point.y() >= self.excerpt_y and "expand" in self.callbacks:
            self.callbacks["expand"]()
        else:
            self.open_reader()

    def minimumSizeHint(self):
        return QSize(100, self.row_height)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._layout_content()

    def update_comment_count(self, item, expanded=False):
        count = comment_count(item)
        if count == self.comment_count and bool(expanded) == self._comments_expanded:
            return
        self.comment_count = count
        self._comments_expanded = bool(expanded)
        self._layout_content()

    @staticmethod
    def _fit_prefix(text, metrics, width):
        lo, hi = 0, len(text)
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if metrics.horizontalAdvance(text[:mid]) <= width:
                lo = mid
            else:
                hi = mid - 1
        return lo

    def _layout_content(self):
        if not hasattr(self, "summary_font"):
            return
        self.left = 13 if self.width() >= 300 else 8
        width = max(1, self.width() - self.left * 2)
        metrics = QFontMetrics(self.summary_font)
        read_width = min(width, metrics.horizontalAdvance(self.read_button.text()) + 5)
        title_metrics = QFontMetrics(self.title_font)
        title_line_height = title_metrics.height()
        self.title_lines = 1
        self.summary_lines = self.base_summary_lines
        if title_metrics.horizontalAdvance(self.title) > width and self.height() >= 105:
            budget = self.height() - self.pad * 2 - self.action_height - self.gap * 2 - 1
            summary_lines = self.summary_lines
            if title_line_height * 2 + self.summary_line_height * summary_lines > budget:
                summary_lines = 1
            if title_line_height * 2 + self.summary_line_height * summary_lines <= budget:
                self.title_lines = 2
                self.summary_lines = summary_lines
        self.title_height = title_line_height * self.title_lines
        self.summary_height = self.summary_line_height * self.summary_lines
        self.content_height = self.pad * 2 + self.title_height + self.summary_height + self.action_height + self.gap * 2 + 1
        self.title_display_lines = []
        rest = self.title
        for index in range(self.title_lines):
            if index == self.title_lines - 1:
                self.title_display_lines.append(title_metrics.elidedText(rest, Qt.TextElideMode.ElideRight, width))
            else:
                count = self._fit_prefix(rest, title_metrics, width)
                self.title_display_lines.append(rest[:count])
                rest = rest[count:]
        self.excerpt_y = self.pad + self.title_height + self.gap
        text = self.author + "：" + self.summary
        # Shape only enough text for the visible lines, even for long AI articles.
        end = 128
        while end < len(text) and metrics.horizontalAdvance(text[:end]) <= width * self.summary_lines:
            end *= 2
        text = text[:end]
        self.excerpt_lines = []
        if self.summary_lines > 1 and metrics.horizontalAdvance(text) > width:
            count = self._fit_prefix(text, metrics, width)
            self.excerpt_lines.append(text[:count])
            text = text[count:]
        self.excerpt_lines.append(metrics.elidedText(text, Qt.TextElideMode.ElideRight, max(1, width - read_width - 4)))
        link_line = len(self.excerpt_lines) - 1
        # A short excerpt can finish before the last reserved line.
        link_x = self.left + metrics.horizontalAdvance(self.excerpt_lines[-1]) + 3
        if link_x + read_width > self.width() - self.left:
            link_x = self.width() - self.left - read_width
        link_y = self.excerpt_y + link_line * self.summary_line_height
        self.read_button.setGeometry(link_x, link_y, read_width, self.summary_line_height)
        self.actions_y = self.height() - self.pad - self.action_height - 1
        font_size = self.action_font_size
        compact = width < 390
        comment_label = ("收起评论" if self._comments_expanded else "评论") + f" {self.comment_count}"
        self.comment_button.setText(str(self.comment_count) if width < 390 else comment_label)
        self.comment_button.setToolTip(comment_label)
        self.comment_button.setAccessibleName(comment_label)
        self.save_button.setText("" if width < 305 else "已收藏" if self.item.get("saved") else "收藏")
        self.share_button.setText("" if compact else "分享")
        x = self.left
        rows = [(self.like_button, 76 if font_size == 14 else 65), (self.dislike_button, 32 if font_size == 14 else 27)]
        comment_width = QFontMetrics(self.comment_button.font()).horizontalAdvance(self.comment_button.text()) + 30
        rows += [(self.comment_button, max(34, comment_width)),
                 (self.save_button, 74 if self.save_button.text() == "已收藏" else 63 if self.save_button.text() else 26),
                 (self.share_button, 64 if self.share_button.text() else 26), (self.more_button, 25)]
        for index, (control, control_width) in enumerate(rows):
            gap = 4 if index == 1 else 16 if index == 2 and not compact else 8 if index > 1 else 0
            x += gap
            control.setGeometry(x, self.actions_y, max(1, min(control_width, self.width() - self.left - x)), self.action_height)
            control.setVisible(x < self.width() - self.left)
            x += control_width
        if self.impact_button is not None:
            score_width = self.impact_button.fontMetrics().horizontalAdvance(self.impact_button.text()) + 10
            left = self.width() - self.left - score_width
            self.impact_button.setVisible(left >= x + 8)
            self.impact_button.setGeometry(left, self.actions_y, score_width, self.action_height)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        painter.fillRect(self.rect(), QColor(self.colors["paper"]))
        painter.setPen(QColor(self.colors["line"]))
        painter.drawLine(0, self.height() - 1, self.width(), self.height() - 1)
        width = max(1, self.width() - self.left * 2)
        painter.setFont(self.title_font)
        painter.setPen(QColor(self.colors["ink"]))
        title_line_height = QFontMetrics(self.title_font).height()
        for index, title in enumerate(self.title_display_lines):
            painter.drawText(QRect(self.left, self.pad + index * title_line_height, width, title_line_height), Qt.AlignmentFlag.AlignVCenter, title)
        painter.setFont(self.summary_font)
        painter.setPen(QColor(self.colors["ink"]))
        for index, text in enumerate(self.excerpt_lines):
            painter.drawText(QRect(self.left, self.excerpt_y + index * self.summary_line_height, width, self.summary_line_height), Qt.AlignmentFlag.AlignVCenter, text)
        if self.hasFocus() and self._keyboard_focus:
            painter.setPen(QColor(self.colors["accent"]))
            painter.drawRect(self.rect().adjusted(0, 0, -1, -1))

    def focusInEvent(self, event):
        self._keyboard_focus = event.reason() in (Qt.FocusReason.TabFocusReason, Qt.FocusReason.BacktabFocusReason, Qt.FocusReason.ShortcutFocusReason)
        super().focusInEvent(event)
        self.update()

    def focusOutEvent(self, event):
        self._keyboard_focus = False
        super().focusOutEvent(event)
        self.update()

    def keyPressEvent(self, event):
        self._keyboard_focus = True
        self.update()
        super().keyPressEvent(event)
