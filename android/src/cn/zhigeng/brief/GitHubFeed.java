package cn.zhigeng.brief;

import org.json.JSONArray;
import org.json.JSONObject;
import java.net.URLEncoder;
import java.nio.charset.StandardCharsets;
import java.time.*;
import java.util.ArrayList;
import java.util.List;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/** Search returns cumulative stars. Only the weekly page supplies a weekly delta. */
final class GitHubFeed {
    private static final Pattern CARD = Pattern.compile("(?is)<article\\b[^>]*\\bBox-row\\b[^>]*>(.*?)</article>");
    private static final Pattern REPO = Pattern.compile("(?is)<h2\\b[^>]*>\\s*<a\\b[^>]*\\bhref=[\"']/([\\w.-]+/[\\w.-]+)[\"']");
    private static final Pattern DESCRIPTION = Pattern.compile("(?is)<p\\b[^>]*>(.*?)</p>");
    private static final Pattern LANGUAGE = Pattern.compile("(?is)itemprop=[\"']programmingLanguage[\"'][^>]*>([^<]+)<");
    private static final Pattern TOTAL = Pattern.compile("(?is)href=[\"'][^\"']+/stargazers[\"'][^>]*>.*?([\\d,]+)\\s*</a>");
    private static final Pattern GAIN = Pattern.compile("(?i)([\\d,]+)\\s+stars? this week");

    static JSONArray fetch(JSONObject source) throws Exception {
        LocalDate today = LocalDate.now(ZoneOffset.UTC);
        String query = "created:>=" + today.minusDays(30) + " stars:>=100 fork:false archived:false";
        String url = "https://api.github.com/search/repositories?q=" + URLEncoder.encode(query, "UTF-8") + "&sort=stars&order=desc&per_page=30";
        try {
            JSONObject response = new JSONObject(new String(Feeds.download(url), StandardCharsets.UTF_8));
            JSONArray recent = recent(response.getJSONArray("items"), source, today);
            if (recent.length()>0) return recent;
        } catch (Exception unavailable) {
            if (Thread.currentThread().isInterrupted()) throw unavailable;
        }
        return weekly(new String(Feeds.download("https://github.com/trending?since=weekly"), StandardCharsets.UTF_8), source);
    }

    static JSONArray recent(JSONArray rows, JSONObject source, LocalDate today) throws Exception {
        List<JSONObject> result = new ArrayList<>();
        for (int i=0; i<rows.length(); i++) {
            JSONObject repo = rows.optJSONObject(i);
            if (repo == null || repo.optBoolean("fork") || repo.optBoolean("archived") || repo.optBoolean("private")) continue;
            String created = repo.optString("created_at");
            LocalDate date;
            try { date = Instant.parse(created).atZone(ZoneOffset.UTC).toLocalDate(); }
            catch (DateTimeException invalid) { continue; }
            if (date.isBefore(today.minusDays(30)) || date.isAfter(today)) continue;
            String language = repo.isNull("language") ? "" : repo.optString("language");
            JSONObject row = project(source, repo.optString("full_name"), repo.isNull("description") ? "" : repo.optString("description"),
                    language, repo.optInt("stargazers_count"), -1, created, repo.optString("pushed_at"));
            if (row != null) result.add(row);
        }
        result.sort((a,b)->Integer.compare(b.optInt("githubStars"),a.optInt("githubStars")));
        return new JSONArray(result);
    }

    private static String field(Pattern pattern, String card) {
        Matcher match = pattern.matcher(card);
        return match.find() ? match.group(1).trim() : "";
    }
    static String readmeText(String html) {
        String article = field(Pattern.compile("(?is)<article\\b[^>]*>(.*?)</article>"),html);
        if (article.isEmpty()) return "";
        String prose = article.replaceAll("(?is)<(pre|svg|nav|picture|details|table)\\b[^>]*>.*?</\\1\\s*>"," ")
                .replaceAll("(?is)<img\\b[^>]*>"," ").replaceAll("(?is)</?code\\b[^>]*>","");
        StringBuilder text = new StringBuilder();
        for (String line : MaterialCleaner.clean(prose, null).split("\n")) {
            if (line.length()<24 || line.matches("(?i).*(?:\\d[\\d,.]*[km]?\\+?\\s*stars?\\b|star history|shields\\.io|stargazers|badge\\.svg|github\\.com/.*/actions/).*")) continue;
            if (text.length()>0) text.append('\n');
            text.append(line);
        }
        return text.toString();
    }
    static void addReadme(JSONObject row) {
        String url = row.optString("url");
        if (!url.matches("https://github\\.com/[\\w-]+/[\\w.-]+") || row.optBoolean("githubReadme")) return;
        try {
            String api = "https://api.github.com/repos/" + url.substring("https://github.com/".length()) + "/readme";
            String text = readmeText(new String(Feeds.download(api, "application/vnd.github.html+json"), StandardCharsets.UTF_8));
            if (text.length()<80) return;
            String full = row.getString("sourceText") + "\n\nREADME 节选\n" + text;
            row.put("sourceText",full).put("summary",MaterialCleaner.excerpt(full,700)).put("githubReadme",true);
        } catch (Exception unavailable) { /* The original metadata remains readable. */ }
    }
    static JSONArray weekly(String html, JSONObject source) throws Exception {
        JSONArray result = new JSONArray();
        Matcher cards = CARD.matcher(html);
        while (cards.find() && result.length()<30) {
            String card = cards.group(1);
            try {
                int stars = Integer.parseInt(field(TOTAL,card).replace(",",""));
                int gain = Integer.parseInt(field(GAIN,card).replace(",",""));
                JSONObject row = project(source,field(REPO,card),field(DESCRIPTION,card),field(LANGUAGE,card),stars,gain,"","");
                if (row!=null) result.put(row);
            } catch (NumberFormatException missingCounts) { /* Skip incomplete cards. */ }
        }
        return result;
    }

    private static JSONObject project(JSONObject source, String name, String description, String language, int stars, int gain, String created, String pushed) throws Exception {
        String about = MaterialCleaner.clean(description, null);
        if (!name.matches("[A-Za-z0-9_-][A-Za-z0-9_-]*/[A-Za-z0-9_.-]+") || name.endsWith("/..") || name.endsWith("/.")
                || stars<100 || about.length()<12 || about.matches("(?i)https?://\\S+")) return null;
        StringBuilder body = new StringBuilder("项目简介：").append(about).append('\n');
        if (!language.isEmpty()) body.append("主要语言为 ").append(language).append("。");
        if (gain<0) {
            body.append("仓库创建于 ").append(created,0,10).append("，累计获得 ").append(stars).append(" 颗星。");
            if (pushed.matches("\\d{4}-\\d{2}-\\d{2}T.*")) body.append("最近推送代码的日期为 ").append(pushed,0,10).append("。");
        } else {
            body.append("GitHub 周趋势榜记录该项目本周新增 ").append(gain).append(" 颗星，累计获得 ").append(stars).append(" 颗星。");
        }
        String title = (gain<0 ? "GitHub 近期高星 · " : "GitHub 周趋势 · ") + name + "  ★ " + stars;
        JSONObject row = Feeds.item(source,title,"https://github.com/"+name,body.toString(),created,name.split("/")[0]);
        if (row!=null) {
            row.put("sourceScope","github_project").put("githubStars",stars).put("githubMode",gain<0?"recent":"weekly");
            if (gain>=0) row.put("githubWeeklyStars",gain);
        }
        return row;
    }
}
