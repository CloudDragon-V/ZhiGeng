"""Public GitHub repositories. A weekly trend is not a newly created project."""
from datetime import datetime, timedelta, timezone
import json
import re
from urllib.parse import urlencode

from . import sources
from .article_content import ArticleContentError, extract_article_html
from .content_quality import content_issue

GITHUB_URL = "https://github.com/trending"
WEEKLY_URL = GITHUB_URL + "?since=weekly"
_NAME = re.compile(r"[a-zA-Z0-9-]+/[a-zA-Z0-9_.-]+")


def search_url(now):
    since = (now.astimezone(timezone.utc) - timedelta(days=30)).date()
    return "https://api.github.com/search/repositories?" + urlencode({
        "q": f"created:>={since} stars:>=100 fork:false archived:false",
        "sort": "stars", "order": "desc", "per_page": 30,
    })


def _project(source, repo, description, stars, language, *, created="", pushed="", weekly=None, topics=()):
    if not isinstance(repo, str) or not _NAME.fullmatch(repo) or repo.split("/")[1] in (".", ".."):
        return None
    if type(stars) is not int or stars < 100 or not isinstance(description, str):
        return None
    description = sources.plain_text(description, None)
    meaning = re.sub(r"https?://\S+|[\W_]", "", description, flags=re.I)
    if len(meaning) < 12 or meaning.casefold() == re.sub(r"[\W_]", "", repo).casefold():
        return None
    language = sources.plain_text(language, 50) if isinstance(language, str) else ""
    facts = [f"累计 {stars:,} 星"]
    if weekly is not None:
        facts.append(f"本周新增 {weekly:,} 星")
    if language:
        facts.append("主要语言 " + language)
    if created:
        facts.append("创建于 " + created[:10])
    if pushed:
        facts.append("最近推送 " + pushed[:10])
    material = [description, ("GitHub 本周趋势" if weekly is not None else "GitHub 近30天新建项目") + " · " + " · ".join(facts)]
    if isinstance(topics, list):
        tags = [t for t in topics[:8] if isinstance(t, str) and re.fullmatch(r"[a-z0-9-]{1,50}", t)]
        if tags:
            material.append("项目标签 " + "、".join(tags))
    title = repo + (" · 本周趋势" if weekly is not None else " · 近期高星") + (" · " + language if language else "")
    item = sources.build_item(source, title, "https://github.com/" + repo, "\n".join(material), created, repo.split("/")[0])
    item.update(platform="github", content_scope="github_project", github_stars=stars,
                github_mode="weekly" if weekly is not None else "recent",
                evidence_label="GitHub 本周趋势" if weekly is not None else "GitHub 仓库简介")
    if weekly is not None:
        item["github_weekly_stars"] = weekly
    return None if content_issue(item, source_only=True) else item


def parse_recent(data, source, now):
    payload = json.loads(data)
    if not isinstance(payload, dict) or not isinstance(payload.get("items"), list):
        raise sources.SourceError("GitHub 未返回项目列表")
    result = {}
    for row in payload["items"][:30]:
        if not isinstance(row, dict) or any(row.get(flag) for flag in ("fork", "archived", "private", "disabled")):
            continue
        created = sources.parse_date(row.get("created_at"))
        if not created or not now - timedelta(days=30) <= datetime.fromisoformat(created) <= now:
            continue
        item = _project(source, row.get("full_name"), row.get("description"), row.get("stargazers_count"),
                        row.get("language"), created=created, pushed=sources.parse_date(row.get("pushed_at")),
                        topics=row.get("topics"))
        if item:
            result.setdefault(item["url"].casefold(), item)
    return sorted(result.values(), key=lambda item: item["github_stars"], reverse=True)


class _WeeklyProjects(list):
    warning = "近期新建项目暂不可用，本次读取 GitHub 本周趋势"


def parse_weekly(data, source):
    """Use the stargazers anchor for both the repository path and its total."""
    result = {}
    for block in re.findall(r"<article\b[^>]*>(.*?)</article>", data.decode("utf-8", "replace"), re.S | re.I):
        link = re.search(r'<a\b[^>]*\bhref="/([^"]+)/stargazers"[^>]*>(.*?)</a>', block, re.S | re.I)
        intro = re.search(r"<p\b[^>]*>(.*?)</p>", block, re.S | re.I)
        week = re.search(r"\b([0-9][0-9,]*)\s+stars?\s+this week\b", block, re.I)
        if not link or not intro or not week:
            continue
        total = sources.plain_text(link[2]).replace(",", "")
        delta = week[1].replace(",", "")
        if not re.fullmatch(r"[0-9]{1,12}", total) or len(delta) > 12:
            continue
        lang = re.search(r'<span\b[^>]*\bitemprop="programmingLanguage"[^>]*>(.*?)</span>', block, re.S | re.I)
        item = _project(source, link[1], intro[1], int(total), lang[1] if lang else "", weekly=int(delta))
        if item:
            result.setdefault(item["url"].casefold(), item)
    return _WeeklyProjects(result.values())


def fetch_projects(source):
    if source.get("url", "").rstrip("/") != GITHUB_URL:
        raise sources.SourceError("GitHub 项目请使用 https://github.com/trending")
    now = datetime.now(timezone.utc)
    try:
        data = sources.fetch_bytes(search_url(now), {"Accept": "application/vnd.github+json"}, timeout=10)
        projects = parse_recent(data, source, now)
        if projects:
            return projects
    except (sources.SourceError, ValueError):
        pass
    try:
        weekly = parse_weekly(sources.fetch_bytes(WEEKLY_URL, {"Accept": "text/html"}, timeout=8), source)
        if weekly:
            return weekly
    except sources.SourceError:
        pass
    raise sources.SourceError("GitHub 近期高星与本周趋势均未取得可读项目，请稍后重试")


def fetch_readme(item):
    """Read rendered documentation only, without following links or downloading code."""
    repo = item.get("url", "").removeprefix("https://github.com/")
    if (item.get("source_kind") != "github" or item.get("url") != "https://github.com/" + repo
            or not _NAME.fullmatch(repo) or repo.split("/")[1] in (".", "..")):
        raise ArticleContentError("GitHub 仓库地址无效")
    try:
        raw = sources.fetch_bytes("https://api.github.com/repos/" + repo + "/readme",
                                  {"Accept": "application/vnd.github.html+json"}, timeout=7)
    except sources.SourceError as exc:
        raise ArticleContentError("GitHub 项目说明暂不可用") from exc
    page = raw.decode("utf-8", "replace")
    if not re.search(r'<article\b[^>]*\bclass="[^"]*\bmarkdown-body\b', page, re.I):
        raise ArticleContentError("GitHub 未返回项目说明")
    # Hide command listings, inline table-of-contents links and badge clutter.
    page = re.sub(r'<pre\b[^>]*>.*?</pre>|<li\b[^>]*>\s*<a\b[^>]*href="#[^"]+"[^>]*>[^<]*</a>\s*</li>',
                  "", page, flags=re.I | re.S)
    text, _ = extract_article_html(page)
    lines = []
    for line in text.splitlines():
        if (len(line.strip()) < 14 or line.endswith((":", "：")) or re.fullmatch(r"https?://\S+", line)
                or line.count(" · ") >= 3 or line.count(" | ") >= 3
                or re.search(r"\b[\d,.]+[km]?\s+(?:github )?stars\b", line, re.I)):
            continue
        lines.append(line)
    excerpt = "\n".join(lines).strip()
    if len(excerpt) < 100:
        raise ArticleContentError("GitHub 项目说明缺少具体内容")
    return excerpt


def fetch_github_content(item):
    text = (item.get("source_content") or item["summary"]) + "\n\nREADME 摘录\n" + fetch_readme(item)
    return {"text": text, "source_url": item["url"], "status": "ready", "content_scope": "github_project"}
