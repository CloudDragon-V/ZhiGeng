package cn.zhigeng.brief;

import android.app.*;
import android.app.job.*;
import android.content.*;
import android.graphics.Bitmap;
import android.os.*;
import android.view.*;
import android.webkit.*;
import org.json.*;
import java.io.*;
import java.lang.reflect.*;
import java.util.concurrent.*;
import java.util.function.Consumer;

/** Test-only instrumentation. No real API keys, user feeds, or paid requests. */
public final class AndroidSmoke extends Instrumentation {
    private final JSONArray checks = new JSONArray();
    private final JSONArray layouts = new JSONArray();
    private Bundle args;
    private WebView web;
    private Activity activity;
    private Context target;
    private Context isolated;
    private JSONObject networkEvidence;
    private JSONObject upgradeEvidence;
    private JSONObject wheelEvidence;
    private JSONArray contextEvents;
    private JSONObject liveSnapshot;
    private JSONObject nprEvidence;
    private JSONObject bilingualFixture;
    private String alarmEvidence;
    private Field repositoryField;
    private Object originalRepository;
    private int failures;

    @Override public void onCreate(Bundle arguments) { args = arguments == null ? new Bundle() : arguments; start(); }
    private void check(String name, boolean success) throws Exception {
        checks.put(new JSONObject().put("name",name).put("passed",success));
        if (!success) failures++;
    }
    private Class<?> type(String name) throws Exception { return target.getClassLoader().loadClass("cn.zhigeng.brief."+name); }
    private Object create(String name, Context context) throws Exception {
        Constructor<?> c=type(name).getDeclaredConstructor(Context.class); c.setAccessible(true); return c.newInstance(context);
    }
    private Object call(Object object,String name,Class<?>[] parameters,Object... values) throws Exception {
        Method m=object.getClass().getDeclaredMethod(name,parameters);m.setAccessible(true);return m.invoke(object,values);
    }
    private Object staticCall(String owner,String name,Class<?>[] parameters,Object... values) throws Exception {
        Method m=type(owner).getDeclaredMethod(name,parameters);m.setAccessible(true);return m.invoke(null,values);
    }
    private String ids(JSONArray rows) throws Exception {
        JSONArray result=new JSONArray();for(int i=0;i<rows.length();i++)result.put(rows.getJSONObject(i).getString("id"));return result.toString();
    }
    private JSONObject byId(JSONArray rows,String id) throws Exception {
        for(int i=0;i<rows.length();i++)if(id.equals(rows.getJSONObject(i).getString("id")))return rows.getJSONObject(i);throw new Exception("Missing test row "+id);
    }
    private String readFile(File file) throws Exception {
        try(InputStream in=new FileInputStream(file);ByteArrayOutputStream out=new ByteArrayOutputStream()){byte[] buffer=new byte[8192];int count;while((count=in.read(buffer))!=-1)out.write(buffer,0,count);return out.toString("UTF-8");}
    }
    private void writeFile(File file,String text) throws Exception {
        file.getParentFile().mkdirs();try(FileOutputStream out=new FileOutputStream(file)){out.write(text.getBytes("UTF-8"));}
    }
    private JSONObject cleanupGood(String id,int length) throws Exception {
        String summary=new String(new char[length]).replace('\0','文');
        return new JSONObject().put("id",id).put("title","清理合格验收材料").put("summary",summary).put("sourceText","这是保留的原始资料，测试只核对本地清理规则，不会作为实际新闻发布。")
            .put("aiPrepared",true).put("editingVersion",2).put("read",true).put("saved",true).put("url","https://example.com/"+id).put("category","个人发展")
            .put("appraisal","1. 操作记录让接手工作的成员找到每次修改的具体位置。\n2. 开放导出步骤让不同工具之间的资源交接有可复查依据。\n3. 公开运行环境让读者知道实验在哪些机器条件下完成。\n4. 素材制作流程被拆开后，团队可以逐项分配协作职责。\n5. 保存中间过程让返工有路可循，减少重新寻找材料的时间。");
    }
    private JSONObject impactFixture() throws Exception {
        return new JSONObject().put("event",0).put("event_reason","事件发生在远方，目前不影响本地通勤。")
                .put("reading",2).put("reading_reason","可能让你在安排旅行时考虑铁路线路。");
    }
    private void cleanupData() throws Exception {
        JSONObject base=fixture().put("items",new JSONArray().put(cleanupGood("good",1000)).put(cleanupGood("long",5000))
            .put(cleanupGood("short",999).put("saved",false)).put(cleanupGood("missing-comments",1200).put("saved",false).put("appraisal",""))
            .put(cleanupGood("old-deleted",1200).put("deleted",true)).put(cleanupGood("pending",99).put("saved",false).put("pendingBrief",true)));
        String good=base.getJSONArray("items").getJSONObject(0).toString(),longRow=base.getJSONArray("items").getJSONObject(1).toString();
        JSONObject report=(JSONObject)staticCall("HistoryUpgrade","apply",new Class<?>[]{JSONObject.class},base);
        check("cleanup_clears_old_unsaved_and_pending",report.getInt("removed")==3&&byId(base.getJSONArray("items"),"short").optBoolean("historyCleared")&&byId(base.getJSONArray("items"),"pending").optBoolean("deleted"));
        check("cleanup_preserves_all_bookmarks",good.equals(byId(base.getJSONArray("items"),"good").toString())&&longRow.equals(byId(base.getJSONArray("items"),"long").toString()));
        check("cleanup_retains_existing_tombstone",!byId(base.getJSONArray("items"),"old-deleted").optBoolean("historyCleared")&&base.getJSONArray("items").length()==6);
        JSONObject more=cleanupGood("later-source-only",120).put("saved",false);base.getJSONArray("items").put(more);
        String once=base.toString();staticCall("HistoryUpgrade","apply",new Class<?>[]{JSONObject.class},base);
        check("cleanup_runs_only_once_and_does_not_delete_future_source_mode",once.equals(base.toString())&&!more.optBoolean("deleted"));
        JSONObject empty=fixture().put("items",new JSONArray());JSONObject emptyResult=(JSONObject)staticCall("HistoryUpgrade","apply",new Class<?>[]{JSONObject.class},empty);
        check("cleanup_empty_library_is_valid",emptyResult.getInt("removed")==0);
        JSONArray sources=empty.getJSONArray("sources");check("english_defaults_added_to_existing_install",sources.length()==4);
        JSONObject existing=new JSONObject(sources.getJSONObject(0).toString()).put("name","自定义英语源").put("enabled",false);
        JSONObject custom=fixture().put("items",new JSONArray()).put("sources",new JSONArray().put(existing));
        staticCall("HistoryUpgrade","apply",new Class<?>[]{JSONObject.class},custom);
        check("english_existing_custom_disabled_source_preserved",custom.getJSONArray("sources").getJSONObject(0).toString().equals(existing.toString())&&custom.getJSONArray("sources").length()==sources.length());
        custom.put("sources",new JSONArray());staticCall("HistoryUpgrade","apply",new Class<?>[]{JSONObject.class},custom);
        check("english_sources_do_not_resurrect_after_user_removal",custom.getJSONArray("sources").length()==0);
        JSONArray candidates=(JSONArray)staticCall("Repository","publishCandidates",new Class<?>[]{JSONObject.class,int.class},base,10);
        boolean deletedCandidate=false;for(int i=0;i<candidates.length();i++)if(candidates.getJSONObject(i).optBoolean("deleted"))deletedCandidate=true;
        check("cleanup_tombstones_never_reenter_refresh_candidates",!deletedCandidate);
        String lesson="We explain how to use have to for obligations. You have to wear a seat belt in a car. The phrase describes a rule that comes from outside the speaker.";
        for(int i=0;i<2;i++){
            String tail=i==0?"6 Minute English now has a VIDEO VERSION!":"TRANSCRIPT AND WORKSHEET";
            String xml="<rss><channel><item><title>English learning practice</title><link>https://www.bbc.co.uk/programmes/test-lesson</link><description><![CDATA[<p>"+lesson+"</p><p>"+tail+" Subscribe to our new service.</p>]]></description></item></channel></rss>";
            JSONArray parsed=(JSONArray)staticCall("Feeds","parseRss",new Class<?>[]{byte[].class,JSONObject.class},xml.getBytes("UTF-8"),sources.getJSONObject(i));
            JSONObject row=parsed.getJSONObject(0);JSONObject ai=((JSONArray)staticCall("AiClient","prepareArticles",new Class<?>[]{JSONArray.class},parsed)).getJSONObject(0);
            check("english_podcast_keeps_lesson_and_removes_promo_"+i,row.getString("sourceText").equals(lesson)&&row.getString("sourceScope").equals("podcast_description")&&ai.getString("sourceScope").equals("podcast_description")&&ai.getString("material").contains("have to"));
        }
        String semantic=lesson+"\nHave to and must express obligations. The word newsletter means a regular publication sent to subscribers.";
        boolean historicalPromos=true;
        for(String tail:new String[]{"Get a transcript and worksheet.","As always, find the transcript.","✔️ Have you signed up for our newsletter?","Subscribe to our other channel.","Have you tried our podcasts?","Find our other podcast.","Check out this video series.","LEARN ABOUT TENSES:","Learn English from authentic BBC programme clips.","Listen to natural English conversations with Real Easy English.","Listen to Hannah’s podcast."}){
            JSONObject row=(JSONObject)staticCall("Feeds","item",new Class<?>[]{JSONObject.class,String.class,String.class,String.class,String.class},sources.getJSONObject(1),"Grammar learning","https://example.com/grammar",semantic+"\n"+tail,"");
            historicalPromos&=row.getString("sourceText").equals(semantic);
        }
        check("english_historical_promotion_removed_but_lesson_preserved",historicalPromos);
    }
    private void upgrade(boolean seed) throws Exception {
        if(!Build.HARDWARE.contains("ranchu")&&!Build.HARDWARE.contains("goldfish"))throw new Exception("Upgrade test requires the dedicated emulator");
        File dataFile=new File(target.getFilesDir(),"briefs-v1.json"),baseline=new File(target.getExternalFilesDir(null),"upgrade-baseline.json");
        Object secure=create("SecureKeys",target),repo=create("Repository",target);
        String synthetic="sk-test-only-upgrade-preservation-123456";
        if(seed){
            JSONObject state=(JSONObject)call(repo,"defaults",new Class<?>[0]);state.put("items",fixture().getJSONArray("items"));
            state.put("migrationV112",new JSONObject().put("removed",7).put("completedAt","2026-12-07T08:00:00Z"));
            JSONArray oldSources=state.getJSONArray("sources");oldSources.remove(0);
            String duplicate=args.getString("duplicateUrl");
            oldSources.put(new JSONObject().put("id","retained-id").put("name","自定义现有源").put("url",duplicate)
                .put("category","时事").put("type","rss").put("enabled",false).put("status","已停用"));
            state.getJSONArray("items").put(2,cleanupGood("qa-2",1200)).put(3,cleanupGood("qa-3",5000));
            state.getJSONArray("items").getJSONObject(4).put("saved",true).put("pendingBrief",true);
            state.getJSONArray("items").getJSONObject(6).put("deleted",true);
            state.getJSONArray("items").put(7,dictionarySample().put("saved",true));
            state.getJSONObject("settings").put("profile","覆盖升级保留测试偏好").put("zoom",85).put("notifications",false).put("theme","sky");
            for(int i=0;i<state.getJSONArray("sources").length();i++)state.getJSONArray("sources").getJSONObject(i).put("enabled",false);
            state.put("messages",new JSONArray().put(new JSONObject().put("role","user").put("content","覆盖升级应保留此条测试对话")));
            staticCall("PublicSources","install",new Class<?>[]{JSONObject.class,android.content.res.AssetManager.class},state,target.getAssets());
            String removed=readCatalogue("public_sources.json").getJSONObject(1).getString("url");
            for(int i=0;i<oldSources.length();i++) if (removed.equals(oldSources.getJSONObject(i).getString("url"))) {oldSources.remove(i);break;}
            state.getJSONObject("settings").put("english",false).put("stories",true);
            oldSources.put(new JSONObject().put("id","custom-expansion").put("name","旧库的自定义名称")
                .put("url",args.getString("expansionUrl")+"?utm_source=upgrade").put("category","生活见闻")
                .put("type","rss").put("enabled",false).put("status","已停用"));
            writeFile(dataFile,state.toString());writeFile(baseline,state.toString());
            call(secure,"save",new Class<?>[]{String.class,String.class},"openai",synthetic);
            check("old_version_seeded",target.getPackageManager().getPackageInfo(target.getPackageName(),0).versionName.equals("1.24.0"));
        }else{
            JSONObject before=new JSONObject(readFile(baseline));
            check("raw_history_survives_apk_replacement",readFile(dataFile).equals(readFile(baseline)));
            JSONObject state=(JSONObject)call(repo,"snapshot",new Class<?>[0]);JSONObject raw=new JSONObject(readFile(dataFile));
            check("new_version_installed",target.getPackageManager().getPackageInfo(target.getPackageName(),0).versionName.equals("1.26.0"));
            JSONObject word=request(repo,"article",new JSONObject().put("id","qa-7")).getJSONObject("article");
            check("upgrade_dictionary_cleans_old_record_without_rewriting",WORD_BODY.equals(word.optString("sourceText"))
                && !word.has("translation") && WORD_BODY.equals(byId(state.getJSONArray("items"),"qa-7").optString("summary"))
                && byId(before.getJSONArray("items"),"qa-7").toString().equals(byId(raw.getJSONArray("items"),"qa-7").toString()));
            check("upgrade_preserves_selected_theme",state.getJSONObject("settings").getString("theme").equals("sky"));
            check("upgrade_never_repeats_old_cleanup",raw.has("migrationV126")&&raw.getJSONObject("migrationV112").toString().equals(before.getJSONObject("migrationV112").toString()));
            check("upgrade_preserves_good_content_and_flags",byId(raw.getJSONArray("items"),"qa-2").toString().equals(byId(before.getJSONArray("items"),"qa-2").toString())&&byId(raw.getJSONArray("items"),"qa-3").toString().equals(byId(before.getJSONArray("items"),"qa-3").toString()));
            check("upgrade_preserves_pending_saved_and_deleted",byId(raw.getJSONArray("items"),"qa-4").optBoolean("saved")&&byId(raw.getJSONArray("items"),"qa-4").optBoolean("pendingBrief")&&byId(raw.getJSONArray("items"),"qa-6").optBoolean("deleted"));
            check("upgrade_preserves_preferences_and_dialogue",raw.getJSONObject("settings").toString().equals(before.getJSONObject("settings").toString())&&raw.getJSONArray("messages").toString().equals(before.getJSONArray("messages").toString()));
            String once=readFile(dataFile);call(repo,"snapshot",new Class<?>[0]);check("upgrade_migration_is_idempotent",once.equals(readFile(dataFile)));
            JSONArray catalog=readCatalogue("reading_sources.json");
            int base=before.getJSONArray("sources").length(), count=raw.getJSONArray("sources").length();
            JSONArray available=readCatalogue("public_sources.json"), extra=additions(available);
            check("upgrade_adds_only_missing_catalogue_sources",raw.getInt("readingSourcesV117")==catalog.length()-1
                    &&raw.getInt("publicSourcesV125")==extra.length()-1&&count==base+extra.length()-1);
            java.util.Set<String> wanted=new java.util.HashSet<>();
            for(int i=0;i<extra.length();i++) wanted.add(extra.getJSONObject(i).getString("url"));
            wanted.remove(args.getString("expansionUrl"));
            boolean removedAbsent=true, onlyNew=true;
            for(int i=0;i<count;i++) {
                JSONObject item=raw.getJSONArray("sources").getJSONObject(i);
                removedAbsent&=!available.getJSONObject(1).getString("url").equals(item.getString("url"));
                if(i>=base) onlyNew&="2026-12".equals(item.optString("added"))&&wanted.remove(item.getString("url"));
            }
            check("upgrade_preserves_old_removed_public_source",removedAbsent);
            check("upgrade_appends_only_tagged_public_sources",onlyNew&&wanted.isEmpty());
            JSONObject retained=byId(raw.getJSONArray("sources"),"custom-expansion");
            check("upgrade_custom_new_feed_stays_named_and_disabled",!retained.getBoolean("enabled")&&"旧库的自定义名称".equals(retained.getString("name"))
                &&"生活见闻".equals(retained.getString("category"))&&!retained.has("added"));
            boolean sourceSettings=true;for(int i=0;i<base;i++)sourceSettings&=raw.getJSONArray("sources").getJSONObject(i).toString().equals(before.getJSONArray("sources").getJSONObject(i).toString());for(int i=base;i<count;i++)sourceSettings&=raw.getJSONArray("sources").getJSONObject(i).getBoolean("enabled");
            check("upgrade_preserves_disabled_sources_and_enables_only_new_defaults",sourceSettings);
            check("deleted_old_default_not_recreated",!raw.getJSONArray("sources").toString().contains("chinanews.com.cn/rss/scroll-news.xml"));
            String drop=raw.getJSONArray("sources").getJSONObject(count-1).getString("id");
            request(repo,"removeSource",new JSONObject().put("id",drop));
            check("removed_catalogue_source_not_recreated",((JSONObject)call(repo,"snapshot",new Class<?>[0])).getJSONArray("sources").length()==count-1);
            check("upgrade_keeps_keystore_identity",synthetic.equals(call(secure,"get",new Class<?>[]{String.class},"openai")));
            call(secure,"delete",new Class<?>[]{String.class},"openai");
        }
        upgradeEvidence=new JSONObject().put("phase",seed?"seed":"check").put("syntheticCredential",true).put("noPhysicalDevice",true);
    }
    private String js(String script) throws Exception {
        CountDownLatch latch=new CountDownLatch(1);String[] result={null};
        runOnMainSync(()->web.evaluateJavascript(script,value->{result[0]=value;latch.countDown();}));
        if(!latch.await(8,TimeUnit.SECONDS))throw new Exception("JavaScript callback timed out");
        return result[0];
    }
    private boolean awaitJs(String condition,int seconds)throws Exception {
        for(int i=0;i<seconds*10;i++){if("true".equals(js(condition)))return true;Thread.sleep(100);}return false;
    }
    private WebView findWeb(View view) {
        if(view instanceof WebView)return (WebView)view;
        if(view instanceof ViewGroup){ViewGroup group=(ViewGroup)view;for(int i=0;i<group.getChildCount();i++){WebView found=findWeb(group.getChildAt(i));if(found!=null)return found;}}
        return null;
    }
    private void keys() throws Exception {
        isolated=new ContextWrapper(target){
            @Override public Context getApplicationContext(){return this;}
            @Override public SharedPreferences getSharedPreferences(String name,int mode){return target.getSharedPreferences("smoke_"+name,mode);}
            @Override public File getFilesDir(){File dir=new File(target.getFilesDir(),"smoke-isolated");dir.mkdirs();return dir;}
        };
        Object secure=create("SecureKeys",isolated);
        String a="sk-test-only-zhigeng-openai-123456",b="sk-test-only-zhigeng-deepseek-654321";
        Class<?>[] two={String.class,String.class},one={String.class};
        try {
            call(secure,"save",two,"openai",a);call(secure,"save",two,"deepseek",b);
            check("two_provider_keys_roundtrip",a.equals(call(secure,"get",one,"openai"))&&b.equals(call(secure,"get",one,"deepseek")));
            check("credentials_encrypted_at_rest",!isolated.getSharedPreferences("credentials",0).getAll().toString().contains(a));
            check("credential_reload",a.equals(call(create("SecureKeys",isolated),"get",one,"openai")));
            boolean rejected=false;try{call(secure,"save",two,"openai","invalid");}catch(InvocationTargetException e){rejected=true;}
            check("invalid_key_preserves_previous",rejected&&a.equals(call(secure,"get",one,"openai")));
            call(secure,"delete",one,"openai");
            check("delete_one_provider_preserves_other",Boolean.FALSE.equals(call(secure,"has",one,"openai"))&&Boolean.TRUE.equals(call(secure,"has",one,"deepseek")));
            Object repository=create("Repository",isolated);
            JSONObject snapshot=(JSONObject)call(repository,"snapshot",new Class<?>[0]);
            check("repository_has_settings_and_sources",snapshot.has("settings")&&snapshot.has("sources"));
            check("snapshot_contains_no_plaintext_key",!snapshot.toString().contains(b));
            check("no_zhihu_configuration",!snapshot.toString().toLowerCase().contains("zhihu")&&!snapshot.toString().contains("知乎"));
        } finally {
            call(secure,"delete",one,"openai");call(secure,"delete",one,"deepseek");
            isolated.getSharedPreferences("credentials",0).edit().clear().commit();
        }
    }
    private JSONObject request(Object repository,String action,JSONObject params) throws Exception {
        return (JSONObject)call(repository,"request",new Class<?>[]{String.class,JSONObject.class},action,params);
    }
    private void data() throws Exception {
        File db=new File(isolated.getFilesDir(),"briefs-v1.json");
        Object repository=create("Repository",isolated);
        JSONObject initial=(JSONObject)call(repository,"snapshot",new Class<?>[0]);
        catalogueChecks(repository,initial);
        // Previous viewports intentionally edit the two switches. Start each viewport
        // with product defaults rather than turning the decorated snapshot into state.
        JSONObject state=(JSONObject)call(repository,"defaults",new Class<?>[0]);
        state.put("items",fixture().getJSONArray("items"));
        try(FileOutputStream out=new FileOutputStream(db)){out.write(state.toString().getBytes("UTF-8"));}
        JSONObject saved=request(repository,"saveSettings",new JSONObject().put("provider","deepseek").put("profile","测试偏好：多读时事与工程实践").put("zoom",85));
        check("preferences_persist",((JSONObject)call(create("Repository",isolated),"snapshot",new Class<?>[0])).getJSONObject("settings").getInt("zoom")==85);
        String order=ids(saved.getJSONArray("items"));
        JSONObject delta=request(repository,"mark",new JSONObject().put("id","qa-0").put("read",true).put("saved",true));
        check("mark_only_returns_current_flags",delta.length()==3&&delta.getString("id").equals("qa-0")&&delta.getBoolean("read")&&delta.getBoolean("saved"));
        JSONArray rows=((JSONObject)call(create("Repository",isolated),"snapshot",new Class<?>[0])).getJSONArray("items");
        check("read_items_keep_same_order",ids(rows).equals(order));
        check("saved_item_survives_reload",byId(rows,"qa-0").getBoolean("saved"));
        JSONArray nextOrder = new JSONArray();
        for (int i = rows.length()-1; i >= 0; i--) nextOrder.put(rows.getJSONObject(i).getString("id"));
        JSONObject beforeShuffle = new JSONObject(readFile(db));
        JSONObject shuffled = request(repository,"shuffle",new JSONObject().put("ids",nextOrder));
        String shuffledOrder = nextOrder.toString();
        JSONObject afterShuffle = new JSONObject(readFile(db));
        afterShuffle.remove("feedOrder"); beforeShuffle.remove("feedOrder");
        check("shuffle_changes_only_order",!shuffledOrder.equals(order)&&shuffled.length()==1&&shuffled.getInt("count")==9&&afterShuffle.toString().equals(beforeShuffle.toString()));
        check("shuffle_survives_reload",ids(((JSONObject)call(create("Repository",isolated),"snapshot",new Class<?>[0])).getJSONArray("items")).equals(shuffledOrder));
        request(repository,"delete",new JSONObject().put("id","qa-1"));
        rows=((JSONObject)call(create("Repository",isolated),"snapshot",new Class<?>[0])).getJSONArray("items");
        check("delete_survives_reload",rows.length()==8&&!rows.toString().contains("\"id\":\"qa-1\""));
        JSONObject beforeClear = new JSONObject(readFile(db));
        boolean refused = false;
        try { request(repository,"clearHistory",new JSONObject()); } catch (InvocationTargetException expected) { refused = true; }
        check("history_requires_confirmation",refused && beforeClear.toString().equals(readFile(db)));
        Object vault = create("SecureKeys",isolated);
        String testKey = "sk-test-only-history-123456789";
        call(vault,"save",new Class<?>[]{String.class,String.class},"deepseek",testKey);
        try {
            JSONObject yes = new JSONObject().put("confirmed",true);
            request(repository,"clearHistory",yes);
            JSONObject cleared = request(create("Repository",isolated),"snapshot",new JSONObject());
            check("history_preserves_favorites_after_restart",cleared.getInt("clearedCount")==7&&cleared.getJSONArray("items").length()==1&&byId(cleared.getJSONArray("items"),"qa-0").getBoolean("saved"));
            check("history_keeps_settings_keys_sources",cleared.getJSONObject("settings").toString().equals(beforeClear.getJSONObject("settings").toString())&&new JSONObject(readFile(db)).getJSONArray("sources").toString().equals(beforeClear.getJSONArray("sources").toString())&&testKey.equals(call(vault,"get",new Class<?>[]{String.class},"deepseek")));
            JSONObject restored = request(create("Repository",isolated),"restoreHistory",yes);
            check("history_undo_excludes_individual_tombstones",restored.getInt("clearedCount")==0&&ids(restored.getJSONArray("items")).equals(ids(rows))&&new JSONObject(readFile(db)).getJSONArray("items").toString().equals(beforeClear.getJSONArray("items").toString()));
        } finally {call(vault,"delete",new Class<?>[]{String.class},"deepseek");}
        boolean invalid=false;try{request(repository,"saveSettings",new JSONObject().put("morning","22:00").put("evening","08:00"));}catch(InvocationTargetException e){invalid=true;}
        check("invalid_settings_leave_previous",invalid&&((JSONObject)call(repository,"snapshot",new Class<?>[0])).getJSONObject("settings").getString("morning").equals("08:00"));
        Method canonical=type("Feeds").getDeclaredMethod("canonical",String.class);canonical.setAccessible(true);
        check("canonical_keeps_encoded_paths",canonical.invoke(null,"https://example.com/a%2Fb?x=a%20b&utm_source=t#part").equals("https://example.com/a%2Fb?x=a%20b"));
        Method parse=type("Feeds").getDeclaredMethod("parseRss",byte[].class,JSONObject.class);parse.setAccessible(true);
        String xml="<rss><channel><item><title>Only title</title><link>https://example.com/title</link></item><item><title>Test article</title><link>https://example.com/a</link><description><![CDATA[<p>项目组公开了本地编辑器中的角色制作测试资料，涵盖资源导入、动作修改和导出。</p><p>八组测试分别记录了所用素材及运行环境，开发者可按已公布的操作步骤复查相应流程。</p>]]></description></item></channel></rss>";
        rows=(JSONArray)parse.invoke(null,xml.getBytes("UTF-8"),new JSONObject().put("name","测试来源").put("id","test").put("category","时事"));
        check("rss_excludes_title_only",rows.length()==1);
        check("rss_keeps_body_paragraphs",rows.getJSONObject(0).getString("summary").contains("\n"));
        Method required=type("AiClient").getDeclaredMethod("requiredText",JSONObject.class,String.class,int.class);required.setAccessible(true);
        invalid=false;try{required.invoke(null,new JSONObject().put("reply",123),"reply",6000);}catch(InvocationTargetException e){invalid=true;}
        check("ai_rejects_non_string_reply",invalid);
        editorial(repository, db);
        if(args.getString("network","false").equals("true")){
            JSONArray english=new JSONArray();staticCall("HistoryUpgrade","addEnglishSources",new Class<?>[]{JSONArray.class},english);
            JSONArray englishEvidence=new JSONArray();for(int i=0;i<english.length();i++){
                JSONObject source=english.getJSONObject(i);JSONArray fetched;
                try {fetched=(JSONArray)staticCall("Feeds","fetch",new Class<?>[]{JSONObject.class},source);}
                catch(InvocationTargetException temporary) {fetched=(JSONArray)staticCall("Feeds","fetch",new Class<?>[]{JSONObject.class},source);}
                check("english_live_source_returns_readable_items_"+i,fetched.length()>0);
                JSONObject first=fetched.getJSONObject(0);englishEvidence.put(new JSONObject().put("name",source.getString("name")).put("url",source.getString("url")).put("items",fetched.length()).put("sourceScope",first.optString("sourceScope")).put("firstTitle",first.getString("title")).put("characters",first.getString("sourceText").length()));
            }
            JSONArray events = new JSONArray(), timings = new JSONArray();
            long started = System.nanoTime();
            Consumer<String> onBrief = payload -> {
                try {
                    timings.put(TimeUnit.NANOSECONDS.toMillis(System.nanoTime() - started));
                    JSONObject event = new JSONObject(payload);
                    String id = event.getString("id");
                    JSONObject disk = new JSONObject(readFile(db));
                    JSONObject savedItem = byId(disk.getJSONArray("items"),id);
                    check("live_committed_before_delivery_"+events.length(),!savedItem.optBoolean("pendingBrief") && savedItem.has("commentsPreparedAt")
                            && disk.getJSONArray("feedOrder").getString(0).equals(id) && event.getString("summary").length() > 0);
                    events.put(id);
                } catch (Exception error) { throw new RuntimeException(error); }
            };
            JSONObject live=(JSONObject)call(repository,"request",new Class<?>[]{String.class,JSONObject.class,Consumer.class},"fetch",new JSONObject(),onBrief);
            liveSnapshot=new JSONObject(live.toString());
            rows=live.getJSONArray("items");int real=0;boolean old=false;
            for(int i=0;i<rows.length();i++){JSONObject row=rows.getJSONObject(i);if(!row.getString("id").startsWith("qa-"))real++;if(row.getString("id").equals("qa-0"))old=true;}
            JSONObject project=null;
            for(int i=0;i<rows.length();i++) if ("github_project".equals(rows.getJSONObject(i).optString("sourceScope"))) project=rows.getJSONObject(i);
            // The project search and the category feeds race. With a full batch,
            // a slow source is intentionally left for the next rotation.
            JSONObject git=new JSONObject().put("batch",project==null?2:1);
            JSONArray genres=new JSONArray();
            for(int i=0;i<rows.length();i++) {
                JSONObject row=rows.getJSONObject(i);
                if(!row.optString("reading").isEmpty()){
                    JSONObject detail=request(repository,"article",new JSONObject().put("id",row.getString("id"))).getJSONObject("article");
                    check("live_reading_original_visible_"+i,detail.getString("sourceText").startsWith(detail.getString("summary")));
                    genres.put(new JSONObject().put("source",row.getString("source")).put("reading",row.getString("reading")));
                }
            }
            networkEvidence=new JSONObject().put("readingDeliveries",genres).put("realItems",real).put("sources",live.getJSONArray("sources")).put("notice",live.optString("notice")).put("english",englishEvidence).put("github",git);
            check("free_sources_return_at_least_five",real>=5);
            boolean same = events.length()==real;
            for(int i=0;i<events.length();i++)same&=rows.getJSONObject(i).getString("id").equals(events.getString(events.length()-1-i));
            check("live_refresh_order_matches_each_delivery",same);
            networkEvidence.put("deliveryIds",events).put("deliveryMs",timings).put("totalMs",TimeUnit.NANOSECONDS.toMillis(System.nanoTime() - started));
            check("fetch_ten_on_healthy_sources",real==10 && timings.length()==10 && timings.getLong(0)<timings.getLong(9));
            check("refresh_publishes_at_most_ten",real<=10);
            check("refresh_keeps_existing_briefs",old);
            boolean preparedBeforeDelivery=true;for(int i=0;i<rows.length();i++){JSONObject row=rows.getJSONObject(i);if(row.getString("id").startsWith("qa-"))continue;preparedBeforeDelivery&=!row.optBoolean("pendingBrief")&&!row.optString("commentsPreparedAt").isEmpty()&&row.optString("commentsStatus").equals("disabled")&&!row.optString("commentsSourceStatus").isEmpty();}
            check("new_issue_attempts_public_comments_and_marks_ai_disabled_before_delivery",preparedBeforeDelivery);
            check("refresh_does_not_restore_deleted",!rows.toString().contains("\"id\":\"qa-1\""));
            if(real>0){String id="";for(int i=0;i<rows.length();i++)if(!rows.getJSONObject(i).getString("id").startsWith("qa-")){id=rows.getJSONObject(i).getString("id");break;}
                request(repository,"delete",new JSONObject().put("id",id));
                JSONObject second=request(repository,"fetch",new JSONObject());
                if(project==null) {
                    JSONArray next=second.getJSONArray("items");
                    for(int i=0;i<next.length();i++)if("github_project".equals(next.getJSONObject(i).optString("sourceScope"))){project=next.getJSONObject(i);break;}
                }
                check("repeat_refresh_respects_delete",!second.getJSONArray("items").toString().contains("\"id\":\""+id+"\""));
                int checked=0;
                JSONArray after=second.getJSONArray("sources");
                for(int i=0;i<after.length();i++)if(after.getJSONObject(i).optLong("checkedAt")>0)checked++;
                check("second_refresh_rotates_beyond_first_window",checked>25);
                networkEvidence.put("sources",after).put("checkedAfterTwo",checked);
            }
            check("github_live_project_enters_batch", project!=null&&project.optInt("githubStars")>=100&&project.optString("url").startsWith("https://github.com/"));
            if(project!=null)git.put("url",project.getString("url")).put("title",project.getString("title")).put("stars",project.getInt("githubStars")).put("mode",project.getString("githubMode")).put("readme",project.optBoolean("githubReadme"));

        }
    }
    private JSONArray readCatalogue(String file) throws Exception {
        return (JSONArray)staticCall("PublicSources","catalogue",new Class<?>[]{android.content.res.AssetManager.class,String.class},target.getAssets(),file);
    }
    private void readingChecks(Object repo,JSONObject initial) throws Exception {
        JSONArray sources=initial.getJSONArray("sources");
        int english=0,stories=0;
        for(int i=0;i<sources.length();i++){
            String group=sources.getJSONObject(i).optString("reading");
            if("english".equals(group))english++;
            if("stories".equals(group))stories++;
        }
        check("reading_catalogue_groups_include_old_english_and_new_stories",english>4 && stories>0);
        JSONObject preferences=new JSONObject().put("english",false).put("stories",true);
        request(repo,"saveSettings",preferences);
        JSONObject saved=((JSONObject)call(create("Repository",isolated),"snapshot",new Class<?>[0])).getJSONObject("settings");
        check("reading_preferences_persist",!saved.getBoolean("english")&&saved.getBoolean("stories"));
        boolean rejected=false;
        try {request(repo,"saveSettings",new JSONObject().put("stories","no"));} catch(InvocationTargetException expected){rejected=true;}
        check("reading_preferences_require_booleans",rejected);
        String article="The sea was still but a light shone from the shore as I started across the bridge. It reminded me of a summer when we had sailed from here for the first time. A whistle sounded as I turned my head to see a train pass through the trees in the valley below me.";
        JSONArray sample=new JSONArray(), drafts=new JSONArray();
        for(String key : new String[]{"news","english","stories","english2","stories2"}){
            JSONObject source=new JSONObject().put("id",key).put("category","兴趣探索").put("enabled",true);
            if(!key.equals("news"))source.put("reading",key.replace("2",""));
            sample.put(source);
            JSONObject item=(JSONObject)staticCall("Feeds","item",new Class<?>[]{JSONObject.class,String.class,String.class,String.class,String.class},source,"A train crossing","https://example.org/"+key,article,"");
            drafts.put(item.put("pendingBrief",true));
        }
        JSONObject batch=new JSONObject().put("items",drafts).put("sources",sample);
        Class<?>[] params={JSONObject.class,int.class};
        JSONArray chosen=(JSONArray)staticCall("Repository","publishCandidates",params,batch,3);
        check("reading_preference_preserves_news",chosen.length()==3&&"english".equals(chosen.getJSONObject(0).optString("reading"))&&"stories".equals(chosen.getJSONObject(1).optString("reading"))&&"news".equals(chosen.getJSONObject(2).optString("sourceId")));
        chosen=(JSONArray)staticCall("Repository","publishCandidates",params,batch.put("settings",preferences),2);
        check("reading_disable_one_group",chosen.length()==2&&"stories".equals(chosen.getJSONObject(0).optString("reading"))&&"news".equals(chosen.getJSONObject(1).optString("sourceId")));
        chosen=(JSONArray)staticCall("Repository","publishCandidates",params,batch.put("settings",preferences.put("stories",false)),1);
        check("reading_disable_both_groups",chosen.length()==1&&"news".equals(chosen.getJSONObject(0).optString("sourceId")));
        JSONArray prepared=(JSONArray)staticCall("AiClient","prepareArticles",new Class<?>[]{JSONArray.class},drafts);
        check("reading_ai_receives_genre","english".equals(prepared.getJSONObject(1).optString("reading"))&&"stories".equals(prepared.getJSONObject(2).optString("reading")));
        boolean valid=true;
        for (String teaser : new String[]{"Too short.",article+"…",article+" [...]",article+" Continue reading"})
            valid&=!(boolean)staticCall("ReadingText","substantial",new Class<?>[]{String.class},teaser);
        check("reading_rejects_teasers_not_content",valid&&(boolean)staticCall("ReadingText","substantial",new Class<?>[]{String.class},article));
        String extracted=(String)staticCall("ReadingText","extract",new Class<?>[]{String.class,JSONObject.class},
                "<article>header<div class='entry-content'><div><p>"+article+"</p></div><aside>promo</aside></div>comments</article>",new JSONObject());
        check("reading_extracts_only_article",article.equals(extracted));
        JSONObject source=sample.getJSONObject(1).put("url","https://another.example.org/rss");
        JSONObject incomplete=(JSONObject)staticCall("Feeds","item",new Class<?>[]{JSONObject.class,String.class,String.class,String.class,String.class},
            source,"A story","https://example.com/story","<p>"+article+"</p><p><a href='/story'>Read more &raquo;</a></p>","");
        JSONArray filtered=(JSONArray)staticCall("ReadingText","filter",new Class<?>[]{JSONArray.class,JSONObject.class,java.util.Set.class},
            new JSONArray().put(incomplete),source,java.util.Collections.emptySet());
        check("reading_hidden_teaser_link_still_blocks_incomplete_story",filtered.length()==0&&!incomplete.getString("sourceText").contains("Read more"));
        String ads="\nThe post Testing appeared first on Blog.\nThe post Testing first appeared on Blog.\nPremium Members: PDF Transcript | Quizzes | PhraseCast | Lesson Module\nDownload: Podcast MP3>>>\nRead More About This Topic\n最新评论:";
        check("reading_footer_labels_removed",cleanLine(article+ads,source).equals(cleanLine(article,source)));
        JSONArray aged=new JSONArray().put(drafts.getJSONObject(1).put("published",java.time.Instant.now().minusSeconds(60*86400L).toString()));
        Class<?>[] filter={JSONArray.class, JSONObject.class, java.util.Set.class};
        check("reading_age_window_per_genre",((JSONArray)staticCall("ReadingText","filter",filter,aged,source,java.util.Collections.emptySet())).length()==0 &&
            ((JSONArray)staticCall("ReadingText","filter",filter,aged,source.put("reading","stories"),java.util.Collections.emptySet())).length()==1);
    }
    private void catalogueChecks(Object repo,JSONObject initial) throws Exception {
        JSONArray catalog=readCatalogue("public_sources.json"), reading=readCatalogue("reading_sources.json");
        JSONArray sources=initial.getJSONArray("sources");
        check("public_catalogue_includes_github_and_large_feed_collection",catalog.length()>40&&sources.length()==13+catalog.length()+reading.length()&&catalog.getJSONObject(0).getString("kind").equals("github"));
        JSONArray extra=additions(sources);
        check("expansion_fresh_enabled_once",extra.length()==additions(catalog).length()&&extra.length()>0);
        JSONObject first=extra.getJSONObject(0);
        JSONObject disabled=request(repo,"toggleSource",new JSONObject().put("id",first.getString("id")).put("enabled",false));
        JSONArray offPlan=(JSONArray)staticCall("PublicSources","plan",new Class<?>[]{JSONArray.class,JSONObject.class,java.util.Set.class},
            disabled.getJSONArray("sources"),new JSONObject(),null);
        check("expansion_toggle_stops_acquisition",!ids(offPlan).contains(first.getString("id"))
            && !byId(request(create("Repository",isolated),"snapshot",new JSONObject()).getJSONArray("sources"),first.getString("id")).getBoolean("enabled"));
        JSONObject enabled=request(repo,"toggleSource",new JSONObject().put("id",first.getString("id")).put("enabled",true));
        check("expansion_toggle_back_on",byId(enabled.getJSONArray("sources"),first.getString("id")).getBoolean("enabled"));
        JSONObject added=request(repo,"addSource",new JSONObject().put("name","临时订阅").put("url","https://example.org/android-qa-test-feed"));
        JSONArray all=added.getJSONArray("sources");
        check("manual_subscription_above_forty",all.length()==sources.length()+1);
        request(repo,"removeSource",new JSONObject().put("id",all.getJSONObject(all.length()-1).getString("id")));
        JSONArray ordered=new JSONArray(sources.toString());
        for (int i=0;i<ordered.length();i++) {ordered.getJSONObject(i).remove("checkedAt");ordered.getJSONObject(i).remove("selectedAt");}
        ordered.getJSONObject(0).put("enabled",false);
        java.util.Set<String> seen=new java.util.HashSet<>();
        boolean valid=true;
        for(int pass=0;pass<ordered.length();pass++){
            JSONArray plan=(JSONArray)staticCall("PublicSources","plan",new Class<?>[]{JSONArray.class,JSONObject.class,java.util.Set.class},ordered,new JSONObject(),null);
            if (pass==0) {
                int n=additions(plan).length();
                check("expansion_mixes_with_established_sources",n>0&&n<=10&&n<plan.length()&&ids(plan).contains(first.getString("id")));
            }
            valid&=plan.length()<=25&&plan.getJSONObject(0).optString("type").equals("github");
            for(int i=0;i<plan.length();i++){JSONObject s=plan.getJSONObject(i);valid&=s.getBoolean("enabled");s.put("checkedAt",pass+1);seen.add(s.getString("id"));}
            if(seen.size()==ordered.length()-1)break;
        }
        check("bounded_plan_covers_every_enabled_source_and_prioritizes_github",valid&&seen.size()==ordered.length()-1);
        JSONArray drafts=new JSONArray();
        for (int i=0;i<extra.length();i++) drafts.put(englishFixture().put("id","draft-"+i)
            .put("sourceId",extra.getJSONObject(i).getString("id")).put("pendingBrief",true));
        JSONArray selected=(JSONArray)staticCall("Repository","publishCandidates",new Class<?>[]{JSONObject.class,int.class},
            new JSONObject().put("sources",sources).put("items",drafts).put("settings",initial.getJSONObject("settings")),10);
        check("expansion_eligible_for_selection",selected.length()==Math.min(10,extra.length()));
        readingChecks(repo, initial);
        JSONObject gh=catalog.getJSONObject(0).put("id","gh");
        JSONObject good=new JSONObject().put("full_name","demo/example").put("description","Offline indexing of short research notes for full-text search without a server.").put("language","Python").put("stargazers_count",1300).put("created_at","2026-12-01T00:00:00Z").put("pushed_at","2026-12-07T00:00:00Z");
        JSONArray fixtures=new JSONArray().put(good).put(new JSONObject(good.toString()).put("full_name","demo/top").put("stargazers_count",1900));
        for (String field:new String[]{"archived","private","fork"})fixtures.put(new JSONObject(good.toString()).put(field,true));
        fixtures.put(new JSONObject(good.toString()).put("stargazers_count",99)).put(new JSONObject(good.toString()).put("created_at","2025-02-01T00:00:00Z")).put(new JSONObject(good.toString()).put("description",JSONObject.NULL));
        JSONArray recent=(JSONArray)staticCall("GitHubFeed","recent",new Class<?>[]{JSONArray.class,JSONObject.class,java.time.LocalDate.class},fixtures,gh,java.time.LocalDate.of(2026,12,8));
        check("github_recent_filters_and_sorts_without_invented_weekly_growth",recent.length()==2&&recent.getJSONObject(0).getInt("githubStars")==1900&&!recent.getJSONObject(0).has("githubWeeklyStars")&&recent.getJSONObject(0).getString("sourceText").contains("2026-12-07"));
        String html="<article class=\"Box-row\"><h2><a href=\"/demo/repo\">repo</a></h2><p>Offline indexing for local research notes with fast full-text search on a laptop.</p><a href=\"/demo/repo/stargazers\"><svg></svg>10,201</a><span>1,234 stars this week</span></article>";
        JSONObject weekly=((JSONArray)staticCall("GitHubFeed","weekly",new Class<?>[]{String.class,JSONObject.class},html,gh)).getJSONObject(0);
        check("github_weekly_separates_cumulative_and_weekly",weekly.getInt("githubStars")==10201&&weekly.getInt("githubWeeklyStars")==1234&&weekly.getString("published").isEmpty());
        String readme=(String)staticCall("GitHubFeed","readmeText",new Class<?>[]{String.class},"<article><p>Offline indexing of large collections of research reports.</p><pre>npm install do-not-run-test-only</pre><p>10,000 stars and more marketing boilerplate</p></article>");
        check("github_readme_keeps_prose_and_discards_code_and_promo_counts",readme.startsWith("Offline")&&!readme.contains("npm")&&!readme.contains("stars"));
    }
    private void editorial(Object repository,File db) throws Exception {
        String facts="项目组在2026年12月1日公布角色制作流程，记录了十二种素材的导入、动作修改和导出结果，开发者可根据同一运行环境复查这些步骤，实验比例为30%。";
        JSONObject article=new JSONObject().put("id","edit-test").put("title","编辑器测试资料公布").put("source","量子位").put("author","闻乐").put("published","2026-12-01T08:33:12+08:00");
        String clutter="< img id=\"wx_img\" src=\"https://example.com/logo.png\">\n编辑器测试资料公布\n闻乐\n2026-12-01\n08:33:12\n来源：量子位\n";
        String clean=(String)staticCall("MaterialCleaner","clean",new Class<?>[]{String.class,JSONObject.class},clutter+facts,article);
        check("cleaner_removes_screenshot_clutter",clean.equals(facts));
        check("cleaner_preserves_fact_dates_and_numbers",clean.contains("2026年12月1日")&&clean.contains("30%"));
        String nested=(String)staticCall("MaterialCleaner","clean",new Class<?>[]{String.class,JSONObject.class},"&amp;lt;img src=&amp;quot;pixel&amp;quot;&amp;gt;<script>evil()</script>"+facts,article);
        check("cleaner_removes_nested_entities_and_script",nested.equals(facts));
        String shared=(String)staticCall("MaterialCleaner","clean",new Class<?>[]{String.class,JSONObject.class},"<div class=\"share\">分享菜单杂项</div><p>"+facts+"</p>",article);
        check("cleaner_removes_page_furniture_class",shared.equals(facts));
        String noAuthor=(String)staticCall("MaterialCleaner","clean",new Class<?>[]{String.class,JSONObject.class},clutter+facts,new JSONObject(article.toString()).put("author","").put("published","2026-12-01T10:00:00+08:00"));
        check("cleaner_handles_page_clock_and_rss_clock_difference",noAuthor.equals(facts));
        String code="```html\n<img src=\"example.png\">\n```\na < b and c > d";
        String kept=(String)staticCall("MaterialCleaner","clean",new Class<?>[]{String.class,JSONObject.class},code,article);
        check("cleaner_preserves_code_and_comparisons",kept.contains("<img src=\"example.png\">")&&kept.contains("a < b and c > d"));
        check("cleaner_code_cleanup_is_idempotent",kept.equals(staticCall("MaterialCleaner","clean",new Class<?>[]{String.class,JSONObject.class},kept,article)));
        article.put("sourceText",clutter+facts).put("summary",facts);
        JSONArray prepared=(JSONArray)staticCall("AiClient","prepareArticles",new Class<?>[]{JSONArray.class},new JSONArray().put(article));
        check("model_input_uses_clean_source",prepared.getJSONObject(0).getString("material").equals(facts));
        StringBuilder longText=new StringBuilder();for(int i=0;i<200;i++)longText.append("第").append(i).append("轮记录：").append(facts).append('\n');
        JSONArray bounded=(JSONArray)staticCall("AiClient","prepareArticles",new Class<?>[]{JSONArray.class},new JSONArray().put(new JSONObject(article.toString()).put("sourceText",longText.toString())));
        check("model_source_budget_is_twelve_thousand",bounded.getJSONObject(0).getString("material").length()==12000&&bounded.getJSONObject(0).optBoolean("sourceTextTruncated"));
        String five="1.【交接有据可查】操作记录让接手工作的成员找到每次修改的具体位置。\n\n2.【工具之间的桥】开放导出步骤让不同工具之间的资源交接有可复查依据。\n\n3.【复现从环境开始】公开运行环境让读者知道实验在哪些机器条件下完成。\n\n4.【流程变成分工】素材制作流程被拆开后，团队可以逐项分配协作职责。\n\n5.【全员考古的成本】保存中间过程让返工有路可循，少演一次全员考古。";
        String edited="项目组公开了角色制作实验的操作步骤与运行环境，测试涵盖十二种素材，记录了导入、动作修改和导出的结果。材料公布的实验比例为30%，开发者可以按同一环境复查制作流程。";
        StringBuilder expandedBuilder=new StringBuilder(edited);
        for(int i=0;i<18;i++)expandedBuilder.append("\n\n").append(i+1).append("个协作环节的观察：公开步骤让不同人员使用同一套过程说明核对输入与输出，交接时能够定位材料变化出现在哪一段。这里讨论的是可复查流程对团队工作的作用，环境、素材和操作顺序各自影响复现条件，记录这些条件可以帮助后来者设计自己的比较方法。");
        edited=(String)staticCall("MaterialCleaner","clean",new Class<?>[]{String.class,JSONObject.class},expandedBuilder.toString(),article);
        JSONObject answer=new JSONObject().put("id","edit-test").put("summary",clutter+edited).put("appraisal",five);
        JSONObject payload=new JSONObject().put("items",new JSONArray().put(answer));
        JSONObject styleAnswer=new JSONObject(answer.toString()).put("appraisal",five.replace("操作记录让接手工作的成员找到每次修改的具体位置。","提速靠提前算好可复用的结果，而不是让大模型回答得更快。"));
        JSONArray styleResult=(JSONArray)staticCall("AiClient","validateCurated",new Class<?>[]{JSONObject.class,JSONArray.class},new JSONObject().put("items",new JSONArray().put(styleAnswer)),new JSONArray().put(article));
        check("generated_appraisal_removes_corrective_tail",styleResult.getJSONObject(0).getString("appraisal").contains("提速靠提前算好可复用的结果。")&&!styleResult.getJSONObject(0).getString("appraisal").contains("而不是"));
        styleAnswer=new JSONObject(answer.toString()).put("appraisal","这并不意味着所有设备都已支持。");
        boolean rejectedStyle=false;try{staticCall("AiClient","validateCurated",new Class<?>[]{JSONObject.class,JSONArray.class},new JSONObject().put("items",new JSONArray().put(styleAnswer)),new JSONArray().put(article));}catch(InvocationTargetException expected){rejectedStyle=true;}
        check("all_template_comments_rejected_before_publication",rejectedStyle);
        JSONObject cached=new JSONObject(article.toString()).put("summary",edited).put("aiPrepared",true).put("appraisal","这并不意味着所有设备都已支持。该设备不支持离线识别。");
        String beforeCached=cached.toString();JSONObject display=(JSONObject)staticCall("Repository","displayItem",new Class<?>[]{JSONObject.class,boolean.class},cached,true);
        check("cached_appraisal_filtered_without_mutating_source_or_storage",display.getString("appraisal").equals("该设备不支持离线识别。")&&cached.toString().equals(beforeCached)&&display.getString("sourceText").equals(facts)&&display.getString("summary").equals(facts));
        for(String provider:new String[]{"openai","deepseek"}){
            Constructor<?> ctor=type("AiClient").getDeclaredConstructor(String.class,String.class,String.class);ctor.setAccessible(true);Object ai=ctor.newInstance(provider,"sk-test-only-no-network","fixture-model");
            JSONObject body=(JSONObject)call(ai,"generationBody",new Class<?>[]{String.class,JSONObject.class,JSONObject.class,String.class,int.class},"仅测试编辑规则",new JSONObject().put("articles",prepared),new JSONObject().put("type","object"),"fixtures",5000);
            check(provider+"_routes_selected_model",body.getString("model").equals("fixture-model")&&("deepseek".equals(provider)?body.has("messages"):body.has("input")));
            JSONObject response="deepseek".equals(provider)?new JSONObject().put("choices",new JSONArray().put(new JSONObject().put("finish_reason","stop").put("message",new JSONObject().put("content",payload.toString())))):new JSONObject().put("status","completed").put("output",new JSONArray().put(new JSONObject().put("content",new JSONArray().put(new JSONObject().put("type","output_text").put("text",payload.toString())))));
            JSONObject parsed=(JSONObject)call(ai,"parseCompletion",new Class<?>[]{JSONObject.class},response);
            JSONArray accepted=(JSONArray)staticCall("AiClient","validateCurated",new Class<?>[]{JSONObject.class,JSONArray.class},parsed,new JSONArray().put(article));
            check(provider+"_keeps_short_body_and_five_comments",accepted.getJSONObject(0).getString("summary").equals(facts)&&accepted.getJSONObject(0).getBoolean("summaryEdited"));
        }
        JSONObject six=new JSONObject(answer.toString()).put("appraisal","1. 一\n2. 二\n3. 三\n4. 四\n5. 五\n6. 六\n7. 七\n8. 八\n9. 九");
        boolean reject=false;try{staticCall("AiClient","validateCurated",new Class<?>[]{JSONObject.class,JSONArray.class},new JSONObject().put("items",new JSONArray().put(six)),new JSONArray().put(article));}catch(InvocationTargetException expected){reject=true;}
        check("rejects_nine_appraisals",reject);
        JSONObject rawState=new JSONObject(readFile(db));JSONObject old=byId(rawState.getJSONArray("items"),"qa-0");old.put("sourceText",clutter+facts).put("summary",clutter+facts).put("title",article.getString("title")).put("source","量子位").put("author","闻乐").put("published",article.getString("published")).put("aiPrepared",false);writeFile(db,rawState.toString());
        String before=readFile(db);JSONObject detail=request(repository,"article",new JSONObject().put("id","qa-0")).getJSONObject("article");
        check("legacy_article_display_cleans_without_rewriting",detail.getString("sourceText").equals(facts)&&before.equals(readFile(db)));
        JSONObject shortResponse=(JSONObject)staticCall("AiClient","briefSchema",new Class<?>[]{boolean.class,boolean.class},true,true);
        JSONObject longResponse=(JSONObject)staticCall("AiClient","briefSchema",new Class<?>[]{boolean.class,boolean.class},false,false);
        check("short_schema_only_comments_translation",!shortResponse.getJSONObject("properties").has("summary")&&shortResponse.getJSONObject("properties").has("appraisal")
                &&shortResponse.getJSONObject("properties").has("translation")&&longResponse.getJSONObject("properties").has("summary"));
        check("short_source_skips_model_summary",!detail.getBoolean("needsEditing")&&detail.getString("summary").equals(facts));
        JSONObject first=request(repository,"ensureSummary",new JSONObject().put("id","qa-0"));
        JSONObject second=request(repository,"ensureSummary",new JSONObject().put("id","qa-0"));
        check("opening_legacy_never_generates",first.getString("summaryStatus").equals("cached")&&second.getString("summaryStatus").equals("cached"));
        JSONObject forced=request(repository,"summarize",new JSONObject().put("id","qa-0"));
        check("manual_retry_bypasses_cooldown",forced.getString("summaryStatus").equals("local")&&!forced.getBoolean("summaryEdited"));
        JSONObject oldAi=new JSONObject(article.toString()).put("summary",edited).put("aiPrepared",true).put("read",true).put("saved",true);
        staticCall("Repository","applyGenerated",new Class<?>[]{JSONObject.class,JSONObject.class},oldAi,new JSONObject().put("summary",facts).put("appraisal","旧稿不应丢失").put("summaryEdited",false));
        check("rejected_edit_retains_existing_summary_and_flags",oldAi.getString("summary").equals(edited)&&oldAi.getBoolean("read")&&oldAi.getBoolean("saved"));
        JSONObject legacy=new JSONObject().put("id","legacy-only-summary").put("title",article.getString("title")).put("summary",facts);
        staticCall("Repository","applyGenerated",new Class<?>[]{JSONObject.class,JSONObject.class},legacy,new JSONObject().put("summary",edited).put("appraisal",five).put("summaryEdited",true));
        check("editing_preserves_legacy_only_source_summary",legacy.optString("sourceSummary").equals(facts)&&facts.equals(staticCall("MaterialCleaner","material",new Class<?>[]{JSONObject.class},legacy)));
        englishChecks(edited,five);
        for(int count:new int[]{999,1000,1001}) {
            String body=new String(new char[count]).replace('\0','测');
            JSONObject boundary=new JSONObject().put("id","threshold").put("title","正文阈值测试").put("sourceText",body).put("summary","旧摘要").put("aiPrepared",true);
            boolean direct=(Boolean)staticCall("MaterialCleaner","direct",new Class<?>[]{JSONObject.class},boundary);
            JSONObject shown=(JSONObject)staticCall("Repository","displayItem",new Class<?>[]{JSONObject.class,boolean.class},boundary,true);
            check("threshold_"+count+"_uses_full_source_only_at_or_below_1000",direct==(count<=1000)&&(count>1000||shown.getString("summary").equals(body)));
        }

        JSONObject discussion=new JSONObject().put("appraisal",five);
        JSONObject good=(JSONObject)staticCall("AiClient","validateComments",new Class<?>[]{JSONObject.class},discussion);
        check("five_distinct_ai_comments_validated",((JSONArray)staticCall("AiClient","opinions",new Class<?>[]{String.class},good.getString("appraisal"))).length()==5);
        check("comment_response_contains_no_recommendation",good.length()==1&&!good.has("recommendation"));
        boolean duplicateRejected=false;try{staticCall("AiClient","validateComments",new Class<?>[]{JSONObject.class},new JSONObject(discussion.toString()).put("appraisal",five.substring(0,five.lastIndexOf("5."))+"5.【换个标题重复】操作记录让接手工作的成员找到每次修改的具体位置。"));}catch(InvocationTargetException expected){duplicateRejected=true;}
        check("repeated_comment_cannot_complete_five",duplicateRejected);
        JSONArray numeric=(JSONArray)staticCall("AiClient","opinions",new Class<?>[]{String.class},"1.【交接中的记录】不同成员能够沿制作记录查找具体流程。\n\n2.【近似改写标题】不同成员能够沿制作记录查找具体流程啊。\n\n3.【投资与实验成本】公开环境帮助实验复现。\n1.5亿元投入分配到三组不同实验。");
        check("near_duplicate_bodies_ignored_and_decimal_paragraph_intact",numeric.length()==2&&numeric.getString(1).contains("1.5亿元"));
        JSONObject ready=new JSONObject(article.toString());
        JSONObject preparedResult=new JSONObject().put("id",article.getString("id")).put("summary",edited).put("appraisal",five);
        JSONArray preparedOutput=(JSONArray)staticCall("AiClient","validateCurated",new Class<?>[]{JSONObject.class,JSONArray.class},new JSONObject().put("items",new JSONArray().put(preparedResult)),new JSONArray().put(article));
        staticCall("Repository","applyGenerated",new Class<?>[]{JSONObject.class,JSONObject.class},ready,preparedOutput.getJSONObject(0));
        check("same_generation_prepares_five_titled_comments_before_delivery",ready.optString("commentsStatus").equals("ready")&&(Boolean)staticCall("AiClient","commentsReady",new Class<?>[]{JSONObject.class},ready)&&ready.optString("summary").equals(facts));
        check("five_comments_ready_without_recommendation_field",!ready.has("aiRecommendation")&&!preparedOutput.getJSONObject(0).has("recommendation"));
        check("short_material_keeps_original_for_reader",preparedOutput.getJSONObject(0).getString("summary").equals(facts)&&((JSONObject)staticCall("Repository","displayItem",new Class<?>[]{JSONObject.class,boolean.class},ready,true)).getString("summary").equals(facts));
        JSONObject incomplete=new JSONObject(article.toString());staticCall("Repository","applyGenerated",new Class<?>[]{JSONObject.class,JSONObject.class},incomplete,new JSONObject(answer.toString()).put("summaryEdited",false));
        check("incomplete_comments_keep_valid_article_without_fake_five",!incomplete.optBoolean("aiPrepared")&&incomplete.optString("summary").equals(facts)&&incomplete.optString("editingStatus").equals("failed"));
        check("zero_completed_reports_generation_failure",((String)staticCall("Repository","preparationNotice",new Class<?>[]{int.class,int.class},0,10)).contains("生成失败，本次未发布"));
        check("partial_completed_reports_unfinished_count",((String)staticCall("Repository","preparationNotice",new Class<?>[]{int.class,int.class},3,10)).contains("7 篇未完成"));
        for(int count:new int[]{999,1000,1001}) {
            String body=new String(new char[count]).replace('\0','文');
            JSONObject raw=new JSONObject(article.toString()).put("sourceText",body);
            JSONObject boundary=new JSONObject(answer.toString()).put("summary",count<=1000?"":facts);
            JSONArray validated=(JSONArray)staticCall("AiClient","validateCurated",new Class<?>[]{JSONObject.class,JSONArray.class},new JSONObject().put("items",new JSONArray().put(boundary)),new JSONArray().put(raw));
            check("generated_body_boundary_"+count,validated.getJSONObject(0).getString("summary").equals(count<=1000?body:facts));
        }
        JSONObject draft=new JSONObject(article.toString()).put("impact",impactFixture()).put("pendingBrief",true).put("summary",facts).put("appraisal",five).put("aiPrepared",true);
        check("short_body_with_five_comments_ready",(Boolean)staticCall("Repository","publishPrepared",new Class<?>[]{JSONObject.class,boolean.class},draft,true)&&!draft.getBoolean("pendingBrief"));
        draft.put("pendingBrief",true);
        draft.put("summary",edited).put("appraisal","单条不足以发布，保留待重试。");
        check("long_body_without_five_comments_stays_pending",!(Boolean)staticCall("Repository","publishPrepared",new Class<?>[]{JSONObject.class,boolean.class},draft,true)&&draft.getBoolean("pendingBrief"));
        draft.put("appraisal",five);
        check("complete_body_and_comments_publish_together",(Boolean)staticCall("Repository","publishPrepared",new Class<?>[]{JSONObject.class,boolean.class},draft,true)&&!draft.getBoolean("pendingBrief"));
        JSONObject sourceOnly=new JSONObject(article.toString()).put("pendingBrief",true).put("commentsStatus","disabled");
        check("no_key_source_only_remains_readable_without_fake_ai",(Boolean)staticCall("Repository","publishPrepared",new Class<?>[]{JSONObject.class,boolean.class},sourceOnly,false)&&!sourceOnly.optBoolean("aiPrepared"));
        JSONObject summaryOnly=new JSONObject().put("id",article.getString("id")).put("summary",edited).put("appraisal","");
        JSONArray only=(JSONArray)staticCall("AiClient","validateCurated",new Class<?>[]{JSONObject.class,JSONArray.class,boolean.class},new JSONObject().put("items",new JSONArray().put(summaryOnly)),new JSONArray().put(article),false);
        ready.put("aiRecommendation","历史荐读保留原值");String oldComments=ready.getString("appraisal"),oldRec=ready.getString("aiRecommendation");
        staticCall("Repository","applyGenerated",new Class<?>[]{JSONObject.class,JSONObject.class,boolean.class},ready,only.getJSONObject(0),false);
        check("automatic_summary_accepts_empty_appraisal_and_preserves_comment_cache",ready.getString("appraisal").equals(oldComments)&&ready.getString("aiRecommendation").equals(oldRec)&&ready.getString("commentsStatus").equals("ready"));
        JSONArray candidates=new JSONArray();for(int i=0;i<23;i++)candidates.put(new JSONObject(article.toString()).put("id","candidate-"+i).put("sourceId","fixture").put("pendingBrief",true));
        JSONObject batch=new JSONObject().put("items",candidates).put("sources",new JSONArray().put(new JSONObject().put("id","fixture").put("enabled",true)));
        JSONArray one=(JSONArray)staticCall("Repository","publishCandidates",new Class<?>[]{JSONObject.class,int.class},batch,10);
        check("selection_does_not_publish_drafts",one.getJSONObject(0).getBoolean("pendingBrief"));
        for(int i=0;i<one.length();i++)staticCall("Repository","publishPrepared",new Class<?>[]{JSONObject.class,boolean.class},one.getJSONObject(i),false);
        JSONArray two=(JSONArray)staticCall("Repository","publishCandidates",new Class<?>[]{JSONObject.class,int.class},batch,10);
        for(int i=0;i<two.length();i++)staticCall("Repository","publishPrepared",new Class<?>[]{JSONObject.class,boolean.class},two.getJSONObject(i),false);
        JSONArray three=(JSONArray)staticCall("Repository","publishCandidates",new Class<?>[]{JSONObject.class,int.class},batch,10);

        check("cached_candidates_publish_ten_ten_three",one.length()==10&&two.length()==10&&three.length()==3&&candidates.length()==23&&!ids(one).equals(ids(two)));
    }
    private String shell(String command) throws Exception {
        try(ParcelFileDescriptor p=getUiAutomation().executeShellCommand(command);InputStream in=new FileInputStream(p.getFileDescriptor());ByteArrayOutputStream out=new ByteArrayOutputStream()){
            byte[] bytes=new byte[8192];int count;while((count=in.read(bytes))>=0)out.write(bytes,0,count);return out.toString("UTF-8");
        }
    }
    private static final class Fragmented extends ByteArrayInputStream {
        Fragmented(String text)throws Exception{super(text.getBytes("UTF-8"));}
        @Override public synchronized int read(byte[] b,int off,int len){return super.read(b,off,Math.min(len,1));}
        @Override public synchronized int available(){return 0;} // Model a socket with no next packet immediately ready.
        synchronized int unread(){return super.available();}
    }
    private String dataEvent(JSONObject value){return "data: "+value.toString()+"\r\n\r\n";}
    private String deepDelta(String text,String finish)throws Exception{return dataEvent(new JSONObject().put("choices",new JSONArray().put(new JSONObject().put("index",0).put("delta",new JSONObject().put("content",text)).put("finish_reason",finish==null?JSONObject.NULL:finish))));}
    private String openDelta(String text)throws Exception{return dataEvent(new JSONObject().put("type","response.output_text.delta").put("delta",text));}
    private String openDone(String text)throws Exception{return dataEvent(new JSONObject().put("type","response.completed").put("response",new JSONObject().put("status","completed").put("output",new JSONArray().put(new JSONObject().put("content",new JSONArray().put(new JSONObject().put("type","output_text").put("text",text)))))));}
    private JSONObject readStream(String provider,InputStream bytes,Consumer<String> progress)throws Exception{return (JSONObject)staticCall("ChatStream","read",new Class<?>[]{InputStream.class,String.class,Consumer.class},bytes,provider,progress);}
    private void rejectsStream(String name,String provider,String sse)throws Exception{boolean rejected=false;try{readStream(provider,new Fragmented(sse),null);}catch(InvocationTargetException expected){rejected=true;}check(name,rejected);}
    private void streams() throws Exception {
        httpBoundary();
        String raw="{\"reply\":\"先看到中文，\\\"引号\\\"\\n下一行\\uD83D\\uDE00\",\"profile\":\"只在完成后提出偏好\"}";
        String expected=new JSONObject(raw).getString("reply");
        for(String provider:new String[]{"openai","deepseek"}){
            StringBuilder events=new StringBuilder(": keep-alive\r\n\r\n");
            if(provider.equals("deepseek"))events.append(dataEvent(new JSONObject().put("choices",new JSONArray().put(new JSONObject().put("index",0).put("delta",new JSONObject().put("reasoning_content","这段推理不应出现在回复中"))))));
            for(int i=0;i<raw.length();i+=3){String part=raw.substring(i,Math.min(raw.length(),i+3));events.append(provider.equals("deepseek")?deepDelta(part,null):openDelta(part));}
            events.append(provider.equals("deepseek")?deepDelta("","stop")+"data: [DONE]\r\n\r\n":openDone(raw));
            Fragmented bytes=new Fragmented(events.toString());StringBuilder shown=new StringBuilder();int[] count={0},remaining={0};boolean[] safe={true};
            JSONObject result=readStream(provider,bytes,value->{if(count[0]++==0)remaining[0]=bytes.unread();if(!value.startsWith(shown.toString())||value.contains("profile")||value.contains("推理")||value.contains("只在完成后"))safe[0]=false;shown.setLength(0);shown.append(value);});
            check(provider+"_fragmented_utf8_reply_before_terminal",remaining[0]>50&&count[0]>3&&shown.toString().equals(expected));
            check(provider+"_stream_only_decoded_reply",safe[0]&&result.getString("profile").equals("只在完成后提出偏好"));
            JSONObject denied=(JSONObject)staticCall("AiClient","validateChat",new Class<?>[]{JSONObject.class,String.class},new JSONObject(result.toString()),"解释这条新闻");
            check(provider+"_unauthorized_profile_discarded_after_validation",denied.isNull("profile"));
        }
        check("nested_reply_is_not_previewed",staticCall("ChatStream","replyPrefix",new Class<?>[]{String.class},"{\"profile\":{\"reply\":\"隐藏\"},\"reply\":\"显示").equals("显示"));
        check("incomplete_unicode_waits_for_completion",staticCall("ChatStream","replyPrefix",new Class<?>[]{String.class},"{\"reply\":\"中文\\uD83D").equals("中文"));
        String framed="\ufeff: ping\r\rdata: {\"choices\":[{\"index\":0,\rdata: \"delta\":{\"content\":"+JSONObject.quote(raw)+"},\"finish_reason\":\"stop\"}]}\r\rdata: [DONE]\r\r";
        check("sse_bom_cr_and_multiline_data",readStream("deepseek",new Fragmented(framed),null).getString("reply").equals(expected));
        rejectsStream("missing_done_is_interrupted","deepseek",deepDelta(raw,"stop"));
        rejectsStream("truncated_json_not_accepted","deepseek",deepDelta("{\"reply\":\"已有一段","stop")+"data: [DONE]\n\n");
        rejectsStream("length_finish_not_complete","deepseek",deepDelta(raw,"length")+"data: [DONE]\n\n");
        rejectsStream("trailing_non_json_content_rejected","deepseek",deepDelta(raw+" extra","stop")+"data: [DONE]\n\n");
        rejectsStream("changed_duplicate_reply_rejected","deepseek",deepDelta("{\"reply\":\"先显示\",\"reply\":\"另一段\",\"profile\":null}","stop")+"data: [DONE]\n\n");
        rejectsStream("openai_failure_interrupts","openai",openDelta("{\"reply\":\"已有一段")+dataEvent(new JSONObject().put("type","response.failed")));
        rejectsStream("openai_mismatched_final_rejected","openai",openDelta(raw)+openDone("{\"reply\":\"changed\",\"profile\":null}"));
        rejectsStream("provider_error_rejected","deepseek",dataEvent(new JSONObject().put("error",new JSONObject().put("message","synthetic"))));
        rejectsStream("oversize_stream_rejected","deepseek",deepDelta("{\"reply\":\""+new String(new char[50001]).replace('\0','a'),null));
        boolean invalid=false;try{staticCall("AiClient","validateChat",new Class<?>[]{JSONObject.class,String.class},new JSONObject().put("reply","回复").put("profile",12),"修改偏好");}catch(InvocationTargetException e){invalid=true;}check("invalid_profile_never_applied",invalid);
    }
    private void schedule() throws Exception {
        Method next=type("Schedules").getMethod("next",String.class,long.class);
        long eighteen=1796032800000L; // 2026-11-30 18:00 Asia/Shanghai
        check("evening_is_two_hours_later",((Long)next.invoke(null,"20:00",eighteen))-eighteen==7200000L);
        check("morning_rolls_to_next_day",((Long)next.invoke(null,"08:00",eighteen))-eighteen==14*3600000L);
        check("same_slot_rolls_to_next_day",((Long)next.invoke(null,"18:00",eighteen))-eighteen==24*3600000L);
        check("job_service_declared",target.getPackageManager().getServiceInfo(new ComponentName(target,"cn.zhigeng.brief.BriefJobService"),0).permission.equals("android.permission.BIND_JOB_SERVICE"));
        Method apply=type("Schedules").getMethod("apply",Context.class,JSONObject.class),queue=type("Schedules").getMethod("queue",Context.class,int.class);
        JSONObject defaults=new JSONObject().put("morning","08:00").put("evening","20:00").put("notifications",true);
        apply.invoke(null,target,defaults);
        String alarms=shell("dumpsys alarm");
        alarmEvidence=alarms;
        check("early_and_evening_alarms_registered",alarmCount(alarms)==2);
        Field workField=type("MainActivity").getDeclaredField("WORK");workField.setAccessible(true);
        ExecutorService work=(ExecutorService)workField.get(null);CountDownLatch entered=new CountDownLatch(1),release=new CountDownLatch(1);
        work.execute(()->{entered.countDown();try{release.await(10,TimeUnit.SECONDS);}catch(InterruptedException ignored){}});
        entered.await(10,TimeUnit.SECONDS);
        try {
            queue.invoke(null,target,0);queue.invoke(null,target,1);
            JobScheduler scheduler=(JobScheduler)target.getSystemService(Context.JOB_SCHEDULER_SERVICE);
            JobInfo early=scheduler.getPendingJob(301),late=scheduler.getPendingJob(302);
            check("two_persisted_network_jobs",early!=null&&late!=null&&early.isPersisted()&&late.isPersisted()&&early.getNetworkType()==JobInfo.NETWORK_TYPE_ANY&&late.getNetworkType()==JobInfo.NETWORK_TYPE_ANY);
            apply.invoke(null,target,new JSONObject(defaults.toString()).put("notifications",false));
            check("disabled_schedule_cancels_jobs",scheduler.getPendingJob(301)==null&&scheduler.getPendingJob(302)==null);
            check("disabled_schedule_cancels_alarms",alarmCount(shell("dumpsys alarm"))==0);
            Thread.sleep(200);
        } finally {release.countDown();apply.invoke(null,target,defaults);}
    }
    private void themeData() throws Exception {
        Object repo=create("Repository",isolated);JSONObject initial=(JSONObject)call(repo,"snapshot",new Class<?>[0]);
        String items=initial.getJSONArray("items").toString(),messages=initial.getJSONArray("messages").toString();
        JSONObject baseline=new JSONObject(initial.getJSONObject("settings").toString());baseline.remove("theme");
        for(String theme:new String[]{"desk","sky","stars","plain"}){
            request(repo,"saveSettings",new JSONObject().put("theme",theme));JSONObject saved=(JSONObject)call(create("Repository",isolated),"snapshot",new Class<?>[0]);
            JSONObject settings=saved.getJSONObject("settings");check("theme_"+theme+"_persists",settings.getString("theme").equals(theme));settings.remove("theme");
            check("theme_"+theme+"_preserves_profile_history_models",settings.toString().equals(baseline.toString())&&items.equals(saved.getJSONArray("items").toString())&&messages.equals(saved.getJSONArray("messages").toString()));
        }
        boolean invalid=false;try{request(repo,"saveSettings",new JSONObject().put("theme","external-url"));}catch(InvocationTargetException expected){invalid=true;}
        check("invalid_theme_leaves_saved_selection",invalid&&((JSONObject)call(repo,"snapshot",new Class<?>[0])).getJSONObject("settings").getString("theme").equals("plain"));
        File db=new File(isolated.getFilesDir(),"briefs-v1.json");JSONObject legacy=new JSONObject(readFile(db));legacy.getJSONObject("settings").remove("theme");writeFile(db,legacy.toString());String raw=readFile(db);
        check("legacy_theme_defaults_to_desk_without_rewriting",((JSONObject)call(repo,"snapshot",new Class<?>[0])).getJSONObject("settings").getString("theme").equals("desk")&&raw.equals(readFile(db)));
    }
    private int alarmCount(String dump){java.util.regex.Matcher matcher=java.util.regex.Pattern.compile("(?m)^\\s*tag=\\*walarm\\*:cn\\.zhigeng\\.brief/\\.AlarmReceiver\\s*$").matcher(dump);int count=0;while(matcher.find())count++;return count;}
    private JSONObject display(JSONObject row, boolean detail) throws Exception {
        return (JSONObject)staticCall("Repository","displayItem",new Class<?>[]{JSONObject.class,boolean.class},row,detail);
    }
    private static final String EN_BODY="The lamp in the window had gone dark when I reached the old railway bridge.\nA distant whistle floated over the water as the last train left the little town.";
    private static final String WORD_BODY="labile · LAY-byle · adjective\nA labile system is likely to change when conditions shift.\nThe patient noticed a change after the storm.\n“Pressure varies.” — Jane Doe, Science Journal\nDid you know that the Latin root refers to slipping?";
    private JSONObject dictionarySample() throws Exception {
        String raw="<font size=\"-1\">\n<font color=\"#000066\">Merriam-Webster's Word of the Day for December 12, 2026 is:</font>\nlabile \u0095 \\LAY-byle\\ \u0095 adjective\n"
            +"A labile system is likely to change when conditions shift.\n// The patient noticed a change after the storm.\nSee the entry >\nExamples:\n"
            +"“Pressure varies.” — Jane Doe, Science Journal\nDid you know?\nDid you know that the Latin root refers to slipping?\n</font>";
        return englishFixture().put("id","qa-7").put("source","Custom word feed").put("title","labile")
            .put("url","https://www.merriam-webster.com/word-of-the-day/labile-2026-12-12").put("sourceText",raw)
            .put("translation","旧版译文需要对照新原文核验").put("translationOf",staticCall("Feeds","id",new Class<?>[]{String.class},raw));
    }
    private String cleanLine(String value,JSONObject row) throws Exception {
        return (String)staticCall("MaterialCleaner","clean",new Class<?>[]{String.class,JSONObject.class},value,row);
    }
    private void dictionaryChecks() throws Exception {
        JSONObject row=dictionarySample(), detail=display(row,true);
        check("dictionary_legacy_preview_detail",WORD_BODY.equals(display(row,false).optString("summary"))
            &&WORD_BODY.equals(detail.optString("sourceText"))&&WORD_BODY.equals(detail.optString("summary"))&&!detail.has("translation"));
        JSONObject model=((JSONArray)staticCall("AiClient","prepareArticles",new Class<?>[]{JSONArray.class},new JSONArray().put(row))).getJSONObject(0);
        check("dictionary_model_and_translation_input",WORD_BODY.equals(model.optString("material"))
            &&WORD_BODY.equals(staticCall("AiClient","translationSpan",new Class<?>[]{JSONObject.class},row)));
        row.put("translationOf",staticCall("Feeds","id",new Class<?>[]{String.class},WORD_BODY))
            .put("translation","例句：\n// 这种系统容易变化。\n查看词条 >\n你知道吗？\n这个词有拉丁语词根。");
        check("dictionary_current_translation_clean",display(row,true).optString("translation").equals("这种系统容易变化。\n这个词有拉丁语词根。"));
        row.put("sourceSummary",row.remove("sourceText"));
        check("dictionary_summary_fallback",WORD_BODY.equals(display(row,true).optString("summary")));
        String alternate="Merriam-Webster’s Word of the Day for December 10, 2026 is: beguile  \\bih-GHYLE\\ verb\n[See the entry >](https://www.merriam-webster.com/dictionary/beguile)\n// One example.\n// Another example.\nListen to the podcast\nSubscribe to our newsletter →\n———\n→";
        check("dictionary_itunes_variant",cleanLine(alternate,row).equals("beguile · bih-GHYLE · verb\nOne example.\nAnother example."));
        String code="https://example.net/a//b\n//cdn.example.com/path\n6 > 5 and 1 < 4\n"+"\u0060\u0060\u0060js\n// Keep code\nx = a // b;\n\u0060\u0060\u0060";
        check("dictionary_preserves_code_url_comparison",code.equals(cleanLine(code,row)));
        String ordinary="Examples:\nDid you know?\n// Keep this comment\nDid you know that Listen Now was a radio segment?\nRead more about the research here.";
        check("dictionary_does_not_suppress_normal_headings",ordinary.equals(cleanLine(ordinary+"\nRead more »\n[Subscribe](https://example.org)\n───",new JSONObject())));
    }
    private static final String TRANSLATION="我走到旧铁路桥时，窗里的灯已经熄灭。\n末班车驶离小镇，远处的汽笛声从水面飘来。";
    private static final String ZH_BODY="远处传来一声汽笛，桥头熄灭的灯与驶离小城的末班车同时给人一种告别感。作者靠声音和光线的变化写出旅途将尽。";
    private JSONObject englishFixture() throws Exception {
        return new JSONObject().put("title","The Last Train").put("id","en-test").put("source","Night reading").put("sourceText",EN_BODY)
                .put("summary",ZH_BODY).put("aiPrepared",true).put("saved",true).put("read",true).put("editingMessage","事实待核实");
    }
    private void englishChecks(String edited,String five) throws Exception {
        dictionaryChecks();
        automaticTranslation(five);
        JSONObject story=englishFixture().put("reading","stories").put("appraisal",five).put("editingVersion",2)
                .put("summary","阅读提示\n事实待核实\n"+edited);
        String before=story.toString();
        JSONObject detail=display(story,true),card=display(story,false);
        check("english_story_original_above_chinese",EN_BODY.equals(detail.optString("summary"))&&!detail.has("interpretation")&&!detail.has("translation")
                &&card.optString("summary").equals(EN_BODY)&&!card.has("interpretation")&&!card.has("sourceText"));
        check("english_projection_preserves_storage_and_comments",before.equals(story.toString())&&detail.optBoolean("saved")&&detail.optBoolean("read")
                &&((JSONArray)staticCall("AiClient","opinions",new Class<?>[]{String.class},detail.getString("appraisal"))).length()==5);
        JSONObject old=englishFixture().put("sourceSummary",EN_BODY);
        old.remove("sourceText");
        check("english_old_summary_preserved",display(old,true).getString("summary").equals(EN_BODY)&&!display(old,true).has("translation"));
        old.remove("sourceSummary");
        check("english_no_source_never_invents_original",!display(old,true).optBoolean("englishOriginal")&&!display(old,true).has("interpretation")&&display(old,true).getString("summary").equals(ZH_BODY));
        JSONObject mixed=englishFixture().put("sourceText","团队公开了基于 Python、OpenAI API、PyTorch 和 Windows 的项目开发教程，其中包括背景、指标和端侧推理流程。Run the model on your own computer with the local server enabled.").put("reading","english").put("editingVersion",2);
        check("english_mixed_chinese_technical_unchanged",!display(mixed,true).optBoolean("englishOriginal")&&mixed.getString("sourceText").equals(display(mixed,true).getString("summary")));
        JSONObject noAi=englishFixture().put("aiPrepared",false).put("sourceText",EN_BODY).put("summary",EN_BODY);
        check("english_without_ai_not_duplicated",EN_BODY.equals(display(noAi,true).optString("summary"))&&!display(noAi,true).has("interpretation"));
        JSONObject raw=englishFixture().put("aiPrepared",false).put("summary",EN_BODY);
        JSONObject result=new JSONObject().put("id","en-test").put("summary","").put("translation",TRANSLATION).put("appraisal",five);
        JSONArray generation=(JSONArray)staticCall("AiClient","validateCurated",new Class<?>[]{JSONObject.class,JSONArray.class},
            new JSONObject().put("items",new JSONArray().put(result)),new JSONArray().put(raw));
        staticCall("Repository","applyGenerated",new Class<?>[]{JSONObject.class,JSONObject.class},raw,generation.getJSONObject(0));
        JSONObject bilingual=display(raw,true);
        check("translation_single_generation",TRANSLATION.equals(bilingual.optString("translation"))&&EN_BODY.equals(bilingual.optString("summary"))
                &&!bilingual.has("interpretation")&&(boolean)staticCall("AiClient","briefReady",new Class<?>[]{JSONObject.class},raw));
        boolean duplicate=false;
        try {staticCall("ReadingText","validateTranslation",new Class<?>[]{String.class,String.class,String.class,JSONObject.class},ZH_BODY,EN_BODY,ZH_BODY,raw);}
        catch(InvocationTargetException expected){duplicate=true;}
        check("translation_never_reuses_digest",duplicate&&!display(raw.put("translationOf","obsolete"),true).has("translation"));
        StringBuilder longStory=new StringBuilder();
        for(int index=0;index<24;index++)longStory.append(index).append(". ").append(EN_BODY).append('\n');
        JSONObject longRow=englishFixture().put("sourceText",longStory.toString());
        JSONObject longDetail=display(longRow,true);
        String excerpt=longDetail.getString("summary");
        long n=(Long)staticCall("MaterialCleaner","characters",new Class<?>[]{String.class},excerpt);
        check("translation_long_excerpt_aligned",n>1600&&n<=2000&&excerpt.endsWith(".")&&longDetail.getString("sourceText").startsWith(excerpt)
            &&excerpt.equals(staticCall("AiClient","translationSpan",new Class<?>[]{JSONObject.class},longRow))&&ZH_BODY.equals(longDetail.optString("interpretation")));
        String medium=longStory.substring(0,1600).trim();
        JSONObject mediumRow=englishFixture().put("sourceText",medium);
        StringBuilder translation=new StringBuilder();
        for(int i=1;i<10;i++) translation.append(i).append(TRANSLATION).append('\n');
        JSONObject translated=new JSONObject().put("id","en-test").put("summary",ZH_BODY).put("translation",translation.toString()).put("appraisal",five);
        JSONArray mediumResult=(JSONArray)staticCall("AiClient","validateCurated",new Class<?>[]{JSONObject.class,JSONArray.class},
            new JSONObject().put("items",new JSONArray().put(translated)),new JSONArray().put(mediumRow));
        staticCall("Repository","applyGenerated",new Class<?>[]{JSONObject.class,JSONObject.class},mediumRow,mediumResult.getJSONObject(0));
        JSONObject rendered=display(mediumRow,true);
        check("translation_medium_has_summary_and_translation",medium.equals(rendered.optString("summary"))&&ZH_BODY.equals(rendered.optString("interpretation"))
                &&translation.toString().trim().equals(rendered.optString("translation")));
        Object repo=create("Repository",isolated);
        File db=new File(isolated.getFilesDir(),"briefs-v1.json");
        String previous=readFile(db);
        try {
            JSONObject state=new JSONObject(previous);
            state.getJSONArray("items").put(raw);
            writeFile(db,state.toString());
            check("selection_translation_direction","简体中文".equals(staticCall("AiClient","translationTarget",new Class<?>[]{String.class},"lamps"))
                &&"英文".equals(staticCall("AiClient","translationTarget",new Class<?>[]{String.class},"一盏灯")));
            check("selection_translation_missing_key",request(repo,"translateSelection",new JSONObject().put("id","en-test").put("text","A lamp")).optBoolean("needsKey"));
            check("translation_missing_key_no_request",request(repo,"translate",new JSONObject().put("id","en-test")).optBoolean("needsKey"));
            check("title_translation_needs_key",request(repo,"translateTitle",new JSONObject().put("id","en-test")).optBoolean("needsKey"));
            raw.put("titleTranslation","末班车").put("titleTranslationOf",staticCall("Feeds","id",new Class<?>[]{String.class},raw.getString("title")));
            writeFile(db,state.toString());
            check("title_translation_cached_offline","末班车".equals(request(repo,"translateTitle",new JSONObject().put("id","en-test")).optString("translation"))
                &&"末班车".equals(display(raw,false).optString("titleTranslation"))&&EN_BODY.equals(display(raw,true).optString("summary")));
            check("title_change_drops_translation",!display(new JSONObject(raw.toString()).put("title","Across the water"),true).has("titleTranslation"));
            raw.put("translationOf",staticCall("Feeds","id",new Class<?>[]{String.class},EN_BODY));
            writeFile(db,state.toString());
            check("translation_cached_offline",TRANSLATION.equals(request(repo,"translate",new JSONObject().put("id","en-test")).optString("translation")));
        } finally {writeFile(db,previous);}
        JSONObject news=englishFixture().put("sourceText",EN_BODY+"\n"+EN_BODY+"\n"+EN_BODY+"\n"+EN_BODY);
        check("english_general_news_bounded_card_full_detail",display(news,false).getString("summary").length()<=901&&news.getString("sourceText").equals(display(news,true).optString("summary")));
        check("english_notice_hidden_only_standalone",!detail.has("editingMessage")&&ZH_BODY.equals(staticCall("ReadingText","visible",new Class<?>[]{String.class},"阅读提示：情绪表达较多\n"+ZH_BODY))
                &&"这条事实待核实的消息尚未证实。".equals(staticCall("ReadingText","visible",new Class<?>[]{String.class},"这条事实待核实的消息尚未证实。")));
    }
    private void automaticTranslation(String five) throws Exception {
        StringBuilder prose=new StringBuilder();
        long key=System.nanoTime();
        for (int n=1;n<=46;n++) prose.append(n).append(' ').append(key).append(". ").append(EN_BODY).append(' ');
        String marker="The last evening train arrived at the river on "+System.nanoTime()+".";
        String full=prose.append(marker).toString();
        String xml="<rss><channel><item><title>The Last Train</title><link>https://example.org/train</link><description>"+EN_BODY+"</description></item></channel></rss>";
        JSONObject source=new JSONObject().put("id","news").put("name","Night reading");
        JSONObject row=((JSONArray)staticCall("Feeds","parseRss",new Class<?>[]{byte[].class,JSONObject.class},xml.getBytes("UTF-8"),source)).getJSONObject(0);
        row.put("summary",ZH_BODY).put("aiPrepared",true);
        check("ordinary_rss_checks_page_despite_edited_digest",(boolean)staticCall("ReadingText","needsPage",new Class<?>[]{JSONObject.class},row));
        check("rss_does_not_replace_with_shorter_page",!(boolean)staticCall("ReadingText","applyPage",new Class<?>[]{JSONObject.class,String.class},row,"Login") && EN_BODY.equals(row.optString("sourceText")));
        check("ordinary_rss_replaces_lead_before_model",(boolean)staticCall("ReadingText","applyPage",new Class<?>[]{JSONObject.class,String.class},row,full)
            && !row.optBoolean("aiPrepared") && full.equals(row.optString("sourceText")));
        Object repo=create("Repository",isolated);
        File db=new File(isolated.getFilesDir(),"briefs-v1.json");
        String before=readFile(db);
        try {
            JSONObject state=new JSONObject(before).put("items",new JSONArray().put(row));
            writeFile(db,state.toString());
            request(repo,"snapshot",new JSONObject());
            row=(JSONObject)call(repo,"findItem",new Class<?>[]{String.class},row.getString("id"));
            StringBuilder received=new StringBuilder();
            int[] calls={0,0};
            StringBuilder chinese=new StringBuilder();
            for(int n=1;n<=16;n++)chinese.append(n).append(". ").append(TRANSLATION).append('\n');
            Class<?> transport=type("AiClient$Completion");
            Object mock=Proxy.newProxyInstance(transport.getClassLoader(),new Class<?>[]{transport},(proxy,method,values)->{
                JSONObject body=(JSONObject)values[0],input=new JSONObject(body.getString("input"));
                JSONObject answer=new JSONObject();
                if(input.has("articles")) {
                    JSONObject article=input.getJSONArray("articles").getJSONObject(0);
                    JSONObject schema=body.getJSONObject("text").getJSONObject("format").getJSONObject("schema").getJSONObject("properties").getJSONObject("items").getJSONObject("items").getJSONObject("properties");
                    JSONObject item=new JSONObject().put("id",article.getString("id")).put("impact",impactFixture()).put("summary",ZH_BODY).put("appraisal",five);
                    if (calls[0]++==0) {
                        check("auto_translation_title_and_intro_share_call",schema.has("titleTranslation")&&schema.has("summary")&&article.has("translationExcerpt")
                            &&(article.getString("translationExcerpt")+article.getString("material")).equals(full));
                        item.put("titleTranslation","末班车").put("translation",chinese.toString());
                        received.append(article.getString("translationExcerpt"));
                    } else check("reedit_skips_both_cached_translations",!schema.has("titleTranslation")&&!article.has("translationExcerpt"));
                    answer.put("items",new JSONArray().put(item));
                } else {
                    calls[1]++;
                    received.append(input.getString("excerpt"));
                    answer.put("translation",chinese.toString()+(input.getString("excerpt").endsWith(marker)?"终点站。":""));
                }
                return new JSONObject().put("status","completed").put("output",new JSONArray().put(new JSONObject().put("content",
                    new JSONArray().put(new JSONObject().put("type","output_text").put("text",answer.toString())))));
            });
            Constructor<?> constructor=type("AiClient").getDeclaredConstructor(String.class,String.class,String.class,transport);
            constructor.setAccessible(true);
            Object model=constructor.newInstance("openai","sk-test-only-offline","fixture-model",mock);
            Class<?>[] signature={JSONObject.class,type("AiClient")};
            check("auto_translation_ready_before_publication",(boolean)call(repo,"generate",signature,row,model)
                && (boolean)staticCall("Repository","publishPrepared",new Class<?>[]{JSONObject.class,boolean.class},row,true));
            call(repo,"save",new Class<?>[0]);
            int parts=calls[1];
            check("auto_translation_reaches_exact_last_passage",parts>0&&received.toString().replaceAll("\\s+","").equals(full.replaceAll("\\s+","")));
            JSONObject argument=new JSONObject().put("id",row.getString("id"));
            Object opened=create("Repository",isolated);
            bilingualFixture=request(opened,"article",argument).getJSONObject("article");
            check("auto_translation_reopens_offline",bilingualFixture.optString("titleTranslation").equals("末班车")
                && bilingualFixture.getString("translation").contains("铁路桥") && bilingualFixture.optString("translationTail").endsWith("终点站。")
                && !bilingualFixture.optBoolean("translationIncomplete") && !display(row,false).has("translationTail"));
            check("auto_translation_reedit_reuses_all_tail_parts",(boolean)call(repo,"generate",signature,row,model)&&calls[1]==parts);
            row.put("sourceText",full+" And a different ending.");
            call(repo,"save",new Class<?>[0]);
            JSONObject changed=request(opened,"article",argument).getJSONObject("article");
            check("auto_translation_changed_ending_invalidates_cache",changed.optBoolean("translationIncomplete")&&!changed.has("translationTail"));
        } finally { writeFile(db,before); }
    }
    private void longBodies(Object repo) throws Exception {
        File db=new File(isolated.getFilesDir(),"briefs-v1.json");
        String original=readFile(db);
        JSONArray evidence=new JSONArray();
        try {
            for (String language : new String[]{"en","zh"}) {
                String sentence=language.equals("en") ? "The author walked along the old canal before the first passenger train crossed the bridge. "
                        : "作者沿着旧运河步行，直到当天的第一班旅客列车从身后的铁桥上驶过。";
                String tail=language.equals("en") ? "Last paragraph beyond the former limit." : "这里是整篇最后一段，过桥的列车停在终点站。";
                StringBuilder body=new StringBuilder();
                for(int i=1;body.length()<350000;i++) {
                    body.append(i).append(". ");
                    for(int j=0;j<10;j++) body.append(sentence);
                    body.append('\n');
                }
                body.append(tail);
                String xml="<rss><channel><item><title>Railway</title><link>https://example.org/long-"+language+"</link><content><![CDATA["+body+"]]></content></item></channel></rss>";
                JSONObject source=new JSONObject().put("name","Rail stories").put("id","rail").put("category","兴趣探索");
                JSONArray parsed=(JSONArray)staticCall("Feeds","parseRss",new Class<?>[]{byte[].class,JSONObject.class},xml.getBytes("UTF-8"),source);
                JSONObject row=parsed.getJSONObject(0).put("read",true);
                String material=row.getString("sourceText"),id=row.getString("id");
                check("long_rss_tail_"+language,material.length()>340000 && material.endsWith(tail));
                String html="<article><div class='entry-content'>"+body+"</div></article>";
                check("long_html_tail_"+language,material.equals(staticCall("ReadingText","extract",new Class<?>[]{String.class,JSONObject.class},html,row)));
                if(language.equals("en")) {
                    String readme=(String)staticCall("GitHubFeed","readmeText",new Class<?>[]{String.class},html);
                    check("long_readme_tail",readme.length()>340000&&readme.endsWith(tail));
                }
                request(repo,"snapshot",new JSONObject());
                call(repo,"storeNew",new Class<?>[]{JSONObject.class},row);
                call(repo,"save",new Class<?>[0]);
                Object reopened=create("Repository",isolated);
                JSONObject argument=new JSONObject().put("id",id);
                request(reopened,"mark",new JSONObject(argument.toString()).put("saved",true));
                JSONObject card=byId(request(reopened,"snapshot",new JSONObject()).getJSONArray("items"),id);
                JSONObject disk=byId(new JSONObject(readFile(db)).getJSONArray("items"),id);
                check("long_compact_index_"+language,disk.optBoolean("bodyFile")&&!disk.has("sourceText")&&card.optBoolean("saved")
                        &&!card.has("sourceText")&&!card.has("sourceSummary")&&card.getString("summary").length()<=701);
                JSONObject article=request(reopened,"article",argument).getJSONObject("article");
                check("long_persisted_full_"+language,material.equals(article.getString("sourceText"))&&article.getString("summary").length()<3000);
                JSONObject input=((JSONArray)staticCall("AiClient","prepareArticles",new Class<?>[]{JSONArray.class},new JSONArray().put(article))).getJSONObject(0);
                check("long_model_budget_independent_"+language,input.getString("material").length()==12000&&input.optBoolean("sourceTextTruncated"));
                js("window.ZhiGengUI.renderSnapshot({items:["+card+"]});document.querySelector('.brief-card').click();true");
                check("long_webview_toggle_"+language,awaitJs("!document.getElementById('reader-source').hidden",30));
                js("document.getElementById('reader-source-toggle').click();true");
                String last="document.getElementById('reader-source-body').textContent.endsWith("+JSONObject.quote(tail)+")";
                check("long_webview_tail_"+language,awaitJs(last+"&&document.getElementById('reader-source-body').textContent.length==="+material.length(),30));
                js("document.getElementById('reader-scroll').scrollTop=document.getElementById('reader-scroll').scrollHeight;true");
                check("long_webview_scroll_end_"+language,awaitJs("(()=>{const node=document.getElementById('reader-scroll');return node.scrollTop>0&&node.scrollHeight-node.clientHeight-node.scrollTop<2})()",5));
                screenshot("long-tail-"+language);
                js("document.getElementById('reader-back').click();true");
                evidence.put(new JSONObject().put("language",language).put("rssBytes",xml.getBytes("UTF-8").length).put("characters",material.length()).put("indexItemBytes",disk.toString().getBytes("UTF-8").length));
            }
            networkEvidence.put("longBodies",evidence);
        } finally {
            writeFile(db,original);
            js("document.getElementById('brand').click();window.ZhiGengUI.renderSnapshot("+fixture()+");true");
        }
    }
    private void selectionUi() throws Exception {
        // Called with the English article visible. Restore the real bridge only for this test.
        js("window.qaSelectionBridge=window.Native;window.Native=window.qaENNative||window.Native;"
            +"window.qaSelectText=()=>{const n=document.querySelector('#reader-summary').firstChild,r=document.createRange(),s=getSelection();"
            +"r.setStart(n,0);r.setEnd(n,Math.min(n.length,8));s.removeAllRanges();s.addRange(r);"
            +"document.dispatchEvent(new Event('selectionchange'));return s.toString().trim()};"
            +"window.qaSelButton=name=>document.getElementById('selection-'+name);true");
        try {
            String text=(String)new JSONTokener(js("qaSelectText()")).nextValue();
            boolean preview = "selection".equals(args.getString("mode"));
            if (preview || "phone360".equals(args.getString("label"))) { Thread.sleep(600); screenshot("selection-controls"); }
            check("selection_reader_toolbar",!text.isEmpty()&&awaitJs("!qaSelButton('tools').hidden&&!qaSelButton('copy').hidden&&!qaSelButton('speak').hidden&&qaSelButton('stop').hidden",3));
            if("phone360".equals(args.getString("label"))) {
                js("qaSelButton('copy').click();true");
                final String[] clipboard={null};
                runOnMainSync(()->{
                    android.content.ClipboardManager manager=target.getSystemService(android.content.ClipboardManager.class);
                    android.content.ClipData data=manager.getPrimaryClip();
                    if(data!=null&&data.getItemCount()>0)clipboard[0]=String.valueOf(data.getItemAt(0).getText());
                });
                check("selection_clipboard_exact",text.equals(clipboard[0]));
                if(target.getPackageManager().queryIntentServices(new Intent("android.intent.action.TTS_SERVICE"),0).isEmpty()){
                    js("qaSelectText();qaSelButton('speak').click();true");
                    check("selection_offline_voice_missing",awaitJs("qaSelButton('stop').hidden&&qaSelButton('tools').textContent.includes('离线语音包')",8));
                }
            }
            check("selection_language_detection",java.util.Locale.US.equals(staticCall("SelectionSpeech","language",new Class<?>[]{String.class},"The river is in sight"))
                &&java.util.Locale.SIMPLIFIED_CHINESE.equals(staticCall("SelectionSpeech","language",new Class<?>[]{String.class},"车站和远处的灯火")));
            check("selection_speech_chunk_boundary",Integer.valueOf(5).equals(staticCall("SelectionSpeech","boundary",new Class<?>[]{String.class,int.class,int.class},"abcde🌃end",0,6))
                &&Integer.valueOf(6).equals(staticCall("SelectionSpeech","boundary",new Class<?>[]{String.class,int.class,int.class},"abcde。more",0,9)));
            js("window.qaSpeechStops=0;window.qaSpeechRequests=[];window.Native={readSelection:(t,k)=>{qaSpeechRequests.push({t,k});selectionSpeechState(k,'speaking')},stopReading:()=>{qaSpeechStops++}};qaSelectText();qaSelButton('speak').click();true");
            check("selection_mock_speaks_selected_only",js("qaSpeechRequests.length===1&&qaSpeechRequests[0].t===getSelection().toString().trim()&&!qaSelButton('stop').hidden").equals("true"));
            js("getSelection().removeAllRanges();document.dispatchEvent(new Event('selectionchange'));true");
            check("selection_stop_after_deselect",js("!qaSelButton('tools').hidden&&!qaSelButton('stop').hidden").equals("true"));
            js("qaSelButton('stop').click();qaSelectText();qaSelButton('speak').click();selectionSpeechState(qaSpeechRequests[0].k,'done');true");
            check("selection_late_callback_ignored",js("qaSpeechStops===1&&!qaSelButton('stop').hidden").equals("true"));
            js("selectionSpeechState(qaSpeechRequests[1].k,'done');true");
            check("selection_completion_resets_controls",js("qaSelButton('stop').hidden&&!qaSelButton('speak').hidden").equals("true"));
            js("qaSelButton('speak').click();stopSelectionSpeech();true");
            check("selection_navigation_stops",js("qaSpeechStops===2&&getSelection().isCollapsed&&qaSelButton('tools').hidden").equals("true"));
            js("window.qaTranslations=[];window.Native={request:(id,action,input)=>qaTranslations.push({id,action,args:JSON.parse(input)}),copySelection:t=>{window.qaTranslatedCopy=t;return true}};"
               +"ZhiGengUI.renderSnapshot({keyStatus:{openai:true,deepseek:true}});window.qaChosen=qaSelectText();qaSelButton('translate').click();true");
            check("selection_translation_exact_request",js("qaTranslations.length===1&&qaTranslations[0].action==='translateSelection'&&qaTranslations[0].args.text===qaChosen&&qaTranslations[0].args.id==='en-test'").equals("true"));
            js("window.qaTranslationAnswer=(i,t)=>nativeResult(qaTranslations[i].id,{ok:true,data:{translation:t}});qaTranslationAnswer(0,'那盏灯');true");
            check("selection_translation_display",awaitJs("!qaSelButton('result').hidden&&qaSelButton('result-text').textContent==='那盏灯'&&!qaSelButton('result-copy').hidden&&document.getElementById('reader-translation-body').textContent.includes('汽笛')",4));
            if(preview || "phone360".equals(args.getString("label"))) { Thread.sleep(preview ? 450 : 5000); screenshot("selection-translation"); }
            check("selection_translation_copy",js("qaSelButton('result-copy').click();window.qaTranslatedCopy==='那盏灯'").equals("true"));
            js("qaSelButton('result-close').click();qaSelButton('translate').click();stopSelectionSpeech();qaTranslationAnswer(1,'此前的译文');true");
            check("selection_translation_stale_ignored",js("qaSelButton('result').hidden&&!qaSelButton('result-text').textContent").equals("true"));
            js("ZhiGengUI.renderSnapshot({keyStatus:{openai:false,deepseek:false}});qaSelectText();qaSelButton('translate').click();true");
            check("selection_translation_guide",awaitJs("document.getElementById('settings-page').classList.contains('active')&&qaTranslations.length===2",3));
        } finally {
            js("window.stopSelectionSpeech?.();window.Native=qaSelectionBridge;true");
        }
    }

    private void touchText(String selector,int hold) throws Exception {
        JSONObject point=new JSONObject((String)new JSONTokener(js("JSON.stringify((()=>{const r=document.querySelector("+JSONObject.quote(selector)+").getBoundingClientRect();return {x:r.left+32,y:r.top+12,width:innerWidth}})())")).nextValue());
        int[] origin=new int[2];runOnMainSync(()->web.getLocationOnScreen(origin));
        float scale=(float)(web.getWidth()/point.getDouble("width"));
        long start=SystemClock.uptimeMillis();
        for(int action:new int[]{MotionEvent.ACTION_DOWN,MotionEvent.ACTION_UP}) {
            MotionEvent event=MotionEvent.obtain(start,SystemClock.uptimeMillis(),action,origin[0]+(float)point.getDouble("x")*scale,origin[1]+(float)point.getDouble("y")*scale,0);
            event.setSource(InputDevice.SOURCE_TOUCHSCREEN);
            try {getUiAutomation().injectInputEvent(event,true);} finally {event.recycle();}
            if (action==MotionEvent.ACTION_DOWN) Thread.sleep(hold);
        }
        Thread.sleep(300);
    }
    private void inlineUi() throws Exception {
        JSONObject original=englishFixture().put("read",false).put("translation",TRANSLATION)
            .put("translationOf",staticCall("Feeds","id",new Class<?>[]{String.class},EN_BODY))
            .put("appraisal","1. 【行旅】结尾那声汽笛，让告别一直延伸到河的另一岸。");
        JSONObject card=display(original,false),detail=display(original,true);
        JSONObject alternate=new JSONObject(card.toString()).put("id","long").put("title","A walk along the canal");
        JSONArray all=new JSONArray().put(card).put(alternate);
        for (int i=0;i<7;i++)all.put(new JSONObject(card.toString()).put("id","trail-"+i).put("title","A quiet night beside the river"));
        js("window.inlineNative=window.Native;window.inCalls=[];window.inBody="+detail+";window.inQ=s=>document.querySelector(s);"
            +"window.Native={request:(id,a,v)=>{const p=JSON.parse(v);inCalls.push({a,p});const article=p.id==='long'?{...inBody,id:'long',sourceText:inBody.summary.repeat(18)+'End of chapter.',interpretation:'运河边的火车让人回忆起年轻时的旅行。'}:inBody;"
            +"nativeResult(id,{ok:true,data:a==='translateTitle'?{id:p.id,title:inBody.title,translation:'末班车'}:a==='translateSelection'?{translation:'窗边的灯'}:{article}})}};"
            +"ZhiGengUI.renderSnapshot({items:[]});ZhiGengUI.renderSnapshot({items:"+all+",keyStatus:{openai:true,deepseek:true}});"
            +"window.inFirst=inQ('.brief-card');window.inFeed=inQ('#feed-list');inFeed.scrollTop=0;"
            +"window.inSelect=(n,len=8)=>{const t=inQ(n).firstChild,s=getSelection(),r=document.createRange();r.setStart(t,0);r.setEnd(t,Math.min(t.length,len));s.removeAllRanges();s.addRange(r);document.dispatchEvent(new Event('selectionchange'))};true");
        boolean preview="inline".equals(args.getString("mode")) || "phone360".equals(args.getString("label"));
        try {
            if ("inline".equals(args.getString("mode"))) {
                touchText(".card-title",720);
                check("inline_touch_long_press_title",js("!inQ('#selection-tools').hidden&&!inQ('#feed-page').hidden").equals("true"));
                screenshot("inline-touch-title");
            } else js("inSelect('.card-title');true");
            if ("inline".equals(args.getString("mode"))) touchText("#selection-translate",65);
            else js("inQ('#selection-translate').click();true");
            check("inline_title_translation_original_kept",awaitJs("inQ('.card-title').textContent==='The Last Train'&&inQ('.title-translation')?.textContent==='末班车'&&inCalls[0].a==='translateTitle'",3));
            js("stopSelectionSpeech();inFirst.querySelector('.read-full').click();true");
            check("inline_expand_stays_in_feed",awaitJs("inFirst.classList.contains('is-expanded')&&!inQ('#feed-page').hidden&&inQ('#reader-page').hidden&&inFirst.classList.contains('read')",4));
            js("window.inDock=()=>{const buttons=document.querySelectorAll('.brief-card .read-full[aria-expanded=true]');if(buttons.length!==1)return false;"
                +"const b=buttons[0],r=b.getBoundingClientRect(),f=inFeed.getBoundingClientRect(),p=b.parentElement.getBoundingClientRect();"
                +"return b.textContent==='收起'&&r.width>=60&&r.height>=39&&r.right<=f.right+1&&f.right-r.right<15&&r.top>=f.bottom-1"
                +"&&r.bottom<=innerHeight&&innerHeight-r.bottom<12&&Math.abs(p.top-f.bottom)<=1&&document.elementFromPoint(r.x+r.width/2,r.y+r.height/2)===b};true");
            check("floating_collapse_single_touch_target",js("inDock()").equals("true"));
            check("inline_short_origin_translation_no_digest",js("inQ('#inline-summary').textContent===inBody.sourceText&&inQ('#inline-translation-body').textContent===inBody.translation&&inQ('#inline-interpretation').hidden&&inQ('#inline-source').hidden&&inCalls.every(c=>['article','mark','translateTitle'].includes(c.a))").equals("true"));
            if (preview) {Thread.sleep(380);screenshot("inline-reading");}
            js("inSelect('#inline-summary');true");
            check("inline_toolbar_near_selection",awaitJs("(()=>{const t=inQ('#selection-tools').getBoundingClientRect(),b=getSelection().getRangeAt(0).getBoundingClientRect();return t.width>0&&t.left>=0&&t.right<=innerWidth&&t.top>=0&&t.bottom<=innerHeight&&(Math.abs(t.bottom-b.top)<30||Math.abs(t.top-b.bottom)<30)})()",3));
            if (preview) {Thread.sleep(300);screenshot("inline-selection");}
            js("inQ('#selection-translate').click();true");
            check("inline_selection_routes_correct_article",awaitJs("inQ('#selection-result-text').textContent==='窗边的灯'&&inCalls.some(c=>c.a==='translateSelection'&&c.p.id==='en-test'&&c.p.text==='The lamp')",3));
            check("floating_collapse_clear_of_selection",awaitJs("inDock()&&Math.max(inQ('#selection-tools').getBoundingClientRect().bottom,inQ('#selection-result').getBoundingClientRect().bottom)<=inFeed.getBoundingClientRect().bottom+1",3));
            js("stopSelectionSpeech();inQ('.card-comments').click();true");
            check("inline_comments_open_below",js("!inQ('.inline-comments').hidden&&inQ('.inline-comments').textContent.includes('汽笛')&&!inQ('#feed-page').hidden").equals("true"));
            check("floating_collapse_during_comments",js("inDock()").equals("true"));
            js("inQ('.comment-close').click();true");Thread.sleep(80);
            js("inFirst.querySelector('.card-title').click();true");
            check("inline_title_opens_standalone",awaitJs("!inQ('#reader-page').hidden&&inQ('#reader-scroll .title-translation')?.textContent==='末班车'&&inQ('#reader-summary').textContent===inBody.sourceText",4));
            check("floating_collapse_hidden_in_standalone",js("!inQ('.is-expanded .read-full').getClientRects().length").equals("true"));
            js("inQ('#reader-back').click();true");Thread.sleep(140);
            check("inline_back_keeps_same_card",js("inFirst===inQ('.brief-card')&&inFirst.classList.contains('is-expanded')").equals("true"));
            js("inFirst.querySelector('.read-full').click();inFeed.scrollTop=64;window.inTop=inFeed.scrollTop;inQ('[data-id=long] .card-summary').click();true");
            check("inline_long_digest_and_full",awaitJs("inQ('#inline-interpretation-body').textContent.includes('运河')&&!inQ('#inline-source').hidden",3));
            js("inQ('#inline-source-toggle').click();inFeed.scrollTop=900;true");
            check("inline_long_tail_and_sticky_collapse",js("inQ('#inline-source-body').textContent.endsWith('End of chapter.')&&inDock()").equals("true"));
            js("inQ('#inline-source-body').scrollIntoView({block:'end'});true");
            check("floating_collapse_clear_of_last_line",js("inDock()&&Math.abs(inQ('#inline-source-body').getBoundingClientRect().bottom-inFeed.getBoundingClientRect().bottom)<=2").equals("true"));
            js("inFeed.scrollTop=inFeed.scrollHeight;true");
            check("floating_collapse_after_scrolling_past_card",js("inDock()&&inQ('.is-expanded').getBoundingClientRect().bottom<inFeed.getBoundingClientRect().top").equals("true"));
            js("inQ('#tools-open').click();true");
            check("floating_collapse_below_open_dialog",awaitJs("inQ('#tools-dialog').open&&!inDock()",3));
            js("inQ('#tools-close').click();inFeed.scrollTop=900;true");
            check("floating_collapse_restored_after_dialog",awaitJs("inDock()&&inFeed.scrollTop>500",3));
            if ("inline".equals(args.getString("mode"))) {
                touchText(".is-expanded .read-full",65);
                check("floating_collapse_native_tap",awaitJs("!inQ('.is-expanded')",3));
            } else js("inQ('.is-expanded .read-full').click();true");
            check("inline_collapse_restores_offset",js("!inQ('.is-expanded')&&Math.abs(inFeed.scrollTop-inTop)<=2&&inFirst===inQ('.brief-card')").equals("true"));
            check("floating_collapse_releases_reserved_space",js("!inFeed.classList.contains('with-inline')&&!inQ('.read-full[aria-expanded=true]')&&inFeed.clientHeight===inQ('#feed-page').clientHeight").equals("true"));
            if ("inline".equals(args.getString("mode"))) floatingPreview();
        } finally {
            js("stopSelectionSpeech();window.Native=inlineNative;inQ('#brand').click();inFeed.scrollTop=0;ZhiGengUI.renderSnapshot("+fixture()+");true");
        }
    }
    private void floatingPreview() throws Exception {
        String text="下车的时候，天色已经暗了。站台尽头有一家小铺，老人正在把最后一块黑板搬回屋里。黑板上写着一个已经停用的站名。"
            +"\n我顺着河堤往西走，运河泛着一点凉，水面上漂着几片枯叶。沿河的路灯一盏接一盏亮了，像有人用铅笔给这条旧路慢慢描边。"
            +"\n桥头那家修钟表的小铺还开着。玻璃柜里摆着三只怀表，指针各走各的，差得最远的两只足足隔了一个下午。"
            +"\n我问师傅，哪一只走得准？他抬了抬下巴，让我听远处的汽笛。"
            +"\n“每天六点十二分，最后一班客车过桥。我就照着它给大家对表。”"
            +"\n话音刚落，桥上便响起一阵轻轻的震颤。车厢的灯倒映在河面，随着水纹碎成一长串金色的方格。"
            +"\n等末班车远去，他从抽屉里取出一枚铜钥匙，给最小的那只怀表上紧了发条。";
        JSONObject story=new JSONObject().put("id","canal").put("title","运河边的钟表铺").put("read",true)
            .put("source","短篇故事").put("summary",text.substring(0,50)).put("sourceText",text).put("englishOriginal",false);
        js("window.canal="+story+";window.Native={request:id=>nativeResult(id,{ok:true,data:{article:{...canal,summary:canal.sourceText}}})};"
            +"ZhiGengUI.renderSnapshot({items:[canal]});inQ('.read-full').click();true");
        check("floating_preview_mid_article",awaitJs("inQ('#inline-summary')?.textContent===canal.sourceText&&inDock()",3));
        js("inFeed.scrollTop=(inFeed.scrollHeight-inFeed.clientHeight)*.5;true");
        Thread.sleep(220);
        check("floating_preview_scrolled",js("inFeed.scrollTop>0&&inFeed.scrollHeight-inFeed.scrollTop>inFeed.clientHeight+10&&inDock()").equals("true"));
        screenshot("floating-collapse");
        int orientation=activity.getRequestedOrientation();
        try {
            runOnMainSync(()->activity.setRequestedOrientation(android.content.pm.ActivityInfo.SCREEN_ORIENTATION_LANDSCAPE));
            check("floating_live_rotate_landscape",awaitJs("innerWidth>innerHeight&&inQ('.is-expanded')?.dataset.id==='canal'&&inDock()",8));
            Thread.sleep(500);
            screenshot("floating-landscape");
            runOnMainSync(()->activity.setRequestedOrientation(android.content.pm.ActivityInfo.SCREEN_ORIENTATION_PORTRAIT));
            check("floating_live_rotate_portrait",awaitJs("innerWidth<innerHeight&&inQ('.is-expanded')?.dataset.id==='canal'&&inDock()",8));
        } finally {runOnMainSync(()->activity.setRequestedOrientation(orientation));}
    }
    private void nprUi(Object repo) throws Exception {
        JSONObject source=new JSONObject().put("id","npr-test").put("name","NPR · 新闻").put("type","rss")
            .put("url","https://feeds.npr.org/1001/rss.xml");
        byte[] rss=readFile(new File(target.getExternalFilesDir(null),"npr-123.xml")).getBytes("UTF-8");
        JSONArray sample=(JSONArray)staticCall("Feeds","parseRss",new Class<?>[]{byte[].class,JSONObject.class},rss,source);
        JSONObject story=sample.getJSONObject(0);
        String html=readFile(new File(target.getExternalFilesDir(null),"npr-123.html"));
        String body=(String)staticCall("ReadingText","extract",new Class<?>[]{String.class,JSONObject.class},html,story);
        int chars=body.length(),lines=body.split("\n").length;
        String lead=story.getString("sourceText");
        nprEvidence=new JSONObject().put("lead",lead.length()).put("characters",chars).put("lines",lines)
            .put("nonWhitespace",body.replaceAll("\\s+","").length()).put("url",story.getString("url"));
        check("npr_content_encoded_still_only_a_lead",story.getString("title").contains("Puigdemont")&&lead.length()<200&&!lead.contains("Image credit")&&story.getBoolean("rssExcerpt"));
        check("npr_exact_original_paragraphs",body.startsWith("BARCELONA, Spain")&&body.endsWith("national elections last month.")&&lines==23
            && chars>4500 && !body.contains("Sponsor Message")&&!body.contains("Emilio Morenatti")&&!body.contains("coverage or interviews"));
        story.remove("rssExcerpt");
        story.put("aiPrepared",true).put("summary",ZH_BODY).put("translation",TRANSLATION).put("saved",true).put("read",true)
            .put("translationOf",staticCall("Feeds","id",new Class<?>[]{String.class},lead));
        File db=new File(isolated.getFilesDir(),"briefs-v1.json");
        JSONObject state=new JSONObject(readFile(db)).put("items",new JSONArray().put(story));
        writeFile(db,state.toString());
        JSONObject argument=new JSONObject().put("id",story.getString("id"));
        JSONObject detail=request(repo,"article",argument).getJSONObject("article");
        nprEvidence.put("online",detail.optBoolean("pageText")).put("downloadedCharacters",detail.getString("sourceText").length());
        check("npr_old_ai_lead_recovers_from_public_page",detail.optBoolean("pageText")&&detail.getString("sourceText").endsWith("national elections last month.")
            &&detail.getString("sourceText").length()>4500&&detail.getBoolean("saved")&&detail.getBoolean("read")&&!detail.has("translation"));
        String cached=readFile(db);
        check("npr_old_body_offline_no_repeat",request(create("Repository",isolated),"article",argument).getJSONObject("article").getString("sourceText").equals(detail.getString("sourceText"))&&cached.equals(readFile(db)));
        js("ZhiGengUI.renderSnapshot("+request(repo,"snapshot",new JSONObject())+");document.querySelector('.read-full').click();true");
        check("npr_inline_detail",awaitJs("document.getElementById('inline-summary')?.textContent.startsWith('BARCELONA, Spain')&&document.getElementById('inline-source')?.hidden===false",8));
        Thread.sleep(400);screenshot("npr-article");
        js("document.getElementById('inline-source-toggle').click();true");
        check("npr_inline_last_paragraph",awaitJs("document.getElementById('inline-source-body')?.textContent.endsWith('national elections last month.')",3));
    }
    private void dictionaryUi(File capture) throws Exception {
        JSONObject source=new JSONObject().put("id","mw-test").put("name","Merriam-Webster · 每日一词")
            .put("url","https://www.merriam-webster.com/wotd/feed/rss2").put("reading","english");
        // Retain the optional external-feed check, but render a deterministic local example.
        if (capture.isFile()) {
            byte[] rss=readFile(capture).getBytes("UTF-8");
            JSONArray sample=(JSONArray)staticCall("Feeds","parseRss",new Class<?>[]{byte[].class,JSONObject.class},rss,source);
            boolean clean=true;
            for(int i=0;i<sample.length();i++){
                JSONObject item=sample.getJSONObject(i);
                String body=item.getString("sourceText");
                clean &= body.startsWith(item.getString("title")+" · ")&&!body.contains("See the entry")
                    && !body.contains("<font")&&!body.contains("</font>")&&!body.contains("\n// ")
                    && !body.contains("Word of the Day for")&&!body.contains("\nDid you know?\n")&&!body.contains("\nExamples:\n")
                    && body.equals(cleanLine(body,item)) && body.equals(display(item,true).getString("sourceText"));
            }
            check("dictionary_real_rss_ten_entries",sample.length()==10 && clean);
        }
        JSONObject word=dictionarySample();
        word.put("read",true);
        JSONObject detail=display(word,true),card=display(word,false);
        String body=detail.getString("sourceText");
        check("dictionary_pronunciation_quote_origin",body.equals(WORD_BODY));
        js("window.qaWordNative=window.Native;window.qaWordCalls=[];window.Native={request:(id,a,input)=>{qaWordCalls.push(a);nativeResult(id,{ok:true,data:{article:"+detail+"}})}};"
            +"ZhiGengUI.renderSnapshot({items:["+card+"]});true");
        try {
            check("dictionary_real_clean_card",js("document.querySelector('.card-summary').textContent.includes('LAY-byle')&&!document.querySelector('.card-summary').textContent.includes('See the entry')").equals("true"));
            js("document.querySelector('.brief-card').click();true");
            check("dictionary_real_clean_webview_no_translation_call",awaitJs("document.getElementById('reader-summary').textContent==="+JSONObject.quote(body)+"&&qaWordCalls.join(',')==='article'",6));
            Thread.sleep(400);
            screenshot("dictionary");
            js("(()=>{const s=document.getElementById('reader-scroll'),t=document.getElementById('reader-summary').firstChild,r=document.createRange();"
                +"r.setStart(t,t.nodeValue.indexOf('Pressure varies'));r.setEnd(t,t.nodeValue.indexOf('Pressure varies')+2);s.scrollTop+=r.getBoundingClientRect().top-s.getBoundingClientRect().top-12})()");
            Thread.sleep(350);
            screenshot("dictionary-quote");
        } finally {
            js("window.Native=qaWordNative;document.getElementById('reader-back').click();document.getElementById('brand').click();ZhiGengUI.renderSnapshot("+fixture()+");true");
        }
    }
    private void englishUi() throws Exception {
        bilingualFixture.put("read",true);
        js("window.preBilingual=window.Native;window.qaBilingual="+bilingualFixture+";window.qaFullCalls=[];"
            +"window.Native={request:(id,a)=>{qaFullCalls.push(a);nativeResult(id,{ok:true,data:{article:qaBilingual}})}};ZhiGengUI.renderSnapshot({items:[{...qaBilingual,sourceText:undefined,translation:undefined,translationTail:undefined,summary:qaBilingual.summary.slice(0,900)}]});document.querySelector('.read-full').click();true");
        try {
            check("bilingual_card_title_and_intro_without_extra_request",awaitJs("document.querySelector('.brief-card .title-translation')?.textContent==='末班车'&&document.getElementById('inline-translate')?.hidden&&document.getElementById('inline-translation-body').textContent.includes('汽笛')",5));
            js("document.getElementById('inline-source-toggle').click();true");
            check("bilingual_card_detail_resolved",js("document.getElementById('inline-source-toggle').getAttribute('aria-expanded')==='true'&&document.getElementById('inline-source-body').textContent.includes('The last evening train')").equals("true"));
            check("bilingual_card_tail_has_translation_once",js("!document.getElementById('inline-tail').hidden&&document.getElementById('inline-tail-body').textContent.endsWith('终点站。')&&document.getElementById('inline-source-body').textContent===qaBilingual.sourceText.slice(qaBilingual.summary.length).trimStart()&&qaFullCalls.join(',')==='article'").equals("true"));
            js("document.querySelector('.card-title').click();true");
            check("bilingual_reader_no_cost_on_reopening",awaitJs("qaFullCalls.join(',')==='article,article'&&!document.getElementById('reader-source').hidden&&document.getElementById('reader-translate').hidden",4));
            js("document.getElementById('reader-source-toggle').click();true");
            check("bilingual_reader_has_full_text",js("document.getElementById('reader-source-body').textContent.includes('The last evening train')").equals("true"));
            check("bilingual_reader_tail_and_translation",js("document.getElementById('reader-tail-body').textContent.endsWith('终点站。')&&!document.getElementById('reader-tail').hidden&&document.getElementById('reader-source-body').textContent.includes('The last evening train')").equals("true"));
        } finally {
            js("window.Native=preBilingual;document.getElementById('reader-back').click();document.getElementById('brand').click();true");
        }
        JSONObject row=englishFixture().put("translation",TRANSLATION).put("translationOf",staticCall("Feeds","id",new Class<?>[]{String.class},EN_BODY)),card=display(row,false),detail=display(row,true);
        js("window.qaENNative=window.Native;window.qaENCalls=[];window.Native={request:(id,action,input)=>{qaENCalls.push(action);window.nativeResult(id,{ok:true,data:{article:"+detail+"}})}};ZhiGengUI.renderSnapshot({items:["+card+"]});true");
        try {
            check("english_feed_preview",js("document.querySelector('.card-summary').textContent.includes('The lamp in the window')&&!document.querySelector('.card-summary').textContent.includes('汽笛')").equals("true"));
            js("document.querySelector('[data-tab=saved]').click();true");
            check("english_saved_preview",js("document.querySelector('.card-summary').textContent.includes('The lamp in the window')").equals("true"));
            js("document.querySelector('.brief-card').click();true");
            check("english_reader_order",awaitJs("document.getElementById('reader-summary').lang==='en'&&document.getElementById('reader-summary').textContent.includes('\\nA distant whistle')&&!document.getElementById('reader-translation').hidden&&document.getElementById('reader-translation-body').textContent.includes('汽笛')&&document.getElementById('reader-summary').getBoundingClientRect().bottom<=document.getElementById('reader-translation').getBoundingClientRect().top",8));
            check("english_no_duplicate_prompt_or_translation_call",js("document.getElementById('reader-source').hidden&&!document.getElementById('reader-source-note')&&qaENCalls.join(',')==='article'").equals("true"));
            screenshot("english-original");
            selectionUi();
        } finally {
            js("window.Native=qaENNative;document.getElementById('reader-back').click();document.getElementById('brand').click();ZhiGengUI.renderSnapshot("+fixture()+");true");
        }
    }
    private JSONObject fixture() throws Exception {
        JSONArray items=new JSONArray();
        for(int i=0;i<9;i++)items.put(new JSONObject().put("id","qa-"+i).put("title","测试简报 "+(i+1)+"：具体变化与阅读体验核验").put("summary","这是一条仅用于版面验收的测试材料，项目组公开编辑器中的角色制作资料，涵盖资源导入、动作修改和导出，开发者可按操作步骤复查流程。").put("sourceText","< img src=\"https://example.com/logo.png\">\n来源：测试来源\n来源独有的正文细节：模拟报道中项目组测试了十二种素材，记录资源导入、动作修改和导出的步骤，并公布运行环境，读者可以依照这些条件复查相应流程。").put("appraisal","1. 公开操作步骤让团队成员能在相同条件下复查制作流程。\n\n2. 保留修改记录可以追踪模型生成结果，后来接手的人少花时间考古。").put("aiPrepared",true).put("source","测试来源").put("source_name","测试来源").put("category","时事").put("published_at","2026-11-30T08:00:00+08:00").put("read",false).put("saved",false).put("url","https://example.com/test"));
        JSONObject settings=new JSONObject().put("zoom",100).put("fitFive",true).put("provider","openai").put("model","gpt-4.1-mini").put("profile","测试偏好").put("morning","08:00").put("evening","20:00").put("notifications",true);
        return new JSONObject().put("items",items).put("settings",settings).put("sources",new JSONArray()).put("keyStatus",new JSONObject().put("openai",false).put("deepseek",false)).put("messages",new JSONArray());
    }
    private void ui() throws Exception {
        Object repo=create("Repository",isolated);JSONObject state=(JSONObject)call(repo,"snapshot",new Class<?>[0]);state.put("items",fixture().getJSONArray("items")).put("migrationV112",new JSONObject()).put("migrationV126",new JSONObject());
        try(FileOutputStream out=new FileOutputStream(new File(isolated.getFilesDir(),"briefs-v1.json"))){out.write(state.toString().getBytes("UTF-8"));}
        repositoryField=type("MainActivity").getDeclaredField("repository");repositoryField.setAccessible(true);originalRepository=repositoryField.get(null);repositoryField.set(null,repo);
        Intent intent=new Intent().setComponent(new ComponentName(target,"cn.zhigeng.brief.MainActivity")).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK);
        activity=startActivitySync(intent);
        runOnMainSync(()->web=findWeb(activity.getWindow().getDecorView()));
        check("main_webview_present",web!=null);
        if(web==null)return;
        final boolean[] policy={false};
        runOnMainSync(()->policy[0]=!web.getSettings().getAllowFileAccess()&&!web.getSettings().getAllowContentAccess()&&web.getSettings().getMixedContentMode()==WebSettings.MIXED_CONTENT_NEVER_ALLOW);
        check("webview_disallows_external_file_access",policy[0]);
        boolean loaded=false;
        for(int i=0;i<45;i++) { if("true".equals(js("!!(window.ZhiGengUI && window.ZhiGengUI.renderSnapshot && window.ZhiGengUI.metrics)"))){loaded=true;break;}Thread.sleep(300); }
        check("bundled_ui_loaded",loaded);if(!loaded)return;
        check("initial_native_snapshot_loaded",awaitJs("document.querySelectorAll('.brief-card').length===9",20));
        check("bundled_wenkai_font_loaded",awaitJs("Array.from(document.fonts).some(f=>f.family.includes('LXGW WenKai GB Screen')&&f.status==='loaded')",15));
        check("reading_font_regular_and_controls_sans",js("['.card-title','.card-summary','#reader-summary','#reader-title'].every(q=>{const s=getComputedStyle(document.querySelector(q));return s.fontFamily.includes('LXGW WenKai GB Screen')&&s.fontWeight==='400'&&s.fontSynthesis==='none'})&&!getComputedStyle(document.querySelector('.card-comments')).fontFamily.includes('WenKai')&&!getComputedStyle(document.querySelector('.card-author')).fontFamily.includes('WenKai')").equals("true"));
        check("local_https_origin",js("location.origin").contains("https://appassets.androidplatform.net"));
        if ("npr".equals(args.getString("mode"))) {nprUi(repo);return;}
        if ("selection".equals(args.getString("mode"))) {englishUi();return;}
        if ("inline".equals(args.getString("mode"))) {inlineUi();return;}
        File dictionary=new File(target.getExternalFilesDir(null),"merriam-121.xml");
        if ("dictionary".equals(args.getString("mode"))) {dictionaryUi(dictionary);return;}
        nativeBoundaryUi();
        js("window.qaCard=document.querySelector('.brief-card');qaCard.querySelector('.card-save').click();true");
        check("bookmark_updates_in_place",awaitJs("qaCard===document.querySelector('.brief-card') && qaCard.querySelector('.card-save').getAttribute('aria-pressed')==='true'",4));
        js("qaCard.click();true");
        check("read_patches_existing_card",awaitJs("qaCard.classList.contains('read')&&qaCard.getAttribute('aria-label').startsWith('已读，')",4));
        js("document.getElementById('reader-save').click();true");
        check("reader_unsave_syncs_list_in_place",awaitJs("qaCard.querySelector('.card-save').getAttribute('aria-pressed')==='false'&&document.getElementById('reader-save').textContent==='收藏 ◇'",4));
        js("document.getElementById('reader-back').click();true");
        check("back_reuses_original_dom_card",js("qaCard===document.querySelector('.brief-card')").equals("true"));
        historyUi();
        incrementalUi();
        if("wheel".equals(args.getString("mode"))){wheelUi();return;}
        if("interaction".equals(args.getString("mode"))){wheelUi();contextMenuUi();return;}
        englishUi();
        inlineUi();
        if (liveSnapshot!=null && dictionary.isFile()) dictionaryUi(dictionary);
        if (liveSnapshot!=null) longBodies(repo);
        if(liveSnapshot!=null){
            JSONArray realRows=new JSONArray(),all=liveSnapshot.getJSONArray("items");for(int i=0;i<all.length();i++)if(!all.getJSONObject(i).getString("id").startsWith("qa-"))realRows.put(all.getJSONObject(i));
            liveSnapshot.put("items",realRows);liveSnapshot.remove("notice");liveSnapshot.getJSONObject("settings").put("zoom",100);
            js("window.ZhiGengUI.renderSnapshot("+liveSnapshot.toString()+");true");Thread.sleep(500);
            check("real_source_preview_contains_live_article",js("!document.querySelector('.brief-card').dataset.id.startsWith('qa-')").equals("true"));screenshot("real-sources");
        }
        js("window.ZhiGengUI.renderSnapshot("+fixture().toString()+");true");Thread.sleep(700);
        double previousTitle=0;
        for(int zoom:new int[]{70,100,130}){
            js("window.ZhiGengUI.setZoom("+zoom+");true");Thread.sleep(400);
            String encoded=js("JSON.stringify(window.ZhiGengUI.metrics())");
            String raw=(String)new JSONTokener(encoded).nextValue();JSONObject metric=new JSONObject(raw);metric.put("requestedZoom",zoom);layouts.put(metric);
            double visible=metric.optDouble("fullyVisibleCount",metric.optDouble("visibleCards",-1));
            check("at_least_five_cards_zoom_"+zoom,visible>=5);
            double title=Double.parseDouble(metric.getString("titleSize").replace("px","").trim());
            check("title_zoom_not_smaller_"+zoom,title>=previousTitle-0.01);previousTitle=title;
            check("card_actions_fit_zoom_"+zoom,js("Array.from(document.querySelectorAll('.brief-card')).slice(0,5).every(c=>{const a=c.querySelector('.card-actions').getBoundingClientRect(),b=c.getBoundingClientRect(),t=c.querySelector('.card-title').getBoundingClientRect(),s=c.querySelector('.card-summary-wrap').getBoundingClientRect();return a.bottom<=b.bottom+0.6&&a.right<=b.right+0.6&&t.bottom<=s.top+0.6&&s.bottom<=a.top+0.6})").equals("true"));
        }
        themeUi();compactUi();inlineCommentsUi();wheelUi();contextMenuUi();
        check("no_zhihu_controls",js("!document.body.textContent.includes('知乎')").equals("true"));
        js("window.ZhiGengUI.setZoom(100);document.getElementById('feed-list').scrollTop=180;true");Thread.sleep(200);
        String anchor=js("(()=>{const l=document.getElementById('feed-list'),top=l.getBoundingClientRect().top;const a=Array.from(l.children).find(n=>n.getBoundingClientRect().bottom>top+2);return JSON.stringify({id:a.dataset.id,offset:a.getBoundingClientRect().top-top})})()");
        js("document.querySelectorAll('.brief-card')[3].click();true");Thread.sleep(300);
        check("reader_contains_summary",awaitJs("document.getElementById('reader-summary').textContent.includes('来源独有')",8));
        check("source_hidden_by_default",js("document.getElementById('reader-source-body').hidden&&document.getElementById('reader-source-toggle').getAttribute('aria-expanded')==='false'").equals("true"));
        js("document.getElementById('reader-source-toggle').click();true");Thread.sleep(150);
        check("source_expands_cleaned_material",js("!document.getElementById('reader-source-body').hidden&&document.getElementById('reader-source-body').textContent.includes('来源独有')&&!document.getElementById('reader-source-body').textContent.includes('logo.png')").equals("true"));
        js("document.getElementById('reader-source-toggle').click();true");
        check("source_collapses_and_regenerate_visible",js("document.getElementById('reader-source-body').hidden&&!document.getElementById('reader-summarize').hidden").equals("true"));
        js("document.getElementById('next').click();true");Thread.sleep(300);
        js("document.getElementById('reader-back').click();true");Thread.sleep(300);
        JSONObject before=new JSONObject((String)new JSONTokener(anchor).nextValue());
        String after=js("(()=>{const l=document.getElementById('feed-list'),n=Array.from(l.children).find(n=>n.dataset.id==='"+before.getString("id")+"');return n.getBoundingClientRect().top-l.getBoundingClientRect().top})()");
        check("reader_returns_to_same_anchor_after_read",Math.abs(before.getDouble("offset")-Double.parseDouble(after))<2);
        check("reader_mark_keeps_article_in_place",js("document.querySelectorAll('.brief-card')[4].dataset.id==='qa-4'").equals("true"));
        js("document.getElementById('feed-list').scrollTop=0;document.getElementById('notice').hidden=true;true");Thread.sleep(100);
        screenshot("reading");
        js("window.ZhiGengUI.renderSnapshot({messages:[{role:'user',content:'测试：以后多看科技与社会新闻。'},{role:'assistant',content:'测试回复：已准备阅读偏好调整建议，可以在这里继续讨论具体文章。'}]});document.getElementById('assistant-open').click();true");Thread.sleep(300);
        check("assistant_message_uses_normal_flow",js("getComputedStyle(document.querySelector('.chat-message.assistant')).position!=='fixed'").equals("true"));
        check("assistant_message_inside_chat_view",js("(()=>{const a=document.querySelector('.chat-message.assistant').getBoundingClientRect(),v=document.getElementById('chat-messages').getBoundingClientRect();return a.bottom>v.top&&a.top<v.bottom&&a.left>=v.left&&a.right<=v.right&&a.width>0})()").equals("true"));
        screenshot("assistant");streamUi();js("document.getElementById('assistant-close').click();true");feedbackUi();
    }
    private static final class HttpFixture extends java.net.HttpURLConnection {
        final int status;final ByteArrayOutputStream written=new ByteArrayOutputStream();
        HttpFixture(int status)throws Exception{super(new java.net.URL("https://example.invalid/fixture"));this.status=status;}
        @Override public void connect(){}
        @Override public void disconnect(){}
        @Override public boolean usingProxy(){return false;}
        @Override public int getResponseCode(){return status;}
        @Override public OutputStream getOutputStream(){return written;}
    }
    private void httpBoundary() throws Exception {
        for(String provider:new String[]{"openai","deepseek"}){
            Constructor<?> ctor=type("AiClient").getDeclaredConstructor(String.class,String.class,String.class);ctor.setAccessible(true);
            String secret="sk-test-only-offline-http";Object ai=ctor.newInstance(provider,secret,"fixture-model");
            for(boolean streaming:new boolean[]{false,true}){
                java.net.HttpURLConnection c=(java.net.HttpURLConnection)call(ai,"connection",new Class<?>[]{boolean.class,boolean.class},false,streaming);
                check(provider+"_shared_connection_"+(streaming?"stream":"json"),!c.getInstanceFollowRedirects()&&c.getConnectTimeout()==15000&&c.getReadTimeout()==90000&&c.getRequestProperty("Accept").equals(streaming?"text/event-stream":"application/json")&&c.getRequestProperty("Content-Type").equals("application/json"));c.disconnect();
            }
            java.net.HttpURLConnection models=(java.net.HttpURLConnection)call(ai,"connection",new Class<?>[]{boolean.class,boolean.class},true,false);
            check(provider+"_models_keep_shorter_timeout",models.getReadTimeout()==25000&&models.getURL().getPath().endsWith("/models"));models.disconnect();
            HttpFixture post=new HttpFixture(200);JSONObject body=new JSONObject().put("message","中文正文");
            staticCall("AiClient","post",new Class<?>[]{java.net.HttpURLConnection.class,JSONObject.class},post,body);
            call(ai,"requireSuccess",new Class<?>[]{java.net.HttpURLConnection.class},post);
            check(provider+"_shared_post_keeps_utf8_json",post.getRequestMethod().equals("POST")&&post.getDoOutput()&&post.written.toString("UTF-8").equals(body.toString()));
            for(int status:new int[]{401,403,404,429,500}){
                boolean rejected=false;try{call(ai,"requireSuccess",new Class<?>[]{java.net.HttpURLConnection.class},new HttpFixture(status));}catch(InvocationTargetException error){String message=error.getCause().getMessage();rejected=message.contains("HTTP "+status)&&!message.contains(secret);}
                check(provider+"_http_"+status+"_rejected_without_secret",rejected);
            }
        }
    }
    private void nativeBoundaryUi()throws Exception {
        js("window.qaBridgeResult=window.nativeResult;window.qaBridgeDelta=window.nativeChatDelta;window.qaBridgeResults={};window.qaBridgeDeltas=0;window.nativeResult=(id,payload)=>{if(id.startsWith('qa-native-'))window.qaBridgeResults[id]=typeof payload==='string'?JSON.parse(payload):payload;else window.qaBridgeResult(id,payload);};window.nativeChatDelta=(id,text)=>{if(id.startsWith('qa-native-'))window.qaBridgeDeltas++;else window.qaBridgeDelta(id,text);};window.Native.request('qa-native-comments','aiComments',JSON.stringify({id:'qa-0'}));window.Native.request('qa-native-unknown','arbitraryOperation',JSON.stringify({action:'chat',message:'测试边界'}));true");
        try {
            check("native_bridge_ai_comments_reaches_repository_without_paid_call",awaitJs("window.qaBridgeResults['qa-native-comments']?.ok===true&&window.qaBridgeResults['qa-native-comments'].data.items.find(x=>x.id==='qa-0').commentsStatus==='disabled'",8));
            check("native_bridge_unknown_action_rejected_without_stream_events",awaitJs("window.qaBridgeResults['qa-native-unknown']?.ok===false&&window.qaBridgeResults['qa-native-unknown'].error==='未知操作'&&window.qaBridgeDeltas===0",3));
        }finally{js("window.nativeResult=window.qaBridgeResult;window.nativeChatDelta=window.qaBridgeDelta;true");}
    }
    private void mouseWheel() throws Exception {mouseWheel(-3);}
    private void mouseWheel(float axis) throws Exception {
        int before=Integer.parseInt(js("(()=>{if(window.qaNativeWheelCount===undefined){window.qaNativeWheelCount=0;document.addEventListener('wheel',e=>{if(e.isTrusted)window.qaNativeWheelCount++},true);}return window.qaNativeWheelCount})()"));
        JSONObject point=new JSONObject((String)new JSONTokener(js("JSON.stringify((()=>{const r=document.getElementById('reader-scroll').getBoundingClientRect();return {x:(r.left+r.right)/2,y:(r.top+r.bottom)/2,width:innerWidth}})())")).nextValue());
        int[] origin=new int[2];runOnMainSync(()->web.getLocationOnScreen(origin));
        float scale=(float)(web.getWidth()/point.getDouble("width"));
        MotionEvent.PointerProperties properties=new MotionEvent.PointerProperties();properties.id=0;properties.toolType=MotionEvent.TOOL_TYPE_MOUSE;
        MotionEvent.PointerCoords coordinates=new MotionEvent.PointerCoords();coordinates.x=origin[0]+(float)point.getDouble("x")*scale;coordinates.y=origin[1]+(float)point.getDouble("y")*scale;coordinates.setAxisValue(MotionEvent.AXIS_VSCROLL,axis);
        long now=SystemClock.uptimeMillis();MotionEvent event=MotionEvent.obtain(now,now,MotionEvent.ACTION_SCROLL,1,new MotionEvent.PointerProperties[]{properties},new MotionEvent.PointerCoords[]{coordinates},0,0,1,1,0,0,InputDevice.SOURCE_MOUSE,0);
        try{if(!getUiAutomation().injectInputEvent(event,true))throw new Exception("Mouse wheel injection failed");}finally{event.recycle();}
        if(!awaitJs("window.qaNativeWheelCount>"+before,3))throw new Exception("Mouse wheel did not reach the WebView");
    }
    private void wheelUi() throws Exception {
        js("document.querySelector('.brief-card').click();true");
        if(!awaitJs("document.getElementById('reader-summary').textContent.includes('来源独有')&&!document.getElementById('reader-summarize').hidden",8))throw new Exception("Wheel fixture article body did not arrive");
        js("window.qaWheelLog=[];window.qaWheelMomentumStayed=false;document.getElementById('reader-scroll').addEventListener('wheel',e=>{const s=document.getElementById('reader-scroll');window.qaWheelLog.push({t:performance.now(),dy:e.deltaY,dx:e.deltaX,mode:e.deltaMode,top:s.scrollTop,height:s.scrollHeight,client:s.clientHeight,target:e.target.tagName})},{capture:true});document.getElementById('reader-scroll').addEventListener('wheel',e=>{if(e.isTrusted&&window.qaArmMomentum&&document.getElementById('reader-position').textContent==='2 / 9'){window.qaArmMomentum=false;const s=document.getElementById('reader-scroll'),top=s.scrollTop;s.scrollTop=s.scrollHeight;s.dispatchEvent(new WheelEvent('wheel',{deltaY:120,bubbles:true,cancelable:true}));window.qaWheelMomentumStayed=document.getElementById('reader-position').textContent==='2 / 9';s.scrollTop=top;}});document.getElementById('reader-summary').textContent='长文测试：保留完整正文，滚动到末尾之后的新手势才进入下一篇。'.repeat(160);document.getElementById('reader-scroll').scrollTop=0;true");
        // The compositor can still have the short article's scroll bounds until the first long-text frame commits.
        CountDownLatch longFrame = new CountDownLatch(1);
        runOnMainSync(() -> web.postVisualStateCallback(System.nanoTime(), new WebView.VisualStateCallback(){
            @Override public void onComplete(long ignored) { web.invalidate(); longFrame.countDown(); }
        }));
        if (!longFrame.await(8,TimeUnit.SECONDS)) throw new Exception("Long fixture did not reach the compositor");
        waitForIdleSync();
        mouseWheel();awaitJs("document.getElementById('reader-scroll').scrollTop>0",2);
        check("mouse_wheel_scrolls_long_article_before_navigation",js("document.getElementById('reader-position').textContent==='1 / 9'&&document.getElementById('reader-scroll').scrollTop>0").equals("true"));
        // Keep the arrival gesture in one renderer task: host/ADB latency is not a mouse pause.
        js("(()=>{const s=document.getElementById('reader-scroll');s.scrollTop=100;s.dispatchEvent(new WheelEvent('wheel',{deltaY:120,bubbles:true,cancelable:true}));s.scrollTop=s.scrollHeight;s.dispatchEvent(new WheelEvent('wheel',{deltaY:120,bubbles:true,cancelable:true}));})()");
        check("wheel_reaching_bottom_keeps_current_article",js("document.getElementById('reader-position').textContent==='1 / 9'").equals("true"));
        js("window.qaArmMomentum=true;true");Thread.sleep(360);mouseWheel();awaitJs("document.getElementById('reader-position').textContent==='2 / 9'",2);
        wheelEvidence=new JSONObject((String)new JSONTokener(js("JSON.stringify({position:document.getElementById('reader-position').textContent,scrollTop:document.getElementById('reader-scroll').scrollTop,events:window.qaWheelLog})")).nextValue());
        check("fresh_bottom_mouse_wheel_opens_next_article",js("document.getElementById('reader-position').textContent==='2 / 9'&&document.getElementById('reader-scroll').scrollTop===0").equals("true"));
        check("wheel_momentum_cannot_skip_another_article",js("window.qaWheelMomentumStayed&&document.getElementById('reader-position').textContent==='2 / 9'").equals("true"));
        js("document.getElementById('next').click();true");awaitJs("document.getElementById('reader-position').textContent==='3 / 9'",2);Thread.sleep(650);
        js("(()=>{document.getElementById('reader-summary').textContent='上滚长文测试：到达顶部的当前手势继续阅读，新的向上滚轮才返回上一篇。'.repeat(160);const s=document.getElementById('reader-scroll');s.scrollTop=100;s.dispatchEvent(new WheelEvent('wheel',{deltaY:-120,bubbles:true,cancelable:true}));s.scrollTop=0;s.dispatchEvent(new WheelEvent('wheel',{deltaY:-120,bubbles:true,cancelable:true}));})()");
        check("wheel_reaching_top_keeps_current_article",js("document.getElementById('reader-position').textContent==='3 / 9'").equals("true"));
        js("window.qaUpMomentum=false;window.qaArmUp=true;document.getElementById('reader-scroll').addEventListener('wheel',e=>{if(e.isTrusted&&e.deltaY<0&&window.qaArmUp&&document.getElementById('reader-position').textContent==='2 / 9'){window.qaArmUp=false;document.getElementById('reader-scroll').dispatchEvent(new WheelEvent('wheel',{deltaY:-3000,bubbles:true,cancelable:true}));window.qaUpMomentum=document.getElementById('reader-position').textContent==='2 / 9';}});true");
        Thread.sleep(360);mouseWheel(3);awaitJs("document.getElementById('reader-position').textContent==='2 / 9'",2);
        check("fresh_top_mouse_wheel_opens_previous_article",js("document.getElementById('reader-position').textContent==='2 / 9'&&document.getElementById('reader-scroll').scrollTop===0").equals("true"));
        check("upward_wheel_momentum_cannot_skip_another_article",js("window.qaUpMomentum").equals("true"));
        js("document.getElementById('reader-discuss').click();true");Thread.sleep(650);mouseWheel();
        check("assistant_mouse_wheel_does_not_navigate_reader",js("document.getElementById('reader-position').textContent==='2 / 9'&&!document.getElementById('assistant').hidden").equals("true"));
        js("document.getElementById('assistant-close').click();for(let i=0;i<7;i++)document.getElementById('next').click();true");Thread.sleep(350);
        js("document.getElementById('reader-scroll').scrollTop=document.getElementById('reader-scroll').scrollHeight;true");Thread.sleep(650);mouseWheel();
        check("last_article_mouse_wheel_does_not_wrap",js("document.getElementById('reader-position').textContent==='9 / 9'").equals("true"));
        js("document.getElementById('reader-back').click();document.querySelector('.brief-card').click();true");Thread.sleep(650);
        wheelEvidence.put("firstBefore",js("document.getElementById('reader-position').textContent"));mouseWheel(3);
        wheelEvidence.put("firstAfter",js("document.getElementById('reader-position').textContent"));
        check("first_article_mouse_wheel_does_not_wrap",js("document.getElementById('reader-position').textContent==='1 / 9'").equals("true"));
        js("document.getElementById('reader-back').click();true");Thread.sleep(160);
    }
    private void mouseRightClick() throws Exception {
        JSONObject point=new JSONObject((String)new JSONTokener(js("JSON.stringify((()=>{const r=document.getElementById('brand').getBoundingClientRect();return {x:(r.left+r.right)/2,y:(r.top+r.bottom)/2,width:innerWidth}})())")).nextValue());
        int[] origin=new int[2];runOnMainSync(()->web.getLocationOnScreen(origin));float scale=(float)(web.getWidth()/point.getDouble("width"));
        MotionEvent.PointerProperties properties=new MotionEvent.PointerProperties();properties.id=0;properties.toolType=MotionEvent.TOOL_TYPE_MOUSE;
        MotionEvent.PointerCoords coordinates=new MotionEvent.PointerCoords();coordinates.x=origin[0]+(float)point.getDouble("x")*scale;coordinates.y=origin[1]+(float)point.getDouble("y")*scale;
        long now=SystemClock.uptimeMillis();
        Method setActionButton=MotionEvent.class.getDeclaredMethod("setActionButton",int.class);setActionButton.setAccessible(true);
        for(int action:new int[]{MotionEvent.ACTION_HOVER_ENTER,MotionEvent.ACTION_HOVER_MOVE,MotionEvent.ACTION_DOWN,MotionEvent.ACTION_BUTTON_PRESS,MotionEvent.ACTION_BUTTON_RELEASE,MotionEvent.ACTION_UP}){
            boolean down=action==MotionEvent.ACTION_BUTTON_PRESS||action==MotionEvent.ACTION_DOWN;coordinates.pressure=down?1:0;
            MotionEvent event=MotionEvent.obtain(now,SystemClock.uptimeMillis(),action,1,new MotionEvent.PointerProperties[]{properties},new MotionEvent.PointerCoords[]{coordinates},0,down?MotionEvent.BUTTON_SECONDARY:0,1,1,0,0,InputDevice.SOURCE_MOUSE,0);
            if(action==MotionEvent.ACTION_BUTTON_PRESS||action==MotionEvent.ACTION_BUTTON_RELEASE)setActionButton.invoke(event,MotionEvent.BUTTON_SECONDARY);
            try{if(!getUiAutomation().injectInputEvent(event,true))throw new Exception("Mouse right button injection failed: "+action);}finally{event.recycle();}
        }
    }
    private void contextMenuUi() throws Exception {
        String installed=js("(()=>{window.qaContextNative=window.Native;window.qaContextCalls=[];window.qaContextState="+fixture().toString()+";window.Native={request:(id,action,args)=>{const p=JSON.parse(args);window.qaContextCalls.push({id,action,args:p});if(action==='fetch'||(action==='mark'&&window.qaDelayMark))return;if(action==='mark'){const row=window.qaContextState.items.find(x=>x.id===p.id);Object.assign(row,p);}window.nativeResult(id,{ok:true,data:action==='article'?{article:window.qaContextState.items.find(x=>x.id===p.id)}:window.qaContextState});}};return true})()");
        check("context_menu_test_boundary_installed",installed.equals("true"));
        try{
            js("window.qaContextEvents=[];['pointerdown','pointerup','mousedown','mouseup','contextmenu'].forEach(type=>document.addEventListener(type,e=>window.qaContextEvents.push({type:e.type,button:e.button,pointer:e.pointerType||'',target:e.target.tagName}),true));document.getElementById('notice').hidden=true;true");mouseRightClick();
            check("native_right_click_opens_common_menu",awaitJs("document.getElementById('tools-dialog').open",2));
            contextEvents=new JSONArray((String)new JSONTokener(js("JSON.stringify(window.qaContextEvents)")).nextValue());
            check("menu_open_has_zero_network_and_refresh_first",js("window.qaContextCalls.length===0&&document.querySelector('.menu-actions').firstElementChild.id==='menu-refresh'&&document.getElementById('menu-fetch').textContent.includes('10')&&document.getElementById('card-menu').hidden").equals("true"));
            for(String dest:new String[]{"home","saved","sources","settings"}){
                js("document.querySelector('[data-page="+dest+"]').click();document.querySelector('.masthead').dispatchEvent(new MouseEvent('contextmenu',{bubbles:true,cancelable:true,button:2}));true");
                check("global_menu_available_on_"+dest,js("document.getElementById('tools-dialog').open&&document.getElementById('card-menu').hidden&&window.qaContextCalls.length===0").equals("true"));
            }
            js("document.getElementById('tools-close').click();window.qaPasswordMenu=new MouseEvent('contextmenu',{bubbles:true,cancelable:true,button:2});document.getElementById('api-key').dispatchEvent(window.qaPasswordMenu);true");
            check("password_context_menu_keeps_native_editing",js("!window.qaPasswordMenu.defaultPrevented&&!document.getElementById('tools-dialog').open&&window.qaContextCalls.length===0").equals("true"));
            js("(()=>{const selection=getSelection(),range=document.createRange();range.selectNodeContents(document.querySelector('#settings-page h1'));selection.removeAllRanges();selection.addRange(range);window.qaSelectionMenu=new MouseEvent('contextmenu',{bubbles:true,cancelable:true,button:2});document.querySelector('#settings-page h1').dispatchEvent(window.qaSelectionMenu)})()");
            check("selected_text_retains_native_copy_menu",js("!window.qaSelectionMenu.defaultPrevented&&!document.getElementById('tools-dialog').open&&window.qaContextCalls.length===0").equals("true"));
            js("getSelection().removeAllRanges();document.getElementById('tools-open').click();document.querySelector('[data-page=home]').click();document.querySelectorAll('.brief-card')[2].dispatchEvent(new MouseEvent('contextmenu',{bubbles:true,cancelable:true,button:2}));true");
            check("card_context_resolves_real_target_without_requests",js("document.getElementById('tools-dialog').open&&!document.getElementById('card-menu').hidden&&document.getElementById('card-menu-title').textContent.includes('3')&&window.qaContextCalls.length===0").equals("true"));
            js("document.getElementById('card-menu-save').click();true");Thread.sleep(80);
            check("context_collection_targets_pointer_article",js("window.qaContextCalls.length===1&&window.qaContextCalls[0].action==='mark'&&window.qaContextCalls[0].args.id==='qa-2'").equals("true"));
            check("context_collection_uses_saved_state_without_success_mark",js("document.getElementById('card-menu-save').textContent==='取消收藏'&&!document.getElementById('card-menu-save').classList.contains('is-success')").equals("true"));
            js("window.qaDelayMark=true;document.getElementById('card-menu-save').click();window.qaDelayedMark=window.qaContextCalls.slice(-1)[0];document.getElementById('tools-close').click();document.querySelectorAll('.brief-card')[1].dispatchEvent(new MouseEvent('contextmenu',{bubbles:true,cancelable:true,button:2}));window.qaDelayMark=false;window.nativeResult(window.qaDelayedMark.id,{ok:true,data:window.qaContextState});true");Thread.sleep(80);
            check("late_collection_reply_cannot_mark_new_menu_target_success",js("document.getElementById('card-menu-title').textContent.includes('2')&&document.getElementById('card-menu-save').textContent==='收藏简报'&&!document.getElementById('card-menu-save').disabled&&!document.getElementById('card-menu-save').classList.contains('is-success')&&!document.getElementById('card-menu-save').classList.contains('is-busy')").equals("true"));
            js("window.qaContextCalls=[];document.getElementById('menu-fetch').click();window.qaSpin=id=>getComputedStyle(document.getElementById(id),'::before').transform;true");
            Thread.sleep(90);
            String firstHeader=js("qaSpin('fetch')");Thread.sleep(130);
            check("refresh_ring_rotates_on_visible_header",!firstHeader.equals("\"none\"")&&!firstHeader.equals(js("qaSpin('fetch')")));
            js("document.getElementById('tools-open').click();true");Thread.sleep(90);
            String firstButton=js("qaSpin('menu-fetch')");Thread.sleep(130);
            check("refresh_ring_rotates_in_open_menu",!firstButton.equals("\"none\"")&&!firstButton.equals(js("qaSpin('menu-fetch')")));
            check("context_refresh_runs_once_and_disables_during_work",js("window.qaContextCalls.length===1&&window.qaContextCalls[0].action==='fetch'&&document.getElementById('fetch').disabled").equals("true"));
            js("document.getElementById('fetch').click();window.nativeResult(window.qaContextCalls[0].id,{ok:true,data:window.qaContextState});true");Thread.sleep(80);
            check("refresh_ring_stops_on_success",js("qaSpin('fetch')==='none'&&qaSpin('menu-fetch')==='none'").equals("true"));
            check("context_refresh_finishes_without_success_notice",js("window.qaContextCalls.length===1&&!document.getElementById('fetch').disabled&&document.getElementById('notice').hidden").equals("true"));
            js("document.getElementById('tools-close').click();document.querySelectorAll('.brief-card')[1].click();true");Thread.sleep(80);
            js("window.qaContextCalls=[];document.getElementById('reader-summary').dispatchEvent(new MouseEvent('contextmenu',{bubbles:true,cancelable:true,button:2}));true");
            check("reader_context_has_current_article_navigation",js("document.getElementById('tools-dialog').open&&!document.getElementById('menu-back').hidden&&!document.getElementById('menu-previous').disabled&&!document.getElementById('menu-next').disabled&&document.getElementById('card-menu-title').textContent.includes('2')&&window.qaContextCalls.length===0").equals("true"));
            if("phone360".equals(args.getString("label")))screenshot("common-menu");
            js("document.getElementById('card-menu-delete').click();document.getElementById('confirm-cancel').click();true");
            check("context_delete_retains_confirmation_and_cancel",js("window.qaContextCalls.length===0&&!document.getElementById('confirm-dialog').open").equals("true"));
            js("document.getElementById('reader-discuss').click();document.getElementById('chat-messages').dispatchEvent(new MouseEvent('contextmenu',{bubbles:true,cancelable:true,button:2}));true");
            check("assistant_context_opens_same_global_menu",js("document.getElementById('tools-dialog').open&&window.qaContextCalls.length===0").equals("true"));
        }finally{
            js("window.Native=window.qaContextNative;delete window.qaContextNative;document.getElementById('tools-close').click();document.getElementById('assistant-close').click();if(document.getElementById('reader-page').classList.contains('active'))document.getElementById('reader-back').click();true");
        }
    }
    private void compactUi() throws Exception {
        selectTheme("plain");
        check("white_compact_feed_without_persistent_tools",js("getComputedStyle(document.body).backgroundColor==='rgb(255, 255, 255)'&&document.querySelector('.masthead').getBoundingClientRect().height<=(innerWidth<586?70:40)&&!document.getElementById('tools-dialog').open&&!document.querySelector('.bottom-nav')").equals("true"));
        check("regular_title_blue_action_author_summary",js("getComputedStyle(document.querySelector('.card-title')).fontWeight==='400'&&getComputedStyle(document.querySelector('.card-title')).fontFamily.includes('LXGW WenKai GB Screen')&&getComputedStyle(document.querySelector('.card-primary')).backgroundColor==='rgb(231, 240, 255)'&&document.querySelector('.card-author').textContent==='测试来源：'&&document.querySelector('.read-full').textContent==='阅读全文⌄'").equals("true"));
        check("no_fabricated_votes_or_remote_images",js("!document.getElementById('feed-list').textContent.includes('赞同')&&!document.querySelector('#feed-list img')&&Array.from(document.querySelectorAll('.card-actions button:not(.card-comments)')).every(a=>!/[0-9]/.test(a.textContent))").equals("true"));
        js("document.querySelector('.card-primary').click();true");
        check("card_collection_click_saves_without_opening_reader",awaitJs("document.getElementById('feed-page').classList.contains('active')&&document.querySelector('.card-primary').getAttribute('aria-pressed')==='true'",10));
        js("document.querySelector('.card-primary').click();true");
        check("card_collection_can_be_removed",awaitJs("document.querySelector('.card-primary').getAttribute('aria-pressed')==='false'",10));
        js("document.querySelector('.card-more').click();true");
        check("card_more_opens_actual_actions",js("document.getElementById('tools-dialog').open&&!document.getElementById('card-menu').hidden&&document.getElementById('card-menu-read').textContent==='阅读全文'&&!document.getElementById('card-menu-original').disabled").equals("true"));
        js("window.onNativeBack();document.getElementById('tools-open').click();true");
        check("tools_menu_reveals_preserved_controls",js("document.getElementById('tools-dialog').open&&document.querySelectorAll('.tool-nav button').length===4&&document.getElementById('zoom').getBoundingClientRect().width>0&&document.getElementById('assistant-open').getBoundingClientRect().height>0&&document.getElementById('fetch').textContent.includes('10')").equals("true"));
        screenshot("tools");
        js("document.querySelector('[data-page=sources]').click();true");
        check("source_screen_reachable_from_collapsed_menu",js("document.getElementById('sources-page').classList.contains('active')&&!document.getElementById('tools-dialog').open").equals("true"));
        JSONArray currentSources=request(create("Repository",isolated),"snapshot",new JSONObject()).getJSONArray("sources");
        js("window.ZhiGengUI.renderSnapshot({sources:"+currentSources+"});document.querySelector('#sources-filter').value='2026-12';document.querySelector('#sources-filter').dispatchEvent(new Event('change'));true");
        check("expansion_filter_matches_current_catalogue",js("document.querySelectorAll('.source-row').length==="+additions(currentSources).length()+"&&document.querySelector('#sources-filter').selectedOptions[0].textContent==='本次新增'").equals("true"));
        if("phone360".equals(args.getString("label"))) {Thread.sleep(230);screenshot("new-feeds");}
        js("document.querySelector('#sources-filter').value='';true");
        JSONArray demoSources=new JSONArray().put(new JSONObject().put("name","GitHub · 近期高星项目").put("type","github").put("enabled",true).put("category","个人发展").put("url","https://github.com/trending")).put(new JSONObject().put("name","测试报纸").put("category","时事").put("enabled",false));
        js("window.ZhiGengUI.renderSnapshot({sources:"+demoSources+"});const search=document.querySelector('#sources-search');search.value='GitHub';search.dispatchEvent(new Event('input'));true");
        check("sources_search_finds_github_and_shows_criteria",js("document.querySelectorAll('.source-row').length===1&&document.getElementById('sources-list').textContent.includes('100星')&&document.getElementById('sources-count').textContent.includes('1 / 2')").equals("true"));
        js("document.querySelector('#sources-search').value='';document.querySelector('#sources-filter').value='disabled';document.querySelector('#sources-filter').dispatchEvent(new Event('change'));true");
        check("sources_disabled_filter_excludes_github",js("document.querySelectorAll('.source-row').length===1&&document.querySelector('.source-row').textContent.includes('测试报纸')").equals("true"));
        js("window.ZhiGengUI.renderSnapshot({sources:[{name:'Stories',category:'兴趣探索',reading:'stories',enabled:true},{name:'Everyday English',category:'个人发展',reading:'english',enabled:true}]});true");
        for (String group : new String[]{"english","stories"}) {
            js("document.querySelector('#sources-filter').value='"+group+"';document.querySelector('#sources-filter').dispatchEvent(new Event('change'));true");
            check("source_filter_"+group,js("document.querySelectorAll('.source-row').length===1&&document.querySelector('.source-row').textContent.includes(document.querySelector('#sources-filter').selectedOptions[0].textContent)").equals("true"));
        }
        js("document.querySelector('#sources-filter').value='';document.querySelector('#sources-filter').dispatchEvent(new Event('change'));true");
        js("document.getElementById('tools-open').click();document.querySelector('[data-page=settings]').click();true");
        js("document.getElementById('english').checked=false;document.getElementById('stories').checked=true;true");
        check("preferences_and_models_preserved",js("document.getElementById('settings-page').classList.contains('active')&&document.getElementById('provider').options.length===2&&document.getElementById('save-key').getBoundingClientRect().height>0").equals("true"));
        js("document.getElementById('notice').hidden=true;document.querySelector('.save-preferences').click();true");
        check("settings_success_uses_button_feedback_without_notice",awaitJs("document.querySelector('.save-preferences').classList.contains('is-success')&&document.getElementById('notice').hidden",10));
        js("document.getElementById('tools-open').click();document.querySelector('[data-page=home]').click();true");
        js("document.querySelector('[data-tab=settings]').click();true");
        check("reading_switches_roundtrip",js("!document.getElementById('english').checked&&document.getElementById('stories').checked").equals("true"));
        js("document.getElementById('brand').click();true");
        Intent share=(Intent)staticCall("MainActivity","shareIntent",new Class<?>[]{JSONObject.class},new JSONObject().put("title","测试简报").put("url","https://example.com/test"));
        check("native_share_uses_system_text_intent",share.getAction().equals(Intent.ACTION_SEND)&&share.getType().equals("text/plain")&&share.getStringExtra(Intent.EXTRA_TEXT).equals("测试简报\nhttps://example.com/test"));
        boolean rejected=false;try{staticCall("MainActivity","shareIntent",new Class<?>[]{JSONObject.class},new JSONObject().put("url","javascript:alert(1)"));}catch(InvocationTargetException expected){rejected=true;}check("share_rejects_non_web_links",rejected);
        String installed=js("(()=>{window.qaActionNative=window.Native;window.qaActionCalls=[];window.qaActionState="+fixture().toString()+";window.qaActionBridge={request:(id,a,args)=>{window.qaActionCalls.push(a);window.nativeResult(id,{ok:true,data:a==='article'?{article:window.qaActionState.items[0]}:window.qaActionState})}};window.Native=window.qaActionBridge;return window.Native===window.qaActionBridge})()");
        check("compact_actions_test_boundary_installed",installed.equals("true"));
        if(installed.equals("true"))try{
            js("document.querySelector('.card-share').click();true");Thread.sleep(100);
            check("share_button_dispatches_without_card_navigation",js("window.qaActionCalls.includes('share')&&document.getElementById('feed-page').classList.contains('active')").equals("true"));
            js("document.querySelector('.card-comments').click();true");Thread.sleep(100);
            check("comments_button_expands_inline_without_requests",js("!window.qaActionCalls.includes('comments')&&!window.qaActionCalls.includes('aiComments')&&document.getElementById('feed-page').classList.contains('active')&&!document.querySelector('.inline-comments').hidden").equals("true"));
            js("document.querySelector('.card-comments').click();true");Thread.sleep(80);
        }finally{js("window.Native=window.qaActionNative;delete window.qaActionNative;true");}
        selectTheme("desk");
    }
    private void inlineCommentsUi() throws Exception {
        String five="1.【交接有据可查】流程记录能够让交接的成员定位每个步骤。\n\n2.【复现从环境开始】公开环境配置让复现实验有共同基础。\n\n3.【流程变成分工】模块划分让团队清楚各自承担的工作。\n\n4.【工具之间的桥】导出规范帮助不同工具交换制作资源。\n\n5.【全员考古的成本】留住过程让返工少一点全员考古的乐趣。";
        JSONObject data=fixture();JSONObject item=data.getJSONArray("items").getJSONObject(0);
        item.put("appraisal",five).put("appraisalGeneratedAt","2026-12-01T10:00:00Z").put("aiRecommendation","荐读测试：了解团队如何用过程记录降低交接成本。").put("comments",new JSONArray().put(new JSONObject().put("author","真实评论测试作者").put("text","来源评论测试内容：保留具体讨论内容和链接。").put("createdAt","2026-12-02T10:00:00Z").put("url","https://example.com/comment/1").put("source","B站")));
        js("document.getElementById('reader-back').click();window.ZhiGengUI.renderSnapshot("+data+");window.qaInlineFixture="+data+";window.qaCommentNative=window.Native;window.qaCommentCalls=[];window.qaCommentPending=[];window.Native={request:(id,action,args)=>{if(action==='article'||action==='mark'){window.nativeResult(id,{ok:true,data:action==='article'?{article:window.qaInlineFixture.items[0]}:window.qaInlineFixture});return;}window.qaCommentCalls.push(action);window.qaCommentPending.push({id,action,args});}};true");
        try {
            js("(()=>{const t=performance.now();document.querySelector('.card-comments').click();window.qaInlineLatency=performance.now()-t;})()");
            check("comments_open_synchronously_under_120ms",js("window.qaInlineLatency<120&&!document.querySelector('.inline-comments').hidden").equals("true"));
            check("inline_count_excludes_recommendation",js("document.querySelector('.card-comments').getAttribute('aria-label')==='收起评论 6'&&document.querySelector('.card-comments .comment-count').textContent==='6'").equals("true"));
            check("cached_five_comments_without_legacy_recommendation",js("document.getElementById('feed-page').classList.contains('active')&&document.querySelectorAll('.inline-comments .ai-comment').length===5&&!document.querySelector('.inline-comments').textContent.includes('荐读测试')&&!document.querySelector('.comment-recommendation')&&window.qaCommentCalls.length===0").equals("true"));
            check("concrete_angle_titles_with_ai_metadata",js("document.querySelector('.inline-comments .comment-author').textContent==='交接有据可查'&&document.querySelector('.inline-comments .comment-meta').textContent.includes('AI')&&!document.querySelector('.inline-comments').textContent.includes('AI评议')").equals("true"));
            check("comment_font_regular_with_sans_metadata",js("['.inline-comments .comment-author','.inline-comments .comment-text'].every(q=>{const s=getComputedStyle(document.querySelector(q));return s.fontFamily.includes('LXGW WenKai GB Screen')&&s.fontWeight==='400'&&s.fontSynthesis==='none'})&&!getComputedStyle(document.querySelector('.inline-comments .comment-meta')).fontFamily.includes('WenKai')").equals("true"));
            check("real_comments_keep_author_platform_link_below_ai",js("document.querySelector('.inline-comments').textContent.includes('真实评论测试作者')&&document.querySelector('.inline-comments').textContent.includes('B站')&&document.querySelector('.inline-comments .text-button')!==null").equals("true"));
            js("document.querySelector('.card-comments').click();true");
            check("comments_close_synchronously_without_fetch",js("document.querySelector('.inline-comments').hidden&&window.qaCommentCalls.length===0").equals("true"));
            js("document.querySelector('.brief-card').click();true");Thread.sleep(60);
            js("window.qaReaderBeforeComments=document.getElementById('reader-scroll').scrollTop;document.getElementById('reader-comments-load').click();true");
            check("reader_comment_count_matches_visible_rows",js("document.getElementById('reader-comments-load').textContent==='收起评论 6'").equals("true"));
            check("reader_omits_legacy_recommendation",js("!document.getElementById('reader-comments').textContent.includes('荐读测试')&&!document.querySelector('#reader-comments .comment-recommendation')").equals("true"));
            check("reader_comments_use_compact_independent_panel_without_requests",js("document.getElementById('reader-page').classList.contains('active')&&!document.getElementById('comments-section').hidden&&getComputedStyle(document.getElementById('comments-section')).position==='fixed'&&document.querySelector('#reader-comments .comments-heading').textContent==='6 条评论'&&getComputedStyle(document.querySelector('#reader-comments .comment-scroll')).overflowY==='auto'&&window.qaCommentCalls.length===0").equals("true"));
            js("document.querySelectorAll('#reader-comments .comment-sort button')[1].click();true");
            check("latest_comment_order_uses_actual_timestamps",js("document.querySelector('#reader-comments .comment-author').textContent==='真实评论测试作者'&&document.querySelectorAll('#reader-comments .comment-sort button')[1].getAttribute('aria-pressed')==='true'&&window.qaCommentCalls.length===0").equals("true"));
            js("document.querySelector('#reader-comments .comment-sort button').click();true");
            if("phone360".equals(args.getString("label"))){Thread.sleep(70);screenshot("inline-comments-fixture");}
            js("window.qaCommentsTitle=document.getElementById('reader-title').textContent;document.querySelector('#reader-comments .comment-text').textContent+=' 独立评论滚动验收材料。'.repeat(500);document.querySelector('#reader-comments .comment-scroll').scrollTop=100;true");
            mouseWheel(-3);Thread.sleep(120);
            check("comment_panel_native_wheel_scrolls_only_comments",js("document.querySelector('#reader-comments .comment-scroll').scrollTop>100&&document.getElementById('reader-title').textContent===window.qaCommentsTitle&&document.getElementById('reader-scroll').scrollTop===window.qaReaderBeforeComments").equals("true"));
            js("const s=document.querySelector('#reader-comments .comment-scroll');s.scrollTop=s.scrollHeight;true");Thread.sleep(650);mouseWheel(-3);Thread.sleep(90);
            check("comment_panel_bottom_does_not_turn_article",js("document.getElementById('reader-title').textContent===window.qaCommentsTitle&&document.getElementById('reader-scroll').scrollTop===window.qaReaderBeforeComments").equals("true"));
            js("document.querySelector('#reader-comments .comment-scroll').scrollTop=0;true");Thread.sleep(650);mouseWheel(3);Thread.sleep(90);
            check("comment_panel_top_does_not_turn_article",js("document.getElementById('reader-title').textContent===window.qaCommentsTitle&&document.getElementById('reader-scroll').scrollTop===window.qaReaderBeforeComments").equals("true"));
            js("document.querySelector('#reader-comments .comment-close').click();true");
            check("closing_reader_comments_restores_prior_scroll",awaitJs("document.getElementById('comments-section').hidden&&Math.abs(document.getElementById('reader-scroll').scrollTop-window.qaReaderBeforeComments)<1",2));
            js("document.getElementById('reader-back').click();true");Thread.sleep(40);
            data.getJSONArray("items").getJSONObject(0).remove("aiRecommendation");data.getJSONArray("items").getJSONObject(0).put("appraisal","1. 旧缓存评议保留具体制作和团队协作的线索。");
            js("window.ZhiGengUI.renderSnapshot("+data+");document.querySelector('.card-comments').click();document.querySelector('.card-comments').click();document.querySelector('.card-comments').click();true");
            check("old_incomplete_cache_open_never_generates_or_fetches",js("window.qaCommentCalls.length===0&&document.querySelector('.inline-comments').textContent.includes('旧缓存评议')").equals("true"));
            js("document.querySelector('.inline-comments .comment-refresh').click();document.querySelector('.inline-comments .comment-refresh').click();true");
            check("repeated_comments_click_has_one_public_request",js("window.qaCommentCalls.filter(x=>x==='comments').length===1&&window.qaCommentCalls.filter(x=>x==='aiComments').length===0").equals("true"));
            data.getJSONArray("items").getJSONObject(0).getJSONArray("comments").put(new JSONObject().put("author","另一位来源作者").put("text","第二条刚返回的来源评论。").put("url","https://example.com/comment/2"));
            js("window.nativeResult(window.qaCommentPending[0].id,{ok:true,data:"+data+"});true");Thread.sleep(50);
            check("async_public_comment_count_updates_in_place",js("document.querySelector('.card-comments .comment-count').textContent==='3'").equals("true"));
            check("public_comments_need_no_model",js("document.querySelector('.inline-comments').textContent.includes('真实评论测试作者')&&!window.qaCommentCalls.includes('aiComments')").equals("true"));
            js("document.querySelector('.inline-comments .comment-generate').click();true");
            data.getJSONArray("items").getJSONObject(0).put("appraisal",five).put("aiRecommendation","新返回的荐读不计数量");
            js("document.querySelector('.card-comments').click();window.nativeResult(window.qaCommentPending[1].id,{ok:true,data:"+data+"});true");Thread.sleep(50);
            check("late_ai_count_updates_closed_panel",js("document.querySelector('.card-comments .comment-count').textContent==='7'").equals("true"));
            check("late_comment_result_does_not_reopen_closed_panel",js("document.querySelector('.inline-comments').hidden").equals("true"));
        }finally{js("window.Native=window.qaCommentNative;delete window.qaCommentNative;window.ZhiGengUI.renderSnapshot("+fixture()+");true");}
        JSONObject numbered=fixture();JSONObject first=numbered.getJSONArray("items").getJSONObject(0);
        first.put("appraisal","").put("aiRecommendation","荐读不能当作评论计数").put("comments",new JSONArray()).put("saved",true);
        js("window.ZhiGengUI.renderSnapshot("+numbered+");true");
        check("no_cached_comments_show_zero_without_fetch",js("document.querySelector('.card-comments .comment-count').textContent==='0'").equals("true"));
        first.put("appraisal","1. 不同成员能够沿制作记录查找流程。\n\n2. 不同成员能够沿制作记录查找流程。\n\n3. 原始环境参数帮助外部读者复现实验。");
        JSONObject publicRow=new JSONObject().put("author","测试作者").put("text","一条有效的来源评论").put("url","https://example.com/reply/1");
        first.put("comments",new JSONArray().put(publicRow).put(new JSONObject(publicRow.toString())).put(new JSONObject().put("text","   ")).put(new JSONObject().put("text",new JSONObject())));
        js("window.ZhiGengUI.renderSnapshot("+numbered+");true");
        check("duplicate_ai_and_invalid_public_comments_not_counted",js("document.querySelector('.card-comments .comment-count').textContent==='3'").equals("true"));
        first.put("appraisal","1.【交接中的记录】不同成员能够沿制作记录查找具体流程。\n\n2.【近似改写标题】不同成员能够沿制作记录查找具体流程啊。\n\n3.【投资与实验成本】公开环境帮助实验复现。\n1.5亿元投入分配到三组不同实验。");
        js("window.ZhiGengUI.renderSnapshot("+numbered+");document.querySelector('.card-comments').click();true");
        check("comment_number_filters_near_duplicates_and_keeps_decimal_body",js("document.querySelector('.card-comments .comment-count').textContent==='3'&&document.querySelectorAll('.inline-comments .ai-comment').length===2&&document.querySelector('.inline-comments').textContent.includes('1.5亿元')").equals("true"));
        js("document.querySelector('.card-comments').click();true");
        js("document.getElementById('tools-open').click();document.querySelector('[data-page=saved]').click();true");
        check("saved_list_uses_same_comment_number",js("document.querySelector('.card-comments .comment-count').textContent==='3'").equals("true"));
        js("document.getElementById('tools-open').click();document.querySelector('[data-page=home]').click();window.ZhiGengUI.setZoom(130);true");
        check("comment_number_visible_inside_narrow_action_row",js("(()=>{const n=document.querySelector('.comment-count'),b=document.querySelector('.brief-card').getBoundingClientRect(),r=n.getBoundingClientRect();return r.width>0&&r.height>0&&r.right<=b.right+.6&&r.bottom<=b.bottom+.6})()").equals("true"));
        if("small320".equals(args.getString("label")))screenshot("comment-count-small-fixture");
        js("window.ZhiGengUI.setZoom(100);window.ZhiGengUI.renderSnapshot("+fixture()+");true");
    }
    private void selectTheme(String theme)throws Exception {
        js("document.getElementById('theme-select').value='"+theme+"';document.getElementById('theme-select').dispatchEvent(new Event('change'));true");
        if(!awaitJs("document.documentElement.dataset.theme==='"+theme+"'&&document.getElementById('theme-status').className==='state-success'",10))throw new Exception("Theme did not persist: "+theme);
    }
    private void themeUi() throws Exception {
        js("document.getElementById('notice').hidden=true;true");
        for(String theme:new String[]{"desk","sky","stars","plain"}){
            js("document.getElementById('feed-list').scrollTop=30;window.qaThemeNode=document.querySelector('.brief-card');window.qaThemeTop=document.getElementById('feed-list').scrollTop;document.getElementById('tools-open').click();true");
            selectTheme(theme);
            if(Build.VERSION.SDK_INT>=30){
                int[] appearance={-1};runOnMainSync(()->appearance[0]=activity.getWindow().getInsetsController().getSystemBarsAppearance());
                int mask=WindowInsetsController.APPEARANCE_LIGHT_STATUS_BARS|WindowInsetsController.APPEARANCE_LIGHT_NAVIGATION_BARS;
                check(theme+"_native_system_bars_match_contrast",(appearance[0]&mask)==(theme.equals("stars")?0:mask));
            }
            check(theme+"_switch_keeps_nodes_and_position",js("window.qaThemeNode===document.querySelector('.brief-card')&&Math.abs(document.getElementById('feed-list').scrollTop-window.qaThemeTop)<1").equals("true"));
            check(theme+"_is_saved_locally_without_success_notice",js("localStorage.getItem('zhigeng-theme')==='"+theme+"'&&document.getElementById('notice').hidden").equals("true"));
            String contrast="(()=>{const rgb=s=>s.match(/[0-9.]+/g).slice(0,3).map(Number),lum=c=>c.map(v=>{v/=255;return v<=.04045?v/12.92:((v+.055)/1.055)**2.4}).reduce((a,v,i)=>a+v*[.2126,.7152,.0722][i],0),ratio=(a,b)=>(Math.max(lum(a),lum(b))+.05)/(Math.min(lum(a),lum(b))+.05),menu=getComputedStyle(document.getElementById('tools-dialog')),input=getComputedStyle(document.getElementById('theme-select'));return ratio(rgb(menu.color),rgb(menu.backgroundColor))>=7&&ratio(rgb(input.color),rgb(input.backgroundColor))>=7})()";
            check(theme+"_menu_and_form_high_contrast",js(contrast).equals("true"));
            js("byTestId('fetch').classList.add('is-error');true");
            check(theme+"_fetch_error_high_contrast",js(contrast.replace("'theme-select'", "'fetch'").replace(">=7})()", ">=4.5})()")).equals("true"));
            js("byTestId('fetch').classList.remove('is-error');true");
            if("phone360".equals(args.getString("label")))screenshot("theme-menu-"+theme);
            js("document.getElementById('tools-close').click();document.getElementById('feed-list').scrollTop=0;true");Thread.sleep(100);
            check(theme+"_retains_five_or_more_cards",js("window.ZhiGengUI.metrics().fullyVisibleCount>=5").equals("true"));
            check(theme+"_local_backdrop_matches_selection",js("(getComputedStyle(document.getElementById('app')).backgroundImage==='none')==="+(theme.equals("plain")?"true":"false")).equals("true"));
            if("phone360".equals(args.getString("label")))screenshot("theme-"+theme);
            if(theme.equals("stars")){
                js("document.querySelector('.brief-card').click();true");
                check("theme_reader_waits_for_native_short_material",awaitJs("document.getElementById('reader-summary').textContent.includes('来源独有')&&!document.getElementById('reader-summarize').hidden",8));
                js("document.getElementById('reader-scroll').scrollTop=100;window.qaReaderNode=document.getElementById('reader-summary');window.qaReaderTop=document.getElementById('reader-scroll').scrollTop;true");
                selectTheme("sky");
                check("theme_switch_keeps_reader_node_and_position",js("document.getElementById('reader-summary')===window.qaReaderNode&&Math.abs(document.getElementById('reader-scroll').scrollTop-window.qaReaderTop)<1").equals("true"));selectTheme("stars");
                check("stars_reader_uses_light_text",js("getComputedStyle(document.getElementById('reader-summary')).color==='rgb(240, 244, 255)'").equals("true"));
                if("phone360".equals(args.getString("label")))screenshot("theme-reader-stars");
                js("document.getElementById('reader-discuss').click();true");
                check("stars_assistant_uses_dark_surface",js("getComputedStyle(document.getElementById('assistant')).backgroundColor==='rgb(16, 29, 52)'").equals("true"));
                if("phone360".equals(args.getString("label")))screenshot("theme-assistant-stars");
                js("document.getElementById('assistant-close').click();document.getElementById('reader-back').click();true");Thread.sleep(180);
            }
        }
        check("theme_assets_stay_local",js("performance.getEntriesByType('resource').every(r=>r.name.startsWith(location.origin))").equals("true"));
        selectTheme("desk");
    }
    private void streamUi() throws Exception {
        // Test-only native boundary substitute: no network request or credential can leave the emulator.
        String installed=js("(()=>{window.qaOriginalNative=window.Native;window.qaCalls=[];window.qaBridge={request:(id,action,args)=>window.qaCalls.push({id,action,args})};window.Native=window.qaBridge;return window.Native===window.qaBridge})()");
        check("stream_ui_test_bridge_installed",installed.equals("true"));if(!installed.equals("true"))return;
        try {
            js("document.getElementById('chat-input').value='解释这个变化';document.getElementById('chat-form').dispatchEvent(new Event('submit',{cancelable:true}));true");
            check("chat_user_visible_before_network",js("document.getElementById('chat-messages').textContent.includes('解释这个变化')&&document.getElementById('chat-status').textContent.includes('等待当前任务')&&document.getElementById('chat-send').disabled").equals("true"));
            js("window.qaId=window.qaCalls.find(x=>x.action==='chat').id;window.nativeChatDelta(window.qaId,'第一段已到达，后续内容还在生成。');true");Thread.sleep(120);
            check("stream_visible_before_final_native_result",js("document.querySelector('.chat-stream-text').textContent==='第一段已到达，后续内容还在生成。'&&document.getElementById('chat-send').disabled&&document.getElementById('preference-proposal').hidden").equals("true"));
            js("window.qaStreamNode=document.querySelector('.chat-stream');document.getElementById('theme-select').value='stars';document.getElementById('theme-select').dispatchEvent(new Event('change'));true");
            check("theme_switch_during_stream_is_immediate_without_rebuild",js("document.documentElement.dataset.theme==='stars'&&window.qaStreamNode===document.querySelector('.chat-stream')&&document.getElementById('chat-send').disabled&&document.getElementById('theme-status').className==='state-busy'").equals("true"));
            js("window.qaThemeRequest=window.qaCalls.filter(x=>x.action==='saveSettings').slice(-1)[0].id;window.nativeResult(window.qaThemeRequest,{ok:true,data:{notice:'偏好已保存'}});true");Thread.sleep(100);
            check("theme_save_does_not_finish_stream",js("document.getElementById('theme-status').className==='state-success'&&document.getElementById('chat-send').disabled&&window.qaStreamNode===document.querySelector('.chat-stream')").equals("true"));
            screenshot("streaming");
            js("window.nativeChatDelta(window.qaId,'第一段已到达，后续内容还在生成。'+('后续段落。\\n').repeat(180));true");Thread.sleep(120);
            js("document.getElementById('chat-messages').scrollTop=0;window.nativeChatDelta(window.qaId,'第一段已到达，后续内容还在生成。'+('后续段落。\\n').repeat(181));true");Thread.sleep(120);
            check("stream_does_not_pull_reader_to_bottom",js("document.getElementById('chat-messages').scrollTop<2").equals("true"));
            js("window.nativeResult(window.qaId,{ok:true,data:{messages:[{role:'user',content:'解释这个变化'},{role:'assistant',content:'完整回复。'}]}});true");Thread.sleep(120);
            check("final_reply_replaces_preview_without_duplicate",js("!document.querySelector('.chat-stream')&&document.querySelectorAll('.chat-message.assistant').length===1&&document.getElementById('chat-messages').textContent.includes('完整回复。')&&!document.getElementById('chat-send').disabled").equals("true"));
            js("window.nativeChatDelta(window.qaId,'迟到的旧请求');true");Thread.sleep(80);
            check("late_deltas_ignored_after_completion",js("!document.getElementById('chat-messages').textContent.includes('迟到的旧请求')").equals("true"));
            js("document.getElementById('chat-input').value='第二个问题';document.getElementById('chat-form').dispatchEvent(new Event('submit',{cancelable:true}));window.qaSecond=window.qaCalls.filter(x=>x.action==='chat').slice(-1)[0].id;window.nativeChatDelta(window.qaSecond,'连接断开前已显示的内容');true");Thread.sleep(100);
            js("window.nativeResult(window.qaSecond,{ok:false,error:'测试连接中断'});true");Thread.sleep(120);
            check("interrupted_partial_visible_and_retry_enabled",js("document.getElementById('chat-messages').textContent.includes('连接断开前已显示的内容')&&document.getElementById('chat-messages').textContent.includes('回复中断，未保存')&&!document.getElementById('chat-send').disabled&&document.getElementById('chat-input').value==='第二个问题'").equals("true"));
            js("window.nativeChatDelta(window.qaSecond,'中断后的迟到片段');true");Thread.sleep(80);
            check("late_interrupted_delta_ignored",js("!document.getElementById('chat-messages').textContent.includes('中断后的迟到片段')").equals("true"));
            js("window.qaHistory=Array.from({length:20},(_,i)=>({role:i%2?'assistant':'user',content:'第'+i+'条历史消息。'.repeat(15)}));window.ZhiGengUI.renderSnapshot({messages:window.qaHistory});document.getElementById('chat-input').value='保持阅读位置';document.getElementById('chat-form').dispatchEvent(new Event('submit',{cancelable:true}));window.qaThird=window.qaCalls.filter(x=>x.action==='chat').slice(-1)[0].id;document.getElementById('chat-messages').scrollTop=120;window.nativeChatDelta(window.qaThird,'新的片段');true");Thread.sleep(120);
            js("window.nativeResult(window.qaThird,{ok:true,data:{messages:[...window.qaHistory,{role:'user',content:'保持阅读位置'},{role:'assistant',content:'完成后的回复'}]}});true");Thread.sleep(120);
            check("final_redraw_preserves_mid_history_scroll",js("Math.abs(document.getElementById('chat-messages').scrollTop-120)<2").equals("true"));
            js("document.getElementById('assistant-close').click();document.getElementById('assistant-open').click();true");Thread.sleep(120);
            check("reopening_chat_preserves_mid_history_scroll",js("Math.abs(document.getElementById('chat-messages').scrollTop-120)<2").equals("true"));
        } finally {js("window.Native=window.qaOriginalNative;delete window.qaOriginalNative;document.getElementById('chat-input').value='';true");selectTheme("desk");}
    }
    private void historyUi() throws Exception {
        js("window.byTestId=id=>document.getElementById(id);window.qaClicks=[];window.qaBridge=window.Native;window.Native={request:(...a)=>{qaClicks.push(a[1]);qaBridge.request(...a)}};byTestId('tools-open').click();byTestId('clear-history').click();true");
        try {
            check("history_dialog_is_explicit",js("byTestId('confirm-dialog').open&&byTestId('confirm-message').textContent.includes('收藏')").equals("true"));
            js("byTestId('confirm-cancel').click();true");
            check("cancel_history_sends_nothing",js("!qaClicks.length&&document.querySelectorAll('.brief-card').length===9").equals("true"));
            js("byTestId('tools-open').click();byTestId('clear-history').click();byTestId('confirm-ok').click();true");
            check("native_clear_no_auto_fetch",awaitJs("!byTestId('feed-empty').hidden&&!byTestId('undo-history').hidden&&qaClicks.join()==='clearHistory'",5));
            js("byTestId('tools-open').click();byTestId('undo-history').click();byTestId('confirm-ok').click();true");
            check("native_restore_recovers_history",awaitJs("document.querySelectorAll('.brief-card').length===9&&byTestId('undo-history').hidden&&qaClicks.join()==='clearHistory,restoreHistory'",5));
        } finally {js("window.Native=qaBridge;true");}
    }
    private void incrementalUi() throws Exception {
        check("responsive_header_direct_controls",js("(()=>{const els=[...document.querySelectorAll('.masthead button,.masthead select')];return els.length===10&&els.every(node=>{const r=node.getBoundingClientRect();return r.left>=0&&r.right<=innerWidth&&r.height>=24&&r.width>=26&&r.bottom<=byTestId('main').getBoundingClientRect().top+1})&&byTestId('fetch').textContent.includes('10')&&byTestId('refresh').textContent==='刷新'})()").equals("true"));
        js("byTestId('feed-filter').value='read';byTestId('feed-filter').dispatchEvent(new Event('change'));true");
        check("header_read_filter_works",js("document.querySelectorAll('.brief-card').length===1&&document.querySelector('.brief-card').dataset.id==='qa-0'").equals("true"));
        js("byTestId('brand').click();document.querySelector('[data-tab=saved]').click();true");
        check("header_saved_opens",js("window.ZhiGengUI.metrics().page==='saved'").equals("true"));
        js("document.querySelector('[data-tab=sources]').click();true");
        check("header_sources_opens",js("byTestId('sources-page').classList.contains('active')").equals("true"));
        js("document.querySelector('[data-tab=settings]').click();true");
        check("reading_switches_default_on",js("['english','stories'].every(id=>byTestId(id).checked && byTestId(id).offsetWidth>0)").equals("true"));
        check("header_preferences_opens",js("byTestId('settings-page').classList.contains('active')").equals("true"));
        check("visible_ai_entry_on_small_screen",js("(()=>{const b=document.getElementById('ai-settings'),r=b.getBoundingClientRect();return r.left>=0&&r.right<=innerWidth&&r.width>36&&r.height>=22&&b.textContent.includes('AI')})()").equals("true"));
        js("document.getElementById('ai-settings').click();true");
        check("ai_entry_reveals_provider_model_and_key",js("(()=>{const p=document.getElementById('provider').getBoundingClientRect();return p.top>=0&&p.bottom<innerHeight&&['model','api-key','save-key','load-models'].every(id=>document.getElementById(id).offsetWidth>0)})()").equals("true"));
        js("window.qaSavedModel=document.getElementById('model').value;document.getElementById('model').value='draft-model';document.getElementById('ai-settings').click();true");
        check("ai_entry_retains_unsaved_draft",js("document.getElementById('model').value==='draft-model'").equals("true"));
        js("document.getElementById('model').value=qaSavedModel;document.getElementById('brand').click();window.qaBase="+fixture()+";window.ZhiGengUI.renderSnapshot(qaBase);window.qaOriginalBridge=window.Native;window.qaList=document.getElementById('feed-list');window.qaMake=(id)=>({...qaBase.items[0],id,title:'新增简报 '+id,read:true});window.Native={request:(id,action,input)=>{if(action==='fetch')window.qaRefresh=id;else window.nativeResult(id,{ok:true,data:{article:qaMake(JSON.parse(input).id)}})}};document.getElementById('fetch').click();window.qaFirst=qaMake('first');window.nativeBrief(qaRefresh,JSON.stringify(qaFirst));true");
        try {
            check("first_card_visible_while_refresh_pending",js("qaList.firstElementChild.dataset.id==='first'&&qaList.children.length===10&&document.getElementById('fetch').getAttribute('aria-busy')==='true'").equals("true"));
            js("nativeBrief(qaRefresh,qaFirst);nativeBrief('unrelated',qaMake('ignore'));nativeBrief(qaRefresh,{...qaMake('draft'),pendingBrief:true});qaList.scrollTop=110;window.qaAnchor=qaList.children[1];window.qaTop=qaAnchor.getBoundingClientRect().top;nativeBrief(qaRefresh,qaMake('second'));true");
            check("stream_deduplicates_and_keeps_anchor",js("qaList.children.length===11&&qaList.firstElementChild.dataset.id==='second'&&Math.abs(qaAnchor.getBoundingClientRect().top-qaTop)<2").equals("true"));
            js("qaList.firstElementChild.click();nativeBrief(qaRefresh,qaMake('third'));nativeResult(qaRefresh,{ok:true,data:{items:[qaMake('third'),qaMake('second'),qaFirst,...qaBase.items]}});true");
            check("reader_unchanged_while_next_card_arrives",js("document.getElementById('reader-page').classList.contains('active')&&document.getElementById('reader-title').textContent.includes('second')").equals("true"));
            js("document.getElementById('reader-back').click();nativeBrief(qaRefresh,qaMake('late'));true");
            check("completed_stream_order_keeps_history",js("qaList.children.length===12&&Array.from(qaList.children).slice(0,4).map(n=>n.dataset.id).join(',')==='third,second,first,qa-0'").equals("true"));
            js("document.getElementById('fetch').click();nativeBrief(qaRefresh,qaMake('kept'));nativeResult(qaRefresh,{ok:false,error:'模拟刷新中断'});true");
            check("failed_refresh_keeps_first_delivery",js("qaList.firstElementChild.dataset.id==='kept'&&qaList.children.length===13&&!document.getElementById('fetch').disabled").equals("true"));
            js("window.qaShuffleCalls=[];window.Native={request:(id,action,args)=>qaShuffleCalls.push({id,action,args:JSON.parse(args)})};window.qaPrev=qaList.firstElementChild;window.qaClock=performance.now();byTestId('refresh').click();window.qaShuffleMs=performance.now()-qaClock;true");
            check("refresh_immediate_before_local_save_and_no_network",js("qaList.firstElementChild!==qaPrev&&qaList.contains(qaPrev)&&qaShuffleCalls.length===1&&qaShuffleCalls[0].action==='shuffle'&&qaShuffleCalls[0].args.ids[0]===qaList.firstElementChild.dataset.id").equals("true"));
            js("nativeResult(qaShuffleCalls[0].id,{ok:true,data:{count:13}});window.qaPrev=qaList.firstElementChild;byTestId('tools-open').click();byTestId('menu-refresh').click();true");
            check("menu_refresh_local_only",js("qaList.firstElementChild!==qaPrev&&qaShuffleCalls.length===2&&qaShuffleCalls[1].action==='shuffle'&&!byTestId('tools-dialog').open").equals("true"));
            js("nativeResult(qaShuffleCalls[1].id,{ok:true,data:{count:13}});window.ZhiGengUI.renderSnapshot({items:[]});true");
        } finally {
            js("window.Native=qaOriginalBridge;document.getElementById('notice').hidden=true;window.ZhiGengUI.renderSnapshot(qaBase);qaList.scrollTop=0;true");
        }
    }
    private void feedbackUi() throws Exception {
        js("document.getElementById('tools-open').click();document.querySelector('[data-page=settings]').click();document.getElementById('notice').hidden=true;true");
        String installed=js("(()=>{window.qaFeedbackNative=window.Native;window.qaFeedbackCalls=[];window.qaFeedbackBridge={request:(id,action,args)=>window.qaFeedbackCalls.push({id,action,args})};window.Native=window.qaFeedbackBridge;return window.Native===window.qaFeedbackBridge})()");
        check("feedback_test_boundary_installed",installed.equals("true"));if(!installed.equals("true"))return;
        try{
            // Freeze only the transient badge's expiry so a delayed instrumentation round-trip
            // cannot race the 1.8 second display window. Request timers are tested separately.
            js("window.qaFeedbackTimer=window.setTimeout;window.qaOriginalTimer=(fn,ms,...args)=>ms===1800?0:qaFeedbackTimer(fn,ms,...args);window.qaRpcTimers=[];window.setTimeout=(fn,ms,...args)=>{if(ms>=180000){window.qaRpcTimers.push({fn,ms});return 990000+window.qaRpcTimers.length;}return window.qaOriginalTimer(fn,ms,...args)};document.getElementById('fetch').click();true");
            check("refresh_has_thirty_minute_bounded_budget",js("window.qaRpcTimers.some(t=>t.ms===1800000)").equals("true"));
            js("window.qaRpcTimers.filter(t=>t.ms<=180001).forEach(t=>t.fn());document.getElementById('fetch').click();true");Thread.sleep(50);
            check("slow_refresh_retains_busy_and_prevents_duplicate_queue",js("document.getElementById('fetch').classList.contains('is-busy')&&window.qaFeedbackCalls.filter(c=>c.action==='fetch').length===1").equals("true"));
            js("window.setTimeout=window.qaOriginalTimer;window.nativeResult(window.qaFeedbackCalls.slice(-1)[0].id,{ok:true,data:{notice:'新增10条简报'}});true");Thread.sleep(100);
            check("slow_refresh_late_completion_is_received",js("document.getElementById('fetch').classList.contains('is-success')&&!document.getElementById('fetch').classList.contains('is-busy')").equals("true"));
            js("document.getElementById('fetch').click();true");
            js("window.nativeResult(window.qaFeedbackCalls.slice(-1)[0].id,{ok:true,data:{notice:'正文与评论生成失败，本次未发布'}});true");Thread.sleep(150);
            check("refresh_ring_stops_on_error",js("getComputedStyle(document.getElementById('menu-fetch'),'::before').transform==='none'&&getComputedStyle(document.getElementById('fetch'),'::before').transform==='none'").equals("true"));
            check("failed_generation_refresh_has_error_state",js("document.getElementById('fetch').classList.contains('is-error')&&!document.getElementById('fetch').classList.contains('is-success')").equals("true"));
            js("document.getElementById('notice').hidden=true;true");
            js("document.getElementById('settings-form').dispatchEvent(new Event('submit',{cancelable:true}));true");
            check("save_button_waits_for_native_success",js("document.querySelector('.save-preferences').classList.contains('is-busy')&&!document.querySelector('.save-preferences').classList.contains('is-success')&&document.getElementById('notice').hidden").equals("true"));
            js("window.nativeResult(window.qaFeedbackCalls.slice(-1)[0].id,{ok:true,data:{notice:'偏好已保存'}});true");Thread.sleep(100);
            check("completed_save_is_check_without_success_popup",js("document.querySelector('.save-preferences').classList.contains('is-success')&&document.getElementById('notice').hidden").equals("true"));
            js("document.getElementById('settings-form').dispatchEvent(new Event('submit',{cancelable:true}));window.nativeResult(window.qaFeedbackCalls.slice(-1)[0].id,{ok:false,error:'测试：保存失败'});true");Thread.sleep(100);
            check("failed_save_is_red_with_short_error",js("document.querySelector('.save-preferences').classList.contains('is-error')&&!document.querySelector('.save-preferences').classList.contains('is-success')&&!document.getElementById('notice').hidden&&document.getElementById('notice').textContent.includes('保存失败')").equals("true"));
            js("window.qaBeforeCancel=window.qaFeedbackCalls.length;document.getElementById('delete-key').click();document.getElementById('confirm-cancel').click();true");Thread.sleep(80);
            check("cancel_delete_does_not_request_or_show_success",js("window.qaFeedbackCalls.length===window.qaBeforeCancel&&!document.getElementById('delete-key').classList.contains('is-success')").equals("true"));
            js("document.getElementById('notice').hidden=true;document.getElementById('load-models').click();true");
            check("model_loading_has_visible_busy_state",js("document.getElementById('load-models').classList.contains('is-busy')&&document.getElementById('model-status').textContent.includes('正在读取')").equals("true"));
            js("window.nativeResult(window.qaFeedbackCalls.slice(-1)[0].id,{ok:true,data:{models:['fixture-model']}});true");Thread.sleep(100);
            check("model_success_keeps_result_list_without_popup",js("document.getElementById('model-picker').options.length===1&&document.getElementById('load-models').classList.contains('is-success')&&document.getElementById('notice').hidden").equals("true"));
            js("['偏好已保存','密钥已安全保存','简报已删除','来源已添加','来源已更新','阅读偏好已更新'].forEach(notice=>window.ZhiGengUI.renderSnapshot({notice}));true");
            check("routine_success_notices_are_silent",js("document.getElementById('notice').hidden").equals("true"));
            js("window.ZhiGengUI.renderSnapshot({notice:'新增 0 条简报 · 1 个来源暂不可用'});true");
            check("actual_source_failure_notice_remains_visible",js("!document.getElementById('notice').hidden&&document.getElementById('notice').textContent.includes('暂不可用')").equals("true"));
        }finally{js("if(window.qaFeedbackTimer)window.setTimeout=window.qaFeedbackTimer;window.Native=window.qaFeedbackNative;delete window.qaFeedbackNative;document.getElementById('notice').hidden=true;document.getElementById('tools-open').click();document.querySelector('[data-page=home]').click();true");}
    }
    private void screenshot(String prefix) throws Exception {
        String label=args.getString("label","default").replaceAll("[^a-zA-Z0-9_-]","");
        File dir=target.getExternalFilesDir(null);dir.mkdirs();
        CountDownLatch visual=new CountDownLatch(1);
        runOnMainSync(()->web.postVisualStateCallback(System.nanoTime(),new WebView.VisualStateCallback(){@Override public void onComplete(long id){web.invalidate();visual.countDown();}}));
        if(!visual.await(8,TimeUnit.SECONDS))throw new Exception("WebView frame not ready");
        waitForIdleSync();Thread.sleep(150);
        Bitmap screen=getUiAutomation().takeScreenshot();
        if(screen!=null){try(FileOutputStream stream=new FileOutputStream(new File(dir,prefix+"-"+label+".png"))){screen.compress(Bitmap.CompressFormat.PNG,100,stream);}screen.recycle();}
    }
    private JSONObject readingBenchmark() throws Exception {
        keys();
        Object repo=create("Repository",isolated);
        File file=new File(isolated.getFilesDir(),"briefs-v1.json");
        String saved=readFile(file);
        try {
            JSONObject seed=(JSONObject)call(repo,"defaults",new Class<?>[0]);
            staticCall("PublicSources","install",new Class<?>[]{JSONObject.class,android.content.res.AssetManager.class},seed,target.getAssets());
            JSONArray rows=seed.getJSONArray("items");
            for(int i=0;i<100;i++) {
                JSONObject row=cleanupGood("item-"+i,1200).put("read",false).put("saved",false);
                StringBuilder text=new StringBuilder();
                for(int n=0;n<25;n++)text.append("项目").append(i).append("的第").append(n).append("轮测试在三种设备运行，分别记录资源导入、动作修改和导出各步骤的耗时，公开了具体方法和数据。\n");
                rows.put(row.put("summary",text.toString()));
            }
            writeFile(file,seed.toString());
            JSONObject metrics=new JSONObject().put("items",rows.length()).put("sources",seed.getJSONArray("sources").length()).put("fileBytes",file.length());
            for(String action:new String[]{"snapshot","mark","article"}) {
                JSONArray samples=new JSONArray();
                int bytes=0;
                for(int i=0;i<6;i++) {
                    JSONObject input=new JSONObject().put("id","item-"+i).put("read",true);
                    long t=SystemClock.elapsedRealtimeNanos();
                    JSONObject response=request(repo,action,input);
                    byte[] encoded=response.toString().getBytes("UTF-8");
                    double ms=(SystemClock.elapsedRealtimeNanos()-t)/1e6;
                    if(i>0)samples.put(ms);
                    bytes=encoded.length;
                    if(action.equals("snapshot")&&response.getJSONArray("items").length()!=rows.length())throw new Exception("Benchmark fixture not visible");
                }
                metrics.put(action,new JSONObject().put("ms",samples).put("bytes",bytes));
            }
            check("marks_persisted",byId(new JSONObject(readFile(file)).getJSONArray("items"),"item-5").getBoolean("read"));
            return metrics;
        } finally { writeFile(file,saved); }
    }
    private JSONObject acquisitionBenchmark() throws Exception {
        keys();
        File file = new File(isolated.getFilesDir(), "briefs-v1.json");
        String saved = readFile(file);
        try {
            Object repo = create("Repository",isolated);
            JSONObject fresh = (JSONObject)call(repo,"defaults",new Class<?>[0]);
            writeFile(file, fresh.toString());
            JSONObject start = request(repo,"snapshot",new JSONObject());
            JSONArray deliveries = new JSONArray();
            long begin = System.nanoTime();
            Consumer<String> onDelivery = row -> deliveries.put(TimeUnit.NANOSECONDS.toMillis(System.nanoTime() - begin));
            String action = target.getPackageManager().getPackageInfo(target.getPackageName(),0).versionName.equals("1.15.0") ? "refresh" : "fetch";
            JSONObject end = (JSONObject)call(repo, "request", new Class<?>[]{String.class, JSONObject.class, Consumer.class},action,new JSONObject(),onDelivery);
            long finish = TimeUnit.NANOSECONDS.toMillis(System.nanoTime() - begin);
            check("benchmark_clean_free_sources",start.getJSONArray("items").length()==0&&!start.getJSONObject("keyStatus").getBoolean("openai"));
            check("benchmark_ten_deliveries", deliveries.length()==10&&end.getJSONArray("items").length()==10);
            return new JSONObject().put("deliveryMs",deliveries).put("totalMs",finish).put("sourceCount",start.getJSONArray("sources").length());
        } finally { writeFile(file,saved); }
    }
    private JSONArray additions(JSONArray catalogue) throws Exception {
        JSONArray result=new JSONArray();
        for (int i=0;i<catalogue.length();i++) {
            JSONObject source=catalogue.getJSONObject(i);
            if ("2026-12".equals(source.optString("added"))) result.put(source);
        }
        return result;
    }
    private JSONArray expansionProbe(boolean external) throws Exception {
        JSONArray list=external ? new JSONArray(readFile(new File(target.getExternalFilesDir(null),"expansion-probe.json"))) :
                additions(readCatalogue("public_sources.json"));
        JSONArray evidence=new JSONArray();
        ExecutorService pool=Executors.newFixedThreadPool(6);
        java.util.List<Future<JSONObject>> jobs=new java.util.ArrayList<>();
        try {
            for (int i=0;i<list.length();i++) {
                JSONObject source=list.getJSONObject(i).put("id","qa-extra-"+i).put("type","rss");
                jobs.add(pool.submit(()->{
                    JSONObject result=new JSONObject().put("name",source.optString("name")).put("url",source.getString("url")).put("category",source.optString("category"));
                    for(int attempt=1;attempt<=2;attempt++) {
                        result.put("attempts",attempt);
                        try {
                            JSONArray rows=(JSONArray)staticCall("Feeds","fetch",new Class<?>[]{JSONObject.class},source);
                            result.put("count",rows.length());
                            if(rows.length()==0) continue;
                            JSONObject story=rows.getJSONObject(0);
                            result.put("rssCharacters",staticCall("MaterialCleaner","characters",new Class<?>[]{String.class},story.getString("sourceText")));
                            staticCall("ReadingText","completePage",new Class<?>[]{JSONObject.class},story);
                            result.put("title",story.getString("title")).put("articleUrl",story.optString("url"))
                                .put("characters",staticCall("MaterialCleaner","characters",new Class<?>[]{String.class},story.getString("sourceText")))
                                .put("scope",story.optString("sourceScope")).put("pageText",story.optBoolean("pageText"))
                                .put("valid",staticCall("MaterialCleaner","isConcrete",new Class<?>[]{JSONObject.class},story));
                            result.remove("error");
                            break;
                        } catch(Exception error) {result.put("error",String.valueOf(error.getCause()));}
                    }
                    return result;
                }));
            }
            for (Future<JSONObject> job:jobs) {
                JSONObject result=job.get();
                evidence.put(result);
                check("public_extra_readable_"+evidence.length(),result.optBoolean("valid") && result.optInt("count")>0);
            }
        } finally {pool.shutdownNow();}
        check("public_extra_has_sources",evidence.length()>0);
        return evidence;
    }
    private JSONObject expandedDelivery() throws Exception {
        keys();
        File db=new File(isolated.getFilesDir(),"briefs-v1.json");
        String previous=readFile(db);
        try {
            Object repo=create("Repository",isolated);
            JSONObject state=(JSONObject)call(repo,"defaults",new Class<?>[0]);
            staticCall("PublicSources","install",new Class<?>[]{JSONObject.class,android.content.res.AssetManager.class},state,target.getAssets());
            JSONArray sources=state.getJSONArray("sources"), selected=additions(sources);
            java.util.Set<String> ids=new java.util.HashSet<>();
            for (int i=0;i<sources.length();i++) {
                JSONObject source=sources.getJSONObject(i);
                if ("2026-12".equals(source.optString("added"))) ids.add(source.getString("id"));
                else source.put("enabled",false);
            }
            writeFile(db,state.toString());
            JSONObject snapshot=request(repo,"fetch",new JSONObject());
            JSONArray items=snapshot.getJSONArray("items"), names=new JSONArray();
            boolean onlyNew=true;
            for (int i=0;i<items.length();i++) {
                JSONObject item=items.getJSONObject(i);
                onlyNew&=ids.contains(item.getString("sourceId"))&&item.optString("summary").length()>0&&!item.optBoolean("pendingBrief");
                names.put(item.getString("source"));
            }
            check("extra_only_fetch_publishes_new_articles",onlyNew&&items.length()>0&&items.length()<=10);
            return new JSONObject().put("enabled",selected.length()).put("names",names).put("count",items.length());
        } finally {writeFile(db,previous);}
    }
    private JSONArray readingProbe() throws Exception {
        JSONArray catalogue=readCatalogue("reading_sources.json"), evidence=new JSONArray();
        ExecutorService pool=Executors.newFixedThreadPool(6);
        java.util.List<Future<JSONObject>> jobs=new java.util.ArrayList<>();
        boolean english=false, stories=false;
        try {
            for(int i=0; i<catalogue.length();i++) {
                JSONObject source=catalogue.getJSONObject(i).put("id","qa-feed-"+i);
                jobs.add(pool.submit(()-> {
                    JSONObject result=new JSONObject().put("name",source.getString("name")).put("url",source.getString("url")).put("reading",source.getString("reading"));
                    try {
                        JSONArray items=(JSONArray)staticCall("Feeds","fetch",new Class<?>[]{JSONObject.class},source);
                        result.put("count",items.length());
                        if(items.length()>0){
                            JSONObject first=items.getJSONObject(0);
                            result.put("title",first.optString("title")).put("characters",staticCall("MaterialCleaner","characters",new Class<?>[]{String.class},first.getString("sourceText"))).put("pageText",first.optBoolean("pageText"));
                        }
                    } catch(Exception error) {result.put("error",String.valueOf(error.getCause()));}
                    return result;
                }));
            }
            for(Future<JSONObject> job : jobs) {
                JSONObject sample=job.get();
                evidence.put(sample);
                if(sample.optInt("count")>0) {
                    check("reading_body_"+evidence.length(),sample.getInt("characters")>=200);
                    if ("english".equals(sample.getString("reading"))) english=true; else stories=true;
                }
            }
        } finally {pool.shutdownNow();}
        check("new_english_and_story_sources_readable",english && stories);
        return evidence;
    }
    @Override public void onStart() {
        target=getTargetContext();JSONObject report=new JSONObject();
        try { String mode=args.getString("mode","");if(mode.equals("expansion")||mode.equals("probe")) {
            report.put("expansion",expansionProbe(mode.equals("probe")));
            if (mode.equals("expansion")) report.put("extraDelivery",expandedDelivery());
        } else if(mode.equals("reading")){report.put("readingProbe",readingProbe());}else if(mode.equals("acquisition")){report.put("performance",acquisitionBenchmark());}else if(mode.equals("benchmark")){report.put("performance",readingBenchmark());}else if(mode.startsWith("upgrade_")){upgrade(mode.equals("upgrade_seed"));}else{keys();cleanupData();data();themeData();streams();schedule();ui();} } catch(Throwable error) { failures++;try{report.put("error",error.toString()).put("cause",String.valueOf(error.getCause()));}catch(Exception ignored){} }
        finally {if(repositoryField!=null)try{repositoryField.set(null,originalRepository);}catch(Exception ignored){}}
        try {
            report.put("checks",checks).put("layouts",layouts).put("failures",failures).put("sdk",Build.VERSION.SDK_INT).put("version",target.getPackageManager().getPackageInfo(target.getPackageName(),0).versionName).put("emulator",Build.FINGERPRINT.contains("generic")||Build.HARDWARE.contains("ranchu")||Build.HARDWARE.contains("goldfish"));
            if(networkEvidence!=null)report.put("network",networkEvidence);
            if(nprEvidence!=null)report.put("npr",nprEvidence);
            if(upgradeEvidence!=null)report.put("upgrade",upgradeEvidence);
            if(wheelEvidence!=null)report.put("mouseWheel",wheelEvidence);
            if(contextEvents!=null)report.put("contextEvents",contextEvents);
            if(web!=null)report.put("shuffleMs",new JSONTokener(js("window.qaShuffleMs||0")).nextValue()).put("inlineClickMilliseconds",new JSONTokener(js("window.qaInlineLatency||0")).nextValue());
            String label=args.getString("label","default").replaceAll("[^a-zA-Z0-9_-]","");
            File dir=target.getExternalFilesDir(null);dir.mkdirs();
            try(FileOutputStream out=new FileOutputStream(new File(dir,"native-smoke-"+label+".json"))){out.write(report.toString(2).getBytes("UTF-8"));}
            if(alarmEvidence!=null)try(FileOutputStream out=new FileOutputStream(new File(dir,"alarms-"+label+".txt"))){out.write(alarmEvidence.getBytes("UTF-8"));}
        } catch(Exception e){failures++;}
        Bundle result=new Bundle();result.putString("report",report.toString());result.putString("stream","\nZhiGeng checks: "+checks.length()+", failures: "+failures+"\n");
        finish(failures==0?Activity.RESULT_OK:Activity.RESULT_CANCELED,result);
    }
}
