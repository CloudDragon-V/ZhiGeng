package cn.zhigeng.brief;
import android.content.*;
public class BootReceiver extends BroadcastReceiver {
    @Override public void onReceive(Context c,Intent i){
        PendingResult pending=goAsync();new Thread(()->{try{Schedules.apply(c,Schedules.stored(c));}catch(Exception ignored){}finally{pending.finish();}}).start();
    }
}
