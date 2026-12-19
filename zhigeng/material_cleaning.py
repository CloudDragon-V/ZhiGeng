"""Deterministic text cleanup shared by source adapters, AI input and readers.

This removes page furniture, never invents prose, and never changes stored
records by itself. Source code in fenced/inline code or HTML code containers is
kept as text; dates, names and short headings in the article body are retained.
"""
from datetime import datetime
import html
from html.parser import HTMLParser
import re

_TAGS = frozenset("html head body title meta link base article main section div p br hr span a strong b em i u s del ins small sup sub blockquote ul ol li dl dt dd table thead tbody tfoot tr th td h1 h2 h3 h4 h5 h6 figure figcaption img picture source video audio track iframe embed object script style noscript nav aside footer header form button input select option textarea svg canvas pre code".split())
_TAGS |= frozenset("font big tt center mark kbd samp var cite time abbr wbr small col colgroup".split())
_BLOCKS = frozenset("article main section div p br hr blockquote ul ol li dl dt dd table tr h1 h2 h3 h4 h5 h6 figure figcaption header center".split())
_DROP = frozenset("script style noscript nav aside footer form button select textarea svg canvas iframe object video audio head".split())
_VOID = frozenset("img source track embed meta link base input br hr wbr col".split())
_TAG_SPACE = re.compile(r"<\s*(/?)\s*(" + "|".join(sorted(_TAGS, key=len, reverse=True)) + r")(?=[\s/>])", re.I)
_NOISE_CLASS = re.compile(r"(?:^|[-_\s])(?:related|recommend(?:ation)?|comments?|share|social|advert(?:isement)?|ads|login|subscribe|copyright|toolbar|breadcrumb|sidebar|author[-_](?:bio|card|box|profile)|about[-_]author)(?:$|[-_\s])", re.I)
_PROMO = re.compile(r"^(?:点击(?:这里|此处|下方)?(?:阅读原文|查看全文|关注|订阅)|扫码(?:关注|订阅|入群)|扫描二维码|长按(?:识别)?二维码|关注(?:我们|公众号).{0,30}(?:获取|了解|查看更多)|欢迎(?:关注|订阅|加入)|点赞[、，,和及\s]*(?:在看|转发|收藏)|本文首发于.{0,40}(?:公众号|网站)|未经.{0,25}(?:许可|授权).{0,30}(?:转载|使用))[。！!\s]*", re.I)
_COPYRIGHT = re.compile(r"^(?:版权所有|版权声明|Copyright\s*[©(]|未经.{0,20}(?:许可|授权).{0,30}转载|本文(?:为|由).{0,45}(?:转载|翻译))", re.I)
_RELATED = re.compile(r"^(?:相关阅读|相关推荐|推荐阅读|为你推荐|猜你喜欢|更多精彩内容|相关文章)[：:。\s]*$")
_CREDIT = re.compile(r"^(?:声明[：:]?\s*本文.{0,60}(?:转载|翻译)|责任编辑[：:]|原文链接[：:]|原文地址[：:])")
_BIO = re.compile(r"(?:作者简介|作者介绍|关于作者|about the author)(?:[：:]|$)|"
                  r".{1,65}[·|].{0,80}(?:社区\s*KOL|粉丝\s*[\d百千万]|内容月曝光)", re.I)
_PROFILE = re.compile(r"^(?:个人简介[：:]|(?:持续|曾|已)?出版(?:过|多部|多本|了|有)|深度参与|著有)|"
                      r"^.{1,30}(?:[，,·] ?.{0,12}(?:工程师|博主|专栏作家|签约作者|自媒体人)|"
                      r" is (?:an? |the )?(?:writer|author|editor)\b)", re.I)
_CONTACT = re.compile(r"(?:更多(?:内容|精彩|详情)?[，, ]*请(?:关注|订阅)|(?:商务|推广|广告)合作[在请：:\s]|"
                      r"(?:微信公众号|公众号|个人博客|个人主页|联系作者)[：:]|"
                      r"follow (?:me|us) on (?:social media|twitter|x|linkedin|facebook|instagram|github)\b|"
                      r"subscribe to (?:our|my) newsletter\b)", re.I)
_ADDRESS = re.compile(r"(?:https?://)?(?:[a-z0-9-]+\.)+[a-z]{2,}(?:[/?#]\S*)?", re.I)
_BYLINE = re.compile(
    r"(?:作者|撰文|编辑|译者|审校|排版)\s*[：:|｜/]\s*[\w· .、-]{1,40}|"
    r"(?:发布时间|发布于|更新时间|最后更新)[：: ]*[\d年月日/: .-]{8,24}|"
    r"(?:阅读时长|预计阅读|本文共)[：: ]*\d{1,7} *(?:分钟|字)")
_BIBLIOGRAPHY = re.compile(
    r"(?:[一二三四五六七八九十\d]{1,3}[、.]\s*)?(?:参考(?:文献|资料|链接|来源)|资料来源|信息来源(?:[与及]持续验证)?|"
    r"延伸阅读|references|bibliography|further reading|sources)", re.I)
_CITATION = re.compile(
    r"^(?:\[\d+\]|\d{1,3}[.、)]|[-*•] |资料与数据截至|https?://|doi:)|"
    r"(?:https?://|doi:|官网|公告|发布文|文档|(?:19|20)\d\d(?:[-年./),]|$))[^。！？]{0,180}$", re.I)
_CHAPTER = re.compile(r"^(?:#{1,6} +|[一二三四五六七八九十]{1,3}、)")
_LABEL_PREFIX = "✨📚🔗👉📢📣👋✍️ "

# Match complete controls, never arbitrary punctuation inside prose.
_ARROWS = "›»>＞→↗➜➔➤▶▷▸▼↓↑←‹«"
_DECORATION = re.compile(rf"[{_ARROWS}\s]+|(?:[-—–_=•·*─━~]\s*){{3,}}|[•▪◆◇●|]")
_LINK = re.compile(r"\[([^\]\n]{1,90})\]\(https?://[^\n]+\)", re.I)
_SHARE_LINK = re.compile(
    r"https?://(?:www\.)?(?:(?:twitter|x)\.com/intent/tweet|facebook\.com/sharer(?:/sharer)?\.php|"
    r"linkedin\.com/sharing/share-offsite/?|t\.me/share/url|service\.weibo\.com/share/share\.php)\?\S+", re.I)
_WP_FOOTER = re.compile(r"The post .{1,450} (?:appeared first|first appeared) on .{1,150}\.?", re.I)
_FEED_CHROME = re.compile(
    r"(?:premium members|members|free resources): (?:pdf transcript|lesson module)(?: *\| *[^|]{1,40}){1,6}|"
    r"分类[:：].{0,100}\|\s*Tags:.{0,100}\|.*|"
    r"\[\[/?(?:div|collapsible)(?: [^]]{0,160})?\]\]|\{\$(?:side|upon|under)-text\}", re.I)
_NAV = re.compile(
    r"(?:see|view|read) (?:the |full )?(?:dictionary )?entry|"
    r"read more|continue reading|read (?:the )?(?:full )?(?:article|story|post|topic)"
    r"(?: on [\w.-]+\.[a-z]{2,})?|read on aeon|view (?:the )?(?:full article|original|in browser)|"
    r"(?:share|print|email) (?:this|the) (?:article|story|post)|share (?:on|via) (?:facebook|twitter|x|linkedin|whatsapp)|"
    r"(?:previous|next) (?:article|post|story)|back to top|read more about this topic|click to continue|"
    r"download: podcast mp3|not a member yet\? join us here|rate this story|"
    r"you can watch the video news lower on this page|oupblog - academic insights for the thinking world|\[hide\]|"
    r"(?:点击)?(?:阅读原文|阅读全文|继续阅读|查看全文|查看原文|展开全文|查看更多|返回顶部|分享本文|分享到(?:微信|朋友圈|微博)|复制链接|[上下]一[篇页])|"
    r"更多精彩内容请进入[\u3400-\u9fff]{2,12}(?:频道|新闻)|查看(?:完整)?词条|"
    r"继续阅读《.{1,140}》的全文内容|还没有评论，您来说两句？", re.I)
_WORD_HEADER = re.compile(r"Merriam[- ]Webster(?:['’]s)? Word of the Day(?: for .{1,64})?(?: is)?[：:]?", re.I)
_WORD_LABEL = re.compile(
    r"examples?[：:]?|did you know\s*\?|what it means[：:]?|"
    r"(?:listen to|hear) (?:the )?(?:pronunciation|word|podcast|audio)|"
    r"subscribe (?:to|on) (?:itunes|apple podcasts|word of the day)|"
    r"(?:例句|例子|示例|用例)[：:]?|你知道吗[？?]", re.I)
_PRONUNCIATION = re.compile(r"([^•·\x95]{1,80}?)\s*[•·\x95]\s*\\([^\\]{1,100})\\\s*[•·\x95]\s*(.{1,65})")


def _article_lines(lines):
    """Remove marketing blocks and bibliography lists, retaining in-text citations."""
    notes = False
    skip_before = 0
    for i, line in enumerate(lines):
        if notes and (not _CHAPTER.match(line) or line.strip(" #*：:") == "持续验证"):
            continue
        notes = False
        if i < skip_before:
            continue
        if len(line) <= 220 and "\ue100ZGCODE" not in line:
            label = line.strip(" #*【】[]：:").lstrip(_LABEL_PREFIX)
            if _BIBLIOGRAPHY.fullmatch(label) and i + 1 < len(lines) and _CITATION.search(lines[i + 1]):
                notes = True
                continue
            edge = i < 8 or i >= len(lines) - 5
            bio = edge and _BIO.match(label)
            if bio or _CONTACT.match(label) or _PROMO.match(label):
                # Only discard an unlabelled URL next to a marketing cue. A
                # link on its own may be the endpoint in a technical article.
                j = i + 1
                if bio and j < len(lines) and len(lines[j]) <= 200 and _PROFILE.match(lines[j].lstrip(_LABEL_PREFIX)):
                    j += 1
                if j < len(lines) and _ADDRESS.fullmatch(lines[j]):
                    j += 1
                skip_before = j
                continue
        yield line


def navigation_label(value):
    if value.startswith(("https://", "http://")) and _SHARE_LINK.fullmatch(value):
        return True
    if not value or len(value) > 220:
        return False
    label = " ".join(value.split())
    link = _LINK.fullmatch(label)
    if link:
        label = link[1]
    return bool(_NAV.fullmatch(label.strip(_ARROWS + " .…:：。")))


def ends_with_read_more(raw):
    """Retain the evidence that the publisher only supplied a teaser."""
    tail = html.unescape(raw[-1200:])
    tail = re.sub(r"<[^>\n]{1,600}>", "\n", tail)
    return bool(re.search(rf"(?:^|[\r\n])\s*(?:read more|continue reading|read (?:the )?full (?:story|article)|"
                          rf"(?:点击)?(?:阅读全文|继续阅读|查看全文))[\s.…{_ARROWS}]*$", tail, re.I))


def _dictionary_line(line):
    if len(line) <= 220:
        if _WORD_HEADER.fullmatch(line) or _WORD_LABEL.fullmatch(line.strip(_ARROWS + " ")):
            return ""
        pronunciation = _PRONUNCIATION.fullmatch(line)
        if pronunciation:
            return " · ".join(part.strip() for part in pronunciation.groups())
    # Only this dictionary uses a double slash to introduce example sentences.
    return re.sub(r"^(?://|／／)\s+", "", line)


class _PlainArticle(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.stack = []
        self.blocked_depth = 0
        self.link_start = None
        self.cells = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        hidden = (tag in _DROP or "hidden" in attrs or (attrs.get("aria-hidden") or "").lower() == "true"
                  or bool(re.search(r"display\s*:\s*none", attrs.get("style") or "", re.I))
                  or bool(_NOISE_CLASS.search((attrs.get("class") or "") + " " + (attrs.get("id") or ""))))
        blocked = self.blocked_depth > 0
        if tag not in _VOID:
            self.stack.append((tag, hidden))
            self.blocked_depth += int(hidden)
        if blocked or hidden:
            return
        if tag == "a":
            self.link_start = len(self.parts)
        if tag == "tr":
            self.cells.clear()
        elif tag in ("td", "th"):
            self.cells.append(len(self.parts))
        if tag in _BLOCKS:
            self.parts.append("\n")
        elif tag not in _TAGS:
            self.parts.append(self.get_starttag_text())

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in _VOID:
            self.handle_endtag(tag)

    def handle_endtag(self, tag):
        blocked = self.blocked_depth > 0
        for index in range(len(self.stack) - 1, -1, -1):
            if self.stack[index][0] == tag:
                while len(self.stack) > index:
                    self.blocked_depth -= int(self.stack.pop()[1])
                break
        if not blocked:
            if tag == "tr" and self.cells:
                spans = zip(self.cells, self.cells[1:] + [len(self.parts)])
                values = (" ".join("".join(self.parts[a:b]).split()) for a, b in spans)
                self.parts[self.cells[0]:] = [" ｜ ".join(values).strip(" ｜")]
                self.cells.clear()
            if tag == "a" and self.link_start is not None:
                if navigation_label("".join(self.parts[self.link_start:])):
                    del self.parts[self.link_start:]
                    self.parts.append(" ")
                self.link_start = None
            if tag in _BLOCKS:
                self.parts.append("\n")
            elif tag not in _TAGS:
                self.parts.append("</" + tag + ">")

    def handle_data(self, text):
        if not self.blocked_depth:
            self.parts.append(text)

    def handle_comment(self, data):
        pass


def _identity(text):
    return re.sub(r"[\s\u200b]+", "", str(text or "")).casefold()


def _header_values(item):
    values = {_identity(item.get(key)) for key in ("title", "author") if item.get(key)}
    sources = {str(item.get("source_name") or "").strip()}
    sources.update(re.split(r"\s*[·|｜]\s*", str(item.get("source_name") or ""))[:1])
    for source in sources - {""}:
        values.add(_identity(source))
        values.add(_identity("来源：" + source))
        values.add(_identity("来源:" + source))
    author = str(item.get("author") or "").strip()
    if author:
        for prefix in ("作者：", "作者:", "文 / ", "文｜", "文：", "作者 / "):
            values.add(_identity(prefix + author))
    try:
        moment = datetime.fromisoformat(str(item.get("published_at") or "").replace("Z", "+00:00"))
        values.update(_identity(value) for value in (
            moment.strftime("%Y-%m-%d"), moment.strftime("%Y/%m/%d"), moment.strftime("%H:%M:%S"),
            moment.strftime("%H:%M"), moment.strftime("%Y-%m-%d %H:%M:%S"),
            f"{moment.year}年{moment.month}月{moment.day}日", item.get("published_at")))
    except (ValueError, TypeError):
        pass
    return values, sources - {""}, author


def clean_material(text, item=None):
    """Return cleaned plain article text; optional metadata enables exact cleanup.

    Untrusted markup is only parsed as text. A bounded number of entity-decoding
    passes handles feeds which escaped an already escaped image tag. The output
    must still be inserted into the UI as plain/escaped text, never trusted HTML.
    """
    value = str(text or "").replace("\x00", "").replace("\u200b", "").replace("\ufeff", "")
    if not value.strip():
        return ""
    protected = []
    def protect(match):
        protected.append(match.group(0))
        return f"\ue100ZGCODE{len(protected) - 1}\ue101"
    value = re.sub(r"(?ms)^[ \t]*(`{3,}|~{3,})[^\n]*\n.*?^[ \t]*\1[^\S\n]*(?:\n|$)|`[^`\n]+`", protect, value)
    # HTML pre/code examples are meaningful content. Decode their body as text
    # and protect it before the surrounding article markup is removed.
    def protect_html_code(match):
        body = match.group(2)
        for _ in range(3):
            updated = html.unescape(body)
            if updated == body:
                break
            body = updated
        # Retain code delimiters in our plain-text result: another cleanup pass
        # must not mistake an example tag for page furniture.
        if match.group(1).lower() == "code" and "\n" not in body and "`" not in body:
            body = "`" + body + "`"
        else:
            longest = max((len(part) for part in re.findall(r"`+", body)), default=0)
            fence = "`" * max(3, longest + 1)
            body = fence + "\n" + body.strip("\n") + "\n" + fence
        protected.append(body)
        return f"\n\ue100ZGCODE{len(protected) - 1}\ue101\n"
    value = re.sub(r"(?is)<(pre|code)\b[^>]*>(.*?)</\1\s*>", protect_html_code, value)
    for _ in range(3):
        updated = html.unescape(value)
        if updated == value:
            break
        value = updated
    value = re.sub(r"(?is)<(pre|code)\b[^>]*>(.*?)</\1\s*>", protect_html_code, value)
    # The observed malformed image tag uses '< img'. Do not normalize '< b'
    # in ordinary inequalities such as 'a < b and c > d' into a bold element.
    value = _TAG_SPACE.sub(lambda m: "<" + m.group(1) + m.group(2)
                          if m.group(2).lower() in ("img", "iframe", "script", "style", "embed", "source", "meta", "link")
                          else m.group(0), value)
    item = item or {}
    publisher = (
        re.search(r"merriam[- ]webster", str(item.get("source_name", "")), re.I)
        or re.match(r"https?://(?:[\w-]+\.)*merriam-webster\.com/", str(item.get("url", "")), re.I)
    )
    dictionary = re.search(r"Merriam[- ]Webster['’]s Word of the Day|See the (?:dictionary )?entry\s*[>›»→]", value[:3200], re.I)
    parser = _PlainArticle()
    try:
        parser.feed(value)
        parser.close()
        value = "".join(parser.parts).replace("\u200b", "").replace("\ufeff", "")
    except (ValueError, RecursionError):
        # Do not return a raw page on parser failure.
        return ""
    if publisher and not dictionary:
        dictionary = re.search(r"(?im)^[ \t]*(?://\s|／／\s|examples?:|(?:示例|例句|例子)[：:]|查看词条|[^\n]{1,80}[•·\x95]\s*\\)", value[:3200])
    lines = [re.sub(r"[ \t\r\f\v]+", " ", line.replace("\xa0", " ")).strip()
             for line in value.splitlines() if line.strip()]
    lines = list(_article_lines(lines))
    identities, sources, author = _header_values(item)
    result = []
    total_chars = sum(map(len, lines))
    source_chars = 0
    body_chars = 0
    at_opening = True
    metadata_seen = False
    for index, line in enumerate(lines):
        source_chars += len(line)
        if "\ue100ZGCODE" in line:
            result.append(line)
            body_chars += len(line)
            at_opening = False
            continue
        if dictionary:
            line = _dictionary_line(line)
        if re.fullmatch(r"\(Image credit:\s*[^()\n]{1,180}\)", line, re.I):
            continue
        if not line or navigation_label(line) or _DECORATION.fullmatch(line) or _FEED_CHROME.fullmatch(line):
            continue
        if index >= len(lines) - 4 and _WP_FOOTER.fullmatch(line):
            continue
        if body_chars >= 200 and line in ("最新评论:", "最新评论："):
            break
        if _RELATED.fullmatch(line) and body_chars >= 200:
            break
        if _COPYRIGHT.match(line) and len(line) < 220:
            if source_chars >= total_chars * .6 and body_chars >= 200:
                break
            continue
        if _CREDIT.match(line) and len(line) <= 220:
            continue
        if at_opening and index < 24:
            if _identity(line) in identities or _BYLINE.fullmatch(line):
                metadata_seen = True
                continue
            # Feeds can publish a different clock value than the article page.
            # A date/time between a known byline/title and known source credit
            # is still header metadata; isolated body dates never use this rule.
            if (metadata_seen and re.fullmatch(r"(?:\d{4}[-/]\d{1,2}[-/]\d{1,2}|\d{1,2}:\d{2}(?::\d{2})?)", line)
                    and any(_identity(candidate) in identities and candidate.startswith(("来源：", "来源:"))
                            for candidate in lines[index + 1:index + 3])):
                continue
            if (author and author in line and len(line) < 85
                    and re.search(r"(?:发自|编辑于|编译自)\s*\S+", line)):
                continue
            if any(line.startswith(source) for source in sources) and len(line) < 100 and re.search(r"公众号|微信号|出品", line):
                continue
        if result and len(line) >= 30 and _identity(line) == _identity(result[-1]):
            continue
        result.append(line)
        body_chars += len(line)
        if len(line) >= 40 or re.search(r"[。！？.!?]$", line):
            at_opening = False
    value = "\n".join(result)
    if protected:
        def restore_code(match):
            index = int(match.group(1))
            return protected[index] if index < len(protected) else match.group(0)
        value = re.sub(r"\ue100ZGCODE(\d{1,10})\ue101", restore_code, value)
    return value.strip()
