"""Desktop entry point and bounded packaging smoke check."""
import argparse
import ctypes
import hashlib
import json
import logging
import os
from pathlib import Path
import sys
import tempfile


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--background", action="store_true")
    parser.add_argument("--quit", action="store_true", help="Ask the instance using this data directory to exit safely")
    parser.add_argument("--data-dir", type=Path)
    parser.add_argument("--smoke", action="store_true", help="Isolated offline Qt/storage smoke, no startup mutation")
    parser.add_argument("--smoke-output", type=Path)
    parser.add_argument("--offline", action="store_true", help="QA only: stop source auto-fetch")
    args = parser.parse_args()
    if args.offline and not args.data_dir and not args.smoke:
        parser.error("--offline is a QA flag and requires --data-dir")
    if args.smoke or args.offline:
        def block_network(event, args):
            if event in ("socket.getaddrinfo", "socket.connect", "socket.sendto"):
                raise OSError("离线验收已阻止网络访问")
        sys.addaudithook(block_network)

    from zhigeng.platform_support import data_directory, set_autostart
    smoke_temp = tempfile.TemporaryDirectory(prefix="zhigeng-smoke-") if args.smoke and not args.data_dir else None
    data_dir = args.data_dir or (Path(smoke_temp.name) if smoke_temp else data_directory())
    data_dir.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(filename=data_dir / "app.log", level=logging.WARNING, encoding="utf-8", format="%(asctime)s %(levelname)s %(message)s")

    from PySide6.QtCore import QLockFile, QTimer
    from PySide6.QtGui import QIcon
    from PySide6.QtNetwork import QLocalServer
    from zhigeng.desktop_instance import forward_request, serve_requests
    from PySide6.QtWidgets import QApplication, QSystemTrayIcon
    if args.smoke or args.offline:
        # Isolated QA never reads or overwrites the user's provider credentials.
        from zhigeng import credentials
        credentials.PREFIX = "ZhiGeng-QA/" + hashlib.sha256(str(data_dir.resolve()).encode()).hexdigest()[:20] + "/"
    from zhigeng.store import Store
    from zhigeng.engine import Engine
    from zhigeng.ui import MainWindow

    if os.name == "nt":
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("ZhiGeng.Desktop.0.1")
    app = QApplication(sys.argv[:1])
    app.setApplicationName("知更简报")
    from zhigeng import __version__
    app.setApplicationVersion(__version__)
    app.setOrganizationName("ZhiGeng")
    app.setQuitOnLastWindowClosed(False)
    asset_root = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
    if (asset_root / "assets" / "zhigeng.ico").exists():
        app.setWindowIcon(QIcon(str(asset_root / "assets" / "zhigeng.ico")))
    name = "ZhiGeng_" + hashlib.sha256(str(data_dir.resolve()).lower().encode()).hexdigest()[:20]
    lock = QLockFile(str(data_dir / "desktop.lock"))
    lock.setStaleLockTime(0)
    if not lock.tryLock(100):
        return 0 if forward_request(name, args.quit) else 1
    if args.quit:
        lock.unlock()
        logging.shutdown()
        return 0
    QLocalServer.removeServer(name)
    server = QLocalServer()
    if not server.listen(name):
        raise RuntimeError(f"无法建立本地启动连接。{server.errorString()}")
    store = Store(data_dir)
    if args.smoke or args.offline:
        store.save_settings({"schedule_enabled": False, "autostart": False, "ai_enabled": False})
        for source in store.list_sources():
            source["enabled"] = False
            store.upsert_source(source)
    if args.smoke:
        # Only the explicitly requested, isolated smoke mode contains fixture articles.
        from zhigeng.store import now_iso
        with tempfile.TemporaryDirectory() as folder:
            # Zero active feeds simulates total failure without using any network.
            scheduled = Store(Path(folder))
            with scheduled._db() as db:
                db.execute("DELETE FROM sources")
            scheduled.save_settings({"ai_enabled": False})
            slot = "2026-12-18:morning"
            failed = Engine(scheduled).refresh(slot)
            assert failed["status"] == "failed" and slot not in scheduled.completed_slots()
            reopened = Store(Path(folder))
            assert slot in reopened.attempted_slots()
            again = Engine(reopened).refresh(slot)
            assert again["already_attempted"] and again["id"] == failed["id"]
            assert len(reopened.list_digests()) == 1
            assert reopened.acquire_slot("2026-12-18:evening")
            assert not Store(Path(folder)).acquire_slot("2026-12-18:evening")
        from zhigeng.commentary import COMMENTARY_MATCH_VERSION
        fixture_opinions = "\n\n".join((
            "1. 【把等待提前做完】一个日常购物产品案例：提速靠提前算好可复用的结果，而不是让大模型回答得更快。",
            "2. 【摘要也需要底稿】保留原始材料可以查看摘要舍弃的细节，让阅读结论有具体依据。",
            "3. 【讨论也有自己的地址】评论按文章归属缓存，重新打开时能直接接着读，减少等待。",
            "4. 【少翻一次就少断一次思路】原位展开让读者同时看到正文和讨论，往返页面的操作也随之减少。",
            "5. 【声音从哪里来】作者与来源链接一起显示，能看清每段意见来自哪个讨论现场。",
        ))
        rows = [{"id": f"package-qa-{index}", "title": f"安装包测试简报 {index + 1}：标题、摘要与阅读缩放",
                 "summary": "这段本地测试材料包含文章标题、来源和日期。点击卡片后可打开书页，查看完整段落；返回时同一张卡片留在原位，只有点击刷新排序才随机改变阅读次序。",
                 "ai_summary": "这段本地测试材料包含文章标题、来源和日期。点击卡片后可打开书页，查看完整段落；返回时同一张卡片留在原位，只有点击刷新排序才随机改变阅读次序。",
                 "ai_appraisal": fixture_opinions,
                 "ai_impact": {"event": 1, "reading": 4, "event_reason": "本机的工作安排不受影响。",
                               "reading_reason": "能帮助读者选择适合的本地缓存方式。"},
                 "ai_reason": "一个日常购物产品案例：提速靠提前算好可复用的结果，而不是让模型回答得更快。",
                 "source_name": "安装包测试", "category": "时事", "read": False,
                 "url": f"https://example.org/package-test/{index}",
                 "published_at": "2026-11-30T08:00:00+08:00", "fetched_at": "2026-11-30T08:00:00+08:00"} for index in range(9)]
        expanded_fixture = "\n\n".join(
            f"扩展正文第{index + 1}段：{subject}。这段内容仅用于安装包验收，检查来源较短时，已经生成的长篇正文能否完整呈现。"
            "正文和评论分别保存，正文长度单独计算。返回列表应保留卡片位置，评论区域独立滚动，打开已有内容不会再次发起模型请求。"
            for index, subject in enumerate(("事件经过与主要信息", "材料中的时间顺序", "关键概念的具体含义", "过程中的因果关系", "不同参与者的任务",
                "信息传递与等待时间", "缓存如何减少重复工作", "背景与本次变化的联系", "来源中明确出现的细节", "实施过程需要的条件",
                "后续可以观察的变化", "对日常阅读的实际影响")))
        assert len("".join(expanded_fixture.split())) >= 1000
        for row in rows[:-1]:
            row["ai_summary"] = expanded_fixture
        for row in rows:
            row["article_content"] = ('< img src="https://example.org/tracker.png">\n'
                                      + row["title"] + '\n来源：安装包测试\n'
                                      + "原始材料专属段落：本次测试检查来源正文的展开与收起，确保网页图片代码不会显示，同时保留具体信息和来源材料供读者查阅。")
            row["article_content"] += "".join(f"\n第{i}次测试时保留来源网址、正文段落、评论作者与原始发布时间，校对纸面版与电子版的差异。" for i in range(45))
            row["commentary"] = {
                "searched_at": now_iso(), "commentary_match_version": COMMENTARY_MATCH_VERSION, "errors": [],
                "entries": [{"title": row["title"] + "：阅读讨论", "summary": "公开来源评论专属段落：这是安装包验收用的明确标注测试评论。",
                             "author": "测试评论作者", "source": "测试讨论来源", "url": row["url"] + "/discussion", "published_at": ""}],
            }
        rows[-1]["article_content"] = "\n\n".join(
            f"长篇来源专属段落 {index + 1}：这里是第{index + 1}个用于验收的来源段落。"
            + "完整材料讨论本地缓存、阅读定位、文章评论与来源署名的关系，保留具体过程供读者在需要时查阅。"
            for index in range(18))
        # A real legacy/empty comment cache must stay read-only on open, too.
        for field in ("ai_appraisal", "ai_reason", "commentary"):
            rows[-1].pop(field, None)
        rows.append({"id": "package-qa-incomplete", "title": "安装包测试：缺少正文的条目", "summary": "",
                     "source_name": "安装包测试", "content_scope": "title_only", "category": "时事",
                     "published_at": "2026-11-30T08:00:00+08:00", "fetched_at": "2026-11-30T08:00:00+08:00"})
        store.put_items(rows)
        store.save_digest({"id": "package-qa", "title": "安装包测试", "item_ids": [row["id"] for row in rows],
                           "created_at": "2026-11-30T08:00:00+08:00", "status": "ready", "slot_key": ""})
    window = MainWindow(store, Engine(store), auto_start=not (args.smoke or args.offline))
    window._allow_system_changes = not (args.smoke or args.data_dir)

    serve_requests(server, window)
    if not args.smoke and not args.data_dir:
        try:
            set_autostart(store.get_settings().get("autostart", True))
        except OSError:
            logging.warning("Could not update current-user autostart")
    if not args.background or not QSystemTrayIcon.isSystemTrayAvailable():
        window.show_from_tray()

    if args.smoke:
        unexpected_comment_requests = []

        def reject_comment_request(*call_args, **call_kwargs):
            unexpected_comment_requests.append(True)
            raise RuntimeError("Opening cached comments must not request AI or network work")

        window.engine.ensure_inline_comments = reject_comment_request
        window.engine.find_commentary = reject_comment_request

        def finish():
            from zhigeng.paper_theme import ensure_fonts, book_font
            from zhigeng.assistant_service import ACTION_TYPES
            from zhigeng.paper_theme import TypesetLabel
            from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
            from PySide6.QtGui import QMouseEvent, QWheelEvent
            from PySide6.QtTest import QTest
            from time import perf_counter
            from zhigeng.reading_policy import direct_source_text, needs_ai_summary
            from zhigeng.appraisal import split_appraisal

            def first_card():
                return next(window.feed_layout.itemAt(i).widget()
                            for i in range(window.feed_layout.count())
                            if window.feed_layout.itemAt(i).widget() is not None
                            and window.feed_layout.itemAt(i).widget().property("articleId"))

            def click_surface(widget):
                point = widget.rect().center()
                for kind, buttons in ((QEvent.Type.MouseButtonPress, Qt.MouseButton.LeftButton),
                                      (QEvent.Type.MouseButtonRelease, Qt.MouseButton.NoButton)):
                    event = QMouseEvent(kind, QPointF(point), QPointF(widget.mapToGlobal(point)),
                                        Qt.MouseButton.LeftButton, buttons, Qt.KeyboardModifier.NoModifier)
                    app.sendEvent(widget, event)
                app.processEvents()

            def wheel(reader, delta=-120):
                viewport = reader.browser.viewport()
                point = viewport.rect().center()
                event = QWheelEvent(QPointF(point), QPointF(viewport.mapToGlobal(point)),
                                    QPoint(), QPoint(0, delta), Qt.MouseButton.NoButton,
                                    Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.NoScrollPhase, False)
                app.sendEvent(viewport, event)
                app.processEvents()

            assert window.reading_theme_id == "desk"
            theme_checks = []
            for theme_id in ("desk", "sky", "stars", "plain"):
                window.theme_actions[theme_id].trigger()
                app.processEvents()
                assert window.reading_theme_id == theme_id
                assert store.get_ui_state("reading_theme_v019") == theme_id
                assert window.theme_actions[theme_id].isChecked()
                assert window.feed_metrics()["fully_visible"] >= 5
                theme_checks.append({"id": theme_id, "persisted": True, "five_cards": True})
            window.set_reading_theme("desk")
            app.processEvents()

            # Exercise the frozen Qt renderer with the actual disabled toolbar button.
            refresh = window.focus_fetch_button
            previous_task = window._task_kind
            window._task_kind = "refresh"
            window._set_busy(True)
            QTest.qWait(60)
            captured = refresh.grab().toImage()
            moving = False
            for _ in range(5):
                QTest.qWait(70)
                if refresh.grab().toImage() != captured:
                    moving = True
                    break
            assert moving, "The refresh ring stood still"
            window._quiet_task_feedback("success")
            window._set_busy(False)
            assert not refresh._spinner_timer.isActive() and refresh.isEnabled()
            window._task_kind = previous_task

            focused_reading = {
                "enabled": window.reading_focus is True,
                "top_navigation": all(btn.isVisible() for btn in window.nav_buttons),
                "assistant_collapsed": window.assistant_panel.isHidden() and window.assistant_rail.isHidden(),
                "tools_collapsed": window.feed_tools.isHidden(),
                "menu_reachable": window.reading_menu_button.isVisible(),
            }
            assert all(focused_reading.values())
            assert window.ai_settings_button.isVisible()
            window.ai_settings_button.click()
            app.processEvents()
            assert window.stack.currentIndex() == 3
            for field in (window.provider_combo, window.model_edit, window.list_models_button, *window.key_fields.values()):
                assert not field.visibleRegion().isEmpty(), "AI field is outside the settings viewport"
            window.home_button.click()
            assert not hasattr(window, "verify_article")
            assert {"我的简报", "我的收藏", "信息来源", "偏好与推送", "获取 10 条简报", "刷新排序", "阅读秘书"} <= {
                action.text() for action in window.reading_menu.actions()
            }
            window.feed_tools_action.trigger()
            app.processEvents()
            assert window.feed_tools.isVisible()
            window.feed_tools_action.trigger()
            window.focus_assistant_button.click()
            app.processEvents()
            assert window.assistant_panel.isVisible()
            window.focus_assistant_button.click()
            app.processEvents()
            assert window.assistant_panel.isHidden() and window.feed_tools.isHidden()

            context_checks = []
            for page in range(4):
                window.navigate(page)
                menu = window.build_context_menu(window.stack.currentWidget())
                assert menu.actions()[0].objectName() == "contextRefresh"
                assert menu.actions()[0].isEnabled()
                assert {"contextPagesMenu", "contextReadingMenu", "contextAssistant"} <= {
                    action.objectName() for action in menu.actions()}
                assert not menu.property("articleId")
                context_checks.append(page)
                menu.deleteLater()
            window.busy = True
            menu = window.build_context_menu(window.stack.currentWidget())
            assert menu.actions()[0].isEnabled() and menu.actions()[1].objectName() == "contextFetch"
            assert not menu.actions()[1].isEnabled()
            menu.deleteLater()
            window.busy = False
            window.navigate(0)
            app.processEvents()

            compact = first_card()
            compact_id = compact.property("articleId")
            assert compact.read_button.text() == "阅读全文 ˅"
            assert "6" in compact.comment_button.text(), "Comment count must include five AI opinions and one public entry"
            comment_start = perf_counter()
            compact.comment_button.click()
            app.processEvents()
            inline_ms = round((perf_counter() - comment_start) * 1000, 2)
            assert window._reader_dialog is None, "A card comment click opened a separate reader"
            panel = window._inline_panels[("feed", compact_id)]
            assert panel.isVisible()
            assert len(split_appraisal(store.get_item(compact_id)["ai_appraisal"])) == 5
            panel_text = panel.browser.toPlainText()
            assert "公开来源评论专属段落" in panel_text and "测试评论作者" in panel_text
            assert "荐读" not in panel_text and "而不是" not in panel_text
            assert "把等待提前做完" in panel_text and "AI 评议 ·" not in panel_text
            compact.comment_button.click()
            app.processEvents()
            assert ("feed", compact_id) not in window._inline_panels
            compact.share_button.click()
            app.processEvents()
            assert QApplication.clipboard().text() == store.get_item(compact_id)["url"]
            assert compact.share_button.property("feedbackState") == "success"
            compact.read_button.click()
            QTest.qWait(100)
            expanded = first_card()
            assert window._reader_dialog is None and expanded.property("inlineExpanded")
            assert "原始材料专属段落" not in expanded.browser.toPlainText()
            assert "扩展正文第1段" in expanded.browser.toPlainText()
            assert "现实影响 1/5" in expanded.impact_button.text() and "阅读影响 4/5" in expanded.impact_button.text()
            assert not expanded.impact_button.details.isVisible()
            expanded.impact_button.click()
            assert expanded.impact_button.details.isVisible() and "本地缓存方式" in expanded.impact_button.details.text()
            expanded.impact_button.click()
            assert expanded.source_button.isVisible()
            expanded.source_button.click()
            # The document can reflow before Qt updates its scrollbar range.
            # Exercise the final geometry on busy or high-DPI desktops too.
            QTest.qWait(120)
            deadline = perf_counter() + 2.0
            while expanded.browser.verticalScrollBar().maximum() and perf_counter() < deadline:
                QTest.qWait(25)
            assert "原始材料专属段落" in expanded.browser.toPlainText()
            assert "扩展正文第1段" not in expanded.browser.toPlainText()
            assert expanded.browser.verticalScrollBar().maximum() == 0
            assert expanded.browser.find(expanded.browser.toPlainText().splitlines()[1][:6])
            assert expanded.selection_toolbar.copy_button.isVisible()
            assert expanded.selection_toolbar.translate_button.isVisible()
            assert expanded.selection_toolbar.speech_button.isVisible()
            title_menu = window.build_context_menu(expanded.title_label)
            assert any(a.objectName() == "readerTranslateTitle" for a in title_menu.actions())
            title_menu.deleteLater()
            # Settle the cursor and the feed's queued position restoration before scrolling.
            from PySide6.QtGui import QTextCursor
            expanded.browser.moveCursor(QTextCursor.MoveOperation.Start)
            for _ in range(4):
                app.processEvents()
            viewport = window.feed_scroll.viewport()
            floating = expanded.collapse_bottom
            pinned = floating.geometry()
            bar = window.feed_scroll.verticalScrollBar()
            bar.setValue(expanded.y() + expanded.height() // 2)
            app.processEvents()
            assert bar.value() > 0 and floating.isVisible(), (
                bar.value(), bar.maximum(), expanded.height(), floating.isVisible(), viewport.size())
            assert viewport.rect().contains(pinned) and floating.geometry() == pinned
            assert viewport.height() - pinned.bottom() < 48 and viewport.childAt(pinned.center()) is floating
            QTest.mouseClick(window.windowHandle(), Qt.MouseButton.LeftButton, pos=viewport.mapTo(window, pinned.center()))
            QTest.qWait(50)
            assert not floating.isVisible()
            compact = first_card()
            assert compact.property("articleId") == compact_id and not compact.property("inlineExpanded")
            QTest.mouseClick(compact, Qt.MouseButton.LeftButton, pos=QPoint(20, compact.pad + 4))
            app.processEvents()
            assert window._reader_dialog and window._reader_dialog.item_id == compact_id
            reader = window._reader_dialog
            assert "6" in reader.commentary_button.text(), "Reader comment entry lost its actual count"
            assert reader.impact_button.isVisible() and "现实影响 1/5" in reader.impact_button.text()
            assert len("".join(store.get_item(compact_id)["ai_summary"].split())) >= 1000
            assert "".join(expanded_fixture.split()) in "".join(reader.browser.toPlainText().split())
            assert "原始材料专属段落" not in reader.browser.toPlainText()
            reader.source_action.trigger()
            assert "原始材料专属段落" in reader.browser.toPlainText()
            assert "扩展正文第1段" not in reader.browser.toPlainText()
            reader.source_action.trigger()
            assert "".join(expanded_fixture.split()) in "".join(reader.browser.toPlainText().split())
            assert "AI 评议" not in reader.browser.toPlainText() and "荐读" not in reader.browser.toPlainText()
            from zhigeng.brief_presentation import display_summary
            from zhigeng.sources import parse_rss
            from zhigeng.reading_policy import translation_source, translation_fields, brief_length
            from PySide6.QtTextToSpeech import QTextToSpeech
            assert "sapi" in QTextToSpeech.availableEngines()
            original = "\n".join(f"The team prepared the results in advance for day {i}." for i in range(640))
            original += "\nLater, a visitor asked for the same figures."
            feed = f"<rss><channel><item><title>Daily results</title><link>https://example.org/long</link><content>{original}</content></item></channel></rss>"
            long_item, = parse_rss(feed.encode(), dict(id=1, name="Sample", kind="rss", category="时事", url="https://example.org/rss"))
            assert long_item["source_content"] == original
            stored_item = store.get_item(compact_id)
            english_item = dict(stored_item, article_content="", source_content=long_item["source_content"], ai_quality="事实待核实")
            excerpt = translation_source(english_item)
            assert 1350 <= brief_length(excerpt) <= 2000
            translated = "\n".join(f"团队提前备好了第{i}天的结果。" for i in range(excerpt.count("The team")))
            english_item.update(translation_fields(excerpt, translated))
            assert display_summary(english_item).startswith("The team")
            assert reader.show_content(english_item)
            document = reader.browser.toPlainText()
            assert document.index(excerpt) < document.index("原文翻译") < document.index(translated) < document.index("中文摘要")
            assert reader.source_action.isVisible() and "Later, a visitor" not in document
            reader.source_action.trigger()
            assert reader.browser.toPlainText().count(original) == 1
            reader.source_action.trigger()
            assert reader.browser.find("The team")
            assert reader.copy_button.isVisible() and reader.speech_button.isVisible()
            assert "阅读提示" not in document and "事实待核实" not in document
            short = "船长在甲板上捡起一张纸条，上面写着一周前离港时的潮汐记录。水手把纸条收进航海日志，等天亮时再出发。"
            assert reader.show_content(dict(stored_item, article_content=short))
            assert reader.browser.toPlainText() == short
            assert not reader.source_action.isVisible()
            definition = "A brass key can open the old gate leading to the pier."
            sentence = "She left the key in a glass jar by the door."
            vocabulary = dict(stored_item, title="key", author="Merriam-Webster",
                              source_name="Merriam-Webster · 每日一词", article_content="",
                              source_content=f"<font>{definition}\n// {sentence}\nSee the entry &gt;\n"
                                             "Examples:\nDid you know?\nRead more →</font>")
            assert reader.show_content(vocabulary)
            cleaned = definition + "\n" + sentence
            assert display_summary(vocabulary) == cleaned == translation_source(vocabulary)
            assert reader.browser.toPlainText().startswith(cleaned + "\n原文翻译")
            from zhigeng.article_content import needs_article_content, extract_article_html
            lead = "A small library beside the river opened on Saturday. " * 4
            news = dict(stored_item, source_kind="rss", content_scope="source_summary",
                        summary=lead, source_content=lead + "\n(Image credit: Staff)",
                        article_content="", article_content_scope="", title="The riverside library")
            assert needs_article_content(dict(news, content_scope="source_full_text"))
            assert needs_article_content(dict(news, source_content=""))
            story, scope = extract_article_html('<article><div id="storytext"><p>' + lead +
                '</p><p>The last book was returned on Monday.</p></div></article>')
            assert scope == "source_full_text" and story.endswith("on Monday.")
            news.update(article_content=story, article_content_scope=scope, ai_title_translation="河畔图书馆",
                        **translation_fields(story, "河畔的小图书馆周六开馆。最后一本书在周一归还。"))
            assert not needs_article_content(news)
            assert reader.show_content(news)
            assert "on Monday." in reader.browser.toPlainText() and "周一归还。" in reader.browser.toPlainText()
            assert reader.title_translation_text.toPlainText() == "河畔图书馆"
            reader.title_translation_panel.hide()
            assert reader.show_content(stored_item)
            comment_start = perf_counter()
            reader.commentary_button.click()
            app.processEvents()
            reader_comments_ms = round((perf_counter() - comment_start) * 1000, 2)
            assert reader.comments_expanded
            assert reader.comments_panel.isVisible()
            reader_comments_text = reader.comments_panel.browser.toPlainText()
            assert "荐读" not in reader_comments_text
            assert "提速靠提前算好可复用的结果" in reader_comments_text
            assert "而不是" not in reader_comments_text
            assert "公开来源评论专属段落" in reader_comments_text and "测试评论作者" in reader_comments_text
            assert "把等待提前做完" in reader_comments_text and "AI 评议 ·" not in reader_comments_text
            assert "公开来源评论专属段落" not in reader.browser.toPlainText()
            paragraph_scroll = reader.browser.verticalScrollBar().value()
            comments_viewport = reader.comments_panel.browser.viewport()
            comment_point = comments_viewport.rect().center()
            comment_wheel = QWheelEvent(QPointF(comment_point), QPointF(comments_viewport.mapToGlobal(comment_point)),
                                       QPoint(), QPoint(0, -120), Qt.MouseButton.NoButton,
                                       Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.NoScrollPhase, False)
            app.sendEvent(comments_viewport, comment_wheel)
            app.processEvents()
            assert window._reader_dialog is reader and reader.item_id == compact_id
            assert reader.browser.verticalScrollBar().value() == paragraph_scroll
            assert not unexpected_comment_requests and not window._inline_workers
            assert "而不是" in store.get_item(compact_id)["ai_appraisal"], "Displaying cached appraisal rewrote history"
            assert "而不是" in store.get_item(compact_id)["ai_reason"], "Displaying cached recommendation rewrote history"
            assert not hasattr(reader, "verify_button")
            assert all("核查" not in action.text() for action in reader.more_button.menu().actions())
            assert reader.article_index.isHidden() and reader.reader_tools.isHidden()
            assert "< img" not in reader.browser.toPlainText()
            assert "tracker.png" not in reader.browser.toPlainText()
            reader.commentary_button.click()
            assert not reader.comments_expanded and "AI 评议" not in reader.browser.toPlainText()
            QTest.qWait(650)  # A new gesture after the comment panel's close guard.
            reader.browser.verticalScrollBar().setValue(reader.browser.verticalScrollBar().maximum())
            wheel(reader)
            assert window._reader_dialog.item_id != compact_id, "Bottom wheel did not open the next article"
            wheel_id = window._reader_dialog.item_id
            wheel(window._reader_dialog)
            assert window._reader_dialog.item_id == wheel_id, "A single wheel burst skipped multiple articles"
            QTest.qWait(650)
            window._reader_dialog.browser.verticalScrollBar().setValue(0)
            wheel(window._reader_dialog, 120)
            assert window._reader_dialog.item_id == compact_id, "Top wheel did not open the previous article"
            wheel(window._reader_dialog, 120)
            assert window._reader_dialog.item_id == compact_id, "Upward wheel burst skipped another article"
            window._reader_dialog.back_button.click()
            app.processEvents()
            assert first_card().property("articleId") == compact_id, "Reading moved the same card away"
            window.open_article("package-qa-8")
            reader = window._reader_dialog
            assert needs_ai_summary(store.get_item("package-qa-8"))
            assert "长篇来源专属段落 1：" in reader.browser.toPlainText()
            assert "长篇来源专属段落 18：" not in reader.browser.toPlainText()
            reader.source_action.trigger()
            assert "长篇来源专属段落 18：" in reader.browser.toPlainText()
            reader.source_action.trigger()
            assert "长篇来源专属段落 18：" not in reader.browser.toPlainText()
            assert "0" in reader.commentary_button.text()
            reader.commentary_button.click()
            QTest.qWait(80)
            app.processEvents()
            assert reader.comments_expanded and reader.comments_panel.isVisible()
            assert not unexpected_comment_requests and not window._inline_workers
            reader.commentary_button.click()
            reader.back_button.click()
            app.processEvents()
            window.view_mode.setCurrentIndex(window.view_mode.findData("newspaper"))
            app.processEvents()
            regular = first_card()
            regular_id = regular.property("articleId")
            click_surface(regular.findChildren(TypesetLabel)[0])
            QTest.qWait(80)
            expanded = first_card()
            assert expanded.property("inlineExpanded") and window._reader_dialog is None
            assert "原始材料专属段落" not in expanded.browser.toPlainText()
            expanded.source_button.click()
            assert "原始材料专属段落" in expanded.browser.toPlainText()
            expanded.source_button.click()
            assert "原始材料专属段落" not in expanded.browser.toPlainText()
            click_surface(expanded.title_label)
            assert window._reader_dialog and window._reader_dialog.item_id == regular_id
            reader = window._reader_dialog
            menu = reader._reading_context_menu()
            assert menu.actions()[0].objectName() == "contextRefresh"
            reading_actions = [{"text": action.text(), "enabled": action.isEnabled()}
                               for action in menu.actions() if action.objectName() in
                               ("readerContextBack", "readerContextPrevious", "readerContextNext")]
            menu.deleteLater()
            reader.back_button.click()
            QTest.qWait(65)
            # Returning from a title deliberately retains the open article.
            # Collapse it before measuring the compact five-row layout.
            assert first_card() is expanded
            expanded.collapse_bottom.click()
            QTest.qWait(65)
            assert not window._expanded_articles
            window.view_mode.setCurrentIndex(window.view_mode.findData("fitfive"))
            app.processEvents()
            def feed_ids():
                return [window.feed_layout.itemAt(i).widget().property("articleId")
                        for i in range(window.feed_layout.count())
                        if window.feed_layout.itemAt(i).widget() is not None
                        and window.feed_layout.itemAt(i).widget().property("articleId")]
            before = feed_ids()
            assert len(before) == 9 and "package-qa-incomplete" not in before
            window.focus_refresh_button.click()
            assert not window.busy and window.worker is None
            app.processEvents()
            shuffled = feed_ids()
            assert shuffled != before and set(shuffled) == set(before)
            window.render_feed()
            app.processEvents()
            assert feed_ids() == shuffled
            english_urls = {row["url"] for row in store.list_sources() if row["url"] in {
                "https://podcasts.files.bbci.co.uk/p02pc9tn.rss", "https://podcasts.files.bbci.co.uk/p02pc9wq.rss",
                "https://feeds.bbci.co.uk/news/science_and_environment/rss.xml", "https://breakingnewsenglish.com/bne.xml"}}
            assert len(english_urls) == 4
            from zhigeng.store import EXPANDED_SOURCES, PUBLIC_SOURCES, READING_SOURCES, READING_LABELS, reading_group
            from zhigeng.ui import SourceDialog
            window.navigate(2)
            window.source_search.setText("近期高星")
            app.processEvents()
            assert "符合筛选 1 个" in window.source_count.text()
            github = next(s for s in store.list_sources() if s["kind"] == "github")
            dialog = SourceDialog(github, window)
            assert dialog.result_source() == github and dialog.url.isReadOnly()
            dialog.deleteLater()
            window.source_state.setCurrentIndex(1)
            assert "符合筛选 0 个" in window.source_count.text()
            window.source_state.setCurrentIndex(0)
            window.source_search.clear()
            window.source_state.setCurrentText("本次新增")
            assert EXPANDED_SOURCES and f"符合筛选 {len(EXPANDED_SOURCES)} 个" in window.source_count.text()
            for key, name in READING_LABELS.items():
                window.source_category.setCurrentText(name)
                count = sum(reading_group(s) == key for s in EXPANDED_SOURCES)
                assert count and f"符合筛选 {count} 个" in window.source_count.text()
            window.source_state.setCurrentIndex(0)
            for key, name in READING_LABELS.items():
                window.source_category.setCurrentText(name)
                count = sum(reading_group(s) == key for s in store.list_sources())
                assert count and f"符合筛选 {count} 个" in window.source_count.text()
                assert window.reading_checks["prefer_" + key].isChecked()
            window.source_category.setCurrentIndex(0)
            window.navigate(0)
            app.processEvents()
            cleanup_preview = store.cleanup_legacy_briefs(dry_run=True)
            assert cleanup_preview["removed_count"] == 2 and cleanup_preview["compliant_count"] == 8
            cleanup = store.cleanup_legacy_briefs()
            assert cleanup["removed_count"] == 2
            assert len(store.list_brief_items(limit=20)) == 8
            assert store.cleanup_legacy_briefs()["already_applied"]
            # Force both commits to race ahead of painting in this offline process.
            def local_refresh(*, on_item, **kwargs):
                issue = dict(id="smoke-arrivals", title="即时简报", created_at=now_iso(), slot_key="",
                             status="partial", item_ids=[])
                for n in range(2):
                    row = dict(rows[n], id=f"arrival-{n}", url=f"https://example.org/arrival/{n}")
                    store.put_items([row])
                    issue = dict(issue, item_ids=[row["id"], *issue["item_ids"]])
                    assert store.save_live_digest(issue, row)
                    on_item(issue)
                issue = dict(issue, status="ready")
                assert store.save_live_digest(issue)
                return issue

            window.engine.refresh = local_refresh
            refresh.click()
            assert window.worker.wait(5000)
            observed = []
            deadline = perf_counter() + 6
            while window.busy and perf_counter() < deadline:
                QTest.qWait(12)
                head = feed_ids()[0]
                if head.startswith("arrival-") and head not in observed:
                    observed.append(head)
            assert not window.busy and observed == ["arrival-0", "arrival-1"], observed
            assert feed_ids()[:2] == list(reversed(observed)) and len(feed_ids()) == 10
            QTest.qWait(180)
            metrics = window.feed_metrics()
            assert metrics["fully_visible"] >= 5
            visible = metrics["cards"][:5]
            assert all(a["bottom"] <= b["top"] for a, b in zip(visible, visible[1:]))
            output = {
                "independent_sort_and_fetch": True, "arrival_order": observed, "direct_ai_settings": True,
                "result": "ok", "frozen": bool(getattr(sys, "frozen", False)),
                "version": __version__,
                "english_default_sources": len(english_urls),
                "new_public_sources": len(PUBLIC_SOURCES),
                "added_sources": len(EXPANDED_SOURCES),
                "no_repeated_schedule": True,
                "brief_source_switch": True,
                "personal_impact_details": True,
                "reading_sources": len(READING_SOURCES),
                "github_and_source_filters": True,
                "one_time_history_cleanup_verified": True,
                "window_title": window.windowTitle(), "sources": len(store.list_sources()),
                "schedule": [store.get_settings()["morning_time"], store.get_settings()["evening_time"]],
                "default_brief_count": store.get_settings()["max_items"],
                "qt_platform": app.platformName(),
                "bundled_font_families": ensure_fonts(), "reading_font": book_font(18).family(),
                "feed_metrics": metrics,
                "focused_reading": focused_reading,
                "reading_theme_default": "desk",
                "reading_theme_checks": theme_checks,
                "quiet_button_feedback": True,
                "refresh_spinner_moved_and_stopped": moving,
                "cached_appraisal_style_guard": True,
                "recommendations_removed": True,
                "legacy_recommendation_cache_preserved": True,
                "inline_comments_card_and_reader": True,
                "inline_five_distinct_ai_opinions": True,
                "inline_attributed_public_comments": True,
                "comment_buttons_show_actual_count": 6,
                "comments_open_cache_only": not unexpected_comment_requests,
                "comments_content_specific_headings": True,
                "reader_comments_independent_panel": True,
                "reader_comments_wheel_isolated": True,
                "expanded_body_minimum_1000": True,
                "short_original_unchanged": True,
                "translation_below_excerpt": True,
                "selection_copy_and_sapi_available": True,
                "english_original_first_without_quality_banner": True,
                "dictionary_controls_removed": True,
                "rss_full_story_translation": True,
                "floating_collapse": True,
                "complete_feed_characters": len(original),
                "long_source_uses_ai_summary": True,
                "comment_click_to_visible_ms": {"card": inline_ms, "reader": reader_comments_ms},
                "reader_wheel_next_at_bottom": True,
                "reader_wheel_previous_at_top": True,
                "reader_wheel_burst_protected": True,
                "shared_context_pages": context_checks,
                "context_refresh_first": True,
                "context_refresh_busy_guard": True,
                "auxiliary_controls_reachable": True,
                "independent_web_verification_removed": True,
                "navigation": [button.text() for button in window.nav_buttons],
                "credential_fields": sorted(window.key_fields),
                "isolated_credentials": True,
                "whole_card_reading": {"compact_surface": True, "newspaper_summary": True},
                "inline_reading": {"body_in_feed": True, "floating_selection": True, "title_translation_menu": True},
                "stable_read_order": True,
                "local_shuffle": True,
                "incomplete_content_filtered": True,
                "clean_source_material": True,
                "source_fold_and_regenerate_control": True,
                "reader_context_menu": reading_actions,
                "topic_digest_capable": "generate_topic_digest" in ACTION_TYPES
                                        and callable(getattr(window.engine, "generate_topic_digest", None)),
            }
            if args.smoke_output:
                args.smoke_output.parent.mkdir(parents=True, exist_ok=True)
                args.smoke_output.write_text(json.dumps(output, ensure_ascii=False, indent=2), encoding="utf-8")
                window.grab().save(str(args.smoke_output.with_suffix(".png")))
            QTimer.singleShot(150, app.quit)
        def run_checks():
            try:
                finish()
            except Exception:
                import traceback
                if args.smoke_output:
                    args.smoke_output.with_suffix(".error.log").write_text(traceback.format_exc(), encoding="utf-8")
                traceback.print_exc()
                app.exit(1)
        QTimer.singleShot(4000, run_checks)
    result = app.exec()
    server.close()
    lock.unlock()
    logging.shutdown()
    if smoke_temp:
        smoke_temp.cleanup()
    return result


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception:
        logging.exception("Application failed")
        if os.name == "nt" and "--smoke" not in sys.argv:
            ctypes.windll.user32.MessageBoxW(None, "启动遇到问题。请查看本地数据目录中的 app.log。", "知更简报", 0x10)
        raise
