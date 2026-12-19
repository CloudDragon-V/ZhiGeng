package cn.zhigeng.brief;

import java.net.URI;
import java.nio.charset.StandardCharsets;
import java.time.Instant;
import java.time.temporal.ChronoUnit;
import java.util.Set;
import java.util.regex.Matcher;
import java.util.regex.Pattern;
import org.json.JSONArray;
import org.json.JSONObject;

/** Reading display rules and checks for newly acquired material. */
final class ReadingText {
    private static final Pattern NOTICE = Pattern.compile("(?m)^[ \\t]*(?:【?阅读提示】?[：:]?[ \\t]*)?【?(?:事实待核实|情绪表达较多)】?[。！]?[ \\t]*$|^[ \\t]*【?阅读提示】?[：:]?[ \\t]*$");
    private static final Pattern ENGLISH = Pattern.compile("(?i)\\b(?:a|an|the|this|that|these|those|there|with|about|because|for|of|and|from|to|into|on|in|or|when|at|his|her|our|have|has|had|been|are|was|is|were|would|it|i|we|you|he|she|they|can|how|what|your|but)\\b");

    static String visible(String text) {
        if (!(text.contains("阅读提示") || text.contains("事实待核实") || text.contains("情绪表达较多"))) return text;
        return NOTICE.matcher(text).replaceAll("").replaceAll("\\n{3,}", "\n\n").trim();
    }

    // Classify actual prose, independently of the subscription, headline or AI response.
    static boolean english(String text) {
        int words=0, han=0, letters=0, length=Math.min(text.length(),4096);
        boolean inWord=false;
        for(int i=0;i<length;i++) {
            char ch=text.charAt(i);
            boolean latin=ch>='a' && ch<='z' || ch>='A' && ch<='Z';
            if (latin) { letters++; if (!inWord) words++; }
            else if (ch>='\u3400' && ch<='\u9fff') han++;
            inWord=latin;
        }
        if (letters<28 || words<6 || han*3>words) return false;
        Matcher match=ENGLISH.matcher(text).region(0,length);
        return match.find() && (words<14 || match.find());
    }

    static String interpretation(String summary, String source) {
        String rest = summary.startsWith(source) ? summary.substring(source.length()).trim() : summary;
        if (rest.isEmpty() || source.contains(rest)) return "";
        for (int i=0;i<rest.length();i++) if (rest.charAt(i)>='\u3400' && rest.charAt(i)<='\u9fff') return rest;
        return "";
    }

    // Translation and display must always use exactly the same span. Count Unicode
    // code points rather than Java char units, and prefer a real sentence ending.
    private static String span(String text, int start, int target, int maximum) {
        int visible=0, best=0, lastSpace=0, limit=0, distance=Integer.MAX_VALUE;
        for (int i=start; i<text.length();) {
            int ch=text.codePointAt(i);
            i+=Character.charCount(ch);
            boolean whitespace=Character.isWhitespace(ch)||Character.isSpaceChar(ch);
            if (!whitespace && ++visible > maximum) break;
            limit=i;
            if (whitespace && visible>=target*3/4) lastSpace=i;
            boolean boundary = ch=='\n' || "。！？".indexOf(ch)>=0
                    || ".!?".indexOf(ch)>=0 && (i==text.length() || Character.isWhitespace(text.charAt(i)));
            if(boundary && visible>=target*3/4 && Math.abs(visible-target)<distance){
                best=i; distance=Math.abs(visible-target);
            }
        }
        if (limit==text.length()) return text.substring(start);
        return text.substring(start,best>0?best:lastSpace>0?lastSpace:limit).trim();
    }
    static String englishExcerpt(String text) {return span(text,0,1800,2000);}
    static String digest(String text) {return span(text,0,550,700);}
    static String nextTranslation(String text, int start) {return span(text,start,4000,4500);}

    static String translation(JSONObject row, String excerpt) throws Exception {
        String text=row.optString("translation");
        if (text.isEmpty() || !Feeds.id(excerpt).equals(row.optString("translationOf"))) return "";
        return MaterialCleaner.clean(text,row);
    }
    static String validateTranslation(String raw, String excerpt, String summary, JSONObject item) {
        String text=MaterialCleaner.clean(raw,item);
        long han=text.codePoints().filter(c->c>=0x3400&&c<=0x9fff).count();
        if (text.equals(summary) || text.equals(excerpt) || han<(excerpt.length()<25?1:4) || MaterialCleaner.characters(text)*12<MaterialCleaner.characters(excerpt))
            throw new IllegalStateException("译文不完整，可重新翻译");
        return text;
    }

    private static final Pattern TEASER = Pattern.compile("(?i)(?:\\.{3,}|…+|\\[(?:…|\\.{3})\\]|(?:read more|continue reading|阅读全文|继续阅读)\\s*[→>.…]*)\\s*$");
    // A trailing “Read more” link remains evidence of an excerpt even after
    // MaterialCleaner removes the link from the text shown in the reader.
    private static final Pattern READ_MORE = Pattern.compile("(?i)(?:read more|continue reading|阅读全文|继续阅读)(?:[\\s→>…»›.。]|&(?:gt|raquo|rsaquo|rarr|nbsp|#\\d+);|</[a-z]+>)*$");
    static boolean partial(String raw) {
        return raw != null && READ_MORE.matcher(raw).region(Math.max(0,raw.length()-512),raw.length()).find();
    }
    private static final Pattern BODY = Pattern.compile("(?i)<(div|section|article|main)\\b[^>]{0,400}(?:entry-content|post-body|post-content|article[-_]?body|article[-_]?content|story[-_]?text\\b|story[-_]?body|content__article-body|rich_media_content|post__content|itemprop=['\"]articleBody)[^>]*>");
    private static final Pattern ARTICLE = Pattern.compile("(?i)<(article)\\b[^>]*>");
    private static final Pattern HF_BODY = Pattern.compile("(?i)<(div)\\b[^>]*\\bblog-content\\b[^>]*>");
    private static final Pattern LD = Pattern.compile("(?is)<script\\b[^>]*application/ld\\+json[^>]*>(.*?)</script\\s*>");

    static boolean substantial(String text) {
        return MaterialCleaner.characters(text) >= 200 && !TEASER.matcher(text).find();
    }

    private static String structured(Object node, int depth) {
        if (depth>6) return "";
        if (node instanceof JSONObject) {
            JSONObject obj=(JSONObject)node;
            return obj.opt("articleBody") instanceof String ? obj.optString("articleBody") : structured(obj.opt("@graph"),depth+1);
        }
        if (node instanceof JSONArray) {
            JSONArray rows=(JSONArray)node;
            for (int i=0; i<rows.length(); i++) {
                String body=structured(rows.opt(i),depth+1);
                if (!body.isEmpty()) return body;
            }
        }
        return "";
    }

    static String extract(String html, JSONObject row) {
        if (row.optString("url").startsWith("https://huggingface.co/blog/")) return container(html,row,HF_BODY);
        String body=container(html,row,BODY);
        if (body.isEmpty()) body=container(html,row,ARTICLE);
        if (body.isEmpty() || body.length()<1000) {
            Matcher ld=LD.matcher(html);
            while (ld.find()) {
                try {
                    String text=MaterialCleaner.clean(structured(new org.json.JSONTokener(ld.group(1)).nextValue(),0),row);
                    if (text.length()>body.length() && substantial(text)) body=text;
                } catch (org.json.JSONException ignored) { }
            }
        }
        return body;
    }
    private static String container(String html, JSONObject row, Pattern container) {
        Matcher start=container.matcher(html);
        if (!start.find()) return "";
        // Close the actual body before related stories or reader comments.
        Matcher tags = Pattern.compile("(?i)<(/?)" + start.group(1) + "\\b[^>]*>").matcher(html);
        tags.region(start.end(), html.length());
        int depth = 1;
        while (tags.find()) {
            depth += tags.group(1).isEmpty() ? 1 : -1;
            if (depth == 0) {
                String part = html.substring(start.end(), tags.start());
                return partial(part) ? "" : MaterialCleaner.clean(part.replaceAll("(?is)<!--.*?-->",""),row);
            }
        }
        return "";
    }

    private static String domain(String url) {
        return URI.create(url).getHost().toLowerCase(java.util.Locale.ROOT).replaceFirst("^www\\.", "");
    }

    static boolean looksShort(JSONObject row) {
        String body=row.optString("sourceText",row.optString("sourceSummary"));
        return MaterialCleaner.characters(body)<=1000 || TEASER.matcher(body).find() || row.optString("url").matches("(?i)https://(?:www\\.)?npr\\.org/.*");
    }

    static boolean needsPage(JSONObject row) {
        if (row.optBoolean("pageText") || row.optBoolean("videoDescription") || !row.optString("url").startsWith("https://")
                || row.optString("url").contains("merriam-webster.com/") || row.optString("url").startsWith("https://github.com/")
                || !(row.has("rssExcerpt") || row.has("sourceId") || "article".equals(row.optString("sourceScope")))) return false;
        String scope=row.optString("sourceScope","article");
        if (!("article".equals(scope) || "excerpt".equals(scope))) return false;
        return (row.has("rssExcerpt") ? row.optBoolean("rssExcerpt") : !row.optBoolean("bodyFile") && looksShort(row))
            && System.currentTimeMillis()-row.optLong("pageCheckedAt")>30*60_000L;
    }
    static boolean applyPage(JSONObject row,String text) throws Exception {
        String before=MaterialCleaner.material(row);
        if ((row.has("reading") && !substantial(text)) || TEASER.matcher(text).find() || !MaterialCleaner.concrete(text,row.optString("title"))
                || MaterialCleaner.characters(text)<=MaterialCleaner.characters(before)) return false;
        row.put("sourceText",text).put("summary",MaterialCleaner.excerpt(text,700)).put("pageText",true)
                .put("rssExcerpt",false).put("sourceScope","article").put("aiPrepared",false);
        row.remove("sourceSummary");
        row.remove("impact");
        row.remove("bodyEnglish");
        row.remove("bodyFile");
        return true;
    }
    static boolean completePage(JSONObject row) throws Exception {
        if (!needsPage(row)) return false;
        row.put("pageCheckedAt",System.currentTimeMillis()).put("sourceScope","excerpt");
        try {
            String page=new String(Feeds.download(row.getString("url"),"text/html"), StandardCharsets.UTF_8);
            String text=extract(page,row);
            if (applyPage(row,text)) return true;
            if (text.equals(MaterialCleaner.material(row))) row.put("pageText",true).put("sourceScope","article").put("rssExcerpt",false);
        } catch (Exception unavailable) { /* Keep the feed text, label it, and allow a later retry. */ }
        return false;
    }

    static JSONArray filter(JSONArray rows, JSONObject source, Set<String> known) throws Exception {
        Instant cutoff = Instant.now().minus("stories".equals(source.getString("reading")) ? 120 : 45, ChronoUnit.DAYS);
        JSONArray result = new JSONArray();
        JSONObject candidate = null;
        for (int i=0; i<rows.length(); i++) {
            JSONObject row = rows.getJSONObject(i);
            if (known.contains(row.getString("id"))) continue;
            try { if (Instant.parse(row.optString("published")).isBefore(cutoff)) continue; }
            catch (java.time.format.DateTimeParseException undated) { /* Some RSS entries have no timestamp. */ }
            String body = row.getString("sourceText");
            boolean ok = !Boolean.TRUE.equals(row.remove("partial")) && substantial(body);
            if (candidate == null && (!ok || MaterialCleaner.characters(body) < 700)
                    && domain(source.getString("url")).equals(domain(row.getString("url")))) candidate = row;
            if (ok) result.put(row);
        }
        // Only one new same-site page per feed. Rich RSS entries need no round trip.
        if (candidate != null && !Thread.currentThread().isInterrupted() && (result.length()==0 || result.getJSONObject(0)==candidate)) {
            if (completePage(candidate) && result.length()==0) result.put(candidate);
        }
        return result;
    }
}
