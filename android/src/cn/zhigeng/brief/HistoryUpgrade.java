package cn.zhigeng.brief;

import org.json.JSONArray;
import org.json.JSONObject;
import java.time.Instant;
import java.util.HashSet;
import java.util.Set;

/** One explicitly requested historical cleanup, never an ongoing content filter. */
final class HistoryUpgrade {
    static final String MARKER = "migrationV126";
    static final int EDITION = 126;
    static final String[][] ENGLISH_SOURCES = {
        {"BBC · 6分钟英语", "https://podcasts.files.bbci.co.uk/p02pc9tn.rss", "个人发展"},
        {"BBC · 英语语法", "https://podcasts.files.bbci.co.uk/p02pc9wq.rss", "个人发展"},
        {"BBC · 科学英文阅读", "https://feeds.bbci.co.uk/news/science_and_environment/rss.xml", "兴趣探索"},
        {"Breaking News English · 分级英语阅读", "https://breakingnewsenglish.com/bne.xml", "个人发展"}
    };

    static int addEnglishSources(JSONArray sources) throws Exception {
        Set<String> urls = new HashSet<>();
        for (int i=0;i<sources.length();i++) urls.add(key(sources.getJSONObject(i).optString("url")));
        int added=0;
        for (String[] source : ENGLISH_SOURCES) if (urls.add(key(source[1]))) {
            sources.put(new JSONObject().put("id", Feeds.id(source[1])).put("name", source[0]).put("url", source[1])
                .put("category", source[2]).put("type", "rss").put("enabled", true).put("status", "尚未获取"));
            added++;
        }
        return added;
    }
    private static String key(String url) { return url.trim().replaceFirst("/+$", ""); }

    static int change(JSONArray rows, boolean restore, boolean upgrade) throws Exception {
        int changed=0;
        for (int i=0; i<rows.length(); i++) {
            JSONObject row=rows.getJSONObject(i);
            if (upgrade && row.optInt("readingEdition")>=EDITION) continue;
            if (restore && row.optBoolean("historyCleared")) {
                row.remove("historyCleared");
                row.remove("deleted");
            } else if (!restore && !row.optBoolean("deleted") && !row.optBoolean("saved")) {
                row.put("historyCleared",true).put("deleted",true);
            } else continue;
            changed++;
        }
        return changed;
    }

    static JSONObject apply(JSONObject state) throws Exception {
        if (state.has(MARKER)) return state.getJSONObject(MARKER);
        // Keep the old migration ledger, including user-removed feeds. A direct
        // upgrade from an earlier release must also preserve all bookmarks.
        if (!state.has("migrationV112")) {
            int added=addEnglishSources(state.getJSONArray("sources"));
            state.put("migrationV112",new JSONObject().put("sourcesAdded",added).put("supersededBy",MARKER));
        }
        int removed=change(state.getJSONArray("items"),false,true);
        JSONObject report=new JSONObject().put("completedAt",Instant.now().toString()).put("removed",removed);
        state.put(MARKER,report);
        return report;
    }
}
