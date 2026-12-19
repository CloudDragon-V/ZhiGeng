package cn.zhigeng.brief;
import android.content.*;
public class AlarmReceiver extends BroadcastReceiver {
    @Override public void onReceive(Context c,Intent i){
        final PendingResult pending=goAsync();
        // Enqueue quickly; expensive source/AI work belongs to JobService.
        new Thread(()->{try{org.json.JSONObject s=Schedules.stored(c);if(s.optBoolean("notifications",true)){Schedules.apply(c,s);Schedules.queue(c,i.getIntExtra("slot",0)==0?0:1);}}catch(Exception ignored){}finally{pending.finish();}}).start();
    }
}
