"""Bounded RSS/Atom, GitHub and public Bilibili adapters."""
from __future__ import annotations

from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import gzip
import hashlib
from html.parser import HTMLParser
import io
import json
import re
import zlib
from urllib.parse import urlsplit, urlunsplit, parse_qsl, urlencode, urljoin
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError
import xml.etree.ElementTree as ET

from .store import now_iso, SHANGHAI, reading_group
from .material_cleaning import clean_material, ends_with_read_more

MAX_BYTES = 3_000_000
USER_AGENT = "ZhiGeng/0.3 (personal RSS reader)"
BILIBILI_POPULAR = "https://www.bilibili.com/v/popular/all"
LEARNING_PODCAST_FEEDS = {
    "https://podcasts.files.bbci.co.uk/p02pc9tn.rss",
    "https://podcasts.files.bbci.co.uk/p02pc9wq.rss",
}
_PODCAST_PROMOTION = re.compile(
    r"(?:6 Minute English now has a VIDEO VERSION!|TRANSCRIPT AND WORKSHEET|"
    r"FIND BBC LEARNING ENGLISH HERE:|Sign up for our email newsletter|Follow us on social media|"
    r"^[ \t✔️]*(?:As always,\s*)?(?:"
    r"(?:Get|Find|You can find|Read along with|Test yourself with|To practi[cs]e)\b[^\n]*(?:transcript|worksheet|quiz)\b|"
    r"(?:Have you signed up|Subscribe to|(?:And )?sign up)\b[^\n]*\bour\b|"
    r"(?:Have you tried|Find) our (?:other )?podcasts?\b|"
    r"Check out this video series\b|LEARN ABOUT TENSES:|"
    r"Learn English from authentic BBC programme clips\b|"
    r"Listen to (?:natural English conversations with Real Easy English|Hannah['’]s podcast)\b))",
    re.I | re.M)


class SourceError(Exception):
    def __init__(self, message, *, api_code=None, http_status=None, retry_after=None):
        super().__init__(message)
        self.api_code = api_code
        self.http_status = http_status
        self.retry_after = retry_after

class _Text(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True); self.parts = []; self.skip = 0
    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"): self.skip += 1
        elif tag in ("p", "br", "div", "li", "tr"): self.parts.append(" ")
        if tag == "tr": self.cells = 0
        if tag in ("td", "th") and not self.skip:
            if getattr(self, "cells", 0): self.parts.append(" ｜ ")
            self.cells = 1
    def handle_endtag(self, tag):
        if tag in ("script", "style"): self.skip = max(0, self.skip - 1)
    def handle_data(self, data):
        if not self.skip: self.parts.append(data)


def plain_text(value, limit=1800):
    parser = _Text()
    try: parser.feed(str(value or ""))
    except Exception: return ""
    return re.sub(r"\s+", " ", "".join(parser.parts)).strip()[:limit]


def validate_url(url):
    p = urlsplit(url)
    if p.scheme not in ("http", "https") or not p.hostname or p.username or p.password:
        raise ValueError("仅支持无内嵌密码的 HTTP/HTTPS 地址")
    return url


def canonical_url(url):
    validate_url(url)
    p = urlsplit(url)
    # Answer IDs are stable across Zhihu's sharing links, host alias and HTTP
    # redirect. Keep original URLs for reading; use this form only for identity.
    if (p.hostname in ("www.zhihu.com", "zhihu.com") and p.port in (None, 80, 443)
            and re.fullmatch(r"/question/[0-9]{1,30}/answer/[0-9]{1,30}/?", p.path)):
        return "https://www.zhihu.com" + p.path.rstrip("/")
    query = [(k, v) for k, v in parse_qsl(p.query, keep_blank_values=True) if not k.lower().startswith("utm_") and k.lower() not in ("spm", "from", "source", "fbclid")]
    return urlunsplit((p.scheme.lower(), p.netloc.lower(), p.path, urlencode(query), ""))


def item_id(url):
    return hashlib.sha256(canonical_url(url).encode()).hexdigest()[:24]


def parse_date(value):
    if not value: return ""
    try:
        if isinstance(value, (float, int)) or str(value).isdigit():
            number = float(value)
            if number > 1e11: number /= 1000
            dt = datetime.fromtimestamp(number, timezone.utc)
        else:
            try: dt = parsedate_to_datetime(str(value))
            except (ValueError, TypeError): dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        # Dates without a timezone cannot be assigned a fabricated publication zone.
        if dt.tzinfo is None: return ""
        return dt.astimezone(SHANGHAI).isoformat(timespec="seconds")
    except (ValueError, TypeError, OverflowError, OSError): return ""


def fetch_bytes(url, headers=None, timeout=15):
    validate_url(url)
    merged = {"User-Agent": USER_AGENT, "Accept": "application/rss+xml,application/atom+xml,application/xml,text/xml,application/json;q=0.9,*/*;q=0.5"}
    merged.update(headers or {})
    try:
        with urlopen(Request(url, headers=merged), timeout=timeout) as response:
            data = response.read(MAX_BYTES + 1)
            if len(data) > MAX_BYTES: raise SourceError("内容超过 3 MB，已停止读取")
            if data.startswith(b"\x1f\x8b"):
                try:
                    with gzip.GzipFile(fileobj=io.BytesIO(data)) as stream:
                        data = stream.read(MAX_BYTES + 1)
                except (OSError, EOFError, zlib.error):
                    raise SourceError("来源返回的压缩内容不完整") from None
                if len(data) > MAX_BYTES:
                    raise SourceError("解压后内容超过 3 MB，已停止读取")
            return data
    except HTTPError as e:
        code = e.code
        e.close()
        raise SourceError(f"HTTP {code}，请检查来源或访问权限") from None
    except (URLError, TimeoutError, OSError):
        raise SourceError("网络连接失败或超时，请稍后重试") from None


def _child(el, *names):
    for name in names:
        for child in el:
            if child.tag.split("}")[-1] == name:
                return "".join(child.itertext())
    return ""


def build_item(source, title, url, summary, published="", author=""):
    title = plain_text(title, 300)
    # Keep source attribution parameters in reader links; strip trackers only for identity.
    url = validate_url(url)
    summary = clean_material(summary, {"title": title, "url": url, "author": plain_text(author, 160),
                                      "source_name": source["name"], "published_at": parse_date(published)})
    placeholder = re.sub(r"[\s>»›→…。.！!：:]+", "", summary).lower() if len(summary) < 250 else None
    if placeholder in ("", "点击查看原文", "点击阅读原文", "查看原文", "阅读原文", "阅读全文", "点击查看全文", "readmore", "continuereading", "clicktoreadmore") or (len(summary) < 250 and summary.startswith(("http://", "https://")) and " " not in summary):
        summary = ""
    content_scope = "source_summary" if summary else "title_only"
    return {"id": item_id(url), "source_id": source["id"], "source_ids": [source["id"]], "source_name": source["name"], "source_kind": source.get("kind", ""), "title": title,
            "url": url, "summary": summary[:1800], "published_at": parse_date(published), "fetched_at": now_iso(),
            **({"source_content": summary} if len(summary) > 1800 else {}),
            "author": plain_text(author, 160), "category": source["category"], "source_category": source["category"], "content_scope": content_scope,
            "reason": "来自你订阅的信息源，保留不同领域的见闻。", "evidence_label": "来源摘要，未独立核实" if summary else "仅标题，未读取正文",
            "read": False, "saved": False, "feedback": "", "dismissed": False}


def parse_rss(data, source):
    if b"<!ENTITY" in data.upper() or b"<!DOCTYPE" in data.upper():
        raise SourceError("XML 含不支持的文档实体声明")
    try: root = ET.fromstring(data)
    except ET.ParseError: raise SourceError("返回内容不是有效 RSS/Atom，可能是网页或登录页面") from None
    name = root.tag.split("}")[-1].lower()
    if name not in ("rss", "feed", "rdf"):
        raise SourceError("未识别到 RSS/Atom 订阅内容")
    result = []
    group = reading_group(source)
    for e in root.iter():
        if e.tag.split("}")[-1] not in ("item", "entry"): continue
        title = _child(e, "title")
        link = _child(e, "link")
        for node in e:
            if node.tag.split("}")[-1] == "link" and node.attrib.get("href") and node.attrib.get("rel", "alternate") == "alternate":
                link = node.attrib["href"]; break
        if not link:
            candidate = _child(e, "guid", "id")
            if candidate.startswith(("http://", "https://")): link = candidate
        if not title or not link: continue
        try:
            description = _child(e, "description", "summary")
            body = _child(e, "encoded", "content")
            item = build_item(source, title, urljoin(source["url"], link), description or body, _child(e, "pubDate", "published", "date", "updated"), _child(e, "author", "creator"))
            if not item["title"]:
                continue
            saved = item.get("source_content") or item["summary"]
            full_text = clean_material(body, item) if description else saved
            if group:
                if item["url"].startswith("https://www.businessenglishpod.com/") and "/business-english-app-for-" in item["url"]:
                    continue
                item["reading"] = group
            if body and full_text and (not description or len(full_text) > len(saved) or
                                       (item.get("source_content") and len(full_text) == len(saved))):
                item["source_content"] = full_text
                item["content_scope"] = "source_full_text"
            if ends_with_read_more(body if body and len(full_text) >= len(saved) else description):
                item["content_scope"] = "source_excerpt"
            if source["url"].rstrip("/") in LEARNING_PODCAST_FEEDS:
                for field in ("summary", "source_content"):
                    if field in item:
                        item[field] = _PODCAST_PROMOTION.split(item[field], maxsplit=1)[0].strip()
                item["content_scope"] = "podcast_description"
                item["evidence_label"] = "英语节目简介"
            result.append(item)
        except ValueError: continue
        if len(result) >= 100: break
    return result


def fetch_source(source):
    if source["kind"] == "github":
        from .github_projects import fetch_projects
        return fetch_projects(source)
    if source["kind"] == "rss":
        return parse_rss(fetch_bytes(source["url"]), source)
    if source["kind"] == "bilibili":
        return fetch_bilibili(source)
    raise SourceError("不支持的信息源类型")


def fetch_bilibili(source):
    if source.get("url", "").rstrip("/") != BILIBILI_POPULAR:
        raise SourceError("B站来源请选择热门视频入口")
    endpoint = "https://api.bilibili.com/x/web-interface/popular?ps=30&pn=1"
    try:
        payload = json.loads(fetch_bytes(endpoint, {"User-Agent": "Mozilla/5.0", "Referer": "https://www.bilibili.com/"}, timeout=12))
    except (ValueError, TypeError):
        raise SourceError("B站返回内容格式异常") from None
    if not isinstance(payload, dict) or payload.get("code") != 0:
        raise SourceError("B站热门暂时无法读取，请稍后重试")
    data = payload.get("data")
    rows = data.get("list") if isinstance(data, dict) else None
    if not isinstance(rows, list):
        raise SourceError("B站未返回视频列表")
    result = []
    for row in rows[:30]:
        if not isinstance(row, dict) or not re.fullmatch(r"BV[A-Za-z0-9]{10}", str(row.get("bvid", ""))):
            continue
        title = plain_text(row.get("title"), 300)
        if not title:
            continue
        owner = row.get("owner") if isinstance(row.get("owner"), dict) else {}
        item = build_item(source, title, "https://www.bilibili.com/video/" + row["bvid"], row.get("desc", ""), row.get("pubdate", ""), owner.get("name", ""))
        item.update(platform="bilibili", content_scope="video_description", evidence_label="视频简介")
        if isinstance(row.get("aid"), int) and not isinstance(row["aid"], bool) and row["aid"] > 0:
            item["platform_id"] = str(row["aid"])
        result.append(item)
    return result
