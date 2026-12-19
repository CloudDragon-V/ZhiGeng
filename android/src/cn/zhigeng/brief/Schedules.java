package cn.zhigeng.brief;
import android.app.*;
import android.app.job.*;
import android.content.*;
import android.os.*;
import org.json.*;
import java.util.*;
public final class Schedules {
    public static final String CHANNEL="daily_brief";
    public static long next(String time,long now){
        String[] parts=time.split(":");
        Calendar c=Calendar.getInstance(TimeZone.getTimeZone("Asia/Shanghai"));c.setTimeInMillis(now);
        c.set(Calendar.HOUR_OF_DAY,Integer.parseInt(parts[0]));c.set(Calendar.MINUTE,Integer.parseInt(parts[1]));c.set(Calendar.SECOND,0);c.set(Calendar.MILLISECOND,0);
        if(c.getTimeInMillis()<=now)c.add(Calendar.DATE,1);
        return c.getTimeInMillis();
    }
    public static void apply(Context c,JSONObject settings){
        c.getSharedPreferences("reminder_config",Context.MODE_PRIVATE).edit().putString("morning",settings.optString("morning","08:00")).putString("evening",settings.optString("evening","20:00")).putBoolean("notifications",settings.optBoolean("notifications",true)).apply();
        NotificationManager notifications=(NotificationManager)c.getSystemService(Context.NOTIFICATION_SERVICE);
        notifications.createNotificationChannel(new NotificationChannel(CHANNEL,"知更早晚简报",NotificationManager.IMPORTANCE_DEFAULT));
        AlarmManager alarms=(AlarmManager)c.getSystemService(Context.ALARM_SERVICE);
        for(int slot=0;slot<2;slot++){
            Intent intent=new Intent(c,AlarmReceiver.class).putExtra("slot",slot);
            PendingIntent pending=PendingIntent.getBroadcast(c,201+slot,intent,PendingIntent.FLAG_UPDATE_CURRENT|PendingIntent.FLAG_IMMUTABLE);
            alarms.cancel(pending);
            if(settings.optBoolean("notifications",true))alarms.setAndAllowWhileIdle(AlarmManager.RTC_WAKEUP,next(settings.optString(slot==0?"morning":"evening",slot==0?"08:00":"20:00"),System.currentTimeMillis()),pending);
        }
        if(!settings.optBoolean("notifications",true)){JobScheduler scheduler=(JobScheduler)c.getSystemService(Context.JOB_SCHEDULER_SERVICE);scheduler.cancel(301);scheduler.cancel(302);}
    }
    public static JSONObject stored(Context c) throws JSONException {
        SharedPreferences p=c.getSharedPreferences("reminder_config",Context.MODE_PRIVATE);
        return new JSONObject().put("morning",p.getString("morning","08:00")).put("evening",p.getString("evening","20:00")).put("notifications",p.getBoolean("notifications",true));
    }
    public static void queue(Context c,int slot){
        PersistableBundle extra=new PersistableBundle();extra.putInt("slot",slot);
        extra.putString("slotKey",new java.text.SimpleDateFormat("yyyy-MM-dd",Locale.ROOT){{setTimeZone(TimeZone.getTimeZone("Asia/Shanghai"));}}.format(new Date())+"-"+slot);
        ((JobScheduler)c.getSystemService(Context.JOB_SCHEDULER_SERVICE)).schedule(new JobInfo.Builder(301+slot,new ComponentName(c,BriefJobService.class)).setRequiredNetworkType(JobInfo.NETWORK_TYPE_ANY).setExtras(extra).setPersisted(true).build());
    }
    public static void notifyReady(Context c,int slot,String message){
        NotificationManager manager=(NotificationManager)c.getSystemService(Context.NOTIFICATION_SERVICE);
        if(!manager.areNotificationsEnabled())return;
        PendingIntent open=PendingIntent.getActivity(c,0,new Intent(c,MainActivity.class),PendingIntent.FLAG_UPDATE_CURRENT|PendingIntent.FLAG_IMMUTABLE);
        Notification notification=new Notification.Builder(c,CHANNEL).setSmallIcon(c.getApplicationInfo().icon).setContentTitle(slot==0?"知更早报":"知更晚报").setContentText(message).setContentIntent(open).setAutoCancel(true).build();
        try{manager.notify(100+slot,notification);}catch(SecurityException ignored){}
    }
}
