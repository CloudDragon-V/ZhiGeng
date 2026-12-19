"""Retrieve attributable discussion and coverage; never manufacture opinions."""
from __future__ import annotations

from datetime import datetime, timedelta
import json
import re
import time
from urllib.parse import urlencode, urlsplit
import xml.etree.ElementTree as ET

from .sources import SourceError, canonical_url, fetch_bytes, parse_date, plain_text, validate_url
from .store import SHANGHAI, now_iso

MAX_ENTRIES = 8
NETWORK_TIMEOUT = 6
SEARCH_BUDGET = 35
COMMENTARY_MATCH_VERSION = 2
COMMENT_MARKERS = ("评论", "解读", "分析", "深度", "观察", "观点", "社论", "如何看", "为什么", "意味着", "为何", "何时", "启示", "复盘", "如何理解")
RESPONSE_MARKERS = ("回应", "认为", "表示", "直言", "坦言", "谈", "称：", "称:")
STOPWORDS = ("最新", "消息", "报道", "关于", "今日", "目前", "正式", "中国", "全球", "如何", "评论", "分析", "解读", "认为", "表示", "回应", "问题", "发展", "成功", "ceo", "董事长", "总裁", "发布", "谈")
APPOINTMENT_WORDS = ("省委书记", "市委书记", "县委书记", "区委书记", "省委常委", "市委常委", "县委常委", "区委常委",
                     "副书记", "书记", "省长", "市长", "县长", "区长", "主任", "当选", "任命", "担任", "出任", "任职", "中共")


def _normalize(text):
    return re.sub(r"[^a-z0-9\u4e00-\u9fff]", "", str(text).lower())


def _tokens(text):
    text = str(text).lower()
    for word in (*APPOINTMENT_WORDS, *STOPWORDS):
        text = text.replace(word, " ")
    words = set(re.findall(r"[a-z][a-z0-9.+-]*|\d{2,}", text))
    for run in re.findall(r"[\u4e00-\u9fff]+", text):
        words.update(run[i:i + 2] for i in range(len(run) - 1))
    return words


def related(title, candidate_title):
    """Require topic overlap in the title, not merely boilerplate in a snippet."""
    core = re.split(r"[：:｜|]", str(title), maxsplit=1)[0]
    # Match the event before a long subtitle; boilerplate career/appointment
    # terms never stand in for the named person, place or actual event.
    if len(_normalize(core)) < 10:
        core = title
    anchors = _tokens(core)
    matches = anchors & _tokens(candidate_title)
    if not anchors:
        return False
    latin_matches = [s for s in matches if re.match(r"[a-z]", s)]
    coverage = len(matches) / len(anchors)
    return (len(matches) >= 3 and coverage >= .40) or (len(latin_matches) >= 1 and len(matches) >= 2 and coverage >= .50)


def search_query(item):
    title = plain_text(item.get("title", ""), 300)
    # Headlines often put the actor and event before a colon. Keep that event,
    # without inventing keywords or sending the user's profile/article body.
    segments = re.split(r"[：:｜|]", title)
    if len(segments) > 1 and len(_normalize(segments[0])) >= 10:
        title = segments[0]
    versions = re.findall(r"(?:JEP|JDK)\s*\d+", title, re.I)
    if len(versions) >= 2:
        return " ".join(versions)
    title = title.replace("中国", " ").replace("我国", " ")
    title = re.sub(r"([A-Za-z])(?=[\u4e00-\u9fff])|([\u4e00-\u9fff])(?=[A-Za-z])", r"\1\2 ", title)
    title = re.sub(r"CEO|董事长|总裁|官宣|宣布|成功|正式|结束|暴露|事件|功能|在|谈|与|中|：|，", " ", title)
    title = re.sub(r"[^\w\u4e00-\u9fff ]", " ", title)
    words = [word for word in title.split() if word not in ("中国", "我国", "发布", "发射")]
    return " ".join(words[:5])[:65]


def _conflicting_identifier(title, candidate):
    # Two launch IDs or two JEP/JDK versions are different events even when
    # every surrounding word is identical. Do not collapse the identifier.
    patterns = (r"遥感[零〇一二三四五六七八九十百\d]+号(?:[\d-]+)?", r"jep\s*\d+", r"jdk\s*\d+", r"gpt[- ]?\d+(?:\.\d+)*")
    for pattern in patterns:
        original = {_normalize(x) for x in re.findall(pattern, title.lower())}
        other = {_normalize(x) for x in re.findall(pattern, candidate.lower())}
        if original and other and original.isdisjoint(other):
            return True
    return False


def classify_entry(title, url):
    host = (urlsplit(url).hostname or "").lower()
    if any(marker in title for marker in COMMENT_MARKERS):
        return "媒体解读"
    if any(marker in title for marker in RESPONSE_MARKERS):
        return "当事方表态"
    return "相关报道"


def _entry(title, url, summary="", source="", author="", published="", kind=""):
    validate_url(url)
    title = plain_text(title, 300)
    if not title:
        raise ValueError("缺少标题")
    summary = plain_text(summary, 450)
    # Google News descriptions usually repeat the linked headline + publisher.
    # An empty excerpt is preferable to pretending this is a full comment.
    if _normalize(summary) in (_normalize(title), _normalize(title + source)):
        summary = ""
    return {"title": title, "author": plain_text(author, 100),
            "source": plain_text(source, 160) or (urlsplit(url).hostname or ""),
            "summary": summary, "url": url, "published_at": parse_date(published),
            "kind": kind or classify_entry(title, url)}


def parse_news_rss(data):
    if b"<!ENTITY" in data.upper() or b"<!DOCTYPE" in data.upper():
        raise SourceError("评论检索返回无效 XML")
    try:
        root = ET.fromstring(data)
    except ET.ParseError:
        raise SourceError("评论检索暂不可用") from None
    if root.tag.split("}")[-1].lower() != "rss":
        raise SourceError("评论检索未返回订阅结果")
    result = []
    for row in root.findall(".//item")[:40]:
        source = row.findtext("source", "")
        title = row.findtext("title", "")
        if source and title.endswith(" - " + source):
            title = title[:-(len(source) + 3)]
        try:
            result.append(_entry(title, row.findtext("link", ""), row.findtext("description", ""), source,
                                 row.findtext("author", ""), row.findtext("pubDate", "")))
        except ValueError:
            continue
    return result


def search_news(item, timeout=NETWORK_TIMEOUT):
    query = search_query(item)
    published = parse_date(item.get("published_at"))
    anchor = datetime.fromisoformat(published) if published else datetime.now(SHANGHAI)
    query += " after:" + (anchor - timedelta(days=60)).date().isoformat()
    query += " before:" + (datetime.now(SHANGHAI) + timedelta(days=1)).date().isoformat()
    endpoint = "https://news.google.com/rss/search?" + urlencode({"q": query, "hl": "zh-CN", "gl": "CN", "ceid": "CN:zh-Hans"})
    return parse_news_rss(fetch_bytes(endpoint, timeout=timeout))


def search_bilibili(item, timeout=NETWORK_TIMEOUT):
    aid = str(item.get("platform_id", ""))
    if not aid.isdigit():
        raise SourceError("视频编号不可用")
    endpoint = "https://api.bilibili.com/x/v2/reply?" + urlencode({"type": 1, "oid": aid, "sort": 2, "pn": 1, "ps": 5})
    payload = json.loads(fetch_bytes(endpoint, headers={"User-Agent": "Mozilla/5.0", "Referer": "https://www.bilibili.com/"}, timeout=timeout))
    if not isinstance(payload, dict) or payload.get("code") != 0:
        raise SourceError("B站评论暂不可用")
    data = payload.get("data") or {}
    rows = data.get("replies") or []
    if not isinstance(rows, list):
        raise SourceError("B站评论结果格式异常")
    result = []
    for row in rows[:8]:
        if not isinstance(row, dict):
            continue
        rpid = str(row.get("rpid", ""))
        content = row.get("content") or {}
        member = row.get("member") or {}
        if not rpid.isdigit() or not isinstance(content, dict) or not isinstance(member, dict):
            continue
        author = plain_text(member.get("uname", ""), 100)
        message = plain_text(content.get("message", ""), 450)
        if not message:
            continue
        result.append(_entry("热评 · " + (author or "B站用户"), item["url"].split("#")[0] + "#reply" + rpid,
                             message, "哔哩哔哩", author, row.get("ctime", ""), "B站评论"))
    return result


def select_entries(item, rows):
    chosen = []
    seen_urls = set()
    seen_titles = {_normalize(item.get("title", ""))}
    original_url = item.get("url", "")
    if original_url:
        try:
            seen_urls.add(canonical_url(original_url))
        except ValueError:
            pass
    published = parse_date(item.get("published_at"))
    anchor = datetime.fromisoformat(published) if published else datetime.now(SHANGHAI)
    now = datetime.now(SHANGHAI)
    scored = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        if item.get("platform") == "bilibili" and row.get("kind") == "B站评论":
            # Comments belong to this exact video; different reply anchors must
            # not be canonicalized into a single article URL.
            video_url = item.get("url", "").split("#")[0]
            candidate_url = row.get("url", "")
            if not isinstance(candidate_url, str) or not re.fullmatch(re.escape(video_url) + r"#reply\d+", candidate_url):
                continue
            try:
                normalized = _entry(row.get("title", ""), candidate_url, row.get("summary", ""), "哔哩哔哩",
                                    row.get("author", ""), row.get("published_at", ""), "B站评论")
            except (ValueError, TypeError):
                continue
            if normalized["summary"]:
                scored.append((30, normalized))
            continue
        try:
            normalized = _entry(row.get("title", ""), row.get("url", ""), row.get("summary", ""),
                                row.get("source", row.get("source_name", "")), row.get("author", ""),
                                row.get("published_at", ""))
        except (ValueError, TypeError):
            continue
        if not related(item.get("title", ""), normalized["title"]) or _conflicting_identifier(item.get("title", ""), normalized["title"]):
            continue
        if normalized["published_at"]:
            date = datetime.fromisoformat(normalized["published_at"])
            if date < anchor - timedelta(days=60) or date > now + timedelta(minutes=15):
                continue
        score = len(_tokens(item["title"]) & _tokens(normalized["title"]))
        if normalized["kind"] != "相关报道":
            score += 20
        scored.append((score, normalized))
    source_counts = {}
    for _, row in sorted(scored, key=lambda x: x[0], reverse=True):
        url, title = (row["url"] if row["kind"] == "B站评论" else canonical_url(row["url"])), _normalize(row["title"])
        source_cap = MAX_ENTRIES if row["kind"] == "B站评论" else 2
        if url in seen_urls or title in seen_titles or source_counts.get(row["source"], 0) >= source_cap:
            continue
        chosen.append(row)
        seen_urls.add(url)
        seen_titles.add(title)
        source_counts[row["source"]] = source_counts.get(row["source"], 0) + 1
        if len(chosen) >= MAX_ENTRIES:
            break
    return chosen


def cache_fresh(record, now=None):
    if not isinstance(record, dict) or not record.get("searched_at") or record.get("commentary_match_version") != COMMENTARY_MATCH_VERSION:
        return False
    try:
        age = ((now or datetime.now(SHANGHAI)) - datetime.fromisoformat(record["searched_at"])).total_seconds()
    except (ValueError, TypeError):
        return False
    # Revisit failed/empty searches sooner; successful discussion can be reused.
    ttl = 600 if record.get("errors") else 12 * 3600 if record.get("entries") else 3600
    return 0 <= age < ttl


def collect(item, local_items, deadline=None):
    deadline = deadline if deadline is not None else time.monotonic() + 18
    rows = [] if item.get("platform") == "bilibili" else [dict(row, source=row.get("source_name", "")) for row in local_items if row.get("id") != item["id"]]
    errors = []
    succeeded = []
    # Local source content costs no request; public search provides actual
    # article links without model credentials.
    is_video = item.get("platform") == "bilibili"
    operations = [("B站热评", lambda seconds: search_bilibili(item, seconds))] if is_video else [("公开评论检索", lambda seconds: search_news(item, seconds))]
    for name, operation in operations:
        remaining = deadline - time.monotonic()
        if remaining <= .1:
            errors.append(name + "：本轮检索时间已到")
            continue
        try:
            rows.extend(operation(max(.1, min(NETWORK_TIMEOUT, remaining))))
            succeeded.append(name)
        except Exception:
            # Raw errors may include a request URL/header or account details.
            errors.append(name + "：暂不可用，稍后可重试")
    entries = select_entries(item, rows)
    return {"item_id": item["id"], "status": "partial" if errors else "ready" if entries else "empty",
            "entries": entries, "searched_at": now_iso(), "errors": errors, "channels": succeeded,
            "query": search_query(item), "commentary_match_version": COMMENTARY_MATCH_VERSION}
