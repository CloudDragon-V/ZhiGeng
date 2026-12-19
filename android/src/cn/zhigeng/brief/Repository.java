package cn.zhigeng.brief;

import android.content.Context;
import android.util.AtomicFile;
import org.json.JSONArray;
import org.json.JSONObject;
import java.io.File;
import java.io.FileOutputStream;
import java.nio.charset.StandardCharsets;
import java.time.Instant;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.Collections;
import java.util.HashMap;
import java.util.HashSet;
import java.util.Iterator;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.concurrent.CompletionService;
import java.util.concurrent.FutureTask;
import java.util.concurrent.ExecutorCompletionService;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;
import java.util.concurrent.TimeUnit;

/** Device-local reading database. Network operations must be called on a worker. */
public final class Repository {
    private static final Object LOCK = new Object();
    private static final int BATCH_SIZE = 10;
    private static final Set<String> CATEGORIES = new HashSet<>(Arrays.asList("时事", "个人发展", "生活见闻", "兴趣探索"));
    private final AtomicFile file;
    private final android.content.res.AssetManager assets;
    private final SecureKeys keys;
    private final ArticleTranslation translations;
    private JSONObject state;
    public Repository(Context context) {
        assets = context.getAssets();
        file = new AtomicFile(new File(context.getFilesDir(), "briefs-v1.json"));
        keys = new SecureKeys(context.getApplicationContext());
        translations = new ArticleTranslation(context.getFilesDir());
    }
    private JSONObject defaults() throws Exception {
        JSONObject settings = new JSONObject().put("provider", "openai").put("openaiModel", "gpt-6.2-sol").put("deepseekModel", "deepseek-flash")
                .put("profile", "希望了解时事、社会、科技和生活见闻，也喜欢英语阅读和短篇故事。关注变化对日常生活和学习的实际影响。")
                .put("morning", "08:00").put("evening", "20:00").put("notifications", true).put("zoom", 100).put("theme","desk");
        String[][] sources = {
            {"中新网", "https://www.chinanews.com.cn/rss/scroll-news.xml", "时事", "rss"},
            {"BBC中文", "https://feeds.bbci.co.uk/zhongwen/simp/rss.xml", "时事", "rss"},
            {"IT之家", "https://www.ithome.com/rss/", "个人发展", "rss"},
            {"InfoQ", "https://www.infoq.cn/feed", "个人发展", "rss"},
            {"B站热门", "https://www.bilibili.com/v/popular/all", "兴趣探索", "bilibili"},
            {"少数派", "https://sspai.com/feed", "生活见闻", "rss"},
            {"Solidot", "https://www.solidot.org/index.rss", "兴趣探索", "rss"},
            {"量子位", "https://www.qbitai.com/feed", "个人发展", "rss"},
            {"联合国新闻", "https://news.un.org/feed/subscribe/zh/news/all/rss.xml", "时事", "rss"}
        };
        JSONArray list = new JSONArray();
        for (String[] source : sources) list.put(new JSONObject().put("id", Feeds.id(source[1])).put("name", source[0]).put("url", source[1])
                .put("category", source[2]).put("type", source[3]).put("enabled", true).put("status", "尚未获取"));
        HistoryUpgrade.addEnglishSources(list);
        return new JSONObject().put("settings", settings).put("sources", list).put("items", new JSONArray()).put("messages", new JSONArray())
            .put("migrationV112",new JSONObject().put("freshInstall",true))
            .put(HistoryUpgrade.MARKER,new JSONObject().put("freshInstall",true));
    }
    private void load() throws Exception {
        if (!file.getBaseFile().exists() && !new File(file.getBaseFile().getPath() + ".bak").exists()) {
            state = defaults(); PublicSources.install(state, assets); save(); return;
        }
        try {
            state = new JSONObject(new String(file.readFully(), StandardCharsets.UTF_8));
            state.getJSONObject("settings"); state.getJSONArray("sources"); state.getJSONArray("items"); state.getJSONArray("messages");
        } catch (Exception error) { throw new IllegalStateException("本机阅读数据无法读取，原文件已保留，请勿清除应用数据"); }
        if (!state.has(HistoryUpgrade.MARKER)) {
            // New-edition marker and reversible tombstones commit together, before any fetch.
            HistoryUpgrade.apply(state);
            save();
        }
        if (PublicSources.pending(state)) {
            PublicSources.install(state, assets);
            save();
        }
    }
    private void save() throws Exception {
        FileOutputStream stream = null;
        try {
            stream = file.startWrite(); stream.write(state.toString().getBytes(StandardCharsets.UTF_8)); file.finishWrite(stream);
        } catch (Exception error) { if (stream != null) file.failWrite(stream); throw new IllegalStateException("保存失败，请检查手机剩余空间"); }
    }
    // Keep long bodies out of the index rewritten by every read/star operation.
    // The threshold selects storage only. Both paths retain the same text.
    private AtomicFile bodyFile(JSONObject item) throws Exception {
        return new AtomicFile(new File(file.getBaseFile().getParentFile(),"body-"+Feeds.id(item.getString("id"))+".txt"));
    }
    private void storeNew(JSONObject item) throws Exception {
        item.put("readingEdition",HistoryUpgrade.EDITION);
        storeBody(item);
        state.getJSONArray("items").put(item);
    }
    private void storeBody(JSONObject item) throws Exception {
        String body = item.optString("sourceText");
        if (body.length() > 32*1024) {
            AtomicFile target = bodyFile(item);
            FileOutputStream stream = null;
            try {
                stream = target.startWrite();
                stream.write(body.getBytes(StandardCharsets.UTF_8));
                target.finishWrite(stream);
            } catch (Exception error) {
                if (stream != null) target.failWrite(stream);
                throw new IllegalStateException("长文未保存，请检查手机剩余空间");
            }
            item.put("bodyFile",true).put("sourceSummary",MaterialCleaner.excerpt(body,700))
                    .put("bodyEnglish", ReadingText.english(body));
            item.remove("sourceText");
        }
    }
    private JSONObject withBody(JSONObject item) throws Exception {
        if (!item.optBoolean("bodyFile")) return item;
        String body = new String(bodyFile(item).readFully(), StandardCharsets.UTF_8);
        return new JSONObject(item.toString()).put("sourceText",body);
    }
    public synchronized JSONObject snapshot() throws Exception { return request("snapshot", new JSONObject()); }
    synchronized JSONObject settings() throws Exception {
        synchronized (LOCK) { load(); return state.getJSONObject("settings"); }
    }
    public synchronized JSONObject request(String action, JSONObject args) throws Exception {
        return request(action,args,null);
    }
    public synchronized JSONObject request(String action, JSONObject args, java.util.function.Consumer<String> progress) throws Exception {
        synchronized (LOCK) {
            load();
            if (args == null) args = new JSONObject();
            switch (action) {
                case "snapshot": return view("");
                case "saveSettings": saveSettings(args); save(); return view("偏好已保存");
                case "saveKey": keys.save(args.getString("provider"), args.getString("key")); return view("密钥已安全保存");
                case "deleteKey": keys.delete(args.getString("provider")); return view("密钥已删除");
                case "models": return new JSONObject().put("models", client(args.getString("provider")).models());
                case "fetch": return fetch(progress);
                case "shuffle": return saveOrder(args.getJSONArray("ids"));
                case "clearHistory":
                case "restoreHistory":
                    if (!args.optBoolean("confirmed")) throw new IllegalArgumentException("请先确认历史操作");
                    return changeHistory(action.equals("restoreHistory"));
                case "article": return article(findItem(args.getString("id")));
                case "mark": {
                    JSONObject item = findItem(args.getString("id"));
                    for (String field : new String[]{"read", "saved"}) if (args.has(field)) {
                        if (!(args.get(field) instanceof Boolean)) throw new IllegalArgumentException("阅读状态格式无效");
                        item.put(field, args.getBoolean(field));
                    }
                    save();
                    return new JSONObject().put("id", item.getString("id")).put("read", item.optBoolean("read")).put("saved", item.optBoolean("saved"));
                }
                case "delete": findItem(args.getString("id")).put("deleted", true); save(); return view("简报已删除");
                case "addSource": addSource(args); save(); return view("来源已添加");
                case "toggleSource": {
                    if (!(args.get("enabled") instanceof Boolean)) throw new IllegalArgumentException("来源状态格式无效");
                    findSource(args.getString("id")).put("enabled", args.getBoolean("enabled")); save(); return view("来源已更新");
                }
                case "removeSource": {
                    String id = args.getString("id"); findSource(id); JSONArray next = new JSONArray(), all = state.getJSONArray("sources");
                    for (int i = 0; i < all.length(); i++) if (!id.equals(all.getJSONObject(i).getString("id"))) next.put(all.getJSONObject(i));
                    state.put("sources", next); save(); return view("来源已移除，历史简报保留");
                }
                case "comments": return comments(args.getString("id"),args.optBoolean("force"));
                case "aiComments": return aiComments(args.getString("id"),args.optBoolean("force"));
                case "translate": return translate(args.getString("id"));
                case "translateTitle": {
                    JSONObject item=findItem(args.getString("id"));
                    String title=item.optString("title").trim(), digest=Feeds.id(title);
                    if (title.isEmpty()) throw new IllegalArgumentException("没有可翻译的标题");
                    String text=cachedTitle(item);
                    if (text.isEmpty()) {
                        String provider=state.getJSONObject("settings").getString("provider");
                        if (!keys.has(provider)) return new JSONObject().put("needsKey",true);
                        text=client(provider).translateSelection(title);
                        item.put("titleTranslation",text).put("titleTranslationOf",digest);
                        save();
                    }
                    return new JSONObject().put("id",item.getString("id")).put("title",item.optString("title")).put("translation",text);
                }
                case "translateSelection": {
                    findItem(args.getString("id"));
                    String text=args.getString("text").trim();
                    if (text.isEmpty() || text.codePointCount(0,text.length())>4000)
                        throw new IllegalArgumentException("请选择 1 至 4000 个字符");
                    String provider=state.getJSONObject("settings").getString("provider");
                    if (!keys.has(provider)) return new JSONObject().put("needsKey",true);
                    return new JSONObject().put("translation",client(provider).translateSelection(text));
                }
                case "summarize": return summarize(args.getString("id"), true);
                case "ensureSummary": return summarize(args.getString("id"), false);
                case "chat": return chat(args,progress);
                default: throw new IllegalArgumentException("未知操作");
            }
        }
    }
    private JSONObject changeHistory(boolean restore) throws Exception {
        HistoryUpgrade.change(state.getJSONArray("items"),restore,false);
        save();
        return view("");
    }
    private JSONObject saveOrder(JSONArray ids) throws Exception {
        JSONArray items = state.getJSONArray("items");
        List<JSONObject> rows = new ArrayList<>();
        Set<String> valid = new HashSet<>();
        for (int i = 0; i < items.length(); i++) {
            JSONObject row = items.getJSONObject(i);
            if (!row.optBoolean("pendingBrief") && !row.optBoolean("deleted")) {
                rows.add(row);
                valid.add(row.getString("id"));
            }
        }
        for (int i = 0; i < ids.length(); i++)
            if (!valid.remove(ids.getString(i))) throw new IllegalArgumentException("阅读列表已变化，请重试");
        // Rows received while a shuffle was queued stay at the front.
        JSONArray order = new JSONArray();
        if (!valid.isEmpty()) {
            orderItems(rows);
            for (JSONObject row : rows) if (valid.contains(row.getString("id"))) order.put(row.getString("id"));
        }
        for (int i = 0; i < ids.length(); i++) order.put(ids.getString(i));
        state.put("feedOrder", order);
        save();
        return new JSONObject().put("count", ids.length());
    }
    private void orderItems(List<JSONObject> visible) throws Exception {
        final Map<String,Integer> ranks = new HashMap<>();
        JSONArray order = state.optJSONArray("feedOrder");
        if (order != null) for (int i = 0; i < order.length(); i++) ranks.put(order.optString(i), i);
        Collections.sort(visible, (a,b) -> {
            if (!ranks.isEmpty()) {
                int position = Integer.compare(ranks.getOrDefault(a.optString("id"), Integer.MAX_VALUE),
                        ranks.getOrDefault(b.optString("id"), Integer.MAX_VALUE));
                if (position != 0) return position;
            }
            int fetched = b.optString("publishedToFeedAt", b.optString("fetchedAt")).compareTo(a.optString("publishedToFeedAt", a.optString("fetchedAt")));
            return fetched != 0 ? fetched : b.optString("published").compareTo(a.optString("published"));
        });
    }
    private static boolean acceptedSummary(JSONObject item) {
        return item.optBoolean("aiPrepared") && MaterialCleaner.concrete(MaterialCleaner.clean(item.optString("summary"), item), item.optString("title"));
    }
    static String cachedTitle(JSONObject item) throws Exception {
        if (!item.has("titleTranslation") || !item.optString("titleTranslationOf").equals(Feeds.id(item.optString("title").trim()))) return "";
        return item.optString("titleTranslation").trim();
    }
    private static JSONObject displayItem(JSONObject item, boolean includeSource) throws Exception {
        String source = ReadingText.visible(MaterialCleaner.material(item)), title = item.optString("title");
        String summary = ReadingText.visible(MaterialCleaner.clean(item.optString("summary"), item));
        boolean sourceValid = MaterialCleaner.concrete(source, title), summaryValid = MaterialCleaner.concrete(summary, title);
        if (!includeSource && !sourceValid && !summaryValid) return null;
        boolean direct = sourceValid && (includeSource || !item.optBoolean("bodyFile")) && MaterialCleaner.characters(source) <= 1000;
        boolean prepared = item.optBoolean("aiPrepared") && summaryValid;
        boolean originalFirst = sourceValid && (!includeSource && item.has("bodyEnglish") ? item.getBoolean("bodyEnglish") : ReadingText.english(source));
        String interpretation = originalFirst && includeSource && !direct && prepared ? ReadingText.digest(ReadingText.interpretation(summary,source)) : "";
        if (originalFirst) summary = includeSource ? ReadingText.englishExcerpt(source) : MaterialCleaner.excerpt(source, 900);
        else if (direct) summary = source;
        else if (sourceValid) summary = ReadingText.digest(prepared ? summary : source);
        String translation = originalFirst && includeSource ? ReadingText.translation(item,summary) : "";
        JSONObject row = new JSONObject();
        for (Iterator<String> names=item.keys(); names.hasNext();) {
            String name=names.next();
            if (!"sourceText".equals(name) && !"sourceSummary".equals(name)) row.put(name,item.get(name));
        }
        row.put("summary", summary).put("appraisal", AppraisalStyle.clean(MaterialCleaner.clean(item.optString("appraisal"), item)))
                .put("directText",direct).put("aiPrepared", prepared).put("needsEditing", false)
                .put("englishOriginal", originalFirst)
                .put("interpretation", interpretation.isEmpty() ? null : interpretation);
        row.remove("editingMessage");
        row.remove("translationOf");
        row.remove("titleTranslationOf");
        if (cachedTitle(item).isEmpty()) row.remove("titleTranslation");
        row.put("translation",translation.isEmpty()?null:translation);
        if (includeSource) {
            row.put("sourceText", source);
        } else if (summary.length() > 4000) row.put("summary",MaterialCleaner.excerpt(summary, 700));
        row.remove("deleted");
        return row;
    }
    private JSONObject article(JSONObject item) throws Exception {
        if (ReadingText.needsPage(item)) {
            boolean changed=completePage(item);
            save();
            String provider=state.getJSONObject("settings").getString("provider");
            if (changed && keys.has(provider) && ReadingText.english(MaterialCleaner.material(withBody(item)))) {
                try { generate(item,client(provider)); }
                catch (Exception unavailable) { recordAttempt(item,"failed","已补齐原文，整理暂未完成"); }
                save();
            }
        }
        JSONObject row=displayItem(withBody(item),true);
        if (row.optBoolean("englishOriginal") && row.has("translation")) {
            JSONObject tail=translations.read(row.getString("sourceText"),row.getString("summary"),null);
            row.put("translationIncomplete",tail.optBoolean("translationIncomplete")).put("translationTail",tail.opt("translationTail"));
        }
        return new JSONObject().put("article",row);
    }
    private boolean completePage(JSONObject item) throws Exception {
        if (!ReadingText.needsPage(item)) return false;
        JSONObject original=withBody(item);
        boolean changed=ReadingText.completePage(original);
        if (original!=item) {
            if (changed) { storeBody(original); item.remove("impact"); }
            for (Iterator<String> names=original.keys(); names.hasNext();) {
                String key=names.next();
                if (changed || !"sourceText".equals(key)) item.put(key,original.get(key));
            }
        } else if (changed) storeBody(item);
        return changed;
    }
    private JSONObject translate(String id) throws Exception {
        JSONObject item = findItem(id), original=withBody(item);
        String source=ReadingText.visible(MaterialCleaner.material(original));
        String excerpt = AiClient.translationSpan(original);
        if (excerpt.isEmpty()) throw new IllegalArgumentException("没有可翻译的英文原文");
        String translation = ReadingText.translation(item,excerpt);
        String provider=state.getJSONObject("settings").getString("provider");
        AiClient ai=keys.has(provider) ? client(provider) : null;
        if (translation.isEmpty()) {
            if (ai==null) return new JSONObject().put("needsKey",true);
            translation = ai.translate(excerpt,item);
            if (translation.equals(item.optString("summary"))) throw new IllegalStateException("原文翻译与摘要重复");
            item.put("translation",translation).put("translationOf",Feeds.id(excerpt));
            save();
        }
        JSONObject tail=translations.read(source,excerpt,ai==null ? null : part->ai.translate(part,item));
        if (tail.optBoolean("translationIncomplete")) tail.put("needsKey",true);
        return tail.put("id",id).put("translation",translation);
    }
    private JSONObject view(String notice) throws Exception {
        List<JSONObject> rows = new ArrayList<>();
        int pendingCount = 0, candidateCount = 0, clearedCount = 0;
        JSONArray all = state.getJSONArray("items");
        for (int i = 0; i < all.length(); i++) {
            JSONObject row = all.getJSONObject(i);
            if (row.optBoolean("deleted")) { if (row.optBoolean("historyCleared")) clearedCount++; continue; }
            if (row.optBoolean("pendingBrief")) { candidateCount++; continue; }
            JSONObject display = displayItem(row, false);
            if (display == null) pendingCount++; else rows.add(display);
        }
        orderItems(rows);
        JSONObject out = new JSONObject().put("settings", new JSONObject(state.getJSONObject("settings").toString()))
                .put("keyStatus", new JSONObject().put("openai", keys.has("openai")).put("deepseek", keys.has("deepseek")))
                .put("items", new JSONArray(rows)).put("sources", new JSONArray(state.getJSONArray("sources").toString()))
                .put("messages", new JSONArray(state.getJSONArray("messages").toString()))
                .put("clearedCount", clearedCount).put("batchSize", BATCH_SIZE).put("pendingCount", pendingCount).put("candidateCount", candidateCount);
        JSONArray sources = out.getJSONArray("sources");
        for (int i=0; i<sources.length(); i++) {
            JSONObject source = sources.getJSONObject(i);
            String group = PublicSources.group(source);
            if (!group.isEmpty()) source.put("reading", group);
        }
        if(!out.getJSONObject("settings").has("theme"))out.getJSONObject("settings").put("theme","desk");
        if (state.has("lastRefresh")) out.put("lastRefresh", state.getString("lastRefresh"));
        if (!notice.isEmpty()) out.put("notice", notice);
        return out;
    }
    private void saveSettings(JSONObject patch) throws Exception {
        Set<String> allowed = new HashSet<>(Arrays.asList("provider", "openaiModel", "deepseekModel", "profile", "morning", "evening", "notifications", "zoom", "theme", "english", "stories"));
        JSONObject merged = new JSONObject(state.getJSONObject("settings").toString());
        Iterator<String> names = patch.keys();
        while (names.hasNext()) { String name = names.next(); if (!allowed.contains(name)) throw new IllegalArgumentException("不支持的设置项"); merged.put(name, patch.get(name)); }
        SecureKeys.validateProvider(merged.getString("provider"));
        for (String name : new String[]{"openaiModel", "deepseekModel"}) {
            Object value = merged.get(name);
            if (!(value instanceof String) || !((String)value).matches("[A-Za-z0-9][A-Za-z0-9_.:/-]{0,199}")) throw new IllegalArgumentException("模型名称格式无效");
        }
        for (String name : new String[]{"morning", "evening"}) {
            Object value = merged.get(name);
            if (!(value instanceof String) || !((String)value).matches("(?:[01][0-9]|2[0-3]):[0-5][0-9]")) throw new IllegalArgumentException("推送时间需为 HH:MM");
        }
        if (merged.getString("morning").compareTo(merged.getString("evening")) >= 0) throw new IllegalArgumentException("早报时间应早于晚报时间");
        Object profile = merged.get("profile"), zoom = merged.get("zoom");
        if (!(profile instanceof String) || ((String) profile).trim().isEmpty() || ((String) profile).length() > 5000) throw new IllegalArgumentException("阅读偏好需为1—5000字");
        if (!(zoom instanceof Number) || ((Number) zoom).doubleValue() < 70 || ((Number) zoom).doubleValue() > 130) throw new IllegalArgumentException("缩放范围为70%—130%");
        if (!(merged.get("notifications") instanceof Boolean)) throw new IllegalArgumentException("推送开关格式无效");
        for (String group : new String[]{"english", "stories"}) if (merged.has(group) && !(merged.get(group) instanceof Boolean))
            throw new IllegalArgumentException("阅读优先项格式无效");
        if(!merged.has("theme"))merged.put("theme","desk");
        if(!(merged.get("theme") instanceof String)||!Arrays.asList("desk","sky","stars","plain").contains(merged.getString("theme")))throw new IllegalArgumentException("请选择已有阅读主题");
        state.put("settings", merged);
    }
    private void addSource(JSONObject args) throws Exception {
        String name = Feeds.text(args.optString("name"), 80), url = Feeds.safeUrl(args.getString("url"));
        String category = args.optString("category", "时事");
        if (name.isEmpty()) throw new IllegalArgumentException("请填写来源名称");
        if (!CATEGORIES.contains(category)) throw new IllegalArgumentException("请选择已有分类");
        JSONArray sources = state.getJSONArray("sources"); String id = Feeds.id(url);
        String identity = PublicSources.key(url);
        for (int i = 0; i < sources.length(); i++) if (identity.equals(PublicSources.key(sources.getJSONObject(i).getString("url")))) throw new IllegalArgumentException("这个来源已经添加");
        String type = identity.equals("https://github.com/trending") ? "github" : "rss";
        sources.put(new JSONObject().put("id", id).put("name", name).put("url", url).put("type", type).put("category", category).put("enabled", true).put("status", "尚未获取"));
    }
    private JSONObject findSource(String id) throws Exception {
        JSONArray rows = state.getJSONArray("sources");
        for (int i = 0; i < rows.length(); i++) if (id.equals(rows.getJSONObject(i).getString("id"))) return rows.getJSONObject(i);
        throw new IllegalArgumentException("来源不存在");
    }
    private JSONObject findItem(String id) throws Exception {
        JSONArray rows = state.getJSONArray("items");
        for (int i = 0; i < rows.length(); i++) {
            JSONObject item = rows.getJSONObject(i);
            if (id.equals(item.getString("id")) && !item.optBoolean("deleted")) return item;
        }
        throw new IllegalArgumentException("简报不存在或已删除");
    }
    private AiClient client(String provider) throws Exception {
        SecureKeys.validateProvider(provider); JSONObject settings = state.getJSONObject("settings");
        return new AiClient(provider, keys.get(provider), settings.getString(provider + "Model"));
    }
    private static final class Fetch {
        final JSONObject source; JSONArray items; String error;
        Fetch(JSONObject source) { this.source = source; }
    }
    private JSONObject fetch(java.util.function.Consumer<String> onBrief) throws Exception {
        JSONArray sources = state.getJSONArray("sources"), stored = state.getJSONArray("items");
        Map<String,JSONObject> known = new HashMap<>();
        for (int i = 0; i < stored.length(); i++) known.put(stored.getJSONObject(i).getString("id"), stored.getJSONObject(i));
        JSONObject settings = state.getJSONObject("settings");
        JSONArray plan = PublicSources.plan(sources, settings, null), candidates = new JSONArray();
        Set<String> served = new HashSet<>();
        Map<String,String> reading = new HashMap<>();
        for (int i=0; i<stored.length(); i++) if (stored.getJSONObject(i).optBoolean("pendingBrief") && !stored.getJSONObject(i).optBoolean("deleted")) candidates.put(stored.get(i));
        Set<String> staged = new HashSet<>();
        ExecutorService pool = Executors.newFixedThreadPool(8);
        CompletionService<Fetch> completion = new ExecutorCompletionService<>(pool);
        ExecutorService pagePool=Executors.newFixedThreadPool(4);
        CompletionService<JSONObject> pages=new ExecutorCompletionService<>(pagePool);
        List<Future<Fetch>> tasks = new ArrayList<>(); Set<String> pending = new HashSet<>();
        int failures = 0, succeeded = 0, attempted = 0, addedCount = 0, completed=0;
        boolean requireAi = keys.has(state.getJSONObject("settings").getString("provider"));
        int usable = 0, distinctSources = 0;
        String githubId = null;
        FutureTask<JSONObject> readme = null;
        long checkedAt = System.currentTimeMillis();
        long deadline = System.nanoTime() + TimeUnit.SECONDS.toNanos(40);
        try {
          try {
            for (int i = 0; i < plan.length(); i++) {
                JSONObject source = plan.getJSONObject(i);
                if ("github".equals(source.optString("type"))) githubId = source.getString("id");
                String group = PublicSources.priority(source, settings);
                if (!group.isEmpty()) reading.put(source.getString("id"), group);
                source.put("checkedAt", checkedAt);
                pending.add(source.getString("id"));
                tasks.add(completion.submit(() -> {
                    Fetch fetched = new Fetch(source);
                    try { fetched.items = Feeds.fetch(source, known.keySet()); }
                    catch (Exception error) { fetched.error = "暂时无法读取"; }
                    return fetched;
                }));
            }
            for (int i = 0; i < tasks.size(); i++) {
                long remaining = Math.max(0, deadline - System.nanoTime());
                Future<Fetch> task = completion.poll(remaining, TimeUnit.NANOSECONDS); if (task == null) break;
                Fetch fetched = task.get(); String sourceId = fetched.source.getString("id"); pending.remove(sourceId);
                String group = reading.remove(sourceId);
                if (fetched.error != null) { fetched.source.put("status", fetched.error); failures++; continue; }
                succeeded++; fetched.source.put("status", fetched.items.length() == 0 ? "当前没有可读摘要" : "已读取 " + fetched.items.length() + " 条");
                // Start publishing one per fast feed while the other network workers continue.
                // Keep four slots for the usual category rotation, retries and GitHub.
                boolean github = sourceId.equals(githubId);
                int collected = 0;
                for (int j = 0; j < fetched.items.length() && collected < BATCH_SIZE; j++) {
                    JSONObject incoming = fetched.items.getJSONObject(j); String id = incoming.getString("id");
                    if (!known.containsKey(id) && !staged.contains(id) && MaterialCleaner.isConcrete(incoming)) {
                        staged.add(id);
                        incoming.put("pendingBrief", true);
                        if (collected == 0 && github) {
                            JSONObject project = new JSONObject(incoming.toString());
                            readme = new FutureTask<>(() -> { GitHubFeed.addReadme(project); return project; });
                            new Thread(readme, "github-readme").start();
                        }
                        if (collected == 0 && !github && attempted < BATCH_SIZE - CATEGORIES.size()
                                && (group == null || served.add(group))) {
                            attempted++;
                            pages.submit(()->{ ReadingText.completePage(incoming); return incoming; });
                            fetched.source.put("selectedAt", checkedAt);
                        } else candidates.put(incoming);
                        collected++;
                    }
                }
                if (collected > 0) distinctSources++;
                usable += collected;
                for (Future<JSONObject> page; (page=pages.poll())!=null;) {
                    JSONObject finished=page.get();
                    completed++;
                    storeNew(finished);
                    if (prepareOne(finished,requireAi,onBrief)) addedCount++;
                }
                if (distinctSources >= BATCH_SIZE && !pending.contains(githubId) && served.containsAll(reading.values())) break;
                // With a full reserve, give slow sources only a short opportunity to
                // improve diversity. A sparse batch keeps the full network budget.
                if (usable >= BATCH_SIZE) deadline = Math.min(deadline, System.nanoTime() + TimeUnit.SECONDS.toNanos(2));
            }
            for (String id : pending) {
                if (usable >= BATCH_SIZE) findSource(id).put("status", "本批已满，留待轮换");
                else { findSource(id).put("status", "读取超时，稍后重试"); failures++; }
            }
          } finally {
            for (Future<Fetch> task : tasks) if (!task.isDone()) task.cancel(true);
            if (readme != null && !readme.isDone()) readme.cancel(true);
            pool.shutdownNow();
          }
        if (tasks.isEmpty()) return view("请先启用至少一个信息来源");
        // Keep all saved articles, tombstones and retry drafts. Unselected RSS
        // candidates stay in memory only to avoid rewriting megabytes per click.
        JSONArray selected = publishCandidates(new JSONObject().put("sources", sources).put("settings", settings).put("items", candidates), BATCH_SIZE - attempted, served);
        for(int i=0;i<selected.length();i++) {
            JSONObject row = selected.getJSONObject(i);
            if (i == 0 && readme != null && !readme.isCancelled()) {
                JSONObject project = readme.get();
                if (project.getString("id").equals(row.getString("id"))) {
                    row = project;
                    selected.put(i, row);
                }
            }
            final JSONObject next=row;
            pages.submit(()->{
                if (!known.containsKey(next.getString("id"))) ReadingText.completePage(next);
                return next;
            });
            findSource(row.getString("sourceId")).put("selectedAt", checkedAt);
        }
        state.put("lastRefresh", Instant.now().toString()); save();
        attempted += selected.length();
        for (int i=completed; i<attempted; i++) {
            JSONObject row=pages.take().get();
            if (!known.containsKey(row.getString("id"))) storeNew(row);
            else if (ReadingText.needsPage(row)) completePage(row);
            if (prepareOne(row,requireAi,onBrief)) addedCount++;
        }
        String aiNote = attempted == 0 ? "" : requireAi ? preparationNotice(addedCount, attempted) : " · 保存 API 密钥后可使用 AI 整理";
        String notice = addedCount == 0 ? "没有新增简报，历史已保留" : "新增 " + addedCount + " 条简报";
        if (failures > 0) notice += " · " + failures + " 个来源暂不可用";
        if (succeeded == 0 && addedCount == 0) notice = "本次来源未能读取，已有简报保留";
        return view(notice + aiNote);
        } finally { pagePool.shutdownNow(); }
    }
    private boolean prepareOne(JSONObject row, boolean requireAi, java.util.function.Consumer<String> onBrief) throws Exception {
        JSONObject settings = state.getJSONObject("settings");
        if (requireAi) {
            boolean ready;
            try {
                ready = generate(row,client(settings.getString("provider")));
            } catch (Exception error) {
                recordAttempt(row,"failed","正文与评论暂未完成，材料已保留待下次重试");
                row.put("commentsStatus","failed").put("commentsError","评论尚未整理完成。");
                ready = false;
            }
            if (!ready) { save(); return false; }
        } else {
            recordAttempt(row,"local","保存所选服务商密钥后可整理");
            row.put("commentsStatus","disabled").put("commentsError","保存模型密钥后，可手动准备评论。");
        }
        prepareComments(row);
        if (!publishPrepared(row, requireAi)) return false;
        String id = row.getString("id");
        JSONArray previous = state.optJSONArray("feedOrder"), order = new JSONArray().put(id);
        if (previous != null) for (int j = 0; j < previous.length(); j++)
            if (!id.equals(previous.optString(j))) order.put(previous.getString(j));
        state.put("feedOrder", order);
        save(); // Never announce a draft or a row that has not been committed.
        if (onBrief != null) onBrief.accept(displayItem(row, false).toString());
        return true;
    }
    private boolean generate(JSONObject row,AiClient ai) throws Exception {
        JSONObject original=withBody(row);
        JSONObject result=ai.curate(original,state.getJSONObject("settings").getString("profile"));
        if (!applyGenerated(row,result)) return false;
        if (result.has("translation")) {
            String source=ReadingText.visible(MaterialCleaner.material(original)),intro=ReadingText.englishExcerpt(source);
            if (source.length()>intro.length()) {
                save();
                try { translations.read(source,intro,part->ai.translate(part,row)); }
                catch (Exception unavailable) { /* Keep the intro and all completed passages. The reader offers a resume action. */ }
            }
        }
        return true;
    }
    static String preparationNotice(int completed, int requested) {
        if(completed==0 && requested>0)return " · 正文与评论生成失败，本次未发布，材料已保留";
        if(completed<requested)return " · 另有 "+(requested-completed)+" 篇未完成，材料已保留";
        return "";
    }
    static boolean publishPrepared(JSONObject item, boolean requireAi) throws Exception {
        if(requireAi && !AiClient.briefReady(item))return false;
        item.put("pendingBrief",false).put("publishedToFeedAt",Instant.now().toString()).put("commentsPreparedAt",Instant.now().toString());
        return true;
    }
    static JSONArray publishCandidates(JSONObject state, int maximum) throws Exception {
        return publishCandidates(state, maximum, Collections.emptySet());
    }
    private static JSONArray publishCandidates(JSONObject state, int maximum, Set<String> served) throws Exception {
        JSONArray stored = state.getJSONArray("items"), sources = state.getJSONArray("sources"), available = new JSONArray();
        Map<String,List<JSONObject>> groups = new HashMap<>();
        for (int i = 0; i < stored.length(); i++) {
            JSONObject row = stored.getJSONObject(i);
            if (row.optBoolean("pendingBrief") && !row.optBoolean("deleted") && MaterialCleaner.isConcrete(row))
                groups.computeIfAbsent(row.optString("sourceId"), k->new ArrayList<>()).add(row);
        }
        for (int i = 0; i < sources.length(); i++) {
            JSONObject source = sources.getJSONObject(i);
            if (groups.containsKey(source.getString("id"))) available.put(source);
        }
        JSONArray plan = PublicSources.plan(available, state.optJSONObject("settings"), served);
        List<List<JSONObject>> ordered = new ArrayList<>();
        for (int i=0; i<plan.length(); i++) ordered.add(groups.get(plan.getJSONObject(i).getString("id")));
        JSONArray selected = new JSONArray();
        for (int offset = 0; selected.length() < Math.min(BATCH_SIZE, maximum); offset++) {
            boolean found = false;
            for (List<JSONObject> group : ordered) if (offset < group.size()) {
                JSONObject row = group.get(offset);
                selected.put(row); found = true;
                if (selected.length() >= Math.min(BATCH_SIZE, maximum)) break;
            }
            if (!found) break;
        }
        return selected;
    }
    private JSONObject chat(JSONObject args, java.util.function.Consumer<String> progress) throws Exception {
        Object rawMessage = args.opt("message");
        if (!(rawMessage instanceof String) || ((String)rawMessage).trim().isEmpty() || ((String)rawMessage).length() > 4000) throw new IllegalArgumentException("请输入1—4000字的消息");
        String message = ((String)rawMessage).trim(); JSONObject settings = state.getJSONObject("settings"), article = null;
        if (!args.optString("articleId").isEmpty()) {
            JSONObject item = findItem(args.getString("articleId"));
            JSONObject display = displayItem(withBody(item), true);
            article = new JSONObject().put("title", display.getString("title")).put("summary", display.optString("interpretation",display.optString("summary")))
                    .put("sourceText", display.optString("sourceText")).put("appraisal", display.optString("appraisal"));
        }
        AiClient ai = client(settings.getString("provider")); JSONArray messages = state.getJSONArray("messages");
        JSONObject result = ai.chat(message, settings.getString("profile"), messages, article,progress);
        messages.put(new JSONObject().put("role", "user").put("content", message));
        messages.put(new JSONObject().put("role", "assistant").put("content", result.getString("reply"))); save();
        JSONObject view = view("").put("reply", result.getString("reply"));
        if (!result.isNull("profile")) view.put("preferenceProposal", new JSONObject().put("profile", result.getString("profile")));
        return view;
    }
    private static void recordAttempt(JSONObject item, String status, String message) throws Exception {
        item.put("editingStatus", status).put("editingCheckedAt", System.currentTimeMillis()).put("editingMessage", message);
    }
    static boolean applyGenerated(JSONObject item, JSONObject result) throws Exception {
        return applyGenerated(item,result,true);
    }
    static boolean applyGenerated(JSONObject item, JSONObject result, boolean includeComments) throws Exception {
        String summary=MaterialCleaner.clean(result.optString("summary"),item);
        String opinion=includeComments?AppraisalStyle.clean(MaterialCleaner.clean(result.optString("appraisal"),item)):item.optString("appraisal");
        String material=ReadingText.visible(MaterialCleaner.material(item));
        boolean direct=!item.optBoolean("bodyFile")&&MaterialCleaner.characters(material)<=1000;
        if(direct) summary=material;
        if(!result.optBoolean("summaryEdited") || !MaterialCleaner.concrete(summary,item.optString("title"))
                || (!direct && (MaterialCleaner.characters(summary)>700 || !MaterialCleaner.edited(summary,item)))
                || (includeComments && !AiClient.commentsReady(new JSONObject().put("appraisal",opinion)))) {
            recordAttempt(item,"failed","整理尚未完成，现有内容保留");return false;
        }
        if(includeComments)item.put("appraisal",opinion).put("impact",result.optJSONObject("impact")).put("appraisalGeneratedAt",Instant.now().toString()).put("commentsStatus","ready").put("commentsError","");
        // Some legacy rows may have only a source summary. Keep that original
        // material before replacing the display field with model prose.
        if (!item.optBoolean("aiPrepared")
                && !MaterialCleaner.concrete(MaterialCleaner.clean(item.optString("sourceText"), item), item.optString("title"))
                && !MaterialCleaner.concrete(MaterialCleaner.clean(item.optString("sourceSummary"), item), item.optString("title"))) {
            item.put("sourceSummary", item.optString("summary"));
        }
        if(result.has("translation") && result.has("translationOf"))
            item.put("translation",result.getString("translation")).put("translationOf",result.getString("translationOf"));
        if(result.has("titleTranslation") && result.has("titleTranslationOf"))
            item.put("titleTranslation",result.getString("titleTranslation")).put("titleTranslationOf",result.getString("titleTranslationOf"));
        item.put("summary", summary).put("aiPrepared", true).put("editingVersion", 3);
        recordAttempt(item, "ready", "已保存");
        return true;
    }
    private JSONObject summarize(String id, boolean force) throws Exception {
        JSONObject item = findItem(id), settings = state.getJSONObject("settings");
        if (!MaterialCleaner.isConcrete(item)) {
            return view("这篇暂缺少具体来源内容，现有记录已保留").put("summaryEdited", false).put("summaryStatus", "unavailable");
        }
        if (!force) {
            return view("").put("summaryEdited", false).put("summaryStatus", "cached");
        }
        if (!item.optBoolean("bodyFile") && MaterialCleaner.direct(item))
            return view("").put("summaryEdited", false).put("summaryStatus", "local");
        String provider = settings.getString("provider");
        if (!keys.has(provider)) {
            recordAttempt(item, acceptedSummary(item) ? "failed" : "local", "请先在偏好页保存所选服务商的 API 密钥");
            save(); return view(item.getString("editingMessage")).put("summaryEdited", false).put("summaryStatus", "local");
        }
        recordAttempt(item, "pending", "正在整理"); save();
        boolean edited = false;
        try {
            if (ReadingText.needsPage(item)) completePage(item);
            edited = generate(item,client(provider));
        } catch (Exception error) {
            recordAttempt(item, "failed", "AI 整理暂未完成，已保留现有内容；请检查所选模型、密钥或连接后重试");
        }
        save(); return view(item.optString("editingMessage")).put("summaryEdited", edited)
                .put("summaryStatus", edited ? "ready" : "failed");
    }
    private JSONObject aiComments(String id, boolean force) throws Exception {
        JSONObject item=findItem(id);
        String provider=state.getJSONObject("settings").getString("provider");
        if (force || !AiClient.commentsReady(item)) {
            if (keys.has(provider)) {
                try {
                    JSONObject generated=client(provider).comments(withBody(item),state.getJSONObject("settings").getString("profile"));
                    item.put("appraisal",generated.getString("appraisal")).put("impact",generated.optJSONObject("impact")).put("commentsError","").put("commentsStatus","ready").put("appraisalGeneratedAt",Instant.now().toString()); save();
                } catch(Exception error) {item.put("commentsStatus","failed").put("commentsError","评论暂未整理完成，可手动重试。");save();}
            } else {item.put("commentsStatus","disabled").put("commentsError","保存模型密钥后，可手动准备评论。");save();}
        }
        return view("");
    }
    private JSONObject comments(String id, boolean force) throws Exception {
        JSONObject item = findItem(id);
        if (item.has("comments") && !force) return view("");
        String notice = prepareComments(item);
        save();
        return view(notice);
    }
    private String prepareComments(JSONObject item) throws Exception {
        String id = item.getString("id");
        if (!item.optString("aid").isEmpty()) {
            try { item.put("comments", Feeds.comments(item)).put("commentsSourceStatus","ready").put("commentsSourceMessage",""); return "已更新评论"; }
            catch (Exception error) {item.put("commentsSourceStatus","failed").put("commentsSourceMessage","B站评论暂不可用，已有内容保留。");return "评论暂不可用，稍后重试";}
        }
        JSONArray related = new JSONArray(), items = state.getJSONArray("items"); String title = item.optString("title");
        Set<String> terms = new HashSet<>();
        for (String token : title.split("[^\\p{L}\\p{N}]+")) if (token.length() >= 3) terms.add(token.toLowerCase());
        for (int i = 0; i < items.length() && related.length() < 5; i++) {
            JSONObject other = items.getJSONObject(i);
            if (id.equals(other.optString("id")) || other.optBoolean("deleted") || item.optString("source").equals(other.optString("source"))) continue;
            boolean match = false;
            for (String term : terms) if (other.optString("title").toLowerCase().contains(term)) { match = true; break; }
            if (match) related.put(new JSONObject().put("label","相关报道").put("author", other.optString("source")).put("text", "相关报道：" + other.optString("title")).put("url", other.optString("url")));
        }
        item.put("comments", related).put("commentsSourceStatus",related.length()>0?"ready":"empty").put("commentsSourceMessage","");
        return related.length() > 0 ? "找到 " + related.length() + " 条相关报道" : "本地暂未找到相关报道";
    }
}
