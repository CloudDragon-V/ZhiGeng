"""Cached editorial observations and attributed public responses, shown in place."""
import html
import math
from PySide6.QtCore import Qt, Signal, QSize, QPointF
from PySide6.QtGui import QTextDocument, QWheelEvent
from PySide6.QtWidgets import QApplication, QScrollArea, QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QTextBrowser, QSizePolicy
from .paper_theme import book_font, READING_FAMILY
from .comment_count import visible_comments
from .reading_theme import palette
from datetime import datetime
from PySide6.QtGui import QShortcut, QKeySequence

def _label(text, name="muted"):
    widget = QLabel(str(text))
    widget.setTextFormat(Qt.TextFormat.PlainText)
    widget.setWordWrap(True)
    widget.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    widget.setObjectName(name)
    return widget


def comment_rows(item):
    rows = []
    opinions, entries = visible_comments(item)
    for opinion in opinions:
        rows.append((opinion["title"] + " · AI", opinion["text"], ""))
    for entry in entries:
        identity = " · ".join(dict.fromkeys(str(entry.get(k) or "").strip() for k in ("kind", "source", "author") if entry.get(k)))
        rows.append((identity or "公开评论", "\n".join(str(entry.get(k) or "") for k in ("title", "summary") if entry.get(k)), entry.get("url", "")))
    return rows


class CommentBody(QTextBrowser):
    """One selectable document that grows with its parent feed, without inner scrolling."""
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("inlineCommentBody")
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setOpenLinks(False)
        self.document().setDefaultFont(book_font(16))
        self.document().setDocumentMargin(0)
        self._measure_html = ""
        self._height_cache = {}
        policy = QSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        policy.setHeightForWidth(True)
        self.setSizePolicy(policy)
        self.setStyleSheet("QTextBrowser { background: transparent; border: none; }")

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, width):
        width = max(1, width - 2)
        if width not in self._height_cache:
            # Never resize the displayed document during parent layout probes.
            document = QTextDocument()
            document.setDefaultFont(book_font(16))
            document.setDocumentMargin(0)
            document.setHtml(self._measure_html)
            document.setTextWidth(width)
            self._height_cache[width] = math.ceil(document.size().height()) + 12
        return self._height_cache[width]

    def setHtml(self, text):
        self._measure_html = text
        self._height_cache.clear()
        super().setHtml(text)

    def sizeHint(self):
        return QSize(400, self.heightForWidth(max(1, self.width())))

    def minimumSizeHint(self):
        return QSize(0, 0)

    def wheelEvent(self, event):
        parent = self.parentWidget()
        while parent is not None:
            if isinstance(parent, QScrollArea):
                viewport = parent.viewport()
                forwarded = QWheelEvent(QPointF(viewport.mapFromGlobal(event.globalPosition().toPoint())),
                                        event.globalPosition(), event.pixelDelta(), event.angleDelta(),
                                        event.buttons(), event.modifiers(), event.phase(), event.inverted())
                QApplication.sendEvent(viewport, forwarded)
                event.accept()
                return
            parent = parent.parentWidget()
        event.ignore()


class InlineCommentsPanel(QFrame):
    collapse_requested = Signal()
    refresh_requested = Signal()
    public_requested = Signal()

    def __init__(self, item, open_link, parent=None):
        super().__init__(parent)
        self.item_id = item["id"]
        self.setObjectName("inlineComments")
        self.setProperty("inlineCommentsFor", self.item_id)
        self._open_link = open_link
        self._rows = None
        box = QVBoxLayout(self)
        box.setContentsMargins(18, 12, 18, 18)
        box.setSpacing(12)
        top = QHBoxLayout()
        top.addWidget(_label("评论", "opinionHeading"))
        top.addStretch()
        self.refresh_button = QPushButton("↻", self)
        self.refresh_button.setObjectName("refreshInlineComments")
        self.refresh_button.setToolTip("重新生成 AI 评议")
        self.refresh_button.clicked.connect(self.refresh_requested.emit)
        top.addWidget(self.refresh_button)
        self.public_button = QPushButton("各界评论", self)
        self.public_button.clicked.connect(self.public_requested.emit)
        top.addWidget(self.public_button)
        close = QPushButton("收起 ∧", self)
        close.clicked.connect(self.collapse_requested.emit)
        top.addWidget(close)
        box.addLayout(top)
        self.status = _label("")
        self.status.setObjectName("inlineCommentsStatus")
        self.status.hide()
        box.addWidget(self.status)
        self.browser = CommentBody(self)
        self.browser.anchorClicked.connect(lambda url: self._open_link(url.toString()))
        box.addWidget(self.browser)
        self.show_item(item)

    def show_item(self, item):
        rows = comment_rows(item)
        if rows == self._rows:
            return
        self._rows = rows
        sections = []
        for title, text, url in rows:
            sections.append('<p style="margin-top:16px; margin-bottom:8px; font-size:16px; font-weight:400">' + html.escape(title) + '</p>')
            sections.append('<p style="margin-top:0; margin-bottom:16px; font-size:16px; line-height:160%">' + html.escape(text).replace('\n', '<br>') + '</p>')
            if url.startswith(('https://', 'http://')):
                sections.append('<p><a href="' + html.escape(url, quote=True) + '">查看来源 ↗</a></p>')
        self.browser.setHtml(f'<div style="font-family:\'{READING_FAMILY}\'">' + (''.join(sections) or '<p>暂无已保存评论。</p>') + '</div>')
        self.browser.updateGeometry()
        self.updateGeometry()

    def set_state(self, message="", *, ai_busy=False, public_busy=False):
        self.status.setText(message)
        self.status.setVisible(bool(message))
        self.refresh_button.setEnabled(not ai_busy)
        self.refresh_button.setText("◌" if ai_busy else "↻")
        self.public_button.setEnabled(not public_busy)
        self.public_button.setProperty("feedbackState", "busy" if public_busy else "")


def comment_records(item):
    """Structured display data without invented names, dates or social counts."""
    opinions, entries = visible_comments(item)
    records = [dict(title=row['title'], text=row['text'], author='', source='AI',
                    date=item.get('ai_appraisal_at') or '', url='', kind='ai') for row in opinions]
    for entry in entries:
        title = entry.get('title') or ''
        body = entry.get('summary') or title
        if entry.get('kind') != 'B站评论' and title and title not in (entry.get('author'), entry.get('source'), body):
            body = title + '\n' + body
        records.append(dict(title=entry.get('author') or entry.get('source') or entry.get('kind') or '公开评论',
                            text=body,
                            author=entry.get('author') or '', source=entry.get('source') or entry.get('kind') or '',
                            date=entry.get('published_at') or '', url=entry.get('url') or '', kind=entry.get('kind') or 'public'))
    return records


class CommentsScrollBrowser(QTextBrowser):
    def wheelEvent(self, event):
        super().wheelEvent(event)
        # Edges are terminal within the comment sheet, never article navigation.
        event.accept()

    def scroll_event(self, event):
        self.wheelEvent(event)


class ReaderCommentsOverlay(QFrame):
    closed = Signal()
    refresh_requested = Signal()
    public_requested = Signal()

    def __init__(self, item, open_link, parent):
        super().__init__(parent)
        self.item_id = item['id']
        self.setObjectName('readerCommentsOverlay')
        self.theme_id = str(parent.property('readingTheme') or 'desk')
        self._item = dict(item)
        self._render_key = None
        self.sort_mode = 'default'
        self.sheet = QFrame(self)
        self.sheet.setObjectName('readerCommentSheet')
        box = QVBoxLayout(self.sheet)
        box.setContentsMargins(16, 12, 16, 12)
        box.setSpacing(9)
        header = QHBoxLayout()
        self.count_label = QLabel()
        self.count_label.setObjectName('readerCommentCount')
        header.addWidget(self.count_label)
        header.addStretch()
        self.sort_buttons = {}
        for mode, text in (('default', '默认'), ('latest', '最新')):
            button = QPushButton(text)
            button.setCheckable(True)
            button.setChecked(mode == self.sort_mode)
            button.clicked.connect(lambda checked=False, mode=mode: self.set_sort(mode))
            header.addWidget(button)
            self.sort_buttons[mode] = button
        self.close_button = QPushButton('×')
        self.close_button.setAccessibleName('关闭评论')
        self.close_button.setToolTip('关闭评论（Esc）')
        self.close_button.setFixedWidth(30)
        self.close_button.clicked.connect(self.closed.emit)
        header.addWidget(self.close_button)
        box.addLayout(header)
        self.browser = CommentsScrollBrowser(self.sheet)
        self.browser.setObjectName('readerCommentsBody')
        self.browser.setOpenLinks(False)
        self.browser.setFrameShape(QFrame.Shape.NoFrame)
        self.browser.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.browser.document().setDocumentMargin(0)
        self.browser.document().setDefaultFont(book_font(15))
        self.browser.anchorClicked.connect(lambda url: open_link(url.toString()))
        box.addWidget(self.browser, 1)
        self.status = QLabel('')
        self.status.setWordWrap(True)
        self.status.hide()
        box.addWidget(self.status)
        footer = QHBoxLayout()
        footer.addStretch()
        self.refresh_button = QPushButton('↻ 更新观点')
        self.refresh_button.setToolTip('主动重新生成 AI 评议')
        self.refresh_button.clicked.connect(self.refresh_requested.emit)
        footer.addWidget(self.refresh_button)
        self.public_button = QPushButton('↻ 公开评论')
        self.public_button.setToolTip('主动更新公开评论')
        self.public_button.clicked.connect(self.public_requested.emit)
        footer.addWidget(self.public_button)
        box.addLayout(footer)
        self.escape = QShortcut(QKeySequence('Escape'), self)
        self.escape.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        self.escape.activated.connect(self.closed.emit)
        self.set_reading_theme(self.theme_id)
        self.reposition()

    def reposition(self):
        self.setGeometry(self.parentWidget().rect())
        width = max(220, min(650, self.width()-40))
        height = max(220, min(820, self.height()-36))
        self.sheet.setGeometry((self.width()-width)//2, (self.height()-height)//2, width, height)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        width = max(220, min(650, self.width()-40))
        height = max(220, min(820, self.height()-36))
        self.sheet.setGeometry((self.width()-width)//2, (self.height()-height)//2, width, height)

    def mousePressEvent(self, event):
        if not self.sheet.geometry().contains(event.position().toPoint()):
            self.closed.emit()
        event.accept()

    def wheelEvent(self, event):
        self.browser.scroll_event(event)

    def set_sort(self, mode):
        if mode not in self.sort_buttons:
            return
        self.sort_mode = mode
        for key, button in self.sort_buttons.items():
            button.setChecked(key == mode)
        self.show_item(self._item)
        self.browser.verticalScrollBar().setValue(0)

    def set_reading_theme(self, theme):
        self.theme_id = theme
        colors = palette(theme)
        self.setStyleSheet(f"""
            QFrame#readerCommentsOverlay {{ background: rgba(0,0,0,45); }}
            QFrame#readerCommentSheet {{ background: {colors['paper']}; border: 1px solid {colors['line']}; border-radius: 5px; }}
            QLabel#readerCommentCount {{ font-size: 14px; font-weight: 600; color: {colors['ink']}; }}
            QTextBrowser#readerCommentsBody {{ background: {colors['paper']}; border: none; color: {colors['ink']}; font-family: '{READING_FAMILY}'; font-size:15px; }}
            QPushButton {{ border: 0; padding: 5px 9px; color: {colors['muted']}; background: transparent; }}
            QPushButton:checked, QPushButton:hover {{ color: {colors['accent']}; background: {colors['panel']}; }}
            QPushButton:disabled {{ color: {colors['muted']}; }}
            QLabel {{ color: {colors['muted']}; font-size: 12px; }}
        """)
        self._render_key = None
        self.show_item(self._item)

    def show_item(self, item):
        self._item = dict(item)
        rows = comment_records(item)
        self.count_label.setText(f'{len(rows)} 条评论')
        if self.sort_mode == 'latest':
            def timestamp(row):
                try:
                    return datetime.fromisoformat(row['date'].replace('Z','+00:00')).timestamp()
                except (ValueError, TypeError):
                    return float('-inf')
            rows = sorted(rows, key=timestamp, reverse=True)
        self.displayed_records = rows
        key = repr((rows, self.theme_id, self.sort_mode))
        if key == self._render_key:
            return
        self._render_key = key
        colors = palette(self.theme_id)
        chunks = []
        for row in rows:
            icon = '◇' if row['kind']=='ai' else (row['author'] or row['source'] or '议')[:1]
            meta = list(dict.fromkeys(value for value in (row['kind'] if row['kind'] != 'ai' else '', row['source'], row['date'][:16].replace('T',' ')) if value))
            content = html.escape(row['text']).replace('\n','<br>')
            link = (' &nbsp; <a style="color:'+colors['accent']+'" href="'+html.escape(row['url'],quote=True)+'">查看来源 ↗</a>') if row['url'].startswith(('http://','https://')) else ''
            chunks.append(f'<table width="100%" cellspacing="0" cellpadding="0" style="margin-top:10px; margin-bottom:14px"><tr>'
                          f'<td width="30" valign="top"><span style="color:{colors["accent"]}; font-size:18px">{html.escape(icon)}</span></td>'
                          f'<td><p style="margin-top:0; margin-bottom:4px; font-size:16px; font-weight:400; color:{colors["ink"]}">{html.escape(row["title"])}</p>'
                          f'<p style="margin-top:0; margin-bottom:6px; font-size:15px; line-height:145%; color:{colors["ink"]}">{content}</p>'
                          f'<p style="margin-top:0; margin-bottom:12px; font-family:\'Microsoft YaHei UI\'; font-size:12px; color:{colors["muted"]}">{html.escape(" · ".join(meta))}{link}</p></td></tr></table>')
        before = self.browser.verticalScrollBar().value()
        self.browser.setHtml(f'<div style="font-family:\'{READING_FAMILY}\'">' + (''.join(chunks) or f'<p style="color:{colors["muted"]};font-size:15px">暂无已保存评论。</p>') + '</div>')
        self.browser.verticalScrollBar().setValue(before)

    def set_state(self, message='', *, ai_busy=False, public_busy=False):
        self.status.setText(message)
        self.status.setVisible(bool(message))
        self.refresh_button.setEnabled(not ai_busy)
        self.public_button.setEnabled(not public_busy)
        self.refresh_button.setText('◌ 更新观点' if ai_busy else '↻ 更新观点')
        self.public_button.setText('◌ 公开评论' if public_busy else '↻ 公开评论')
