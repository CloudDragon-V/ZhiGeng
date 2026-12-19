package cn.zhigeng.brief;

import java.lang.reflect.Method;
import org.json.JSONArray;
import org.json.JSONObject;

/** Run the APK's compiled Java reading path against local data and intercepted completions. */
public final class ReadingPipeline {
    static int count;
    static void check(boolean ok, String name) {
        if (!ok) throw new AssertionError(name);
        count++;
    }
    static final String BIO = "✨ 示例作者 · 技术作者 · 社区 KOL，粉丝 5 万+\n"
        + "📚 已出版多本作品，深度参与社区活动。\n"
        + "🔗 更多请关注测试专栏。\nexample.org/promo\n";
    static final String FOOTER = "\n五、信息来源与持续验证\n资料与数据截至 2026 年 12 月 16 日。\nWarp 官网\n持续验证：\nGitHub star 与发布节奏：后续变化。";
    static final String FACTS = "ADE 为每个任务分配独立工作目录。开发者可同时查看多个智能体的进度，分别审阅变更，并决定合并哪些代码。worktree 只隔离文件，多个进程可能共享网络和凭据。";
    static final String DIGEST = "编程工作台将开发任务分别交给不同智能体，同一界面能查看进度、审查文件和合并代码。共享系统权限时仍要单独管理凭据。";
    static final String FIVE = "1. 【隔离任务】单独的文件目录让每个任务保留自己的修改记录。\n"
        + "2. 【共享权限】进程共享系统网络与凭证时，操作边界还得按实际需要收紧。\n"
        + "3. 【集中审查】开发者能在同一个窗口对照不同版本的代码。\n"
        + "4. 【并行进度】任务状态集中展示后，等待中的工作可以先切到别处。\n"
        + "5. 【合并时机】工具允许人先查看差异再决定是否接纳结果。";
    static JSONObject article(String source) throws Exception {
        return new JSONObject().put("id","a").put("title","如何使用 ADE").put("sourceText",source).put("summary",DIGEST);
    }
    static JSONObject response(JSONObject item) throws Exception {
        String text = new JSONObject().put("items",new JSONArray().put(item)).toString();
        JSONObject part = new JSONObject().put("type","output_text").put("text",text);
        return new JSONObject().put("status","completed").put("output",new JSONArray().put(
            new JSONObject().put("content",new JSONArray().put(part))));
    }
    static JSONObject impact() throws Exception {
        return new JSONObject().put("event",0).put("event_reason","你只使用单个本地工具，当前项目的运行环境没有变化。")
            .put("reading",5).put("reading_reason","读完共享权限的例子后，你可能会在并行开发前单独检查凭据。");
    }
    static JSONObject display(JSONObject item) throws Exception {
        Method method=Repository.class.getDeclaredMethod("displayItem",JSONObject.class,boolean.class);
        method.setAccessible(true);
        return (JSONObject)method.invoke(null,item,true);
    }
    static void history() throws Exception {
        JSONObject old=article(FACTS).put("id","old").put("read",true);
        JSONObject draft=article(FACTS).put("id","pending").put("pendingBrief",true);
        JSONObject saved=article(FACTS).put("id","saved").put("saved",true);
        JSONObject deleted=article(FACTS).put("id","deleted").put("deleted",true);
        JSONObject current=article(FACTS).put("id","new").put("readingEdition",126);
        JSONArray rows=new JSONArray().put(old).put(draft).put(saved).put(deleted).put(current);
        JSONObject state=new JSONObject().put("items",rows).put("sources",new JSONArray()).put("migrationV112",new JSONObject())
            .put("settings",new JSONObject().put("profile","偏好").put("notifications",true))
            .put("messages",new JSONArray().put("历史对话")).put("feedOrder",new JSONArray().put("old").put("saved"));
        String prior=rows.toString();
        check(HistoryUpgrade.apply(state).getInt("removed")==2,"old article and draft cleared");
        check(old.optBoolean("historyCleared") && draft.optBoolean("historyCleared"),"reversible tombstones");
        check(saved.optBoolean("saved") && !saved.optBoolean("deleted"),"bookmarks untouched");
        check(!deleted.optBoolean("historyCleared") && !current.optBoolean("deleted"),"individual deletion and new editions untouched");
        check(state.getJSONArray("sources").length()==0 && state.getJSONObject("settings").getBoolean("notifications")
            && state.getJSONObject("settings").getString("profile").equals("偏好") && state.getJSONArray("messages").length()==1,"settings unchanged");
        JSONObject reopened=new JSONObject(state.toString());
        JSONArray persisted=reopened.getJSONArray("items");
        check(HistoryUpgrade.change(persisted,true,false)==2 && persisted.toString().equals(prior),"restore read status, drafts and raw rows");
        persisted.put(article(FACTS).put("id","newly-added"));
        String before=reopened.toString();
        HistoryUpgrade.apply(reopened);
        check(reopened.toString().equals(before),"restart after restore and fetch");
        JSONObject fresh=new JSONObject().put("items",new JSONArray().put(article(FACTS)))
            .put(HistoryUpgrade.MARKER,new JSONObject().put("freshInstall",true));
        HistoryUpgrade.apply(fresh);
        check(!fresh.getJSONArray("items").getJSONObject(0).optBoolean("deleted"),"fresh installs do not clear");
        JSONObject ancient=new JSONObject().put("items",new JSONArray().put(saved)).put("sources",new JSONArray());
        check(HistoryUpgrade.apply(ancient).getInt("removed")==0 && !saved.optBoolean("deleted"),"pre-1.12 saved items retained");
    }
    public static void main(String[] args) throws Exception {
        history();
        JSONObject source = new JSONObject().put("id","rss").put("name","示例来源");
        JSONObject fresh = Feeds.item(source,"编程工作台的权限","https://example.org/ade",BIO+FACTS+FOOTER,"");
        check(fresh.getString("sourceText").equals(FACTS),"ADE body cleanup");
        check(Feeds.item(source,"自我介绍","https://example.org/ad",BIO,"")==null,"discard empty promotions");
        check(MaterialCleaner.clean("<table><tr><th>项目</th><th>功能</th></tr><tr><td>Orca</td><td>多会话</td></tr></table>",null)
            .equals("项目 ｜ 功能\nOrca ｜ 多会话"),"separate cells");
        String intact = FACTS + "\n二、信息来源\n记者在现场采访了四位读者，核对了他们使用工具的记录。\nhttps://example.org/docs";
        check(MaterialCleaner.clean(intact,null).equals(intact),"preserve a genuine section and reference");
        check(AiClient.validImpact(null)==null,"no invented old score");
        for (Object n:new Object[]{-1,6,0.2,true,"5"})
            check(AiClient.validImpact(impact().put("event",n))==null,"invalid score "+n);
        check(AiClient.validImpact(impact().put("reading_reason",""))==null,"no reasonless scores");
        check(MaterialCleaner.clean("代码示例\n"+FACTS+"\n```\n参考资料\n```\n继续正文",null).endsWith("继续正文"),"code untouched");
        for(int n: new int[]{999,1000,1001}) {
            String body=FACTS+new String(new char[n-(int)MaterialCleaner.characters(FACTS)]).replace('\0','文');
            JSONObject old=article(BIO+body+FOOTER).put("aiPrepared",true).put("saved",true).put("appraisal","历史讨论");
            String before=old.toString();
            JSONObject view=display(old);
            check(view.getBoolean("directText")== (n<=1000),"direct threshold "+n);
            check(view.getString("sourceText").equals(body) && view.getString("summary").equals(n<=1000?body:DIGEST),"clean display "+n);
            check(before.equals(old.toString()),"read does not mutate "+n);
            check(!view.has("impact"),"no automatic assessment of old rows");
            int[] calls={0};
            AiClient ai = new AiClient("openai","fixture","model",request->{
                calls[0]++;
                JSONObject properties=request.getJSONObject("text").getJSONObject("format").getJSONObject("schema")
                    .getJSONObject("properties").getJSONObject("items").getJSONObject("items").getJSONObject("properties");
                check(properties.has("appraisal") && properties.has("impact") && !properties.has("quality") && !properties.has("translation")
                    && properties.has("summary")== (n>1000),"comments required, no rating "+n);
                JSONObject input=new JSONObject(request.getString("input")).getJSONArray("articles").getJSONObject(0);
                check(input.getString("material").equals(body),"clean payload");
                check(new JSONObject(request.getString("input")).getString("profile").contains("并行开发"),"personalization");
                JSONObject answer=new JSONObject().put("id","a").put("appraisal",FIVE).put("impact",impact());
                if (n>1000) answer.put("summary",DIGEST);
                return response(answer);
            });
            JSONObject result=ai.curate(old,"开发者，学习并行开发");
            check(calls[0]==1,"one request for article, opinions and both scores");
            check(Repository.applyGenerated(old,result) && old.getString("summary").equals(n<=1000?body:DIGEST),"short original, long summary");
            JSONObject scores=display(old).getJSONObject("impact");
            check(scores.getInt("event")==0 && scores.getInt("reading")==5 && scores.getString("reading_reason").contains("检查凭据"),"low score still published");
            check(Repository.publishPrepared(old,true) && AiClient.opinions(old.getString("appraisal")).length()==5,"five distinct comments");
            old.remove("impact");
            check(!Repository.publishPrepared(old,true),"incomplete scores cannot publish");
            old.put("impact",impact()).remove("appraisal");
            check(!Repository.publishPrepared(old,true),"withhold pending comments");
            check(Repository.publishPrepared(old,false),"no-key source mode");
        }
        for (String bad: new String[]{FIVE.substring(0,FIVE.lastIndexOf("\n5.")),FIVE.replace("工具允许人先查看差异再决定是否接纳结果。","开发者能在同一个窗口对照不同版本的代码。"),FIVE+"\n6. 【其他用途】这里故意提供了第六条完全不同的评论内容。"}) {
            try { AiClient.validateComments(new JSONObject().put("appraisal",bad)); throw new AssertionError("invalid opinions were accepted"); }
            catch(IllegalStateException expected){ count++; }
        }
        JSONObject english=article("The editor opened several files and then the reviewers inspected all the changes in each worktree.").put("title","开源协作");
        AiClient translator = new AiClient("openai","fixture","model",request->{
            JSONObject properties=request.getJSONObject("text").getJSONObject("format").getJSONObject("schema")
                .getJSONObject("properties").getJSONObject("items").getJSONObject("items").getJSONObject("properties");
            check(!properties.has("summary") && properties.has("appraisal") && properties.has("translation"),"short English translation and comments");
            return response(new JSONObject().put("id","a").put("impact",impact()).put("appraisal",FIVE).put("translation","编辑打开几个文件，审阅者检查了每个工作树的所有更改。"));
        });
        JSONObject translated=translator.curate(english,"");
        check(translated.has("impact") && translated.has("translation") && translated.getString("summary").equals(english.getString("sourceText")), "English original and complete scores");
        for (JSONObject bad:new JSONObject[]{null,impact().put("reading",9)}) {
            int[] attempts={0};
            AiClient incomplete=new AiClient("openai","fixture","model",body->{
                attempts[0]++;
                return response(new JSONObject().put("id","a").put("appraisal",FIVE).put("impact",bad));
            });
            try { incomplete.curate(article(FACTS),""); throw new AssertionError("invalid score passed"); }
            catch(IllegalStateException expected) {check(attempts[0]==1 && expected.getMessage().contains("评分"),"bad impact blocked with no retry");}
        }
        System.out.println("ReadingPipeline "+count+" passed");
    }
}
