"""Reusable collection and finite-brief selection, independent of Qt."""
from __future__ import annotations

from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed, wait, FIRST_COMPLETED
from datetime import datetime, timedelta
from difflib import SequenceMatcher
from functools import lru_cache
from itertools import batched, islice, zip_longest
import hashlib
import json
import re
import threading
import time
import uuid

from .store import SHANGHAI, now_iso, CATEGORIES, READING_LABELS, SOURCE_EDITION, reading_group
from .sources import fetch_source, build_item, SourceError, plain_text, validate_url, canonical_url
from . import ai, commentary
from .article_content import fetch_article_content, needs_article_content, extractive_summary, ArticleContentError, rss_lead
from .content_quality import content_issue, roundup_titles, split_roundup, source_input
from .material_cleaning import clean_material
from .reading_policy import (needs_ai_summary, source_length, source_text, cached_translation,
                             translation_chunks, brief_length, english_original)
from .appraisal import has_complete_appraisal

DEVELOPMENT_WORDS = ("python", "数据处理", "数据清洗", "标准化", "数据质量", "材料数据", "人工智能", "机器学习", "开源", "开发者", "api", "机器人", "大模型", "数据库")
EMOTIONAL = ("狗腿子", "弱智", "再不学就晚了", "普通人彻底没机会", "全部完蛋", "必须立刻转行")
NEGATIVE_FEEDBACK = ("少推", "不可信", "重复", "焦虑", "less", "untrusted", "unreliable", "duplicate", "anxiety")
POSITIVE_FEEDBACK = ("值得", "有收获", "useful", "like")
ARTICLE_FAILURE_COOLDOWN = timedelta(minutes=10)
SUMMARY_EDIT_COOLDOWN = timedelta(minutes=5)
SOURCE_WORKERS = 16
AUTO_SOURCE_LIMIT = 16
AUTO_FAILURE_STREAK = 3
MANUAL_COUNT = 10
MANUAL_FETCH_BUDGET = 20
READING_DAYS = {"english": 45, "stories": 120}


def preferred_readings(settings):
    return [key for key in READING_LABELS if settings.get("prefer_" + key, True)]


def has_edited_summary(item):
    summary = clean_material(item.get("ai_summary", ""), item)
    return bool(summary) and item.get("summary_edit_status") != "local" and not content_issue(
        {"title": item.get("title", ""), "summary": summary}, source_only=True)


def needs_summary_editing(item):
    """A reader may edit a concrete cached article once, without bulk migration."""
    if not needs_ai_summary(item) or has_edited_summary(item):
        return False
    if item.get("summary_edit_status") in ("pending", "failed", "local"):
        try:
            checked = datetime.fromisoformat(item.get("summary_edit_checked_at", ""))
            if checked.tzinfo is not None and datetime.now(SHANGHAI) - checked < SUMMARY_EDIT_COOLDOWN:
                return False
        except (ValueError, TypeError):
            pass
    return True


def normalized_title(title):
    return re.sub(r"[^\w\u4e00-\u9fff]", "", title.lower())


def classify_local(item):
    if item.get("reading") in READING_LABELS:
        return item["source_category"], READING_LABELS[item["reading"]]
    if item.get("source_kind") == "github":
        return item["source_category"], "了解近期开发者关注的开源工具和实际用途。"
    text = (item["title"] + " " + item.get("summary", "")).lower()
    if any(term in text for term in DEVELOPMENT_WORDS):
        return "个人发展", "涉及 AI、Python 或数据工程，可按当前需要了解。"
    if item["category"] == "个人发展":
        # A technology publisher's every gadget story is not career development.
        return "兴趣探索", "科技见闻，感兴趣再展开，不必跟进每次更新。"
    if item["category"] == "时事":
        return "时事", "了解近期事件与背景。"
    return item["category"], item["reason"]


def eligible(item, settings):
    if item.get("dismissed"): return False
    text = (item["title"] + " " + item.get("summary", "")).lower()
    author = item.get("author", "").lower()
    return not any(term.lower() in text for term in settings["blocked_terms"] if term) and not any(term.lower() in author for term in settings["blocked_authors"] if term)


def select_items(candidates, settings, history, previously_sent=None, now=None, *, chosen=()):
    now = now or datetime.now(SHANGHAI)
    previously_sent = previously_sent or set()
    prior_titles = [normalized_title(x["title"]) for x in history if x["id"] in previously_sent]
    # Compare only contenders near the top of the list, not every feed row
    # against the entire publication history on each refresh.
    @lru_cache(maxsize=None)
    def repeated(title):
        return any(20 * min(len(title), len(old)) >= 9 * (len(title) + len(old))
                   and SequenceMatcher(None, title, old).ratio() >= .90 for old in prior_titles)

    negative = Counter(); positive = Counter()
    for old in history:
        feedback = old.get("feedback", "").lower()
        if any(x in feedback for x in NEGATIVE_FEEDBACK): negative[old["source_id"]] += 1
        elif any(x in feedback for x in POSITIVE_FEEDBACK): positive[old["source_id"]] += 1
    scored = []
    for original in candidates:
        item = dict(original)
        if item["id"] in previously_sent or not eligible(item, settings): continue
        if any(x in item.get("feedback", "").lower() for x in NEGATIVE_FEEDBACK): continue
        title = normalized_title(item["title"])
        if len(title) < 3: continue
        score = 100.0
        if item.get("published_at"):
            dt = datetime.fromisoformat(item["published_at"])
            age = (now - dt).total_seconds() / 3600
            # Past issues remain readable in history; new issues use recent news.
            if age < -.25: continue
            days = 30 if item.get("source_kind") == "github" else READING_DAYS.get(item.get("reading"), 14)
            if age > 24 * days:
                continue
            score -= min(65, max(0, age) * .45)
        else: score -= 15
        if item.get("read"): score -= 30
        score += min(12, positive[item["source_id"]] * 3)
        score -= min(50, negative[item["source_id"]] * 12)
        if any(x in item["title"] for x in EMOTIONAL): score -= 40
        scored.append((score, item))
    scored.sort(key=lambda pair: pair[0], reverse=True)
    selected = list(chosen)
    source_counts = Counter(row["source_id"] for row in chosen)
    topic_counts = Counter(row["category"] for row in chosen)
    maximum = settings["max_items"]
    # Soft diversity balancing: give represented categories an initial slot, then mix.
    ordered = []
    represented = {row.get("reading") for row in chosen}
    if maximum >= 5:
        # The GitHub adapter returns repositories in rank order. One discovery
        # can compete with breaking news even when a project is a few weeks old.
        projects = [(score, item) for score, item in scored if item.get("source_kind") == "github"
                    and not item.get("read") and not negative[item["source_id"]]]
        projects.sort(key=lambda pair: pair[1].get("github_stars", 0), reverse=True)
        for project in projects:
            if not repeated(normalized_title(project[1]["title"])):
                ordered.append(project)
                break
        for key in preferred_readings(settings):
            if key in represented:
                continue
            for pair in scored:
                item = pair[1]
                if (item.get("reading") == key and not item.get("read")
                        and not negative[item["source_id"]] and not repeated(normalized_title(item["title"]))):
                    ordered.append(pair)
                    break
    for category in CATEGORIES:
        for score, item in scored:
            if item["category"] == category and not repeated(normalized_title(item["title"])):
                ordered.append((score, item)); break
    initial = {x[1]["id"] for x in ordered}
    ordered.extend(x for x in scored if x[1]["id"] not in initial)
    for _score, item in ordered:
        if source_counts[item["source_id"]]: continue
        if item.get("reading") and item["reading"] in represented: continue
        if item["category"] == "个人发展" and topic_counts[item["category"]] >= max(1, round(maximum * .35)): continue
        norm = normalized_title(item["title"])
        if repeated(norm): continue
        if any(SequenceMatcher(None, norm, normalized_title(old["title"])).ratio() >= .72 for old in selected): continue
        selected.append(item); source_counts[item["source_id"]] += 1; topic_counts[item["category"]] += 1
        represented.add(item.get("reading"))
        if len(selected) >= maximum: break
    # Diversity is a preference, not a reason to return four articles when ten
    # distinct, eligible reports are available from one source or subject.
    selected_ids = {item["id"] for item in selected}
    for _score, item in scored:
        if len(selected) >= maximum:
            break
        if item["id"] in selected_ids:
            continue
        norm = normalized_title(item["title"])
        if repeated(norm): continue
        if any(SequenceMatcher(None, norm, normalized_title(old["title"])).ratio() >= .72 for old in selected):
            continue
        selected.append(item)
        selected_ids.add(item["id"])
    return selected[len(chosen):]


class Engine:
    def __init__(self, store):
        self.store = store
        self._lock = threading.Lock()
        self._comments_guard = threading.Lock()
        self._comments_inflight = set()
        # Reuse a bounded pool across clicks. Late downloads never write to storage.
        self._feeds = ThreadPoolExecutor(max_workers=SOURCE_WORKERS)
        self._pages = ThreadPoolExecutor(max_workers=4)

    def ensure_inline_comments(self, item_id, force=False, progress=None):
        """Generate five cached AI comments off-thread, independently per article.

        Public source comments are fetched separately by find_commentary. A
        menu open never waits for that network fetch to show cached AI prose.
        """
        item = self.store.get_item(item_id)
        if not item:
            return {"item_id": item_id, "item": None, "status": "missing", "message": "文章已不存在", "cached": True}
        if not force and has_complete_appraisal(item.get("ai_appraisal")):
            return {"item_id": item_id, "item": item, "status": "ready", "message": "", "cached": True}
        with self._comments_guard:
            if item_id in self._comments_inflight:
                return {"item_id": item_id, "item": item, "status": "busy", "message": "", "cached": True}
            self._comments_inflight.add(item_id)
        try:
            # Re-read after taking ownership so another completed edit wins.
            item = self.store.get_item(item_id)
            if item is None:
                return {"item_id": item_id, "item": None, "status": "missing", "message": "文章已不存在", "cached": True}
            if not force and has_complete_appraisal(item.get("ai_appraisal")):
                return {"item_id": item_id, "item": item, "status": "ready", "message": "", "cached": True}
            from .discussion import DiscussionService
            if progress:
                progress("正在整理评论…")
            appraisal = DiscussionService(self.store).appraise(item)
            if not has_complete_appraisal(appraisal):
                raise ai.AIError("评论尚不足5条不同内容，可重试")
            self.store.save_appraisal(item_id, appraisal, expected_item=item)
            return {"item_id": item_id, "item": self.store.get_item(item_id), "status": "ready", "message": "", "cached": False}
        except Exception as exc:
            message = str(exc)[:180] if isinstance(exc, (ai.AIError, ValueError)) else "评论暂未完成，点击重试"
            return {"item_id": item_id, "item": self.store.get_item(item_id), "status": "failed", "message": message, "cached": True}
        finally:
            with self._comments_guard:
                self._comments_inflight.discard(item_id)

    def generate_topic_digest(self, topic, *, max_items=None, progress=None):
        """Build a separate issue from source material without changing preferences."""
        from .topic_digest import generate_topic_digest
        if not self._lock.acquire(blocking=False):
            raise RuntimeError("已有一次更新正在进行")
        try:
            return generate_topic_digest(self, topic, max_items=max_items, progress=progress)
        finally:
            self._lock.release()

    def refresh(self, slot_key="", progress=None, *, only_new=False, on_item=None):
        """For interactive refreshes, notify after each complete article is committed."""
        if not self._lock.acquire(blocking=False): raise RuntimeError("已有一次更新正在进行")
        try:
            if slot_key and not self.store.acquire_slot(slot_key):
                prior = self.store.slot_digest(slot_key) or dict(
                    id="", slot_key=slot_key, item_ids=[], status="skipped",
                    summary="本期已开始过，跳过重复抓取。")
                return dict(prior, already_attempted=True, already_completed=prior["status"] in ("ready", "partial"))
            return self._refresh(slot_key, progress or (lambda _: None), only_new=only_new, on_item=on_item)
        finally:
            self._lock.release()

    def _save_feeds(self, group, pending, digest, progress, protected=()):
        """Persist one completed group. Downloads and callbacks stay outside the write lock."""
        fetched_ids = []
        success = 0
        errors = digest["errors"]
        messages = []
        with self.store.source_batch() as save:
            for future in group:
                source = pending.pop(future)
                name = source["name"]
                try:
                    rows = future.result()
                    for item in rows:
                        item["category"], item["reason"] = classify_local(item)
                    warning = getattr(rows, "warning", "")
                    if protected:
                        rows = [r for r in rows if r["id"] not in protected]
                    count = f"获取 {len(rows)} 条"
                    status = f"部分完成 · {count} · {warning}" if warning else f"正常 · {count}"
                    save(source["id"], rows, status)
                except Exception as exc:
                    # Do not persist arbitrary errors containing URLs or credentials.
                    detail = str(exc)[:300] if isinstance(exc, (SourceError, ValueError)) else "获取失败，请检查网络或来源格式"
                    save(source["id"], (), "失败 · " + detail)
                    errors.append(f"{name}：{detail}")
                    messages.append(f"{name} 暂不可用，继续其他来源")
                else:
                    if warning:
                        errors.append(f"{name}：{warning}")
                    fetched_ids.extend(row["id"] for row in rows)
                    success += 1
                    messages.append(f"{name}：{count}")
        for message in messages:
            progress(message)
        digest["successful_sources"] += success
        digest["fetched_count"] += len(fetched_ids)
        return fetched_ids

    def _history(self, only_new):
        cutoff = datetime.now(SHANGHAI) - timedelta(days=7)
        # A removed source candidate may never have appeared in a digest, and
        # publishers can return a new ID for the same URL. Keep all deletion
        # identities outside the bounded history and publication-date windows.
        dismissed_ids, dismissed_urls = self.store.dismissed_article_keys()
        sent = set(dismissed_ids)
        past = set()
        for digest in self.store.list_digests(None, include_deleted=True):
            if only_new or datetime.fromisoformat(digest["created_at"]) >= cutoff:
                sent.update(digest.get("item_ids", []))
            else:
                past.update(digest.get("item_ids", []))
        history = self.store.all_items()
        # A quarterly story stays eligible for months, but should only appear once.
        if past:
            with self.store._db() as db:
                sent.update(key for key, in db.execute("""SELECT i.id FROM json_each(?) ref
                    CROSS JOIN items i ON i.id=ref.value WHERE json_extract(i.data,'$.reading') IS NOT NULL""",
                    (json.dumps(list(past - sent)),)))
        sent_urls = set(dismissed_urls)
        if only_new:
            # Read every published reference, including deleted issues and
            # topic snapshots, rather than only the latest 1,500 raw items.
            with self.store._db() as db:
                rows = db.execute("""SELECT DISTINCT i.id, i.data FROM digests AS d
                    JOIN json_each(d.data, '$.item_ids') AS r
                    JOIN items AS i ON i.id = r.value""").fetchall()
            published = {id_: json.loads(data) for id_, data in rows}
            for item in published.values():
                if item.get("source_article_id"):
                    sent.add(str(item["source_article_id"]))
                if item.get("url"):
                    try:
                        sent_urls.add(canonical_url(item["url"]))
                    except ValueError:
                        pass
            # Full title history also protects old reports whose publisher
            # changed their URLs but kept substantially the same headline.
            history = list({**published, **{item["id"]: item for item in history}}.values())
        return history, sent, sent_urls, dismissed_ids

    @staticmethod
    def _unpublished(rows, dismissed_ids, sent_urls):
        candidates = [x for x in rows
                      if str(x.get("source_article_id") or "") not in dismissed_ids]
        if sent_urls:
            def already_published_url(item):
                try:
                    return bool(item.get("url")) and canonical_url(item["url"]) in sent_urls
                except ValueError:
                    return False
            candidates = [item for item in candidates if not already_published_url(item)]
        return candidates

    def _readable_parts(self, item):
        if item.get("reading") and item.get("content_scope") != "podcast_description":
            full = item.get("article_content_scope") in ("source_full_text", "article_full_text") or item.get("content_scope") in ("source_full_text", "user_import")
            if (not full and source_length(item) < 200) or needs_article_content(item):
                return []
        parts = [part for part in split_roundup(item) if not content_issue(part, source_only=True)]
        self.store.put_items([part for part in parts if part["id"] != item["id"]])
        return parts

    def _full_selection(self, sources, settings, digest, progress, only_new):
        with ThreadPoolExecutor(max_workers=SOURCE_WORKERS) as pool:
            pending = {pool.submit(fetch_source, source): source for source in sources}
            fetched_ids = []
            for group in batched(as_completed(pending), 8):
                fetched_ids.extend(self._save_feeds(group, pending, digest, progress))
        history, sent, sent_urls, dismissed = self._history(only_new)
        candidates = self._unpublished(self.store.items_by_ids(fetched_ids), dismissed, sent_urls)
        # Consider a bounded reserve so empty search snippets do not occupy all
        # requested slots when other concrete reports are available.
        selected = select_items(candidates, dict(settings, max_items=min(40, settings["max_items"] * 2)), history, sent)
        self.store.put_items([x for x in selected if x.get("content_kind") == "background"])
        selected, _content_report = self._complete_article_material(selected, progress)
        readable = []
        for item in selected:
            parts = self._readable_parts(item)
            if not parts:
                digest["missing_content"] += 1
            readable.extend(parts)
        return select_items(readable, settings, history, sent)

    def _refresh(self, slot_key, progress, *, only_new=False, on_item=None):
        settings = self.store.get_settings()
        sources = [x for x in self.store.list_sources() if x.get("enabled")]
        if slot_key or only_new:
            # Timers and the end-of-feed gesture take one rotating batch, even on failure.
            sources = list(islice(self._feed_order(sources, settings), AUTO_SOURCE_LIMIT))
        errors = [] if sources else ["未启用信息源，请在订阅源中添加或启用来源"]
        progress("正在获取你订阅的信息源…")
        slot_name = "早间简报" if slot_key.endswith(":morning") else "晚间简报" if slot_key.endswith(":evening") else "即时简报"
        digest = dict(id=uuid.uuid4().hex, title=slot_name, created_at=now_iso(), slot_key=slot_key,
                      fetched_count=0, successful_sources=0, missing_content=0, errors=errors)
        live = on_item is not None and not slot_key and not only_new
        ai_status = "本地筛选 · 来源摘要（未启用 AI）"
        generation = {}
        if live:
            settings["max_items"] = MANUAL_COUNT
            selected, ai_status, commentary_count, comment_states = self._prepare_live(
                sources, settings, progress, generation, digest, on_item, ai_status)
        else:
            selected = self._full_selection(sources, settings, digest, progress, only_new)
            if settings["ai_enabled"]:
                if not selected: ai_status = "没有新增候选，未调用 AI"
                else: selected, ai_status = self._apply_ai(selected, settings, progress, outcome=generation,
                                                          background=bool(slot_key or only_new))
            commentary_count = self._enrich_commentary(selected, progress) if selected else 0
            comment_states = self._comment_counts(selected)
        missing_content = digest.pop("missing_content")
        if missing_content:
            ai_status += " · 部分来源暂无可读正文"
            errors.append(f"已跳过 {missing_content} 条只有索引、标题或未拆分的新闻合集。")
        generation_failed = generation.get("failed_count", 0)
        status = "failed" if not selected and (not digest["successful_sources"] or generation_failed) else "partial" if errors or missing_content or generation_failed else "ready"
        count = len(selected)
        if generation_failed and not count: summary = "未取得可用简报，本次未发布新内容。"
        elif status == "failed": summary = "本次未能获取有效来源。已有内容仍可阅读，请查看订阅源状态后重试。"
        elif count: summary = f"本次精选 {count} 条，来自 {len({x['source_id'] for x in selected})} 个来源。读完这一批即可，其他内容留待需要时探索。"
        elif missing_content: summary = "订阅源已检查，但本次材料只有标题、索引或未拆分的合集，未生成缺少内容的简报。"
        else: summary = "订阅源已检查，没有新的合适内容；已推送过的文章不会重复堆积。今天可以安心结束阅读。"
        if slot_key and status == "failed":
            summary = "本期定时更新未完成，已停止自动重试。" + ("可在 AI 设置中检查连接。" if generation_failed else "可手动获取。")
        digest.update(item_ids=[x["id"] for x in selected], status=status, ai_status=ai_status, errors=errors,
                      summary=summary, commentary_items=commentary_count)
        digest.update(comment_states, ai_generation_failed=generation_failed, generation_mode="ai" if generation.get("generation_required") else "source_only")
        if only_new and not count and not slot_key:
            # A bottom-of-feed check is not an empty new edition. Source status
            # is already recorded; return the outcome without cluttering history.
            digest["id"] = ""
        elif live:
            if not self.store.save_live_digest(digest):
                return self.store.get_digest(digest["id"])
        else:
            self.store.save_digest(digest)
        progress(summary)
        return digest

    @staticmethod
    def _feed_order(sources, settings=None):
        """Rotate by last check within each section, starting with GitHub discovery."""
        preferred = preferred_readings(settings or {})
        oldest = sorted(sources, key=lambda row: (row.get("last_checked") or "", row.get("reading") not in preferred))
        yield from (row for row in oldest if row["kind"] == "github")
        groups = {key: ([], []) for key in (*CATEGORIES, *preferred)}
        for row in oldest:
            if row["kind"] != "github":
                key = reading_group(row)
                regular, new = groups[key if key in preferred else row["category"]]
                if row.get("added") == SOURCE_EDITION and not row.get("last_checked"):
                    new.append(row)
                else:
                    regular.append(row)

        def alternate(regular, new):
            # Mix new feeds into the first wave. Once checked they rotate normally.
            for pair in zip_longest(regular, new):
                yield from (source for source in pair if source is not None)

        for group in zip_longest(*(alternate(*pair) for pair in groups.values())):
            yield from (row for row in group if row is not None)

    def _live_rows(self, sources, settings, digest, progress, stopped):
        """Yield complete candidates without waiting for all sources or all pages."""
        order = self._feed_order(sources, settings)
        wanted = set(preferred_readings(settings)) & {reading_group(s) for s in sources}
        feeds, pages = {}, {}
        started = time.monotonic()
        def refill():
            for source in islice(order, SOURCE_WORKERS - len(feeds)):
                feeds[self._feeds.submit(fetch_source, source)] = source

        refill()
        try:
            history, sent, sent_urls, _ = self._history(True)
            enabled = {s["id"] for s in sources}
            cutoff = (datetime.now(SHANGHAI) - timedelta(hours=6)).isoformat(timespec="seconds")
            cached = [row for row in history if row.get("source_id") in enabled and row["id"] not in sent
                      and not row.get("read") and not row.get("source_article_id")
                      and (row.get("fetched_at") or "") >= cutoff
                      and (row.get("source_kind") == "github" or (row.get("published_at") or row["fetched_at"]) >= cutoff)]
            cache_ids = {row["id"] for row in cached}
            seen, attempted, chosen, usable = set(), set(), [], {}
            candidates = self._unpublished(cached, sent, sent_urls)
            recent = history[-1500:]
            while not stopped.is_set():
                age = time.monotonic() - started
                timed_out = age >= MANUAL_FETCH_BUDGET
                completed = [f for f in feeds if f.done()][:8]
                if completed:
                    ids = self._save_feeds(completed, feeds, digest, progress, {row["id"] for row in chosen})
                    cache_ids.difference_update(ids)
                    new = self._unpublished(self.store.items_by_ids(ids), sent, sent_urls)
                    recent = (new + recent)[:1500]
                    candidates = new + candidates
                    if not timed_out:
                        refill()
                for future in [f for f in pages if f.done()]:
                    row = pages.pop(future)
                    self._save_page(row, future, progress)
                    candidates.append(self.store.get_item(row["id"]) or row)
                    seen.discard(row["id"])
                if candidates:
                    nominated = select_items((r for r in candidates if r["id"] not in seen),
                                             dict(settings, max_items=24), history, sent)
                    candidates = []
                    for row in nominated:
                        key = row["id"]
                        if key not in attempted and self._needs_page(row):
                            if len(pages) >= 4 and not timed_out:
                                candidates.append(row)
                                continue
                            if not timed_out:
                                pages[self._pages.submit(fetch_article_content, row)] = row
                                attempted.add(key)
                                seen.add(key)
                                continue
                        seen.add(key)
                        parts = self._readable_parts(row)
                        if not parts:
                            digest["missing_content"] += 1
                        for part in parts:
                            if part["id"] not in sent and not part.get("dismissed"):
                                usable[part["id"]] = part
                # Give a fast source one immediate slot while slower sections catch up.
                remaining = feeds or pages
                waiting_for_github = (any(s["kind"] == "github" for s in feeds.values())
                                      or any(r.get("source_kind") == "github" for r in pages.values()))
                fresh = [r for key, r in usable.items() if key not in cache_ids]
                available = select_items(fresh, settings, history, sent, chosen=chosen)
                if len(chosen) + len(available) < MANUAL_COUNT:
                    reserve = (r for key, r in usable.items() if key in cache_ids)
                    available.extend(select_items(reserve, settings, history, sent, chosen=chosen + available))
                for item in available:
                    if remaining and not timed_out:
                        # Keep the fastest site from taking every slot while
                        # other sections are still on their first network trip.
                        prior = sum(r["source_id"] == item["source_id"] for r in chosen)
                        if prior and age < (.45 if len(sources) < 5 else 2.5 if prior == 1 else 4.0):
                            continue
                        if age < 1.2 and item["id"] in cache_ids and len(chosen) >= 2:
                            continue
                        if age < 1.2 and waiting_for_github and len(chosen) == MANUAL_COUNT - 1:
                            continue
                        if age < 3 and item.get("reading") not in wanted:
                            if (len(chosen) >= MANUAL_COUNT - len(wanted)
                                    or item.get("reading") and any(r.get("reading") == item["reading"] for r in chosen)):
                                continue
                    if stopped.is_set():
                        return
                    usable.pop(item["id"])
                    row = self.store.get_item(item["id"])
                    if not row or row.get("dismissed") or not eligible(row, settings):
                        continue
                    chosen.append(row)
                    wanted.discard(row.get("reading"))
                    yield row, recent
                    if len(chosen) >= MANUAL_COUNT:
                        return
                if not remaining or timed_out:
                    if timed_out and remaining:
                        digest["errors"].append("本轮部分来源或正文暂未返回。")
                    return
                delay = min((t - age for t in (.45, 1.2, 3, MANUAL_FETCH_BUDGET) if t > age))
                wait([*feeds, *pages], timeout=min(delay, .5), return_when=FIRST_COMPLETED)
        finally:
            for future in (*feeds, *pages):
                future.cancel()

    def _prepare_live(self, sources, settings, progress, generation, digest, on_item, ai_status):
        """Prepare a bounded number of articles concurrently and publish in finish order."""
        published = []
        counts = Counter(ai_comments_ready=0, ai_comments_failed=0, ai_comments_disabled=0)
        public_count = 0
        lock = threading.Lock()
        stopped = threading.Event()
        deadline = time.monotonic() + commentary.SEARCH_BUDGET

        def prepare(row, recent):
            nonlocal ai_status, public_count
            if stopped.is_set():
                return
            public = comments.submit(self._public_comments, row, recent, deadline)
            outcome = {}
            rows = [row]
            if settings["ai_enabled"]:
                rows, status = self._apply_ai(rows, settings, lambda _: None, outcome=outcome)
            found = public.result()
            with lock:
                if stopped.is_set():
                    return
                if settings["ai_enabled"]:
                    ai_status = outcome.get("label", status)
                    generation["generation_required"] = outcome["generation_required"] or generation.get("generation_required", False)
                    generation["failed_count"] = generation.get("failed_count", 0) + outcome["failed_count"]
                if not rows:
                    return
                item = rows[0]
                state = self._comment_counts(rows)
                snapshot = dict(digest, item_ids=[item["id"], *(r["id"] for r in published)], status="partial",
                                generation_mode="ai" if generation.get("generation_required") else "source_only",
                                commentary_items=public_count + found, summary=f"本期已就绪 {len(published) + 1} 条。",
                                errors=list(digest["errors"]), ai_status="整理中", **{k: counts[k] + v for k, v in state.items()})
                if not self.store.save_live_digest(snapshot, new_item=item):
                    if (self.store.get_digest(digest["id"]) or {}).get("deleted"):
                        stopped.set()
                    return
                published.insert(0, item)
                counts.update(state)
                public_count += found
                try:
                    on_item(snapshot)
                except Exception:
                    stopped.set()
                    raise

        with ThreadPoolExecutor(max_workers=4) as comments, ThreadPoolExecutor(max_workers=4) as editors:
            jobs = [editors.submit(prepare, row, recent)
                    for row, recent in self._live_rows(sources, settings, digest, progress, stopped)]
            for job in as_completed(jobs):
                job.result()
        if not jobs and settings["ai_enabled"]:
            ai_status = "没有新增候选，未调用 AI"
        if generation.get("failed_count"):
            ai_status += f" · {generation['failed_count']}条未完成，未发布"
        return published, ai_status, public_count, counts

    @staticmethod
    def _content_retry_later(item):
        if item.get("content_fetch_status") not in ("unavailable", "partial"):
            return False
        try:
            checked = datetime.fromisoformat(item.get("content_checked_at", ""))
            return checked.tzinfo is not None and datetime.now(SHANGHAI) - checked < ARTICLE_FAILURE_COOLDOWN
        except (ValueError, TypeError):
            return False

    def _needs_page(self, item, force=False):
        full = item.get("article_content") or item.get("content") or item.get("source_content")
        if full and not rss_lead(item) and not item.get("ai_summary") and not item.get("article_summary"):
            try:
                self.store.update_article_content(item["id"], {"article_summary": extractive_summary(clean_material(full, item), limit=500)}, local_extract=True, expected_item=item)
            except ValueError:
                # A concurrent source edit wins over this optional excerpt.
                pass
            item.update(self.store.get_item(item["id"]) or {})
        from .topic_digest import _retired
        retired_source = _retired(item)
        force_page = force and bool(item.get("url")) and item.get("platform") != "bilibili" and item.get("content_scope") not in ("video_description", "podcast_description", "github_project", "user_import")
        return not retired_source and (force_page or needs_article_content(item)) and (force or not self._content_retry_later(item))

    def _save_page(self, item, future, progress):
        supplement = rss_lead(item)
        try:
            content = future.result()
            text = clean_material(content.get("text") or content.get("source_content") or "", item)
            if not text:
                raise ArticleContentError("正文暂时无法读取")
            if item.get("source_kind") == "rss":
                old = source_text(item)
                if old and (brief_length(text) <= brief_length(old)
                            or content.get("content_scope") == "source_summary"):
                    raise ArticleContentError("来源仅返回导语，已保留现有内容")
            material = {"id": item["id"], "title": item["title"], "article_content": text}
            issue = content_issue(material, source_only=True)
            if issue and not (roundup_titles(material) and split_roundup(material)):
                raise ArticleContentError(issue)
            patch = {"article_content": text, "article_summary": extractive_summary(text, limit=500),
                     "article_content_url": str(content.get("source_url") or item.get("url") or ""),
                     "article_content_scope": str(content.get("content_scope") or "source_full_text"),
                     "content_fetch_status": "ready" if content.get("status") == "ready" else "partial",
                     "content_checked_at": now_iso(), "content_fetch_message": ""}
            self.store.update_article_content(item["id"], patch, expected_item=item, supplement=supplement)
            progress("已补齐：" + str(item.get("title") or "文章")[:70])
            return True
        except ValueError:
            # A concurrent change to the article wins over this fetch.
            return False
        except Exception as exc:
            if item.get("article_content") and item.get("article_content_scope") in ("source_full_text", "article_full_text"):
                return False
            message = str(exc)[:160] if isinstance(exc, ArticleContentError) else "正文暂时无法读取，请稍后重试。"
            try:
                self.store.update_article_content(item["id"], {"content_fetch_status": "unavailable", "content_checked_at": now_iso(), "content_fetch_message": message}, expected_item=item)
            except ValueError:
                pass
            return False

    def _complete_article_material(self, items, progress, force=False):
        """Fetch missing page material with bounded fan-out, then keep an extract."""
        def current_rows():
            saved = {row["id"]: row for row in self.store.items_by_ids(item["id"] for item in items)}
            return [saved.get(item["id"], item) for item in items]

        fetches = [item for item in current_rows() if self._needs_page(item, force)]
        succeeded, failed = [], []
        if fetches:
            progress(f"正在读取 {len(fetches)} 篇文章正文，补齐摘要…")
            with ThreadPoolExecutor(max_workers=3) as pool:
                pending = {pool.submit(fetch_article_content, item): item for item in fetches}
                for future in as_completed(pending):
                    item = pending[future]
                    (succeeded if self._save_page(item, future, progress) else failed).append(item["id"])
        return current_rows(), {"requested": len(fetches), "succeeded": succeeded, "failed": failed}

    def ensure_article_summary(self, item_id, force=False, progress=None):
        """Populate a historic reading page once; all work runs off the UI thread."""
        progress = progress or (lambda _: None)
        item = self.store.get_item(item_id)
        if not item:
            return {"item_id": item_id, "item": None, "status": "missing", "message": "文章已不存在", "cached": True}
        if not self._lock.acquire(blocking=False):
            return {"item_id": item_id, "item": item, "status": "busy", "message": "简报正在更新，稍后即可补全摘要。", "cached": True}
        try:
            # Manual editing reuses concrete saved evidence; only an empty page
            # needs a forced network retry. It never refreshes a good source first.
            fetch_force = force and (rss_lead(item) or bool(content_issue(item, source_only=True)))
            rows, report = self._complete_article_material([item], progress, force=fetch_force)
            result = rows[0]
            ai_status = ""
            settings = self.store.get_settings()
            attempted = False
            outcome = {}
            # Opening a cached full article is free. Only a newly acquired English
            # page needs its previous lead translation replaced automatically.
            auto_translate = item_id in report["succeeded"] and rss_lead(item) and bool(english_original(result))
            if (force or auto_translate) and source_text(result) and settings.get("ai_enabled"):
                attempted = True
                _, ai_status = self._apply_ai([result], settings, progress, outcome=outcome,
                                               generate_comments=force or not has_complete_appraisal(result.get("ai_appraisal")))
                result = self.store.get_item(item_id) or result
            issue = content_issue(result, source_only=True)
            readable = not issue
            status = "ready" if readable else "unavailable"
            if readable and result.get("content_fetch_status") in ("partial", "unavailable"):
                status = "partial"
            edited = item_id in outcome.get("edited_ids", [])
            message = "AI 摘要已整理" if edited else "正文已就绪" if readable else issue or result.get("content_fetch_message") or "暂时没有读到正文，可以稍后重新获取。"
            if attempted and not edited:
                message = ("重新整理未完成，已保留现有内容。" if force else "正文已就绪，AI 整理暂未完成。") + (" " + ai_status if ai_status else "")
                if force and readable:
                    status = "partial"
            return {"item_id": item_id, "item": result, "status": status,
                    "message": message, "summary_edited": edited, "ai_attempted": attempted,
                    "editing_status": "ready" if edited else "failed" if attempted else "cached",
                    "cached": report["requested"] == 0 and not attempted, "ai_status": ai_status}
        finally:
            self._lock.release()

    def _translate_part(self, source, model, secret, provider, *, selection=False):
        call_id = self.store.reserve_ai_call()
        usage = None
        try:
            text, usage = ai.translate(source, model, secret, provider, selection=selection)
        except Exception:
            self.store.finish_ai_call(call_id, "failed_or_unknown", usage)
            raise
        self.store.finish_ai_call(call_id, "completed", usage)
        return text

    def complete_translation(self, item, first, model, secret, provider):
        """The main curation request has already translated the first part."""
        original = english_original(item)
        if not original:
            return ""
        parts = translation_chunks(original)
        translated = []
        if first:
            next(parts)
            translated.append(first)
        for part in parts:
            translated.append(self._translate_part(part, model, secret, provider))
        return "\n".join(translated)

    def translate_article(self, item_id, selection=""):
        """Keep selected text local to this reader; only cache the article's own translation."""
        from .credentials import get_secret
        item = self.store.get_item(item_id)
        if not item:
            raise ValueError("文章已不存在")
        source = selection.strip() if selection else english_original(item)
        if not source:
            raise ValueError("没有可翻译的文字")
        if selection and len(source) > 4000:
            raise ValueError("请分段选择，每次翻译不超过 4000 个字符")
        cached = cached_translation(item, source)
        if cached and selection:
            return {"item_id": item_id, "selection_translation": cached, "cached": True}
        if cached:
            return {"item_id": item_id, "item": item, "cached": True}
        settings = self.store.get_settings()
        provider = settings["ai_provider"]
        secret = get_secret(provider) if settings.get("ai_enabled") else None
        if not secret:
            return {"item_id": item_id, "needs_settings": True}
        model = settings[provider + "_model"]
        if selection:
            text = self._translate_part(source, model, secret, provider, selection=True)
            return {"item_id": item_id, "selection_translation": text, "cached": False}
        text = self.complete_translation(item, "", model, secret, provider)
        item = self.store.save_translation(item_id, source, text, item)
        return {"item_id": item_id, "item": item, "cached": False}

    def _edit_material(self, original, profile, model, secret, provider, *, generate_comments=True):
        """Prepare comments, plus any needed summary and translation, without rating the article."""
        supplied = source_input(original)
        call_id = self.store.reserve_ai_call()
        usage = None
        try:
            extra = {} if generate_comments else {"include_comments": False}
            rows, usage = ai.curate([supplied], profile, model, secret, provider=provider, **extra)
            row = ai.validate_result({"items": rows}, [supplied], require_impact=True, **extra)[0]
            row["summary"], edited = ai.edited_summary(row["summary"], supplied)
            if not edited:
                raise ai.AIError("未取得有效正文")
            row["translation"] = self.complete_translation(supplied, row.get("translation"), model, secret, provider)
        except Exception:
            self.store.finish_ai_call(call_id, "failed_or_unknown", usage)
            raise
        self.store.finish_ai_call(call_id, "completed", usage)
        return row

    @staticmethod
    def _comment_counts(items):
        """Count distinct sets already verified before publication."""
        ready = sum(has_complete_appraisal(item.get("ai_appraisal")) for item in items)
        return dict(ai_comments_ready=ready, ai_comments_failed=0, ai_comments_disabled=len(items)-ready)

    def _apply_ai(self, selected, settings, progress, *, outcome=None, generate_comments=True, background=False):
        """Publish only complete model results, preserving the exact text of short articles."""
        outcome = outcome if outcome is not None else {}
        outcome.update(edited_ids=[], failed_count=0, generation_required=False)
        originals = {item["id"]: item for item in selected if not content_issue(item, source_only=True)}
        if not originals:
            return [], "没有可用于整理的正文"
        ready = []

        def record(item, status, comment_status=None, message=""):
            try:
                self.store.record_summary_attempt(item["id"], status, expected_item=item)
                if generate_comments and comment_status:
                    self.store.set_ai_comments_state(item["id"], comment_status, message, expected_item=item)
            except ValueError:
                pass  # Concurrent source edits or deletion win over this request.

        from .credentials import get_secret
        provider = settings.get("ai_provider", "openai")
        config = ai.provider_config(provider)
        model = settings[provider + "_model"]
        try:
            secret = get_secret(provider)
        except (OSError, RuntimeError):
            secret = None
        if not secret:
            for item in originals.values():
                record(item, "local", "disabled", "未配置AI密钥")
            return list(originals.values()), f"未配置 {config['label']} 密钥 · 来源原文"
        outcome["generation_required"] = True
        consecutive_failures = 0
        for index, original in enumerate(originals.values(), 1):
            record(original, "pending")
            progress(f"正在整理正文与评论 {index}/{len(originals)}…" if generate_comments else "正在整理正文…")
            try:
                row = self._edit_material(original, settings["profile"], model, secret, provider, generate_comments=generate_comments)
                saved = self.store.update_item_ai(original["id"], row["summary"], row["category"],
                    appraisal=row["appraisal"], expected_item=original, edited=True, preserve_comments=not generate_comments,
                    translation=row["translation"], title_translation=row.get("title_translation", ""), impact=row.get("impact"))
                outcome["edited_ids"].append(original["id"])
            except Exception as exc:
                outcome["failed_count"] += 1
                record(original, "failed", "failed", "正文或评论未完整生成，可手动重试")
                consecutive_failures += 1
                if background and (isinstance(exc, ai.ServiceUnavailable) or consecutive_failures >= AUTO_FAILURE_STREAK):
                    outcome["stop_reason"] = (str(exc) if isinstance(exc, ai.ServiceUnavailable)
                                              else f"连续 {consecutive_failures} 篇整理失败")
                    break
            else:
                consecutive_failures = 0
                ready.append(saved)
        suffix = f" · {outcome['failed_count']}条未完成，未发布" if outcome["failed_count"] else ""
        if outcome.get("stop_reason"):
            suffix = " · 本批已停止 · " + outcome["stop_reason"]
        outcome["label"] = f"{config['label']} · {model} · 正文与评论"
        return ready, outcome["label"] + suffix

    def import_article(self, title, url, text, category="兴趣探索"):
        if category not in CATEGORIES: raise ValueError("无效分类")
        title = plain_text(title, 300)
        content = clean_material(text, {"title": title})
        if not title or not content: raise ValueError("请输入有效标题和文章正文/摘要")
        if len(content) > 100_000: raise ValueError("导入文本不能超过 10 万字符，请分段保存")
        url = url.strip()
        source = {"id": 0, "name": "手动导入", "category": category}
        if url:
            validate_url(url)
            item = build_item(source, title, url, content)
        else:
            identity = hashlib.sha256((title + "\0" + content).encode("utf-8")).hexdigest()[:24]
            item = {"id": "manual-" + identity, "title": title, "url": "", "summary": content[:1800], "source_id": 0, "source_name": "手动导入", "category": category, "source_category": category, "published_at": "", "fetched_at": now_iso(), "author": "", "read": False, "feedback": "", "dismissed": False}
        item["content"] = content
        item["content_scope"] = "user_import"
        item["reason"] = "由你主动保存，供稍后阅读。"
        item["evidence_label"] = "用户导入文本，未独立核实"
        item["saved"] = True
        self.store.put_items([item])
        self.store.set_item_flags(item["id"], saved=True)
        return item["id"]

    def prepare_import_comments(self, item_id, progress=None):
        """Process imported material with the same threshold as feed articles."""
        item = self.store.get_item(item_id)
        if not item:
            return {"item_id": item_id, "item": None, "status": "missing", "message": "文章已不存在"}
        progress = progress or (lambda _: None)
        settings = self.store.get_settings()
        outcome = {}
        if settings.get("ai_enabled"):
            try:
                self._apply_ai([item], settings, progress, outcome=outcome)
            except Exception:
                outcome.update(generation_required=True, edited_ids=[])
                self.store.record_summary_attempt(item_id, "failed", expected_item=item)
        if item.get("url"):
            try:
                self._enrich_commentary([item], progress)
            except Exception:
                self.store.save_commentary(item_id, {"entries": [], "errors": ["公开评论暂不可用"], "searched_at": now_iso()}, expected_item=item)
        result = self.store.get_item(item_id)
        status = "source_only"
        if outcome.get("generation_required"):
            status = "ready" if item_id in outcome.get("edited_ids", []) else "failed"
        return {"item_id": item_id, "item": result, "status": status,
                "message": "正文已准备好" if status == "ready" else "已保存来源原文" if status == "source_only" else "整理未完成，原文已保存"}

    def _find_commentary(self, item, local_items, force=False, deadline=None, *, persist=True):
        previous = item.get("commentary", {})
        if not force and commentary.cache_fresh(previous):
            return dict(previous, cached=True)
        result = commentary.collect(item, local_items, deadline=deadline)
        if result["errors"] and previous.get("entries"):
            result["entries"] = commentary.select_entries(item, result["entries"] + previous["entries"])
            result["retained_cache"] = True
            result["previous_searched_at"] = previous.get("searched_at", "")
        if persist:
            self.store.save_commentary(item["id"], result, expected_item=item)
        return result

    def find_commentary(self, item_id, force=False, progress=None):
        item = self.store.get_item(item_id)
        if not item:
            raise ValueError("文章不存在")
        if not force and commentary.cache_fresh(item.get("commentary")):
            return dict(item["commentary"], cached=True)
        if progress:
            progress("正在查找各界评论…")
        return self._find_commentary(item, self.store.all_items(), force)

    def _public_comments(self, item, local_items, deadline, persist=True):
        try:
            result = self._find_commentary(item, local_items, False, deadline, persist=persist)
        except Exception:
            result = {"entries": (item.get("commentary") or {}).get("entries", []),
                      "errors": ["公开评论准备未完成，可手动重试"], "searched_at": now_iso()}
            if persist:
                try:
                    self.store.save_commentary(item["id"], result, expected_item=item)
                except ValueError:
                    pass
        if not persist:
            item["commentary"] = result
        return bool(result.get("entries"))

    def _enrich_commentary(self, selected, progress, *, persist=True):
        """Bound a digest's extra searches, including jobs waiting in the queue."""
        local_items = self.store.all_items()
        deadline = time.monotonic() + commentary.SEARCH_BUDGET
        progress("正在为本期新闻查找各界评论…")
        found = 0
        with ThreadPoolExecutor(max_workers=4) as pool:
            futures = [pool.submit(self._public_comments, (self.store.get_item(item["id"]) or item) if persist else item,
                                   local_items, deadline, persist) for item in selected]
            for index, future in enumerate(as_completed(futures), 1):
                found += future.result()
                progress(f"各界评论 {index}/{len(selected)} · {found} 条新闻有相关讨论")
        return found

    def test_ai(self):
        from .credentials import get_secret
        settings = self.store.get_settings()
        provider = settings.get("ai_provider", "openai")
        config = ai.provider_config(provider)
        secret = get_secret(provider)
        if not secret: raise ValueError(f"请先保存 {config['label']} API Key")
        call_id = self.store.reserve_ai_call()
        sample = {"id": "connectivity-check", "title": "连接测试（非新闻）", "summary": "图书馆将纸质借阅卡换成电子卡，读者可用手机查询到期日和续借图书。此段为测试模型连接编写的虚构示例。", "published_at": "", "source_name": "本地测试", "category": "兴趣探索"}
        try:
            _rows, usage = ai.curate([sample], "验证连接即可", settings[provider + "_model"], secret, provider=provider)
            self.store.finish_ai_call(call_id, "completed", usage)
            return f"{config['label']} · {settings[provider + '_model']} 连接与 JSON 输出校验正常。此次测试可能产生 API 费用。"
        except Exception:
            self.store.finish_ai_call(call_id, "failed_or_unknown")
            raise

    def list_models(self, provider=None):
        from .credentials import get_secret
        if provider is None:
            provider = self.store.get_settings().get("ai_provider", "openai")
        config = ai.provider_config(provider)
        secret = get_secret(provider)
        if not secret: raise ValueError(f"请先保存 {config['label']} API Key")
        # Listing is a read-only directory request, not a generation-budget entry.
        return ai.list_models(provider, secret)
