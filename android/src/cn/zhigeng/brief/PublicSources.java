package cn.zhigeng.brief;

import android.content.res.AssetManager;
import org.json.JSONArray;
import org.json.JSONObject;
import java.io.BufferedReader;
import java.io.InputStreamReader;
import java.nio.charset.StandardCharsets;
import java.util.*;

/** The catalogue is an additive, one-time migration. Removed feeds stay removed. */
final class PublicSources {
    static final String MARKER = "publicSourcesV113";
    static final String READING = "readingSourcesV117";
    static final String EXPANSION = "publicSourcesV125";
    static final String RELEASE = "2026-12";
    static final int WINDOW = 24;
    private static final Set<String> ORIGINAL_ENGLISH = new HashSet<>();
    static { for (String[] item : HistoryUpgrade.ENGLISH_SOURCES) ORIGINAL_ENGLISH.add(item[1]); }

    static String group(JSONObject source) {
        return source.optString("reading", ORIGINAL_ENGLISH.contains(source.optString("url")) ? "english" : "");
    }

    static String priority(JSONObject source, JSONObject settings) {
        String group = group(source);
        return group.isEmpty() || settings != null && !settings.optBoolean(group, true) ? "" : group;
    }

    static String key(String url) throws Exception {
        return Feeds.canonical(url).replaceFirst("/+$", "");
    }

    static JSONArray catalogue(AssetManager assets, String file) throws Exception {
        StringBuilder out = new StringBuilder();
        try (BufferedReader reader = new BufferedReader(new InputStreamReader(assets.open(file), StandardCharsets.UTF_8))) {
            String line;
            while ((line = reader.readLine()) != null) out.append(line);
        }
        return new JSONArray(out.toString());
    }

    static boolean pending(JSONObject state) {
        return !state.has(MARKER) || !state.has(READING) || !state.has(EXPANSION);
    }

    static void install(JSONObject state, AssetManager assets) throws Exception {
        JSONArray feeds=state.has(MARKER)&&state.has(EXPANSION) ? null : catalogue(assets,"public_sources.json");
        if (feeds!=null) add(state,MARKER,feeds,"");
        if (!state.has(READING)) add(state, READING, catalogue(assets, "reading_sources.json"), "");
        if (feeds!=null) add(state,EXPANSION,feeds,RELEASE);
    }

    private static void add(JSONObject state, String marker, JSONArray additions, String release) throws Exception {
        if (state.has(marker)) return;
        JSONArray existing = state.getJSONArray("sources");
        Set<String> known = new HashSet<>();
        for (int i=0; i<existing.length(); i++) known.add(key(existing.getJSONObject(i).getString("url")));
        int count = 0;
        for (int i=0; i<additions.length(); i++) {
            JSONObject item = additions.getJSONObject(i);
            if (!release.equals(item.optString("added"))) continue;
            String url = item.getString("url");
            if (!known.add(key(url))) continue;
            existing.put(new JSONObject().put("id", Feeds.id(url)).put("name", item.getString("name"))
                .put("type", item.getString("kind")).put("category", item.getString("category")).put("added", item.opt("added"))
                .put("url", url).put("reading", item.opt("reading")).put("enabled", item.getBoolean("enabled")).put("status", "尚未获取"));
            count++;
        }
        state.put(marker, count);
    }

    // A preferred group gets two early fetch attempts and one early selection.
    // Visit other categories before filling spare places with extra reading.
    static JSONArray plan(JSONArray sources, JSONObject settings, Set<String> served) throws Exception {
        boolean selecting = served != null;
        Map<String,List<JSONObject>> buckets = new LinkedHashMap<>(), reading = new LinkedHashMap<>();
        JSONArray result = new JSONArray();
        for (int i=0; i<sources.length(); i++) {
            JSONObject source = sources.getJSONObject(i);
            if (!source.optBoolean("enabled")) continue;
            String group = priority(source, settings);
            if ("github".equals(source.optString("type"))) result.put(source);
            else if (!group.isEmpty()) reading.computeIfAbsent(group, k->new ArrayList<>()).add(source);
            else buckets.computeIfAbsent(source.optString("category"), k->new ArrayList<>()).add(source);
        }
        Comparator<JSONObject> rotation = Comparator.comparingLong((JSONObject s)->selecting ? 0L : s.optLong("checkedAt"))
                .thenComparingLong(s->s.optLong("selectedAt"));
        for (List<JSONObject> bucket : buckets.values()) {
            bucket.sort(rotation);
            if (!selecting) introduce(bucket,2);
        }
        for (List<JSONObject> bucket : reading.values()) {
            bucket.sort(rotation.thenComparingInt(s->s.has("reading") ? 0 : 1));
            if (!selecting) introduce(bucket,1);
        }
        int limit = selecting ? sources.length() : result.length() + WINDOW;
        for (int round=0; round<(selecting ? 1 : 2); round++) {
            for (Map.Entry<String,List<JSONObject>> entry : reading.entrySet()) {
                if (selecting && served.contains(entry.getKey())) continue;
                if (!entry.getValue().isEmpty()) result.put(entry.getValue().remove(0));
            }
        }
        appendRounds(result, buckets.values(), limit);
        appendRounds(result, reading.values(), limit);
        return result;
    }

    // Alternate untried additions with established feeds. Once tried, a feed
    // returns to normal rotation regardless of the release it came from.
    private static void introduce(List<JSONObject> bucket,int count) {
        List<JSONObject> upcoming=new ArrayList<>();
        for (Iterator<JSONObject> it=bucket.iterator();it.hasNext();) {
            JSONObject source=it.next();
            if (!source.has("checkedAt") && RELEASE.equals(source.optString("added"))) {
                upcoming.add(source);
                it.remove();
            }
        }
        for (int i=0;i<upcoming.size();i++)
            bucket.add(i<count ? Math.min(i*2,bucket.size()) : bucket.size(),upcoming.get(i));
    }

    private static void appendRounds(JSONArray result, Collection<List<JSONObject>> buckets, int limit) {
        for (int i=0; result.length()<limit; i++) {
            int start = result.length();
            for (List<JSONObject> bucket : buckets) if (i < bucket.size()) {
                result.put(bucket.get(i));
                if (result.length() == limit) break;
            }
            if (start == result.length()) break;
        }
    }
}
