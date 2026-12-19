"""One context menu for the app's own pages; native text editing stays intact."""
from PySide6.QtCore import QObject, QEvent
from PySide6.QtGui import QCursor
from PySide6.QtWidgets import (QApplication, QWidget, QMenu, QLineEdit, QTextEdit,
                               QPlainTextEdit, QLabel, QMessageBox, QFileDialog, QDialog)

from .reading_theme import THEME_LABELS
from .reader_view import ArticleReaderDialog
from .inline_reading import ExpandedBriefCard
from .reader_speech import selected_text


class AppContextMenuFilter(QObject):
    def __init__(self, owner):
        super().__init__(owner)
        self.owner = owner

    def eventFilter(self, target, event):
        if event.type() != QEvent.Type.ContextMenu or not owns_surface(self.owner, target):
            return False
        menu = self.owner.build_context_menu(target, event.globalPos())
        point = event.globalPos()
        if point.x() < 0 or point.y() < 0:
            point = target.mapToGlobal(target.rect().center())
        menu.popup(point)
        event.accept()
        return True


def ancestors(widget):
    while isinstance(widget, QWidget):
        yield widget
        widget = widget.parentWidget()


def owns_surface(owner, target):
    if not isinstance(target, QWidget):
        return False
    chain = list(ancestors(target))
    if any(isinstance(widget, (QMenu, QMessageBox, QFileDialog)) for widget in chain):
        return False
    return owner in chain


def _standard_menu(target, global_pos):
    for widget in ancestors(target):
        if isinstance(widget, QLineEdit):
            return widget.createStandardContextMenu()
        if isinstance(widget, (QTextEdit, QPlainTextEdit)):
            point = widget.viewport().mapFromGlobal(global_pos)
            return widget.createStandardContextMenu(point)
        if isinstance(widget, QLabel) and widget.hasSelectedText():
            menu = QMenu(widget)
            selected = widget.selectedText()
            menu.addAction("复制选中文字", lambda: QApplication.clipboard().setText(selected))
            return menu
    return None


def build_context_menu(owner, target=None, global_pos=None, native_menu=None):
    target = target if isinstance(target, QWidget) else owner.stack.currentWidget()
    global_pos = global_pos if global_pos is not None else QCursor.pos()
    chain = list(ancestors(target))
    reader = next((widget for widget in chain if isinstance(widget, ArticleReaderDialog)), None)
    inline = next((widget for widget in chain if isinstance(widget, ExpandedBriefCard)), None)
    article_id = next((str(widget.property("articleId")) for widget in chain if widget.property("articleId")), "")
    if not article_id:
        article_id = next((str(widget.item_id) for widget in chain if getattr(widget, "item_id", None)), "")
    if not article_id and target.window() is owner and owner._reader_dialog is not None:
        # An explicitly open reader may also be operated from its adjacent AI
        # panel. Do not use the secretary's old selected_article on other pages.
        article_id = owner._reader_dialog.item_id
        reader = owner._reader_dialog
    menu = native_menu or _standard_menu(target, global_pos) or QMenu(owner)
    native_actions = list(menu.actions())
    menu.setObjectName("readerContextMenu" if reader is not None else "globalContextMenu")
    menu.setProperty("articleId", article_id)
    actions = {}

    def add(parent, text, name, callback, *, checkable=False):
        action = parent.addAction(text)
        action.setObjectName(name)
        action.setCheckable(checkable)
        action.triggered.connect(lambda checked=False: callback())
        actions[name] = action
        return action

    def submenu(parent, text, name):
        child = parent.addMenu(text)
        child.setObjectName(name)
        child.menuAction().setObjectName(name)
        return child

    refresh = add(menu, "刷新排序", "contextRefresh", owner.shuffle_feed_order)
    fetch = add(menu, "获取 10 条简报", "contextFetch", owner.fetch_briefs)
    if native_actions:
        menu.insertAction(native_actions[0], refresh)
        menu.insertAction(native_actions[0], fetch)
        menu.insertSeparator(native_actions[0])
    before = native_actions[0] if native_actions else None
    if reader is not None and reader.title_label in chain:
        reader.add_title_translation_action(menu, before)
    elif reader is not None and reader in chain and (reader.browser in chain or not native_actions):
        reader.add_reading_actions(menu, native_actions[0] if native_actions else None)
    elif article_id and owner.stack.currentIndex() in (0, 1):
        def reading_action(text, name, callback):
            action = add(menu, text, name, callback)
            if before:
                menu.insertAction(before, action)
        if inline and inline.browser in chain:
            toolbar = inline.selection_toolbar
            value = selected_text(inline.browser).strip()
            if value:
                reading_action("翻译选中文字", "readerTranslateSelection", lambda: inline.translation_requested.emit(value))
            playing = toolbar.speech.is_speaking()
            if value or playing:
                reading_action("停止朗读" if playing else "朗读选中文字", "readerSpeakSelection", toolbar.speak_or_stop)
        translating = inline is not None and not inline.title_translation.isHidden()
        reading_action("收起标题译文" if translating else "翻译标题", "readerTranslateTitle",
                       lambda: owner.translate_title(article_id))
    menu.addSeparator()
    if reader is not None:
        add(menu, "返回列表", "readerContextBack", reader.back_button.click)
        add(menu, "上一篇", "readerContextPrevious", reader.previous_button.click)
        add(menu, "下一篇", "readerContextNext", reader.next_button.click)
        menu.addSeparator()

    if article_id and owner.store.get_item(article_id):
        article = submenu(menu, "这篇简报", "contextArticleMenu")
        if reader is None and owner.stack.currentIndex() in (0, 1):
            add(article, "收起正文" if inline else "展开阅读", "contextReadInline",
                lambda: owner.toggle_inline_reading(article_id))
        add(article, "独立阅读", "contextRead", lambda: owner.open_article(article_id))
        add(article, "收藏这篇", "contextSave", lambda: owner.context_toggle_saved(article_id), checkable=True)
        add(article, "打开原文", "contextOriginal", lambda: owner.open_original(owner.store.get_item(article_id) or {}))
        add(article, "复制原文链接", "contextCopyLink", lambda: owner.copy_article_link(article_id))
        article.addSeparator()
        add(article, "各界评论", "contextCommentary", lambda: owner.open_commentary(article_id))
        add(article, "与 AI 聊聊", "contextDiscuss", lambda: owner.open_discussion(article_id))
        add(article, "AI 重新整理", "contextRegenerate", lambda: owner.context_regenerate(article_id))
        article.addSeparator()
        add(article, "删除这篇", "contextDelete", lambda: owner.delete_article(article_id))

    pages = submenu(menu, "转到页面", "contextPagesMenu")
    for index, title in enumerate(("我的简报", "我的收藏", "信息来源", "偏好与推送")):
        add(pages, title, f"contextPage{index}", lambda index=index: owner.navigate(index), checkable=True)
    add(pages, "AI 设置", "contextAiSettings", owner.show_ai_settings)

    reading = submenu(menu, "阅读设置", "contextReadingMenu")
    themes = submenu(reading, "阅读风格", "contextThemeMenu")
    for theme_id, title in THEME_LABELS.items():
        add(themes, title, "contextTheme_" + theme_id, lambda theme_id=theme_id: owner.set_reading_theme(theme_id), checkable=True)
    zoom = submenu(reading, "列表缩放", "contextZoomMenu")
    for percent in range(70, 131, 10):
        add(zoom, str(percent) + "%", "contextZoom" + str(percent), lambda percent=percent: owner.set_reading_zoom(percent), checkable=True)
    add(reading, "筛选、历史与阅读设置", "contextFeedTools", lambda: owner.set_feed_tools_visible(owner.feed_tools.isHidden()), checkable=True)
    add(menu, "阅读秘书", "contextAssistant", lambda: owner.set_assistant_visible(not owner.assistant_panel.isVisible()), checkable=True)
    menu.addSeparator()
    add(menu, "撤销删除", "contextUndoDelete", owner.undo_last_delete)

    def sync():
        fetch.setEnabled(not owner.busy and not owner.pending_quit)
        if reader is not None:
            for suffix, control in (("Back", reader.back_button), ("Previous", reader.previous_button), ("Next", reader.next_button)):
                actions["readerContext" + suffix].setEnabled(control.isEnabled())
                actions["readerContext" + suffix].setToolTip(control.toolTip())
        item = owner.store.get_item(article_id) if article_id else None
        if "contextSave" in actions:
            for name in ("contextRead", "contextSave", "contextOriginal", "contextCopyLink", "contextCommentary", "contextDiscuss", "contextRegenerate", "contextDelete"):
                actions[name].setEnabled(bool(item))
            if item:
                saved = bool(item.get("saved"))
                actions["contextSave"].setChecked(saved)
                actions["contextSave"].setText("取消收藏" if saved else "收藏这篇")
                from .reader_view import _safe_url
                for name in ("contextOriginal", "contextCopyLink"):
                    actions[name].setEnabled(bool(_safe_url(item.get("url"))))
                from .reading_policy import direct_source_text
                actions["contextRegenerate"].setText("更新正文" if direct_source_text(item) else "AI 重新整理")
                actions["contextRegenerate"].setEnabled(not owner.busy)
                actions["contextCommentary"].setEnabled(not owner.busy)
                actions["contextDelete"].setEnabled(not item.get("dismissed"))
        active_dialog = target.window()
        modal = isinstance(active_dialog, QDialog) and active_dialog is not reader and active_dialog.isModal()
        # Preserve a modal editor's unsaved draft and lifetime. Global refresh,
        # style and native editing still work without closing that editor.
        pages.setEnabled(not modal)
        if modal:
            pages.menuAction().setToolTip("完成或关闭当前窗口后可切换页面")
        actions["contextFeedTools"].setEnabled(not modal)
        if modal:
            for name in ("contextRead", "contextDiscuss", "contextRegenerate"):
                if name in actions:
                    actions[name].setEnabled(False)
        for index in range(4):
            actions[f"contextPage{index}"].setChecked(owner.stack.currentIndex() == index)
        for theme_id in THEME_LABELS:
            actions["contextTheme_" + theme_id].setChecked(owner.reading_theme_id == theme_id)
        for percent in range(70, 131, 10):
            actions["contextZoom" + str(percent)].setChecked(owner._feed_zoom == percent)
        actions["contextAssistant"].setChecked(owner.assistant_panel.isVisible())
        actions["contextFeedTools"].setChecked(not owner.feed_tools.isHidden())
        actions["contextUndoDelete"].setEnabled(bool(owner._last_deleted))
        refresh.setEnabled(not modal and owner.focus_refresh_button.isEnabled())
    sync()
    menu.aboutToShow.connect(sync)
    menu.aboutToHide.connect(menu.deleteLater)
    return menu
