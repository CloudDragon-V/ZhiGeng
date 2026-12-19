package cn.zhigeng.brief;

import org.json.JSONObject;
import java.time.Instant;
import java.time.ZoneId;
import java.time.ZonedDateTime;
import java.time.format.DateTimeFormatter;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.HashSet;
import java.util.List;
import java.util.Locale;
import java.util.Set;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/** Plain-text material only. Cleaning never writes the source record or invents prose. */
final class MaterialCleaner {
    private static final Set<String> VOID = set("img source track embed meta link base input br hr");
    private static final Set<String> DROP = set("script style noscript nav aside footer form button select textarea svg canvas iframe object video audio head");
    private static final Set<String> BLOCK = set("article main section div p br hr blockquote ul ol li dl dt dd table tr h1 h2 h3 h4 h5 h6 figure figcaption header");
    private static final Set<String> TAGS = set("html body title article main section div p br hr span font a strong b em i u s del ins small sup sub blockquote ul ol li dl dt dd table thead tbody tfoot tr th td h1 h2 h3 h4 h5 h6 figure figcaption img picture source video audio track iframe embed object script style noscript nav aside footer header form button input select option textarea svg canvas pre code head meta link base");
    private static final Pattern ENTITY = Pattern.compile("&(#x[0-9a-fA-F]+|#[0-9]+|amp|lt|gt|quot|apos|nbsp);", Pattern.CASE_INSENSITIVE);
    private static final Pattern CODE = Pattern.compile("(?ms)^[ \\t]*(`{3,}|~{3,})[^\\n]*\\n.*?^[ \\t]*\\1[ \\t]*(?:\\n|$)|`[^`\\n]+`");
    private static final Pattern HTML_CODE = Pattern.compile("(?is)<(pre|code)\\b[^>]*>(.*?)</\\1\\s*>");
    private static final Pattern MARKUP = Pattern.compile("(?s)<!--.*?-->|</?[A-Za-z][^<>]*>|<\\s+/?\\s*(?:img|script|style|iframe|embed|source|meta|link)\\b[^<>]*>", Pattern.CASE_INSENSITIVE);
    private static final Pattern TAG_NAME = Pattern.compile("<\\s*(/?)\\s*([A-Za-z][A-Za-z0-9:-]*)");
    private static final Pattern NOISE_ATTR = Pattern.compile("(?is)(?:class|id)\\s*=\\s*['\"][^'\"]*\\b(?:related|recommendation|comments?|share|social|advertisement|ads|login|subscribe|copyright|toolbar|breadcrumb|sidebar|creditHorm|creditRate|licensebox|page-rate-widget-box|rate-box-with-credit-button|bucketwrap|anti-fraud-message)\\b[^'\"]*['\"]");
    private static final Pattern PROMO = Pattern.compile("^(?:点击(?:这里|此处|下方)?(?:阅读原文|查看全文|关注|订阅)|扫码(?:关注|订阅|入群)|扫描二维码|长按(?:识别)?二维码|关注(?:我们|公众号).{0,30}(?:获取|了解|查看更多)|欢迎(?:关注|订阅|加入)|点赞[、，,和及\\s]*(?:在看|转发|收藏)|未经.{0,25}(?:许可|授权).{0,30}(?:转载|使用)).*");
    private static final Pattern RELATED = Pattern.compile("^(?:相关阅读|相关推荐|推荐阅读|为你推荐|猜你喜欢|更多精彩内容|相关文章)[：:。\\s]*$");
    private static final Pattern NORMALIZE = Pattern.compile("[\\s\\p{Punct}，。；：！？、‘’“”·—]");
    private static final Pattern INLINE_SPACE = Pattern.compile("[\\t \\x0B\\f\\r]+");
    private static final Pattern COPYRIGHT = Pattern.compile("(?i)^(?:版权所有|版权声明|Copyright.*|未经.{0,20}(?:许可|授权).{0,30}转载).*");
    private static final Pattern BYLINE = Pattern.compile("^(?:责任编辑|原文链接|原文地址)[：:].*");
    private static final Pattern AUTHOR_PROMO = Pattern.compile("(?i)^[\\p{So}\\p{Sk}\\ufe0f\\s*#➤·-]*(?:"
            + "(?:作者简介|作者介绍|关于作者|作者名片|本文作者|作者信息|作者小传)\\s*(?:[:：].*|$)"
            + "|(?:更多(?:内容|资讯|文章)?请关注|推广合作|商务(?:合作|联系)|广告(?:投放|合作)|联系作者|关注我的|欢迎访问我的|加入读者群|订阅我的|follow me (?:on|at) ).*"
            + "|.{0,96}(?:社区 *KOL|技术作者|博主|自媒体人|个人品牌|粉丝数?)\\s*[,，、·:： ]*.{0,32}(?:粉丝|万\\+|曝光(?:量)?(?:百|千|过|\\d)|阅读量达).*"
            + "|(?:持续|已)?出版(?:多部|多本|过多本).{0,72}(?:深度参与|全面拥抱|个人博客|著有|欢迎关注).*)$");
    private static final Pattern LINK_LINE = Pattern.compile("(?i)^(?:[🔗👉→]\\s*)?(?:https?://)?(?:[a-z0-9-]+\\.)+[a-z]{2,20}(?:/\\S*)?$");
    private static final Pattern APPENDIX = Pattern.compile("(?i)^[#*\\s【]*(?:(?:[一二三四五六七八九十百零〇\\d]{1,5}|第.{1,3}节)[、.．)）:：\\s]+)?"
            + "(?:参考(?:资料|文献|链接|来源)|资料(?:与数据)?来源|信息来源(?:与持续验证)?|引用(?:资料|文献|来源)|来源与参考|"
            + "sources(?: and references)?|references|bibliography|further reading)[】*：:\\s]*$");
    private static final Pattern CHECKLIST = Pattern.compile("^(?:验证清单|持续验证|后续验证)[：:]?$");
    private static final Pattern CITATION = Pattern.compile("(?i)^(?:资料与数据截至|数据截至|站内前作|\\[\\d{1,3}\\]|.{1,72}(?:https?://|官网|文档|发布文|发布帖|发布公告|仓库|github|\\d{4}[-年]\\d{1,2}[-月])).*");
    private static final Pattern END_SENTENCE = Pattern.compile(".*[。！？.!?]$");
    // Limit dictionary headings and the // example convention to vocabulary entries.
    private static final Pattern WORD_PAGE = Pattern.compile("(?i)^https?://(?:[\\w-]+\\.)?merriam-webster\\.com/(?:word-of-the-day|wotd|dictionary)(?:[/#?]|$)");
    private static final Pattern WORD_INTRO = Pattern.compile("(?i)^Merriam[- ]Webster['’]s Word of the Day(?: for [a-z]+ \\d{1,2},? \\d{4})? is\\s*[:：]\\s*");
    private static final Pattern WORD_HEADER = Pattern.compile("^([\\p{L}’' -]{1,96}?) *[•·\\u0095]? *\\\\([^\\\\]{1,112})\\\\ *[•·\\u0095]? *([\\p{L} ,/.-]{1,96})$");
    private static final Pattern WORD_LABEL = Pattern.compile("(?i)(?:examples?|例句|示例|例子) *[:：]|(?:did you know|你知道吗|你知道么) *[?？]");
    private static final Pattern WORD_LINK = Pattern.compile("(?i)\\[([^\\]\\n]{1,100})\\]\\(https?://(?:www\\.)?merriam-webster\\.com/dictionary/[^\\s)]+\\)");
    private static final Pattern RULE = Pattern.compile("[←→↑↓↗↘➜➔➤▸►▶◀»«›‹<>＞＜|｜ ]+|[-—–─═_*=•·|｜ ]{3,}");
    private static final Pattern NAVIGATION = Pattern.compile("(?i)[←→▸▶◀►»«›‹<> ]*(?:(?:see|view|read) (?:the )?(?:full )?(?:dictionary )?entry|read more|continue reading|view in browser|"
            + "listen (?:now|to (?:(?:this|the|our) )?(?:podcast|episode|audio|pronunciation|word of the day))|"
            + "subscribe(?: (?:now|here|to (?:the |our )?(?:podcast|newsletter|word of the day)))?|"
            + "(?:previous|next) (?:word|entry|article|post)|back to top|read more about this topic|download: *podcast mp3|"
            + "查看(?:完整)?(?:词条|条目|词典释义)|点击收听|阅读全文|订阅播客|返回顶部|上一篇|下一篇|最新评论)"
            + "[ !！.。…:：←→↑↓↗↘➜➔➤▸▶◀►»«›‹<>＞＜]*");
    private static final Pattern NAV_LINK = Pattern.compile("\\[([^\\]]{1,128})\\]\\(https?://\\S+\\)");
    private static final Pattern FOOTER = Pattern.compile("(?i)(?:the post .{1,400} (?:appeared first|first appeared) on .{1,150}|premium members: *(?:pdf )?transcript(?: *\\| *[^\\n|]{1,45}){1,10})");
    private MaterialCleaner() {}
    private static Set<String> set(String value) { return new HashSet<>(Arrays.asList(value.split(" "))); }
    private static String norm(String value) { return NORMALIZE.matcher(value).replaceAll("").toLowerCase(Locale.ROOT); }
    private static String field(JSONObject row, String key) { return row == null ? "" : row.optString(key, ""); }
    private static String decode(String value) {
        for (int pass = 0; pass < 3; pass++) {
            Matcher m = ENTITY.matcher(value); StringBuffer out = new StringBuffer(); boolean changed = false;
            while (m.find()) {
                String token = m.group(1), replacement = m.group();
                try {
                    if (token.startsWith("#")) {
                        int point = Integer.parseInt(token.substring(token.toLowerCase(Locale.ROOT).startsWith("#x") ? 2 : 1), token.toLowerCase(Locale.ROOT).startsWith("#x") ? 16 : 10);
                        if (Character.isValidCodePoint(point)) replacement = new String(Character.toChars(point));
                    } else {
                        switch (token.toLowerCase(Locale.ROOT)) {
                            case "amp": replacement = "&"; break; case "lt": replacement = "<"; break;
                            case "gt": replacement = ">"; break; case "quot": replacement = "\""; break;
                            case "apos": replacement = "'"; break; case "nbsp": replacement = " "; break;
                        }
                    }
                } catch (IllegalArgumentException ignored) { }
                changed |= !replacement.equals(m.group()); m.appendReplacement(out, Matcher.quoteReplacement(replacement));
            }
            m.appendTail(out); value = out.toString(); if (!changed) break;
        }
        return value;
    }
    private static String protect(String value, Pattern pattern, List<String> protectedText, boolean html) {
        Matcher matcher = pattern.matcher(value); StringBuffer out = new StringBuffer();
        while (matcher.find()) {
            String code = html ? "```\n" + decode(matcher.group(2)) + "\n```" : matcher.group();
            int index = protectedText.size(); protectedText.add(code);
            matcher.appendReplacement(out, Matcher.quoteReplacement("\n\ue100ZGCODE" + index + "\ue101\n"));
        }
        matcher.appendTail(out); return out.toString();
    }
    static String clean(String text, JSONObject item) {
        String value = text == null ? "" : text.replace("\u0000", "").replace("\u200b", "");
        if (value.trim().isEmpty()) return "";
        List<String> protectedText = new ArrayList<>();
        if (value.indexOf('<') < 0 && value.indexOf('&') < 0 && value.indexOf('`') < 0 && !value.contains("~~~"))
            return finish(value, item, protectedText);
        value = protect(value, CODE, protectedText, false);
        value = protect(value, HTML_CODE, protectedText, true); value = decode(value);
        value = protect(value, HTML_CODE, protectedText, true);
        StringBuilder plain = new StringBuilder(); List<String> stack = new ArrayList<>(); List<Boolean> hidden = new ArrayList<>();
        Matcher markup = MARKUP.matcher(value); int last = 0, blocked = 0;
        boolean hfBlog=field(item,"url").startsWith("https://huggingface.co/blog/");
        while (markup.find()) {
            if (blocked == 0) plain.append(value, last, markup.start()); last = markup.end();
            String raw = markup.group(); Matcher name = TAG_NAME.matcher(raw);
            if (!name.find()) continue;
            String tag = name.group(2).toLowerCase(Locale.ROOT); boolean closing = !name.group(1).isEmpty();
            if (!TAGS.contains(tag)) { if (blocked == 0) plain.append(raw); continue; }
            if (closing) {
                for (int i = stack.size() - 1; i >= 0; i--) if (stack.get(i).equals(tag)) {
                    for (int j = stack.size() - 1; j >= i; j--) { if (hidden.remove(j)) blocked--; stack.remove(j); } break;
                }
                if (blocked == 0 && BLOCK.contains(tag)) plain.append('\n');
            } else {
                boolean hide = DROP.contains(tag) || hfBlog && raw.contains("not-prose") || raw.matches("(?is).*\\bhidden(?:\\s|=|>).*|.*aria-hidden\\s*=\\s*['\"]?true.*|.*display\\s*:\\s*none.*") || NOISE_ATTR.matcher(raw).find();
                if (blocked == 0 && !hide && BLOCK.contains(tag)) plain.append('\n');
                if (blocked == 0 && !hide && ("td".equals(tag) || "th".equals(tag))) {
                    int i = plain.length()-1;
                    while (i >= 0 && (plain.charAt(i)==' ' || plain.charAt(i)=='\t')) i--;
                    if (i>=0 && plain.charAt(i)!='\n') plain.append(" ｜ ");
                }
                if (!VOID.contains(tag) && !raw.endsWith("/>")) {
                    // Malformed pages cannot grow an unbounded parser stack.
                    if (stack.size() >= 512) return finish(plain.toString(), item, protectedText);
                    stack.add(tag); hidden.add(hide); if (hide) blocked++;
                }
            }
        }
        if (blocked == 0) plain.append(value.substring(last));
        return finish(plain.toString(), item, protectedText);
    }
    private static String readingLine(String line, boolean dictionary) {
        if (line.length() <= 600 && FOOTER.matcher(line).matches()) return "";
        if (dictionary) {
            if (line.startsWith("Merriam")) line = WORD_INTRO.matcher(line).replaceFirst("");
            if (line.startsWith("// ")) line = line.substring(3).trim();
            if (line.length() < 40 && WORD_LABEL.matcher(line).matches()) return "";
            if (line.indexOf('\\') >= 0 && line.length() <= 330) {
                Matcher header = WORD_HEADER.matcher(line.replace("&bull;", "•"));
                if (header.matches()) return header.group(1).trim() + " · " + header.group(2).trim() + " · " + header.group(3).trim();
            }
            if (line.contains("](")) line = WORD_LINK.matcher(line).replaceAll("$1");
        }
        if (line.length() <= 140 || line.startsWith("[") && line.length() <= 2500) {
            String label = line;
            if (line.startsWith("[")) {
                Matcher link = NAV_LINK.matcher(line);
                if (link.matches()) label = link.group(1);
            }
            if (label.indexOf('&') >= 0) label = label.replace("&rarr;","→").replace("&raquo;","»").replace("&rsaquo;","›");
            if (RULE.matcher(label).matches() || NAVIGATION.matcher(label).matches()) return "";
        }
        return line;
    }
    private static String finish(String value, JSONObject item, List<String> protectedText) {
        Set<String> header = new HashSet<>(); String title = field(item, "title"), author = field(item, "author"), source = field(item, "source");
        if (source.isEmpty()) source = field(item, "source_name");
        String sourceShort = source.split("[·|｜]", 2)[0].trim();
        boolean dictionary = WORD_PAGE.matcher(field(item, "url")).find() || sourceShort.equalsIgnoreCase("Merriam-Webster")
                || source.startsWith("Merriam-Webster") && (source.contains("每日一词") || source.contains("Word of the Day"));
        for (String text : new String[]{title, author, "作者：" + author, "作者:" + author, source, sourceShort, "来源：" + source, "来源:" + source, "来源：" + sourceShort, "来源:" + sourceShort}) if (!text.isEmpty()) header.add(norm(text));
        try {
            String published = field(item, "published"); if (published.isEmpty()) published = field(item, "published_at");
            ZonedDateTime moment = Instant.parse(published).atZone(ZoneId.of("Asia/Shanghai"));
            for (String format : new String[]{"yyyy-MM-dd", "yyyy/MM/dd", "HH:mm:ss", "HH:mm", "yyyy-MM-dd HH:mm:ss", "yyyy年M月d日"}) header.add(norm(moment.format(DateTimeFormatter.ofPattern(format))));
        } catch (Exception ignored) { }
        List<String> lines = new ArrayList<>();
        for (String line : value.split("\\r?\\n")) {
            line = INLINE_SPACE.matcher(line.replace('\u00a0', ' ')).replaceAll(" ").trim();
            if (line.isEmpty()) continue;
            if (!dictionary && lines.isEmpty() && WORD_INTRO.matcher(line).find()) dictionary = true;
            if (!line.contains("\ue100ZGCODE")) line = readingLine(line,dictionary);
            if (!line.isEmpty()) lines.add(line);
        }
        Set<Integer> metadataBlock = new HashSet<>();
        // Some RSS timestamps differ from the page clock. Strip only an
        // evidenced opening furniture block, not arbitrary short names/dates.
        String fullSource = norm("来源：" + source), shortSource = norm("来源：" + sourceShort);
        for (int end = 0; !sourceShort.isEmpty() && end < Math.min(24, lines.size()); end++) {
            String lineKey = norm(lines.get(end));
            if (!lineKey.equals(fullSource) && !lineKey.equals(shortSource)) continue;
            int start = -1; boolean date = false, clock = false, coherent = true;
            for (int i = Math.max(0, end - 5); i < end; i++) if (!title.isEmpty() && norm(lines.get(i)).equals(norm(title))) { start = i; break; }
            if (start < 0) continue;
            for (int i = start + 1; i < end; i++) {
                String line = lines.get(i);
                if (line.matches("[0-9]{4}[-/年][0-9]{1,2}[-/月][0-9]{1,2}日?")) date = true;
                else if (line.matches("[0-9]{1,2}:[0-9]{2}(?::[0-9]{2})?")) clock = true;
                else if (!line.matches("[\\p{IsHan}A-Za-z ·]{2,16}")) coherent = false;
            }
            if (date && clock && coherent) for (int i = start; i <= end; i++) metadataBlock.add(i);
        }
        StringBuilder out = new StringBuilder(); String prior = ""; boolean opening = true;
        int promo = -2;
        for (int i = 0; i < lines.size(); i++) {
            String line = lines.get(i);
            if (opening && metadataBlock.contains(i)) continue;
            String key = norm(line);
            if (!line.contains("\ue100ZGCODE")) {
                if (line.length() <= 280 && AUTHOR_PROMO.matcher(line).matches()) { promo = i; continue; }
                if (i == promo + 1 && line.length() <= 512 && LINK_LINE.matcher(line).matches()) { promo = i; continue; }
                if (line.equals("来源正文")) continue;
                if (line.length() <= 52 && out.length() >= 40 && APPENDIX.matcher(line).matches()) {
                    boolean ambiguous = line.contains("资料来源") || line.contains("信息来源") && !line.contains("持续验证")
                            || line.toLowerCase(Locale.ROOT).contains("sources");
                    if (!ambiguous || i+1 == lines.size() || CITATION.matcher(lines.get(i+1)).matches()
                            || LINK_LINE.matcher(lines.get(i+1)).matches()) break;
                }
                if (line.length() <= 24 && out.length() >= 40 && CHECKLIST.matcher(line).matches()
                        && i+1 < lines.size() && CITATION.matcher(lines.get(i+1)).matches()) break;
                if (RELATED.matcher(line).matches() && out.length() >= 200) break;
                if (line.length() < 220 && COPYRIGHT.matcher(line).matches()) { if (i >= lines.size() * .6 && out.length() >= 200) break; continue; }
                if (line.length() <= 130 && PROMO.matcher(line).matches()) continue;
                if (line.length() <= 220 && BYLINE.matcher(line).matches()) continue;
                if (opening && i < 24) {
                    if (header.contains(key)) continue;
                    if (!author.isEmpty() && line.contains(author) && line.length() < 85 && line.matches(".*(?:发自|编辑于|编译自)\\s*\\S+.*")) continue;
                    if (!sourceShort.isEmpty() && line.startsWith(sourceShort) && line.length() < 100 && line.matches(".*(?:公众号|微信号|出品).*")) continue;
                }
                if (line.length() >= 30 && key.equals(prior)) continue;
            }
            if (out.length() > 0) out.append('\n'); out.append(line); prior = key;
            if (line.contains("\ue100ZGCODE") || line.length() >= 40 || END_SENTENCE.matcher(line).matches()) opening = false;
        }
        if (protectedText.isEmpty()) return out.toString().trim();
        // Restore all code spans in one pass even for book-length Markdown.
        Matcher span = Pattern.compile("\ue100ZGCODE([0-9]{1,9})\ue101").matcher(out);
        StringBuffer result = new StringBuffer(out.length());
        while (span.find()) {
            int i = Integer.parseInt(span.group(1));
            if (i < protectedText.size()) span.appendReplacement(result, Matcher.quoteReplacement(protectedText.get(i)));
        }
        span.appendTail(result);
        return result.toString().trim();
    }
    static boolean roundup(String title) {
        String[] parts = title.split("[;；]|\\s+[|｜]\\s+");
        if (parts.length < 3) return false; for (String part : parts) if (norm(part).length() < 6) return false; return true;
    }
    static boolean concrete(String text, String title) {
        String normalized = norm(text == null ? "" : text), headline = norm(title == null ? "" : title);
        if (normalized.length() < 40 || roundup(title == null ? "" : title)) return false;
        if (!headline.isEmpty() && (headline.contains(normalized) || normalized.replace(headline, "").isEmpty() || (normalized.startsWith(headline) && normalized.length() - headline.length() < 25))) return false;
        return !text.matches("(?is)https?://\\S+|(?:点击)?(?:查看|阅读|继续阅读)(?:全文|原文)[。.!！…>\\s]*|(?:read\\s*more|continue\\s*reading)[.\\s>]*");
    }
    static String material(JSONObject row) {
        String fallback = "";
        for (String key : new String[]{"sourceText", "sourceSummary", "summary"}) {
            // An AI summary does not become source evidence just because the source is absent.
            if ("summary".equals(key) && row.optBoolean("aiPrepared")) continue;
            String text = clean(row.optString(key, ""), row);
            if (concrete(text, row.optString("title"))) return text;
            if (fallback.isEmpty()) fallback = text;
        }
        return fallback;
    }
    static boolean isConcrete(JSONObject row) { return concrete(material(row), row.optString("title")); }
    static long characters(String text) { return text.codePoints().filter(c -> !Character.isWhitespace(c) && !Character.isSpaceChar(c)).count(); }
    static boolean direct(JSONObject row) {
        String text=material(row);
        return concrete(text,row.optString("title")) && characters(text)<=1000;
    }
    static String excerpt(String text, int limit) {
        if (text.length() <= limit) return text;
        String first = text.substring(0, limit); int end = Math.max(first.lastIndexOf('。'), Math.max(first.lastIndexOf('！'), first.lastIndexOf('\n')));
        return (end >= limit / 3 ? first.substring(0, end + 1) : first) + "…";
    }
    static boolean edited(String summary, JSONObject item) {
        if (!concrete(summary, item.optString("title"))) return false;
        String material = material(item); if (material.length() < 500 || summary.length() < 180) return true;
        String source = material.replaceAll("\\s+", ""); int copied = 0, total = 0;
        for (String part : summary.split("[。！？.!?\\n]+")) { part = part.replaceAll("\\s+", ""); if (part.length() < 12) continue; total += part.length(); if (source.contains(part)) copied += part.length(); }
        return total == 0 || copied < .92 * total;
    }
}
