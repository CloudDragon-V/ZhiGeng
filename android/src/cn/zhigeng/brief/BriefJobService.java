package cn.zhigeng.brief;
import android.app.job.*;
import android.content.*;
import org.json.*;
import java.util.concurrent.atomic.AtomicBoolean;
import java.util.concurrent.ConcurrentHashMap;
public class BriefJobService extends JobService {
    final ConcurrentHashMap<Integer,AtomicBoolean> running=new ConcurrentHashMap<>();
    @Override public boolean onStartJob(JobParameters p){
        final AtomicBoolean stopped=new AtomicBoolean(false);
        AtomicBoolean previous=running.put(p.getJobId(),stopped);
        if(previous!=null)previous.set(true);
        MainActivity.WORK.execute(()->{
            if(stopped.get())return;
            String key=p.getExtras().getString("slotKey","");int slot=p.getExtras().getInt("slot",0);
            SharedPreferences ledger=getSharedPreferences("scheduled_runs",MODE_PRIVATE);
            try{
                if(!key.isEmpty() && !ledger.contains(key) && MainActivity.repository(this).settings().optBoolean("notifications",true)){
                    // Claim before the call: interrupted paid calls must not be repeated automatically.
                    if(!ledger.edit().putString(key,"started").commit())throw new Exception("定时记录保存失败");
                    JSONObject data=MainActivity.repository(this).request("fetch",new JSONObject());
                    ledger.edit().putString(key,"finished").apply();
                    if(!stopped.get())Schedules.notifyReady(this,slot,data.optString("notice","新简报已整理，点击阅读"));
                }
            }catch(Exception e){if(!stopped.get())Schedules.notifyReady(this,slot,"本次更新未完成，点开重试；历史简报仍可阅读");}
            if(running.remove(p.getJobId(),stopped) && !stopped.get())jobFinished(p,false);
        });return true;
    }
    @Override public boolean onStopJob(JobParameters p){AtomicBoolean stopped=running.remove(p.getJobId());if(stopped!=null)stopped.set(true);return false;}
}
