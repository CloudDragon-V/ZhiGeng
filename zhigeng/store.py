"""Thread-safe local persistence. Every transaction closes its connection."""
from __future__ import annotations

from contextlib import contextmanager
from copy import deepcopy
from datetime import datetime, timezone, timedelta
import json
import hashlib
from pathlib import Path
import re
import sqlite3
import uuid
from .content_quality import content_issue

SHANGHAI = timezone(timedelta(hours=8))
SUMMARY_ATTEMPT_KEYS = ("summary_edit_status", "summary_edit_checked_at", "summary_edit_version")
COMMENT_PREPARATION_KEYS = ("ai_comments_status", "ai_comments_message", "ai_comments_prepared_at", "ai_appraisal_at")
LEGACY_CLEANUP_KEY = "legacy_brief_cleanup_v027"
ENGLISH_SOURCES_KEY = "english_sources_v027"
PUBLIC_SOURCES_KEY = "public_sources_v028"
READING_SOURCES_KEY = "reading_sources_v032"
EXPANDED_SOURCES_KEY = "expanded_sources_v039"
SOURCE_EDITION = "2026-12"
READING_LABELS = {"english": "英语阅读", "stories": "小说与短文"}
SOURCE_KINDS = ("rss", "bilibili", "github")
ASSETS = Path(__file__).resolve().parents[1] / "assets"
PUBLIC_SOURCES = json.loads((ASSETS / "public_sources.json").read_text(encoding="utf-8"))
ORIGINAL_PUBLIC_SOURCES = [s for s in PUBLIC_SOURCES if "added" not in s]
EXPANDED_SOURCES = [s for s in PUBLIC_SOURCES if s.get("added") == SOURCE_EDITION]
READING_SOURCES = json.loads((ASSETS / "reading_sources.json").read_text(encoding="utf-8"))
SUMMARY_SNAPSHOT_KEYS = (
    "title", "url", "author", "published_at", "source_name", "summary",
    "article_content", "source_content", "content", "article_summary",
    "content_scope", "article_content_scope", "ai_summary", "ai_appraisal", "ai_impact", "translation_hash", "ai_translation", "ai_title_translation",
)
CATEGORIES = ("时事", "个人发展", "生活见闻", "兴趣探索")
DEFAULT_SETTINGS = {
    "morning_time": "08:00", "evening_time": "20:00", "schedule_enabled": True,
    "autostart": True, "close_to_tray": True, "max_items": 10,
    "ai_enabled": True, "ai_provider": "openai", "openai_model": "gpt-6.2-sol",
    "deepseek_model": "deepseek-flash", "daily_ai_calls": None,
    "profile": "希望了解时事、社会、科技和生活见闻，也喜欢英语阅读和短篇故事。关注变化对日常生活和学习的实际影响。",
    "blocked_terms": [], "blocked_authors": [], "prefer_english": True, "prefer_stories": True,
}
ENGLISH_SOURCES = [
    {"name": "BBC · 6分钟英语", "kind": "rss", "url": "https://podcasts.files.bbci.co.uk/p02pc9tn.rss", "category": "个人发展", "enabled": True},
    {"name": "BBC · 英语语法", "kind": "rss", "url": "https://podcasts.files.bbci.co.uk/p02pc9wq.rss", "category": "个人发展", "enabled": True},
    {"name": "BBC · 科学英文阅读", "kind": "rss", "url": "https://feeds.bbci.co.uk/news/science_and_environment/rss.xml", "category": "兴趣探索", "enabled": True},
    {"name": "Breaking News English · 分级英语阅读", "kind": "rss", "url": "https://breakingnewsenglish.com/bne.xml", "category": "个人发展", "enabled": True},
]
DEFAULT_SOURCES = [
    {"name": "中国新闻网 · 即时新闻", "kind": "rss", "url": "https://www.chinanews.com.cn/rss/scroll-news.xml", "category": "时事", "enabled": True},
    {"name": "BBC 中文 · 新闻与背景", "kind": "rss", "url": "https://feeds.bbci.co.uk/zhongwen/simp/rss.xml", "category": "时事", "enabled": True},
    {"name": "IT之家 · 科技动态", "kind": "rss", "url": "https://www.ithome.com/rss/", "category": "个人发展", "enabled": True},
    {"name": "InfoQ · 软件工程与 AI", "kind": "rss", "url": "https://www.infoq.cn/feed", "category": "个人发展", "enabled": True},
    {"name": "B站 · 热门视频", "kind": "bilibili", "url": "https://www.bilibili.com/v/popular/all", "category": "兴趣探索", "enabled": True},
    {"name": "少数派 · 数字生活", "kind": "rss", "url": "https://sspai.com/feed", "category": "生活见闻", "enabled": True},
    {"name": "Solidot · 科技与科学", "kind": "rss", "url": "https://www.solidot.org/index.rss", "category": "兴趣探索", "enabled": True},
    {"name": "量子位 · AI 动态", "kind": "rss", "url": "https://www.qbitai.com/feed", "category": "个人发展", "enabled": True},
    {"name": "联合国新闻 · 国际视野", "kind": "rss", "url": "https://news.un.org/feed/subscribe/zh/news/all/rss.xml", "category": "时事", "enabled": True},
] + ENGLISH_SOURCES + ORIGINAL_PUBLIC_SOURCES + READING_SOURCES + EXPANDED_SOURCES

_READING_URLS = {s["url"].rstrip("/"): "english" for s in ENGLISH_SOURCES}
_READING_URLS.update({s["url"].rstrip("/"): s["reading"] for s in DEFAULT_SOURCES if s.get("reading")})


def reading_group(source):
    """Tag by feed URL so renamed subscriptions keep their group, replaced URLs do not."""
    return _READING_URLS.get(source.get("url", "").rstrip("/"), "")


def now_iso():
    return datetime.now(SHANGHAI).isoformat(timespec="seconds")


class Store:
    def __init__(self, data_dir: Path):
        self._readability = {}
        self.data_dir = Path(data_dir)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.path = self.data_dir / "zhigeng.sqlite3"
        with self._db() as db:
            db.executescript("""
              CREATE TABLE IF NOT EXISTS settings (id INTEGER PRIMARY KEY CHECK(id=1), data TEXT NOT NULL);
              CREATE TABLE IF NOT EXISTS sources (id INTEGER PRIMARY KEY AUTOINCREMENT, data TEXT NOT NULL);
              CREATE TABLE IF NOT EXISTS items (id TEXT PRIMARY KEY, data TEXT NOT NULL, fetched_at TEXT NOT NULL);
              CREATE TABLE IF NOT EXISTS digests (id TEXT PRIMARY KEY, data TEXT NOT NULL, created_at TEXT NOT NULL, slot_key TEXT NOT NULL);
              CREATE TABLE IF NOT EXISTS ai_calls (id TEXT PRIMARY KEY, day TEXT NOT NULL, status TEXT NOT NULL, usage TEXT);
              CREATE TABLE IF NOT EXISTS refresh_locks (slot_key TEXT PRIMARY KEY, created_at TEXT NOT NULL);
              CREATE TABLE IF NOT EXISTS discussions (id INTEGER PRIMARY KEY AUTOINCREMENT, item_id TEXT NOT NULL, role TEXT NOT NULL, content TEXT NOT NULL, created_at TEXT NOT NULL);
              CREATE INDEX IF NOT EXISTS discussions_item ON discussions(item_id, id);
              CREATE TABLE IF NOT EXISTS assistant_sessions (id TEXT PRIMARY KEY, title TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
              CREATE TABLE IF NOT EXISTS assistant_messages (id INTEGER PRIMARY KEY AUTOINCREMENT, session_id TEXT NOT NULL, role TEXT NOT NULL, content TEXT NOT NULL, created_at TEXT NOT NULL);
              CREATE INDEX IF NOT EXISTS assistant_messages_session ON assistant_messages(session_id,id);
              CREATE TABLE IF NOT EXISTS ui_state (key TEXT PRIMARY KEY, value TEXT NOT NULL);
              CREATE INDEX IF NOT EXISTS items_date ON items(fetched_at DESC);
              CREATE INDEX IF NOT EXISTS items_saved ON items(fetched_at DESC) WHERE json_extract(data, '$.saved') = 1;
              CREATE INDEX IF NOT EXISTS digests_date ON digests(created_at DESC);
            """)
            if not db.execute("SELECT 1 FROM settings WHERE id=1").fetchone():
                db.execute("INSERT INTO settings VALUES (1,?)", (json.dumps(DEFAULT_SETTINGS, ensure_ascii=False),))
                for s in DEFAULT_SOURCES:
                    data = dict(s, status="尚未获取", last_checked="")
                    db.execute("INSERT INTO sources(data) VALUES (?)", (json.dumps(data, ensure_ascii=False),))
            self._add_missing_sources(db, ENGLISH_SOURCES_KEY, ENGLISH_SOURCES)
            self._add_missing_sources(db, PUBLIC_SOURCES_KEY, ORIGINAL_PUBLIC_SOURCES)
            self._add_missing_sources(db, READING_SOURCES_KEY, READING_SOURCES)
            self._add_missing_sources(db, EXPANDED_SOURCES_KEY, EXPANDED_SOURCES)
            # Retire removed integrations without deleting user subscriptions,
            # saved answers, old digests, or credentials from earlier versions.
            for source_id, encoded in db.execute("SELECT id,data FROM sources").fetchall():
                source = json.loads(encoded)
                if source.get("kind") in ("zhihu", "zhihu_author") and source.get("enabled"):
                    source["enabled"] = False
                    db.execute("UPDATE sources SET data=? WHERE id=?", (json.dumps(source, ensure_ascii=False), source_id))
            # Preserve 0.7 article conversations as named sessions, once per article.
            for (article_id,) in db.execute("SELECT DISTINCT item_id FROM discussions").fetchall():
                session_id = "article-" + str(article_id)
                if db.execute("SELECT 1 FROM assistant_sessions WHERE id=?", (session_id,)).fetchone():
                    continue
                old = db.execute("SELECT role,content,created_at FROM discussions WHERE item_id=? ORDER BY id", (article_id,)).fetchall()
                article = db.execute("SELECT data FROM items WHERE id=?", (article_id,)).fetchone()
                title = json.loads(article[0]).get("title", "历史文章对话") if article else "历史文章对话"
                db.execute("INSERT INTO assistant_sessions VALUES (?,?,?,?)", (session_id, str(title)[:80], old[0][2], old[-1][2]))
                db.executemany("INSERT INTO assistant_messages(session_id,role,content,created_at) VALUES (?,?,?,?)", [(session_id, role, content, date) for role, content, date in old])

    @staticmethod
    def _add_missing_sources(db, key, catalog):
        """Each catalog is offered once, including when a reader later removes a feed."""
        if db.execute("SELECT 1 FROM ui_state WHERE key=?", (key,)).fetchone():
            return
        from .sources import canonical_url

        identities = set()
        for (encoded,) in db.execute("SELECT data FROM sources"):
            source = json.loads(encoded)
            try:
                identities.add(canonical_url(source.get("url", "")).rstrip("/"))
            except ValueError:
                continue
        added = []
        for source in catalog:
            identity = canonical_url(source["url"]).rstrip("/")
            if identity in identities:
                continue
            data = dict(source, status="尚未获取", last_checked="")
            added.append(db.execute("INSERT INTO sources(data) VALUES (?)", (json.dumps(data, ensure_ascii=False),)).lastrowid)
            identities.add(identity)
        report = {"added_ids": added, "source_urls": [source["url"] for source in catalog]}
        db.execute("INSERT INTO ui_state(key,value) VALUES (?,?)", (key, json.dumps(report, ensure_ascii=False)))

    @contextmanager
    def _db(self):
        db = sqlite3.connect(self.path, timeout=20)
        try:
            db.execute("PRAGMA journal_mode=WAL")
            with db:
                yield db
        finally:
            db.close()

    @contextmanager
    def _edit_item(self, id_, *, required=True):
        """Read and save one item under a short lock; failed edits roll back."""
        with self._db() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT data FROM items WHERE id=?", (id_,)).fetchone()
            if row is None:
                if required:
                    raise ValueError("文章不存在")
                yield None
                return
            data = json.loads(row[0])
            yield data
            db.execute("UPDATE items SET data=? WHERE id=?", (json.dumps(data, ensure_ascii=False), id_))

    def get_settings(self):
        with self._db() as db:
            row = db.execute("SELECT data FROM settings WHERE id=1").fetchone()
        result = deepcopy(DEFAULT_SETTINGS)
        result.update(json.loads(row[0]))
        # Legacy settings may still contain 0/4/50. The application no longer
        # applies a daily generation cap; preserve the ledger, not the limit.
        result["daily_ai_calls"] = None
        return result

    def validate_settings(self, patch):
        """Return validated settings without changing credentials, files or registry."""
        allowed = set(DEFAULT_SETTINGS)
        unknown = set(patch) - allowed
        if unknown:
            raise ValueError("未知设置字段：" + ", ".join(sorted(unknown)))
        data = self.get_settings()
        data.update(patch)
        data["daily_ai_calls"] = None
        for key in ("morning_time", "evening_time"):
            if not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", str(data[key])):
                raise ValueError("推送时间必须为 HH:MM")
        if data["morning_time"] >= data["evening_time"]:
            raise ValueError("早报时间应早于晚报时间")
        for k, lo, hi in (("max_items", 3, 20),):
            if isinstance(data[k], bool) or not isinstance(data[k], int) or not lo <= data[k] <= hi:
                raise ValueError(f"{k} 范围应为 {lo}—{hi}")
        for k in ("schedule_enabled", "autostart", "close_to_tray", "ai_enabled", "prefer_english", "prefer_stories"):
            if not isinstance(data[k], bool):
                raise ValueError(f"{k} 必须为布尔值")
        for k in ("blocked_terms", "blocked_authors"):
            if not isinstance(data[k], list) or any(not isinstance(x, str) for x in data[k]):
                raise ValueError("屏蔽规则必须为文本列表")
            data[k] = [x.strip()[:120] for x in data[k][:100] if x.strip()]
        data["profile"] = str(data["profile"])[:5000]
        if data["ai_provider"] not in ("openai", "deepseek"):
            raise ValueError("请选择 OpenAI 或 DeepSeek 服务商")
        from .ai import is_text_model_candidate
        for model_key in ("openai_model", "deepseek_model"):
            if not isinstance(data[model_key], str):
                raise ValueError("模型名称必须为文本")
            data[model_key] = data[model_key].strip()
            if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:/-]{0,199}", data[model_key]):
                raise ValueError("模型名称不能为空，且只能包含字母、数字及 . _ : / -")
            if not is_text_model_candidate(data[model_key]):
                raise ValueError("该型号不适用于文字简报，请选择文本模型")
        return data

    def save_settings(self, patch):
        data = self.validate_settings(patch)
        with self._db() as db:
            db.execute("UPDATE settings SET data=? WHERE id=1", (json.dumps(data, ensure_ascii=False),))

    def get_ui_state(self, key, default=None):
        with self._db() as db:
            row = db.execute("SELECT value FROM ui_state WHERE key=?", (str(key),)).fetchone()
        return json.loads(row[0]) if row else default

    def set_ui_state(self, key, value):
        with self._db() as db:
            db.execute("INSERT OR REPLACE INTO ui_state(key,value) VALUES (?,?)", (str(key)[:120], json.dumps(value, ensure_ascii=False)))

    def list_assistant_sessions(self):
        with self._db() as db:
            rows = db.execute("SELECT id,title,created_at,updated_at FROM assistant_sessions ORDER BY updated_at DESC,rowid DESC").fetchall()
        return [dict(zip(("id", "title", "created_at", "updated_at"), row)) for row in rows]

    def create_assistant_session(self, title="新对话"):
        session = {"id": uuid.uuid4().hex, "title": str(title).strip()[:80] or "新对话", "created_at": now_iso(), "updated_at": now_iso()}
        with self._db() as db:
            db.execute("INSERT INTO assistant_sessions VALUES (?,?,?,?)", tuple(session.values()))
        return session

    def list_assistant_messages(self, session_id):
        with self._db() as db:
            rows = db.execute("SELECT role,content,created_at FROM assistant_messages WHERE session_id=? ORDER BY id", (session_id,)).fetchall()
        return [{"role": role, "content": content, "created_at": date} for role, content, date in rows]

    def add_assistant_message(self, session_id, role, content):
        if role not in ("user", "assistant", "system") or not isinstance(content, str) or not content.strip() or len(content) > 64000:
            raise ValueError("对话内容格式无效")
        with self._db() as db:
            session = db.execute("SELECT title FROM assistant_sessions WHERE id=?", (session_id,)).fetchone()
            if not session:
                raise ValueError("对话不存在")
            date = now_iso()
            first = role == "user" and not db.execute("SELECT 1 FROM assistant_messages WHERE session_id=? AND role='user'", (session_id,)).fetchone()
            title = " ".join(content.split())[:32] if first and session[0] == "新对话" else session[0]
            db.execute("INSERT INTO assistant_messages(session_id,role,content,created_at) VALUES (?,?,?,?)", (session_id, role, content, date))
            db.execute("UPDATE assistant_sessions SET title=?,updated_at=? WHERE id=?", (title, date, session_id))

    def list_sources(self):
        with self._db() as db:
            rows = db.execute("SELECT id,data FROM sources ORDER BY id").fetchall()
        return [dict(source, id=id_) for id_, data in rows if (source := json.loads(data)).get("kind") in SOURCE_KINDS]

    def upsert_source(self, source):
        data = dict(source)
        id_ = data.pop("id", None)
        if data.get("kind") not in SOURCE_KINDS or data.get("category") not in CATEGORIES:
            raise ValueError("信息源类型或分类无效")
        if not str(data.get("name", "")).strip() or not str(data.get("url", "")).strip():
            raise ValueError("名称和订阅地址不能为空")
        data["name"] = str(data["name"]).strip()[:160]
        data["url"] = str(data["url"]).strip()[:2000]
        if data["kind"] == "rss":
            from .sources import validate_url
            validate_url(data["url"])
        if data["kind"] == "bilibili":
            from .sources import BILIBILI_POPULAR
            if data["url"].rstrip("/") != BILIBILI_POPULAR:
                raise ValueError("B站来源请使用 https://www.bilibili.com/v/popular/all")
            data["url"] = BILIBILI_POPULAR
        if data["kind"] == "github":
            if data["url"].rstrip("/") != "https://github.com/trending":
                raise ValueError("GitHub 高星项目请使用 https://github.com/trending")
            data["url"] = "https://github.com/trending"
        data.setdefault("enabled", True)
        with self._db() as db:
            if id_:
                old = db.execute("SELECT data FROM sources WHERE id=?", (int(id_),)).fetchone()
                if not old:
                    raise ValueError("该信息源已删除")
                merged = json.loads(old[0])
                if merged.get("kind") not in SOURCE_KINDS:
                    raise ValueError("这个来源已停用，请添加新的信息源")
                old_url = merged["url"]
                merged.update(data)
                if merged["url"].rstrip("/") != old_url.rstrip("/"):
                    merged.pop("added", None)
                    merged.pop("reading", None)
                db.execute("UPDATE sources SET data=? WHERE id=?", (json.dumps(merged, ensure_ascii=False), int(id_)))
            else:
                data.setdefault("status", "尚未获取")
                data.setdefault("last_checked", "")
                id_ = db.execute("INSERT INTO sources(data) VALUES (?)", (json.dumps(data, ensure_ascii=False),)).lastrowid
        return int(id_)

    @contextmanager
    def source_batch(self):
        """Commit a group of completed feeds together, rolling back a bad feed alone."""
        with self._db() as db:
            db.execute("BEGIN IMMEDIATE")

            def save(source_id, rows, status):
                # SQLite can abort the entire transaction on a disk error.
                # Never resume in autocommit mode with earlier results lost.
                if not db.in_transaction:
                    raise sqlite3.OperationalError("订阅写入事务已中止")
                db.execute("SAVEPOINT feed")
                try:
                    self._put_items(db, rows)
                    db.execute("""UPDATE sources SET data=json_set(data, '$.status', ?, '$.last_checked', ?)
                                  WHERE id=?""", (status[:500], now_iso(), source_id))
                except Exception:
                    if db.in_transaction:
                        db.execute("ROLLBACK TO feed")
                    raise
                finally:
                    if db.in_transaction:
                        db.execute("RELEASE feed")

            yield save

    def update_source_status(self, id_, status):
        with self.source_batch() as save:
            save(id_, (), status)

    def delete_source(self, id):
        with self._db() as db:
            db.execute("DELETE FROM sources WHERE id=?", (int(id),))

    def put_items(self, items):
        if not items:
            return 0
        with self._db() as db:
            db.execute("BEGIN IMMEDIATE")
            return self._put_items(db, items)

    def _put_items(self, db, items):
        added = 0
        for item in items:
            data = dict(item)
            old = db.execute("SELECT data FROM items WHERE id=?", (data["id"],)).fetchone()
            if old is None and (data.get("platform") == "zhihu" or data.get("source_kind") in ("zhihu", "zhihu_author")):
                from .sources import canonical_url
                identity = canonical_url(data.get("url", ""))
                match = re.fullmatch(r"https://www\.zhihu\.com(/question/[0-9]{1,30}/answer/[0-9]{1,30})", identity)
                if match:
                    # Pre-0.10 search results may have retained sharing queries
                    # in their IDs. Keep that ID so digest/discussion references
                    # and user flags remain valid; expose it back to the caller.
                    aliases = db.execute("SELECT data FROM items WHERE json_extract(data, '$.url') LIKE ? ORDER BY rowid", ("%" + match.group(1) + "%",)).fetchall()
                    for candidate in aliases:
                        previous = json.loads(candidate[0])
                        if canonical_url(previous.get("url", "")) == identity:
                            old = candidate
                            data["id"] = item["id"] = previous["id"]
                            break
            if old:
                prior = json.loads(old[0])
                if data.get("source_kind") == "github" and (prior.get("ai_summary") or prior.get("saved")):
                    # Live star counts change on every request. Preserve the
                    # evidence and generated comments of an existing issue.
                    continue
                data = self._merge_author_material(prior, data)
                data["source_ids"] = list(dict.fromkeys(
                    [x for row in (prior, data) for x in [*row.get("source_ids", []), row.get("source_id")] if x is not None]
                ))
                # Reader flags and original fetch time survive re-fetches.
                for k in ("read", "saved", "feedback", "dismissed"):
                    if k in prior:
                        data[k] = prior[k]
                derived = ("ai_summary", "ai_appraisal", "ai_impact", "ai_translation", "translation_hash", "ai_title_translation", "ai_reason", "ai_category", "ai_attention", "ai_quality", "verification", "commentary", *SUMMARY_ATTEMPT_KEYS, *COMMENT_PREPARATION_KEYS)
                supplemental = ("article_content", "article_summary", "article_content_url", "article_content_scope", "content_fetch_status", "content_checked_at", "content_fetch_message")
                same_source = all((prior.get(k) or "") == (data.get(k) or "") for k in ("title", "url", "summary", "content"))
                old_body, new_body = prior.get("source_content") or "", data.get("source_content") or ""
                if same_source and old_body and not new_body and "(image credit:" in old_body.lower():
                    from .material_cleaning import clean_material
                    if clean_material(old_body, prior) == data.get("summary"):
                        old_body = ""
                if same_source and old_body != new_body:
                    # A re-fetch can restore only the suffix omitted by older feed readers.
                    prefix = old_body or prior.get("summary") or ""
                    same_source = (len(prefix) == (6000 if old_body else 1800)
                                   and len(new_body) > len(prefix) and new_body.startswith(prefix))
                # RSS refetches can now contain the same article minus old presentation
                # controls. Compare all material before preserving its existing comments.
                if (not same_source and any(k in prior for k in derived)
                        and all(prior.get(k) == data.get(k) for k in ("title", "url", "content"))):
                    from .material_cleaning import clean_material
                    before = prior.get("summary") or ""
                    after = data.get("summary") or ""
                    old_full = clean_material(old_body or before, prior)
                    old_preview = clean_material(before, prior)
                    same_source = (bool(old_full) and old_full == (new_body or after)
                                   and (old_preview == after or
                                        (before == old_body[:1800] and after == old_full[:1800])))
                    if not old_body and len(before) == 1800 and old_preview:
                        same_source = (new_body or after).startswith(old_preview) and after.startswith(old_preview)
                    if same_source and prior.get("ai_translation"):
                        from .reading_policy import cached_translation, translation_fields, translation_source
                        source = translation_source(prior)
                        translation = cached_translation(prior, source)
                        if translation:
                            prior.update(translation_fields(source, translation))
                if same_source:
                    # A title-only RSS response is not a deletion of the body
                    # separately obtained from the article's public page.
                    for key in supplemental:
                        if key in prior:
                            data.setdefault(key, prior[key])
                else:
                    # Changed source material must take precedence over an old
                    # page snapshot and its conclusions.
                    for key in supplemental:
                        # Author snapshots may include fresh full text in this
                        # same fetch; never keep an earlier page's supplement.
                        if item.get("source_kind") == "zhihu_author" and key in item:
                            data[key] = item[key]
                        else:
                            data.pop(key, None)
                same_material = same_source and all((prior.get(k) or "") == (data.get(k) or "") for k in ("article_content", "article_summary"))
                if same_material:
                    for k in derived:
                        if k in prior: data[k] = prior[k]
                else:
                    for k in derived: data.pop(k, None)
                data["first_seen"] = prior.get("first_seen", prior["fetched_at"])
            else:
                added += 1
                data["first_seen"] = data["fetched_at"]
                data.setdefault("source_ids", [data["source_id"]] if data.get("source_id") is not None else [])
            for k in ("read", "saved", "dismissed"):
                data.setdefault(k, False)
            data.setdefault("feedback", "")
            db.execute("INSERT OR REPLACE INTO items VALUES (?,?,?)", (data["id"], json.dumps(data, ensure_ascii=False), data["fetched_at"]))
        return added

    @staticmethod
    def _merge_author_material(prior, incoming):
        """Keep an author's original answer when keyword search returns an excerpt."""
        old_author = prior.get("platform") == "zhihu" and bool(prior.get("author_id"))
        new_author = incoming.get("source_kind") == "zhihu_author" and bool(incoming.get("author_id"))
        if not old_author and not new_author:
            return incoming
        data = dict(prior, **incoming)
        if old_author and not new_author:
            # Search attribution is retained in source_ids, not as a replacement
            # for the subscribed author's identity, dates and original wording.
            data = dict(prior, fetched_at=incoming["fetched_at"])
            data["source_ids"] = list(dict.fromkeys([*prior.get("source_ids", []), *incoming.get("source_ids", []), incoming.get("source_id")]))
            if not prior.get("zhihu_content_complete"):
                old_text = str(prior.get("source_content") or prior.get("content") or "")
                new_text = str(incoming.get("source_content") or incoming.get("content") or "")
                if len(new_text) > len(old_text):
                    data["source_content"] = new_text
            return data
        if old_author and prior["author_id"] != incoming["author_id"]:
            raise ValueError("同一回答的作者标识不一致，未覆盖历史内容")
        # A fresh full snapshot is authoritative even when the author shortens
        # an answer. A same-version preview must not erase a cached full answer.
        changed_version = bool(incoming.get("updated_at")) and incoming.get("updated_at") != prior.get("updated_at")
        if incoming.get("zhihu_content_complete") or changed_version:
            for key in ("source_content", "content", "article_content", "article_summary"):
                if key not in incoming:
                    data.pop(key, None)
        if not incoming.get("zhihu_content_complete") and not changed_version:
            old_text = str(prior.get("source_content") or prior.get("content") or "")
            new_text = str(incoming.get("source_content") or incoming.get("content") or "")
            if len(old_text) > len(new_text):
                for key in ("source_content", "content", "summary", "article_content", "article_summary", "content_scope", "evidence_label", "zhihu_content_complete", "source_content_trimmed"):
                    if key in prior:
                        data[key] = prior[key]
        return data

    def update_article_content(self, id_, patch, *, local_extract=False, expected_item=None, supplement=False):
        """Update only retrieved reading material, never reader flags or identity."""
        allowed = {"article_content", "article_summary", "article_content_url", "article_content_scope", "content_fetch_status", "content_checked_at", "content_fetch_message"}
        if set(patch) - allowed:
            raise ValueError("未知文章正文属性")
        if local_extract and (set(patch) != {"article_summary"} or expected_item is None):
            raise ValueError("本地摘录必须提供对应来源快照")
        with self._edit_item(id_, required=False) as data:
            if data is None:
                return None
            self._check_summary_snapshot(data, expected_item)
            changed = not local_extract and any(k in patch and (patch[k] or "") != (data.get(k) or "") for k in ("article_content", "article_summary"))
            data.update(patch)
            if changed:
                # A linked page fills out the same RSS story. Preserve its discussion,
                # but discard summaries and translations of the old teaser.
                for key in ("ai_summary", "ai_impact", "ai_translation", "translation_hash", "verification", *SUMMARY_ATTEMPT_KEYS):
                    data.pop(key, None)
                if not supplement:
                    for key in ("ai_appraisal", "ai_reason", "ai_category", "ai_attention", "ai_quality", "commentary", *COMMENT_PREPARATION_KEYS):
                        data.pop(key, None)
        return data

    def get_item(self, id):
        with self._db() as db:
            row = db.execute("SELECT data FROM items WHERE id=?", (id,)).fetchone()
        return json.loads(row[0]) if row else None

    def list_items(self, limit=100, category="", saved_only=False, digest_id=None):
        limit = max(0, int(limit))
        if not limit:
            return []
        clauses = ["1 = 1"] if saved_only else ["COALESCE(json_extract(data, '$.dismissed'), 0) = 0"]
        parameters = []
        if category:
            clauses.append("json_extract(data, '$.category') = ?")
            parameters.append(category)
        if saved_only:
            clauses.append("json_extract(data, '$.saved') = 1")
        condition = " AND ".join(clauses)
        with self._db() as db:
            if digest_id:
                digest_row = db.execute("SELECT data FROM digests WHERE id=?", (digest_id,)).fetchone()
                ids = json.loads(digest_row[0]).get("item_ids", []) if digest_row else []
                data = []
                # Digests are small ordered ID lists, independent of the latest-feed window.
                for id_ in ids:
                    row = db.execute("SELECT data FROM items WHERE id=? AND " + condition, (id_, *parameters)).fetchone()
                    if row:
                        data.append(json.loads(row[0]))
                    if len(data) >= limit:
                        break
                return data
            # Filter the full collection before applying the requested display limit.
            rows = db.execute("SELECT data FROM items WHERE " + condition + " ORDER BY fetched_at DESC, rowid DESC LIMIT ?", (*parameters, min(limit, 5000))).fetchall()
        return [json.loads(x[0]) for x in rows]

    def all_items(self, limit=1500):
        with self._db() as db:
            rows = db.execute("SELECT data FROM items ORDER BY fetched_at DESC LIMIT ?", (int(limit),)).fetchall()
        return [json.loads(x[0]) for x in rows]

    def items_by_ids(self, ids):
        """Load every current candidate with its persisted flags, independently of feed size."""
        with self._db() as db:
            return self._items_by_ids(db, dict.fromkeys(ids))

    @staticmethod
    def _items_by_ids(db, ids):
        rows = db.execute("SELECT i.data FROM json_each(?) ref CROSS JOIN items i ON i.id=ref.value ORDER BY ref.key",
                          (json.dumps(list(ids)),))
        return [json.loads(data) for data, in rows]

    def dismissed_article_keys(self):
        """All deletion identities, including older records outside the feed window."""
        from .sources import canonical_url
        ids, urls = set(), set()
        with self._db() as db:
            rows = db.execute("""SELECT id,json_extract(data, '$.source_article_id'),json_extract(data, '$.url')
                FROM items WHERE json_extract(data, '$.dismissed') = 1""").fetchall()
        for id_, source_id, url in rows:
            ids.add(id_)
            if source_id:
                ids.add(str(source_id))
            if url:
                try:
                    urls.add(canonical_url(url))
                except ValueError:
                    pass
        return ids, urls

    def cleanup_legacy_briefs(self, *, dry_run=False):
        """Apply the user's one-time history cleanup, without losing dedupe tombstones.

        The caller stops background writers and backs up the database before applying.
        This is deliberately not a startup migration: future source-only items stay
        available until the user explicitly chooses another cleanup policy.
        """
        from .appraisal import has_complete_appraisal
        from .material_cleaning import clean_material
        from .reading_policy import brief_length

        with self._db() as db:
            db.execute("BEGIN" if dry_run else "BEGIN IMMEDIATE")
            existing = db.execute("SELECT value FROM ui_state WHERE key=?", (LEGACY_CLEANUP_KEY,)).fetchone()
            if existing:
                return dict(json.loads(existing[0]), applied=False, already_applied=True)
            items = {id_: json.loads(encoded) for id_, encoded in db.execute("SELECT id,data FROM items ORDER BY rowid")}
            digests = [(id_, json.loads(encoded)) for id_, encoded in db.execute("SELECT id,data FROM digests ORDER BY rowid")]
            published = {id_ for _, digest in digests for id_ in digest.get("item_ids", [])}
            compliant, removed, saved_removed = set(), [], 0
            for id_, item in items.items():
                body = clean_material(item.get("ai_summary"), item)
                # The request specifies a minimum, not a maximum. Public comments,
                # source text and whitespace do not fill either requirement.
                if brief_length(body) >= 1000 and has_complete_appraisal(item.get("ai_appraisal")):
                    compliant.add(id_)
                    continue
                if not item.get("dismissed") or item.get("saved"):
                    removed.append(id_)
                    saved_removed += bool(item.get("saved"))
                    item.update(dismissed=True, saved=False)
                    if not dry_run:
                        db.execute("UPDATE items SET data=? WHERE id=?", (json.dumps(item, ensure_ascii=False), id_))

            updated, hidden = [], []
            for id_, digest in digests:
                if digest.get("deleted"):
                    continue
                refs = digest.get("item_ids", [])
                visible = list(dict.fromkeys(ref for ref in refs if ref in items and not items[ref].get("dismissed")))
                if not visible:
                    digest["deleted"] = True
                    hidden.append(id_)
                if not visible or len(visible) != len(refs):
                    # Keep item_ids: refresh uses every historical reference to
                    # recognize URLs and source_article_id aliases after deletion.
                    digest.update(visible_item_count=len(visible),
                                  summary=f"清理后保留 {len(visible)} 条符合标准的简报。",
                                  ai_comments_ready=len(visible), ai_comments_failed=0,
                                  ai_comments_disabled=0,
                                  commentary_items=sum(bool((items[ref].get("commentary") or {}).get("entries")) for ref in visible))
                    updated.append(id_)
                    if not dry_run:
                        db.execute("UPDATE digests SET data=? WHERE id=?", (json.dumps(digest, ensure_ascii=False), id_))
            published_removed = sum(id_ in published for id_ in removed)
            report = dict(cleanup_key=LEGACY_CLEANUP_KEY, applied=not dry_run, already_applied=False,
                          items_examined=len(items), compliant_count=len(compliant),
                          noncompliant_count=len(items) - len(compliant),
                          removed_count=len(removed), published_removed=published_removed,
                          candidate_removed=len(removed) - published_removed, saved_removed=saved_removed,
                          removed_ids=removed, updated_digest_ids=updated, hidden_digest_ids=hidden)
            if not dry_run:
                db.execute("INSERT INTO ui_state(key,value) VALUES (?,?)", (LEGACY_CLEANUP_KEY, json.dumps(report, ensure_ascii=False)))
            return report

    def saved_count(self):
        with self._db() as db:
            return db.execute("SELECT COUNT(*) FROM items WHERE json_extract(data, '$.saved') = 1").fetchone()[0]

    def _readable(self, iid, data):
        """Keep one fingerprint and verdict per published ID, never the article text."""
        stamp = hashlib.sha256(data).digest()
        prior = self._readability.get(iid)
        if prior and prior[0] == stamp:
            return prior[1]
        valid = not content_issue(json.loads(data))
        self._readability[iid] = stamp, valid
        return valid

    def brief_page(self, limit=60, offset=0, category="", digest_id=None, shuffle_seed="", content_only=False,
                   *, live_digest=None):
        """One snapshot for the page, ordered reading IDs and unfiltered count.

        CROSS JOIN keeps published IDs on the outside of the lookup. Otherwise
        SQLite can run expensive text checks on the entire candidate pool.
        """
        # A burst can commit several entries before Qt paints the first one.
        # Limit only this edition's references to the last displayed snapshot.
        digest_data = "d.data"
        snapshot_params = ()
        if live_digest:
            digest_data = "CASE WHEN d.id = ? THEN ? ELSE d.data END"
            snapshot_params = (live_digest["id"], json.dumps({"item_ids": live_digest["item_ids"]}))
        params = list(snapshot_params)
        digest_filter = "COALESCE(json_extract(d.data, '$.deleted'), 0) = 0"
        if digest_id is not None:
            digest_filter += " AND d.id = ?"
            params.append(digest_id)
        ready = "brief_content_ready(i.id, CAST(i.data AS BLOB))" if content_only else "1"
        query = f"""WITH ranked_refs AS (
          SELECT e.value AS item_id, d.created_at AS brief_created_at,
                 d.rowid AS digest_sequence, CAST(e.key AS INTEGER) AS item_position,
                 ROW_NUMBER() OVER (PARTITION BY e.value ORDER BY d.created_at DESC,
                   d.rowid DESC, CAST(e.key AS INTEGER) ASC) AS position_rank
          FROM digests AS d, json_each({digest_data}, '$.item_ids') AS e
          WHERE {digest_filter}
        )
        SELECT i.id, r.brief_created_at, {ready}, r.digest_sequence, r.item_position
        FROM ranked_refs AS r CROSS JOIN items AS i ON i.id = r.item_id
        WHERE r.position_rank = 1 AND COALESCE(json_extract(i.data, '$.dismissed'), 0) = 0"""
        if category in READING_LABELS.values():
            query += " AND json_extract(i.data, '$.reading') = ?"
            params.append(next(key for key, label in READING_LABELS.items() if label == category))
        elif category:
            query += " AND COALESCE(NULLIF(json_extract(i.data, '$.ai_category'), ''), json_extract(i.data, '$.category')) = ?"
            params.append(category)
        query += " ORDER BY brief_created_at DESC, digest_sequence DESC, item_position ASC, id ASC"
        with self._db() as db:
            db.execute("BEGIN")
            if content_only:
                db.create_function("brief_content_ready", 2, self._readable, deterministic=True)
            rows = db.execute(query, params).fetchall()
            dates = {iid: stamp for iid, stamp, valid, _, _ in rows if valid}
            # Only shuffle what existed at the click. Subsequent publications
            # stay in delivery order, even after reopening a shuffled feed.
            pinned = {}
            boundary = re.fullmatch(r"(\d+):(\d+):[0-9a-f]{32}", shuffle_seed or "")
            if boundary:
                seq, previous_count = map(int, boundary.groups())
                added = db.execute(f"SELECT json_array_length({digest_data}, '$.item_ids') - ? "
                                   "FROM digests d WHERE rowid=?",
                                   (*snapshot_params, previous_count, seq)).fetchone()
                extra = (added[0] or 0) if added else 0
                pinned = {iid: None for iid, _, valid, n, pos in rows
                          if valid and (n > seq or (n == seq and pos < extra))}
            ids = list(pinned) + self.shuffled_ids((iid for iid in dates if iid not in pinned), shuffle_seed)
            start = max(0, int(offset))
            page = ids[start:start + max(0, int(limit))]
            items = self._items_by_ids(db, page) if page else []
        for item in items:
            item["brief_created_at"] = dates[item["id"]]
        return items, ids, len(rows)

    def shuffle_boundary(self, live_digest=None):
        with self._db() as db:
            row = db.execute("SELECT rowid,id,json_array_length(data, '$.item_ids') "
                             "FROM digests ORDER BY rowid DESC LIMIT 1").fetchone()
        if not row:
            return "0:0"
        seq, issue_id, count = row
        if live_digest and live_digest["id"] == issue_id:
            count = len(live_digest["item_ids"])
        return f"{seq}:{count or 0}"

    @staticmethod
    def shuffled_ids(ids, seed):
        if not isinstance(seed, str) or not seed:
            return list(ids)
        prefix = (seed[:128] + "\n").encode()
        return sorted(ids, key=lambda iid: (hashlib.sha256(prefix + iid.encode()).digest(), iid))

    def list_brief_items(self, limit=60, offset=0, category="", digest_id=None, shuffle_seed="", content_only=False):
        return self.brief_page(limit, offset, category, digest_id, shuffle_seed, content_only)[0]

    def count_brief_items(self, category="", digest_id=None, content_only=False):
        return len(self.brief_page(0, category=category, digest_id=digest_id, content_only=content_only)[1])

    def set_item_flags(self, id, **flags):
        allowed = {"read", "saved", "feedback", "dismissed"}
        if set(flags) - allowed:
            raise ValueError("无效的阅读状态")
        with self._edit_item(id, required=False) as item:
            if item is None:
                return
            for key, value in flags.items():
                item[key] = str(value)[:100] if key == "feedback" else bool(value)

    @staticmethod
    def _check_summary_snapshot(data, expected_item):
        if expected_item is not None and any(data.get(k) != expected_item.get(k) for k in SUMMARY_SNAPSHOT_KEYS):
            raise ValueError("文章内容已更新，请重新整理简报")

    def record_summary_attempt(self, id_, status, expected_item=None):
        if status not in ("pending", "failed", "local"):
            raise ValueError("无效的整理状态")
        with self._edit_item(id_) as data:
            self._check_summary_snapshot(data, expected_item)
            data.update(summary_edit_status=status, summary_edit_checked_at=now_iso())
        return data

    def save_translation(self, id_, source, translation, expected_item):
        from .reading_policy import translation_fields, english_original
        if not source or english_original(expected_item) != source:
            raise ValueError("待译原文已变化")
        with self._edit_item(id_) as data:
            self._check_summary_snapshot(data, expected_item)
            data.update(translation_fields(source, translation))
        return data

    def update_item_ai(self, id_, summary, category, attention="知道就好", quality="正常", appraisal="", *, expected_item=None, edited=False, preserve_comments=False, translation="", title_translation="", impact=None):
        # Parse/clean model and source text before taking the short write lock.
        # The snapshot check below rejects a source edit during that work.
        from .appraisal import clean_generated_appraisal, preparation_state
        source_snapshot = expected_item if expected_item is not None else self.get_item(id_)
        appraisal = clean_generated_appraisal(appraisal)
        comment_state = preparation_state(appraisal)
        if edited:
            from .reading_policy import has_complete_brief
            if not has_complete_brief(summary, source_snapshot) or (not preserve_comments and comment_state["ai_comments_status"] != "ready"):
                raise ValueError("正文与评论尚未完整生成")
        if translation:
            from .reading_policy import translation_fields, english_original
            translated = translation_fields(english_original(source_snapshot), translation)
        with self._edit_item(id_, required=expected_item is not None) as data:
            if data is None:
                return None
            self._check_summary_snapshot(data, source_snapshot)
            data.update(ai_summary=summary, ai_category=category)
            if edited:
                for field in ("ai_attention", "ai_quality", "ai_reason", "ai_impact"):
                    data.pop(field, None)
                if impact:
                    data["ai_impact"] = impact
            else:
                data.update(ai_attention=attention, ai_quality=quality)
            if translation:
                data.update(translated)
                if title_translation:
                    data["ai_title_translation"] = title_translation
            if not preserve_comments:
                data.update(ai_appraisal=appraisal, **comment_state,
                            ai_comments_prepared_at=now_iso(), ai_appraisal_at=now_iso())
            if edited:
                data.update(summary_edit_status="ready", summary_edit_checked_at=now_iso(), summary_edit_version=2)
        return data

    def save_appraisal(self, id_, appraisal, expected_item=None):
        if not isinstance(appraisal, str) or not appraisal.strip() or len(appraisal) > 1200:
            raise ValueError("评议格式无效")
        from .appraisal import clean_appraisal, preparation_state
        appraisal = clean_appraisal(appraisal)
        if not appraisal:
            raise ValueError("评议没有可采用的具体内容")
        comment_state = preparation_state(appraisal)
        with self._edit_item(id_) as data:
            if expected_item and any(data.get(k) != expected_item.get(k) for k in (
                "title", "summary", "ai_summary", "ai_appraisal", "article_content", "source_content",
                "content", "article_summary", "published_at", "source_name", "url", "content_scope",
            )):
                raise ValueError("文章内容已更新，请重新生成评议")
            data["ai_appraisal"] = appraisal.strip()
            data.update(comment_state, ai_comments_prepared_at=now_iso(), ai_appraisal_at=now_iso())

    def set_ai_comments_state(self, id_, status, message="", *, expected_item=None):
        if status not in ("ready", "failed", "disabled"):
            raise ValueError("未知评论准备状态")
        from .appraisal import has_complete_appraisal
        with self._edit_item(id_) as data:
            self._check_summary_snapshot(data, expected_item)
            if status == "ready" and not has_complete_appraisal(data.get("ai_appraisal")):
                raise ValueError("评论尚未准备完整")
            data.update(ai_comments_status=status, ai_comments_message=str(message)[:180], ai_comments_prepared_at=now_iso())
        return data

    def save_commentary(self, id_, commentary, expected_item=None):
        with self._edit_item(id_) as data:
            if expected_item and any(data.get(k) != expected_item.get(k) for k in ("title", "summary")):
                raise ValueError("文章已更新，请重新查找评论")
            data["commentary"] = commentary

    def save_digest(self, digest):
        with self._db() as db:
            db.execute("INSERT OR REPLACE INTO digests VALUES (?,?,?,?)", (digest["id"], json.dumps(digest, ensure_ascii=False), digest["created_at"], digest.get("slot_key", "")))
            if digest.get("slot_key"):
                # Hand off the durable claim to the issue in the same transaction.
                db.execute("DELETE FROM refresh_locks WHERE slot_key=?", (digest["slot_key"],))

    def save_live_digest(self, digest, new_item=None):
        """Advance one issue in place, without undoing a concurrent edit or deletion."""
        with self._db() as db:
            db.execute("BEGIN IMMEDIATE")
            if new_item is not None:
                row = db.execute("SELECT data FROM items WHERE id=?", (new_item["id"],)).fetchone()
                if not row or (current := json.loads(row[0])).get("dismissed"):
                    return False
                try:
                    self._check_summary_snapshot(current, new_item)
                except ValueError:
                    return False
            return db.execute("""INSERT INTO digests VALUES (?,?,?,?)
                ON CONFLICT(id) DO UPDATE SET data=excluded.data
                WHERE COALESCE(json_extract(digests.data, '$.deleted'),0)=0""",
                (digest["id"], json.dumps(digest, ensure_ascii=False), digest["created_at"], digest.get("slot_key", ""))).rowcount == 1

    def list_digests(self, limit=30, include_deleted=False):
        with self._db() as db:
            condition = "" if include_deleted else " WHERE COALESCE(json_extract(data, '$.deleted'),0) = 0"
            sql = "SELECT data FROM digests" + condition + " ORDER BY created_at DESC,rowid DESC"
            params = () if limit is None else (max(0, int(limit)),)
            if limit is not None:
                sql += " LIMIT ?"
            rows = db.execute(sql, params).fetchall()
        return [json.loads(x[0]) for x in rows]

    def set_digest_deleted(self, id, deleted=True):
        with self._db() as db:
            if not db.execute("UPDATE digests SET data=json_set(data, '$.deleted', json(?)) WHERE id=?",
                              (json.dumps(bool(deleted)), id)).rowcount:
                raise ValueError("简报不存在")

    def get_digest(self, id):
        with self._db() as db:
            row = db.execute("SELECT data FROM digests WHERE id=?", (id,)).fetchone()
        return json.loads(row[0]) if row else None

    def completed_slots(self):
        with self._db() as db:
            rows = db.execute("SELECT data FROM digests WHERE slot_key != ''").fetchall()
        return {d["slot_key"] for d in (json.loads(x[0]) for x in rows) if d["status"] in ("ready", "partial")}

    def attempted_slots(self):
        """Failed, hidden and interrupted editions also consume their automatic run."""
        with self._db() as db:
            return {key for key, in db.execute("""SELECT slot_key FROM digests WHERE slot_key != ''
                UNION SELECT slot_key FROM refresh_locks""")}

    def slot_digest(self, slot_key):
        with self._db() as db:
            row = db.execute("""SELECT data FROM digests WHERE slot_key=?
                ORDER BY created_at DESC, rowid DESC LIMIT 1""", (slot_key,)).fetchone()
        return json.loads(row[0]) if row else None

    def acquire_slot(self, slot_key):
        """Commit before networking. A crash must not reopen the same paid run."""
        if not slot_key: return True
        with self._db() as db:
            return db.execute("""INSERT INTO refresh_locks(slot_key, created_at)
                SELECT ?, ? WHERE NOT EXISTS (SELECT 1 FROM digests WHERE slot_key=?)
                ON CONFLICT(slot_key) DO NOTHING""", (slot_key, now_iso(), slot_key)).rowcount == 1

    def release_slot(self, slot_key):
        with self._db() as db:
            db.execute("DELETE FROM refresh_locks WHERE slot_key=?", (slot_key,))

    def reserve_ai_call(self, cap=None):
        """Record a request; cap is ignored for callers from older versions."""
        day = datetime.now(SHANGHAI).date().isoformat()
        with self._db() as db:
            db.execute("BEGIN IMMEDIATE")
            id_ = uuid.uuid4().hex
            db.execute("INSERT INTO ai_calls VALUES (?,?,?,?)", (id_, day, "started", None))
            return id_

    def finish_ai_call(self, id_, status, usage=None):
        with self._db() as db:
            db.execute("UPDATE ai_calls SET status=?,usage=? WHERE id=?", (status, json.dumps(usage) if usage is not None else None, id_))

    def stats(self):
        with self._db() as db:
            total, unread, saved = db.execute("""SELECT
                COALESCE(SUM(CASE WHEN COALESCE(json_extract(data, '$.dismissed'),0)=0 THEN 1 ELSE 0 END),0),
                COALESCE(SUM(CASE WHEN COALESCE(json_extract(data, '$.dismissed'),0)=0 AND COALESCE(json_extract(data, '$.read'),0)=0 THEN 1 ELSE 0 END),0),
                COALESCE(SUM(CASE WHEN json_extract(data, '$.saved')=1 THEN 1 ELSE 0 END),0)
                FROM items""").fetchone()
            calls = db.execute("SELECT COUNT(*) FROM ai_calls WHERE day=?", (datetime.now(SHANGHAI).date().isoformat(),)).fetchone()[0]
        return {"total": total, "unread": unread, "saved": saved, "ai_calls_today": calls}
