"""Bounded, credential-free reading of public article pages.

Only article containers/Article JSON-LD/description metadata are extracted. The
whole page is never treated as an article, so navigation cannot become a brief.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from html.parser import HTMLParser
import ipaddress
import json
import re
import socket
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit, urljoin
from urllib.request import Request, build_opener, HTTPRedirectHandler
from .content_quality import content_issue, roundup_titles, split_roundup
from .material_cleaning import clean_material, navigation_label

MAX_BYTES = 3_000_000
TIMEOUT = 15
USER_AGENT = "ZhiGeng/0.6 (personal article reader)"


class ArticleContentError(Exception):
    """Display-safe error; never includes source HTML or request headers."""


_PLACEHOLDERS = re.compile(r"^(?:点击)?(?:查看|阅读|继续阅读)(?:全文|原文)[。.!！…>\s]*$|^(?:read\s*more|continue\s*reading)[.\s>]*$", re.I)


def _clean(value):
    value = str(value or "").replace("\u200b", "").replace("\xa0", " ")
    return "\n".join(re.sub(r"[ \t\r\f\v]+", " ", x).strip() for x in value.splitlines() if x.strip()).strip()


def _material(value, title=""):
    text = _clean(value)
    if not text or text == _clean(title) or _PLACEHOLDERS.fullmatch(text):
        return ""
    if re.fullmatch(r"https?://\S+", text):
        return ""
    return text


def has_readable_content(item):
    return any(len(_material(item.get(key), item.get("title"))) >= 8 for key in
               ("ai_summary", "article_summary", "article_content", "source_content", "content", "summary"))


def rss_lead(item):
    """A feed description, even with an old AI digest, is not the linked page."""
    if item.get("source_kind") != "rss" or not item.get("url"):
        return False
    page = item.get("article_content")
    if page and item.get("article_content_scope") not in ("source_summary", "source_excerpt"):
        return False
    scope = item.get("content_scope")
    if scope == "source_excerpt":
        return True
    if scope == "source_full_text":
        # Legacy feeds sometimes labelled the lead plus a photo credit as full text.
        body = item.get("source_content") or ""
        return bool(body and "(image credit:" in body.lower()
                    and clean_material(body, item) == clean_material(item.get("summary"), item))
    if scope != "source_summary" or item.get("content"):
        return False
    if item.get("article_content_scope") in ("source_summary", "source_excerpt"):
        return True
    if item.get("source_content"):
        return False
    # The daily vocabulary entry is published in full in the description.
    if "merriam-webster.com/word-of-the-day/" in item["url"]:
        return False
    return True


def needs_article_content(item):
    if item.get("content_scope") == "github_project":
        return bool(item.get("url")) and not item.get("article_content")
    if not item.get("url") or item.get("platform") == "bilibili" or item.get("content_scope") in ("video_description", "podcast_description", "user_import"):
        return False
    if rss_lead(item):
        return True
    if (item.get("article_content_scope") in ("article_full_text", "source_full_text") and item.get("article_content")
            or item.get("content_scope") == "source_full_text" and (item.get("source_content") or item.get("summary"))):
        if not content_issue(item, source_only=True):
            return False
    if item.get("reading") and "merriam-webster.com/word-of-the-day/" not in item.get("url", ""):
        # A story lead may already be hundreds of characters long.
        if item.get("content_scope") == "source_excerpt" or (
                item.get("content_scope") in ("title_only", "source_summary") and len(item.get("summary", "")) < 1000):
            return len("".join(_material(item.get("article_content"), item.get("title")).split())) < 200
    if roundup_titles(item):
        return not bool(split_roundup(item))
    if content_issue(item, source_only=True):
        return True
    if len(_material(item.get("ai_summary"), item.get("title"))) >= 40:
        return False
    if any(len(_material(item.get(k), item.get("title"))) >= 80 for k in ("article_content", "article_summary", "content", "source_content")):
        return False
    return len(_material(item.get("summary"), item.get("title"))) < 160


def extractive_summary(text, limit=500):
    """An extract of source sentences, never an invented summary."""
    text = clean_material(text)
    limit = max(40, min(int(limit), 1800))
    if len(text) <= limit:
        return text
    excerpt = text[:limit]
    endings = [m.end() for m in re.finditer(r"[。！？!?](?:[”’\"']|$)?|\.(?=\s|$)|\n", excerpt)]
    boundary = next((n for n in reversed(endings) if n >= limit * .5), 0)
    return excerpt[:boundary].strip() if boundary else excerpt.rstrip() + "…"


def validate_public_url(url):
    try:
        parsed = urlsplit(str(url))
        host = (parsed.hostname or "").lower().rstrip(".")
        if parsed.scheme not in ("http", "https") or not host or parsed.username or parsed.password or parsed.port not in (None, 80, 443):
            raise ValueError
        if "%" in host or host == "localhost" or host.endswith((".localhost", ".local", ".internal", ".test", ".invalid")):
            raise ValueError
        if any(host == example or host.endswith("." + example) for example in ("example.com", "example.org", "example.net")):
            raise ValueError
        try:
            addresses = [ipaddress.ip_address(host)]
        except ValueError:
            addresses = [ipaddress.ip_address(row[4][0]) for row in socket.getaddrinfo(host, parsed.port or (443 if parsed.scheme == "https" else 80), type=socket.SOCK_STREAM)]
        if not addresses or any(not address.is_global for address in addresses):
            raise ValueError
    except (ValueError, OSError, OverflowError):
        raise ArticleContentError("文章地址不可用或不是公开网页") from None
    return str(url)


class _PublicRedirect(HTTPRedirectHandler):
    max_redirections = 4
    max_repeats = 2

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        target = validate_public_url(urljoin(req.full_url, newurl))
        return super().redirect_request(req, fp, code, msg, headers, target)


_open_article = build_opener(_PublicRedirect()).open


@dataclass
class _Node:
    tag: str
    attrs: dict
    children: list = field(default_factory=list)

    @property
    def identity(self):
        return f"{self.attrs.get('id', '')} {self.attrs.get('class', '')}"


class _ArticleHTML(HTMLParser):
    VOID = {"br", "hr", "img", "meta", "link", "input", "source", "wbr", "area", "base", "embed", "param", "track", "col"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.root = _Node("root", {})
        self.stack = [self.root]
        self.nodes = []
        self.descriptions = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        node = _Node(tag, attrs)
        self.stack[-1].children.append(node)
        self.nodes.append(node)
        if len(self.nodes) > 60_000 or len(self.stack) > 256:
            raise ArticleContentError("文章页面结构过于复杂")
        if tag == "meta" and (attrs.get("property") or attrs.get("name") or "").lower() in ("og:description", "description", "twitter:description"):
            self.descriptions.append(_clean(attrs.get("content")))
        if tag not in self.VOID:
            self.stack.append(node)

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in self.VOID:
            self.handle_endtag(tag)

    def handle_endtag(self, tag):
        for index in range(len(self.stack) - 1, 0, -1):
            if self.stack[index].tag == tag:
                self.stack = self.stack[:index]
                break

    def handle_data(self, data):
        self.stack[-1].children.append(data)


_EXCLUDED = {"script", "style", "nav", "footer", "aside", "form", "button", "input", "select", "textarea", "noscript", "svg", "canvas"}
_NOISE = re.compile(r"(?:^|[-_\s])(?:related|recommend(?:ations?)?|comments?|share|social|advert(?:isement)?|ads|login|subscribe|copyright|toolbar|breadcrumb|sidebar|anti-fraud-message|sponsor-message|sponsorship|author[-_](?:bio|card|box|profile)|about[-_]author)(?:$|[-_\s])", re.I)
_STORY = re.compile(r"(?:^|\s)storytext(?:$|\s)", re.I)
_STORY_INSERT = re.compile(r"(?:^|\s)(?:image|internallink|credit-caption|caption-wrap|ad-wrap|sponsor|tags)(?:$|\s)", re.I)
_BLOCK = {"p", "div", "li", "section", "article", "main", "blockquote", "h1", "h2", "h3", "h4", "pre", "tr"}


def _excluded(node, story):
    attrs = node.attrs
    if (node.tag in _EXCLUDED or "hidden" in attrs or attrs.get("aria-hidden") == "true"
            or re.search(r"display\s*:\s*none", attrs.get("style") or "", re.I) or _NOISE.search(node.identity)):
        return True
    # NPR interleaves full cards and photo credits with the story paragraphs.
    # Preserve ordinary inline links, including links to another NPR story.
    return story and (node.tag == "figcaption" or
                      node.tag in ("div", "section", "figure") and _STORY_INSERT.search(node.identity))


def _article_nodes(parent, story=False):
    """A nested recommendation or hidden preview cannot be a candidate of its own."""
    for node in parent.children:
        if isinstance(node, str):
            continue
        if node.tag == "script":
            yield node
        elif not _excluded(node, story):
            yield node
            yield from _article_nodes(node, story or bool(_STORY.search(node.identity)))


def _node_text(node, story=False):
    if isinstance(node, str):
        return node
    if _excluded(node, story):
        return ""
    if node.tag in ("br", "hr"):
        return "\n"
    story = story or bool(_STORY.search(node.identity))
    if node.tag == "tr":
        cells = [" ".join(_node_text(cell, story).split()) for cell in node.children
                 if not isinstance(cell, str) and cell.tag in ("th", "td")]
        if cells:
            return "\n" + " ｜ ".join(filter(None, cells)) + "\n"
    value = "".join(_node_text(child, story) for child in node.children)
    if node.tag == "a" and navigation_label(value):
        return " "
    if node.tag in ("pre", "code"):
        return "\n````\n" + value + "\n````\n" if node.tag == "pre" else "`" + value + "`"
    return "\n" + value + "\n" if node.tag in _BLOCK else value


def _body_text(value):
    parser = _ArticleHTML()
    parser.feed(str(value))
    return _clean(_node_text(parser.root))


def _trim_article(text):
    return clean_material(text)


def _article_json(value, depth=0):
    if depth > 20:
        return []
    candidates = []
    if isinstance(value, dict):
        kind = value.get("@type", "")
        kinds = kind if isinstance(kind, list) else [kind]
        if any(str(k).lower() in ("article", "newsarticle", "blogposting", "techarticle", "reportagenewsarticle") for k in kinds):
            if isinstance(value.get("articleBody"), str):
                candidates.append(_body_text(value["articleBody"]))
        for child in value.values():
            if isinstance(child, (dict, list)):
                candidates.extend(_article_json(child, depth + 1))
    elif isinstance(value, list):
        for child in value[:100]:
            candidates.extend(_article_json(child, depth + 1))
    return candidates


def _continues_article(weight, body, structured):
    """Some publishers put just the lead in JSON-LD's articleBody field."""
    if weight < 75:
        return False  # A larger main or generic content wrapper may be a listing.
    text = "".join(body.split())
    lead = "".join(structured.split()).rstrip(".…")
    start = text.find(lead)
    if start >= 0:
        # A longer header/byline before an otherwise complete story adds nothing.
        return bool(text[start + len(lead):].strip(".…"))
    # A rewritten standfirst need not occur verbatim in the article.
    return len(text) > len(lead) * (1.2 if weight >= 90 else 2)


def extract_article_html(html_text):
    """Return (body, scope) from clearly identified article material only."""
    parser = _ArticleHTML()
    try:
        parser.feed(html_text)
    except (ValueError, RecursionError):
        raise ArticleContentError("文章页面无法解析") from None
    title = next((_clean(_node_text(n)) for n in parser.nodes if n.tag == "title"), "")
    if re.search(r"just a moment|access denied|security check|captcha|验证.{0,4}(?:身份|安全)|访问验证|安全验证|登录后阅读|登录[／/]注册|^(?:登录|注册|sign in|log in)", title, re.I):
        raise ArticleContentError("网页需要验证或登录，未读取正文")
    candidates = []
    structured = ""
    for node in _article_nodes(parser.root):
        if node.tag == "script" and (node.attrs.get("type") or "").lower() == "application/ld+json":
            try:
                value = json.loads("".join(c for c in node.children if isinstance(c, str)))
                for text in _article_json(value):
                    text = _trim_article(text)
                    if len(text) >= 120 and len(text) > len(structured):
                        structured = text
            except (ValueError, TypeError, RecursionError):
                pass
        identity = node.identity
        weight = 0
        story = _STORY.search(identity)
        if story or "article-preview-content" in node.attrs or "articlebody" in str(node.attrs.get("itemprop", "")).lower() or re.search(r"prosemirror|(?:article|story)[-_](?:body|content)|post[-_]content|entry[-_]content|news[-_]text|news[-_]content|rich_media_content|TRS_Editor", identity, re.I):
            weight = 90
        elif node.tag == "article":
            weight = 75
        elif node.tag == "main":
            weight = 55
        elif re.search(r"(?:^|\s)(?:content|article|post-body|entry-content)(?:$|\s)", identity, re.I):
            weight = 45
        if weight:
            text = _trim_article(_node_text(node))
            # Short containers tend to be cards/headings, not full articles.
            if len(text) >= 120 and len(re.findall(r"[。！？.!?]", text)) >= 2:
                candidates.append((weight, text))
    if candidates:
        # Prefer a real content body to the enclosing article's author/navigation.
        weight, body = max(candidates, key=lambda pair: (pair[0], len(pair[1])))
        if not structured or _continues_article(weight, body, structured):
            return body, "source_full_text"
    if structured:
        return structured, "source_full_text"
    descriptions = [_material(text) for text in parser.descriptions]
    descriptions = [text for text in descriptions if len(text) >= 60]
    if descriptions:
        return max(descriptions, key=len), "source_summary"
    raise ArticleContentError("网页没有可读取的公开正文")


def fetch_article_content(item):
    if item.get("content_scope") == "github_project":
        from .github_projects import fetch_github_content
        return fetch_github_content(item)
    url = validate_public_url(item.get("url", ""))
    request = Request(url, headers={"User-Agent": USER_AGENT, "Accept": "text/html,application/xhtml+xml;q=0.9", "Accept-Encoding": "identity"})
    try:
        with _open_article(request, timeout=TIMEOUT) as response:
            source_url = validate_public_url(response.geturl())
            content_type = response.headers.get_content_type()
            if content_type not in ("text/html", "application/xhtml+xml", "text/plain"):
                raise ArticleContentError("该链接没有返回可读文章页面")
            raw = response.read(MAX_BYTES + 1)
            charset = response.headers.get_content_charset()
        if len(raw) > MAX_BYTES:
            raise ArticleContentError("文章页面超过读取上限")
        if not charset:
            match = re.search(br'charset\s*=\s*[\"\']?([A-Za-z0-9_-]+)', raw[:4096], re.I)
            charset = match.group(1).decode("ascii") if match else "utf-8"
        try:
            html_text = raw.decode(charset, errors="replace")
        except LookupError:
            html_text = raw.decode("utf-8", errors="replace")
        text, scope = extract_article_html(html_text)
        text = clean_material(text, item)
        if not text:
            raise ArticleContentError("文章页面只有图片、导航或署名信息，尚未取得正文")
        return {"text": text, "source_content": text, "content_scope": scope, "source_url": source_url,
                "status": "ready" if scope == "source_full_text" else "partial"}
    except HTTPError as exc:
        status = exc.code
        exc.close()
        raise ArticleContentError(f"文章页面暂不可读（HTTP {status}）") from None
    except (URLError, OSError, TimeoutError):
        raise ArticleContentError("文章正文读取超时或连接失败") from None
