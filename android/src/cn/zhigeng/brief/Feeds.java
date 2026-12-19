package cn.zhigeng.brief;

import android.util.Xml;
import org.json.JSONArray;
import org.json.JSONObject;
import org.xmlpull.v1.XmlPullParser;
import java.io.ByteArrayInputStream;
import java.io.ByteArrayOutputStream;
import java.io.InputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.net.URI;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.time.Instant;
import java.time.ZonedDateTime;
import java.time.format.DateTimeFormatter;
import java.util.Locale;
import java.util.Collections;
import java.util.Set;

final class Feeds {
    private static final java.util.regex.Pattern PODCAST_PROMOTION = java.util.regex.Pattern.compile(
        "(?:6 Minute English now has a VIDEO VERSION!|TRANSCRIPT AND WORKSHEET|"
        + "FIND BBC LEARNING ENGLISH HERE:|Sign up for our email newsletter|Follow us on social media|"
        + "^[ \\t✔️]*(?:As always,\\s*)?(?:"
        + "(?:Get|Find|You can find|Read along with|Test yourself with|To practi[cs]e)\\b[^\\n]*(?:transcript|worksheet|quiz)\\b|"
        + "(?:Have you signed up|Subscribe to|(?:And )?sign up)\\b[^\\n]*\\bour\\b|"
        + "(?:Have you tried|Find) our (?:other )?podcasts?\\b|"
        + "Check out this video series\\b|LEARN ABOUT TENSES:|"
        + "Learn English from authentic BBC programme clips\\b|"
        + "Listen to (?:natural English conversations with Real Easy English|Hannah['’]s podcast)\\b))",
        java.util.regex.Pattern.CASE_INSENSITIVE | java.util.regex.Pattern.MULTILINE);
    static String text(String value, int limit) {
        String clean = MaterialCleaner.clean(value, null);
        return clean.length() > limit ? clean.substring(0, limit) : clean;
    }
    static String safeUrl(String value) throws Exception {
        if (value == null || value.trim().length() > 2048) throw new IllegalArgumentException("链接过长或为空");
        URI uri = new URI(value.trim());
        if (!"https".equalsIgnoreCase(uri.getScheme()) || uri.getHost() == null || uri.getRawUserInfo() != null)
            throw new IllegalArgumentException("链接需为 HTTPS 网站地址");
        return uri.toASCIIString();
    }
    static String canonical(String value) throws Exception {
        URI uri = new URI(safeUrl(value));
        String query = uri.getRawQuery();
        if (query != null) {
            StringBuilder kept = new StringBuilder();
            for (String part : query.split("&")) if (!part.matches("(?i)(utm_[^=]*|from|spm|source|share_source|share_medium)=.*")) {
                if (kept.length() > 0) kept.append('&'); kept.append(part);
            }
            query = kept.length() == 0 ? null : kept.toString();
        }
        String path = uri.getRawPath();
        return "https://" + uri.getRawAuthority().toLowerCase(Locale.ROOT) + (path == null || path.isEmpty() ? "/" : path)
                + (query == null ? "" : "?" + query);
    }
    static String id(String value) throws Exception {
        byte[] digest = MessageDigest.getInstance("SHA-256").digest(value.getBytes(StandardCharsets.UTF_8));
        StringBuilder out = new StringBuilder(); for (int i = 0; i < 12; i++) out.append(String.format(Locale.ROOT, "%02x", digest[i]));
        return out.toString();
    }
    static byte[] download(String url) throws Exception {
        return download(url, null);
    }
    static byte[] download(String url, String requestedType) throws Exception {
        String current = safeUrl(url);
        for (int redirect = 0; redirect < 5; redirect++) {
            HttpURLConnection c = (HttpURLConnection) new URL(current).openConnection();
            c.setConnectTimeout(7000); c.setReadTimeout(9000); c.setInstanceFollowRedirects(false);
            c.setRequestProperty("User-Agent", "Mozilla/5.0 ZhiGengAndroid/1.0");
            c.setRequestProperty("Accept", requestedType != null ? requestedType : "api.github.com".equalsIgnoreCase(new URI(current).getHost()) ?
                    "application/vnd.github+json" : "application/rss+xml, application/atom+xml, application/json, text/xml, */*");
            if (new URI(current).getHost().endsWith("bilibili.com")) c.setRequestProperty("Referer", "https://www.bilibili.com/");
            try {
                int status = c.getResponseCode();
                if (status >= 300 && status < 400) {
                    String location = c.getHeaderField("Location");
                    if (location == null) throw new IllegalStateException("来源跳转地址缺失");
                    current = safeUrl(new URI(current).resolve(location).toString()); continue;
                }
                if (status != 200) throw new IllegalStateException("来源 HTTP " + status);
                try (InputStream stream = c.getInputStream(); ByteArrayOutputStream out = new ByteArrayOutputStream()) {
                    byte[] buffer = new byte[8192]; int read;
                    while ((read = stream.read(buffer)) != -1) {
                        if (out.size() + read > 2500000) throw new IllegalStateException("来源内容过大");
                        out.write(buffer, 0, read);
                    }
                    return out.toByteArray();
                }
            } finally { c.disconnect(); }
        }
        throw new IllegalStateException("来源跳转过多");
    }
    static JSONObject item(JSONObject source, String title, String url, String body, String published) throws Exception {
        return item(source, title, url, body, published, "");
    }
    static JSONObject item(JSONObject source, String title, String url, String body, String published, String author) throws Exception {
        String cleanTitle = text(title, 350);
        String cleanAuthor = text(author, 120);
        JSONObject metadata = new JSONObject().put("title", cleanTitle).put("source", source.optString("name")).put("url",url).put("published", date(published)).put("author", cleanAuthor);
        String cleanBody = MaterialCleaner.clean(body, metadata);
        if (url.matches("(?i)https://(?:www\\.)?npr\\.org/.*"))
            cleanBody = cleanBody.replaceFirst("(?i)\\s*\\(Image credit: [^\\n]+\\)\\s*$", "").trim();
        boolean podcast = source.optString("url").matches("https://podcasts\\.files\\.bbci\\.co\\.uk/p02pc9(?:tn|wq)\\.rss/?");
        if (podcast) {
            java.util.regex.Matcher promotion = PODCAST_PROMOTION.matcher(cleanBody);
            if (promotion.find()) cleanBody = cleanBody.substring(0, promotion.start()).trim();
        }
        if (cleanTitle.isEmpty() || !MaterialCleaner.concrete(cleanBody, cleanTitle)) return null;
        String link = canonical(url);
        String group = PublicSources.group(source);
        return new JSONObject().put("id", id(link)).put("title", cleanTitle).put("url", link)
                .put("reading", group.isEmpty() ? null : group).put("partial",source.has("reading") && ReadingText.partial(body) ? Boolean.TRUE : null)
                .put("summary", MaterialCleaner.excerpt(cleanBody, 700)).put("sourceText", cleanBody).put("appraisal", "")
                .put("source", source.optString("name")).put("sourceId", source.optString("id"))
                .put("author", cleanAuthor).put("sourceScope", podcast ? "podcast_description" : "article")
                .put("category", source.optString("category", "时事"))
                .put("published", date(published)).put("fetchedAt", Instant.now().toString())
                .put("read", false).put("saved", false).put("deleted", false);
    }
    static String date(String value) {
        if (value == null || value.trim().isEmpty()) return "";
        try { return Instant.parse(value).toString(); } catch (Exception ignored) { }
        try { return ZonedDateTime.parse(value, DateTimeFormatter.RFC_1123_DATE_TIME).toInstant().toString(); } catch (Exception ignored) { }
        try { return ZonedDateTime.parse(value).toInstant().toString(); } catch (Exception ignored) { }
        if (value.matches("[0-9]{10}")) return Instant.ofEpochSecond(Long.parseLong(value)).toString();
        return text(value, 80);
    }
    static JSONArray fetch(JSONObject source) throws Exception {
        return fetch(source, Collections.emptySet());
    }
    static JSONArray fetch(JSONObject source, Set<String> known) throws Exception {
        if ("github".equals(source.optString("type"))) return GitHubFeed.fetch(source);
        if ("bilibili".equals(source.optString("type"))) return bilibili(source);
        JSONArray rss = parseRss(download(source.getString("url")), source, known);
        if (!source.has("reading")) return rss;
        return ReadingText.filter(rss, source, known);
    }
    static JSONArray parseRss(byte[] bytes, JSONObject source) throws Exception {
        return parseRss(bytes,source,null);
    }
    private static JSONArray parseRss(byte[] bytes, JSONObject source, Set<String> known) throws Exception {
        boolean linkedBlog=known!=null && "https://huggingface.co/blog/feed.xml".equals(source.optString("url"));
        int attempted=0;
        XmlPullParser p = Xml.newPullParser(); p.setFeature(XmlPullParser.FEATURE_PROCESS_NAMESPACES, true);
        p.setInput(new ByteArrayInputStream(bytes), null);
        JSONArray rows = new JSONArray(); boolean inItem = false;
        int itemDepth = -1; String field = ""; int fieldDepth = -1; StringBuilder content = new StringBuilder();
        String title = "", link = "", body = "", published = "", author = "";
        boolean fullField = false;
        for (int event = p.getEventType(); event != XmlPullParser.END_DOCUMENT; event = p.next()) {
            if (event == XmlPullParser.DOCDECL) throw new IllegalArgumentException("不支持包含外部声明的订阅");
            if (event == XmlPullParser.START_TAG) {
                String name = p.getName();
                if (!inItem && ("item".equals(name) || "entry".equals(name))) {
                    inItem = true; itemDepth = p.getDepth(); title = ""; link = ""; body = ""; published = ""; author = ""; fullField=false;
                } else if (inItem && p.getDepth() == itemDepth + 1) {
                    field = name; fieldDepth = p.getDepth(); content.setLength(0);
                    if ("link".equals(name)) {
                        String href = p.getAttributeValue(null, "href"), rel = p.getAttributeValue(null, "rel");
                        if (href != null && (rel == null || "alternate".equals(rel))) link = href;
                    }
                } else if (inItem && p.getDepth() > fieldDepth && ("p".equals(name) || "div".equals(name) || "br".equals(name) || "li".equals(name))) {
                    content.append("<br>");
                }
            } else if (event == XmlPullParser.TEXT && inItem && !field.isEmpty()) {
                content.append(p.getText());
            } else if (event == XmlPullParser.END_TAG && inItem) {
                if (p.getDepth() > fieldDepth && ("p".equals(p.getName()) || "div".equals(p.getName()) || "li".equals(p.getName()))) content.append("<br>");
                if (p.getDepth() == fieldDepth) {
                    String value = content.toString();
                    if ("title".equals(field)) title = value;
                    else if ("link".equals(field) && !value.trim().isEmpty()) link = value.trim();
                    else if (("description".equals(field) || "summary".equals(field) || "content".equals(field) || "encoded".equals(field)) && value.length() > body.length()) {
                        body = value;
                        fullField = "content".equals(field) || "encoded".equals(field);
                    }
                    else if ("author".equals(field) || "creator".equals(field)) author = value;
                    else if ("pubDate".equals(field) || "published".equals(field) || "updated".equals(field) || "date".equals(field)) published = value;
                    field = ""; fieldDepth = -1;
                }
                if (p.getDepth() == itemDepth) {
                    try {
                        if (link.isEmpty()) throw new IllegalArgumentException("缺少文章链接");
                        if (link.startsWith("http://")) link = "https://" + link.substring(7);
                        if (!link.startsWith("https://")) link = new URI(source.getString("url")).resolve(link).toString();
                        JSONObject row = item(source, title, link, body, published, author);
                        if (row != null) rows.put(row.put("rssExcerpt",!fullField || ReadingText.partial(body) || ReadingText.looksShort(row)));
                        // Hugging Face publishes only links. Follow the newest unseen
                        // same-site entry and require a real article before admitting it.
                        else if (linkedBlog && body.trim().isEmpty() && link.startsWith("https://huggingface.co/blog/")
                                && !known.contains(id(canonical(link)))) {
                            attempted++;
                            String html=new String(download(link,"text/html"),StandardCharsets.UTF_8);
                            String text=ReadingText.extract(html,new JSONObject().put("url",link).put("title",title));
                            if (ReadingText.substantial(text)) {
                                row=item(source,title,link,text,published,author);
                                if (row!=null) rows.put(row.put("pageText",true).put("rssExcerpt",false));
                            }
                        }
                    } catch (Exception ignored) { }
                    inItem = false; if (rows.length() >= 25 || linkedBlog && (rows.length()>0 || attempted>=2)) break;
                }
            }
        }
        return rows;
    }
    private static JSONArray bilibili(JSONObject source) throws Exception {
        JSONObject payload = new JSONObject(new String(download("https://api.bilibili.com/x/web-interface/popular?ps=20&pn=1"), StandardCharsets.UTF_8));
        if (payload.optInt("code", -1) != 0) throw new IllegalStateException("B站暂时无法读取");
        JSONArray rows = payload.getJSONObject("data").getJSONArray("list"), result = new JSONArray();
        for (int i = 0; i < rows.length(); i++) {
            JSONObject r = rows.getJSONObject(i); String bvid = r.optString("bvid");
            if (!bvid.matches("BV[A-Za-z0-9]+")) continue;
            String description = r.optString("desc");
            if (MaterialCleaner.clean(description, null).length() < 20) continue;
            JSONObject row = item(source, r.optString("title"), "https://www.bilibili.com/video/" + bvid, "视频简介：" + description, r.optString("pubdate"));
            if (row != null) { row.put("aid", r.optString("aid")).put("videoDescription", true); result.put(row); }
        }
        return result;
    }
    static JSONArray comments(JSONObject item) throws Exception {
        String aid = item.optString("aid");
        if (!aid.matches("[0-9]+")) return new JSONArray();
        JSONObject payload = new JSONObject(new String(download("https://api.bilibili.com/x/v2/reply?type=1&oid=" + aid + "&sort=2&pn=1&ps=5"), StandardCharsets.UTF_8));
        if (payload.optInt("code", -1) != 0) throw new IllegalStateException("B站评论暂时不可用");
        JSONArray result = new JSONArray(), rows = payload.getJSONObject("data").optJSONArray("replies");
        if (rows == null) return result;
        for (int i = 0; i < rows.length() && i < 5; i++) {
            JSONObject r = rows.getJSONObject(i); String message = MaterialCleaner.clean(r.getJSONObject("content").optString("message"), null);
            if (!message.isEmpty()) result.put(new JSONObject().put("author", text(r.getJSONObject("member").optString("uname"), 80))
                    .put("text", message).put("source","B站").put("createdAt",r.optLong("ctime")>0?java.time.Instant.ofEpochSecond(r.optLong("ctime")).toString():"").put("url", item.getString("url") + "#reply" + r.optString("rpid")));
        }
        return result;
    }
}
