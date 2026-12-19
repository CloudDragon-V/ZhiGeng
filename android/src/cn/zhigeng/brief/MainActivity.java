package cn.zhigeng.brief;

import android.app.*;
import android.os.*;
import android.content.*;
import android.content.pm.PackageManager;
import android.net.Uri;
import android.webkit.*;
import android.graphics.Color;
import android.view.ActionMode;
import android.view.WindowManager;
import org.json.*;
import java.io.*;
import java.util.*;
import java.util.concurrent.*;

/** All web content is bundled locally. Remote articles open in an external browser. */
public class MainActivity extends Activity {
    public static final String ORIGIN = "https://appassets.androidplatform.net/";
    static final ExecutorService WORK = Executors.newSingleThreadExecutor();
    private static Repository repository;
    WebView web;
    private SelectionSpeech speech;
    private ActionMode selectionMode;
    private final Runnable keepToolbarClear=this::syncSelectionMenu;
    android.widget.FrameLayout frame;
    boolean ready;
    public static synchronized Repository repository(Context context) throws Exception {
        if(repository == null) repository = new Repository(context.getApplicationContext());
        return repository;
    }
    @Override public void onCreate(Bundle state) {
        super.onCreate(state);
        getWindow().setStatusBarColor(Color.WHITE);
        getWindow().setNavigationBarColor(Color.WHITE);
        getWindow().setSoftInputMode(WindowManager.LayoutParams.SOFT_INPUT_ADJUST_RESIZE);
        // Android 15 enforces edge-to-edge; keep the reading viewport inside system bars.
        frame = new android.widget.FrameLayout(this);
        frame.setBackgroundColor(Color.WHITE);
        frame.setOnApplyWindowInsetsListener((v,insets)->{
            if(Build.VERSION.SDK_INT>=30){android.graphics.Insets bars=insets.getInsets(android.view.WindowInsets.Type.systemBars() | android.view.WindowInsets.Type.ime());v.setPadding(bars.left,bars.top,bars.right,bars.bottom);}
            else v.setPadding(insets.getSystemWindowInsetLeft(),insets.getSystemWindowInsetTop(),insets.getSystemWindowInsetRight(),insets.getSystemWindowInsetBottom());
            return insets;
        });
        web = new WebView(this);
        speech = new SelectionSpeech(web);
        frame.addView(web,new android.widget.FrameLayout.LayoutParams(-1,-1));
        setContentView(frame);
        WebSettings ws=web.getSettings();
        ws.setJavaScriptEnabled(true);ws.setDomStorageEnabled(true);
        ws.setAllowFileAccess(false);ws.setAllowContentAccess(false);
        ws.setAllowFileAccessFromFileURLs(false);ws.setAllowUniversalAccessFromFileURLs(false);
        ws.setMixedContentMode(WebSettings.MIXED_CONTENT_NEVER_ALLOW);
        ws.setSupportMultipleWindows(false);ws.setJavaScriptCanOpenWindowsAutomatically(false);
        ws.setTextZoom(100); // App zoom is fitted to five rows rather than WebView magnification.
        web.setBackgroundColor(Color.WHITE);
        web.setWebViewClient(new LocalPages(this));
        web.setWebChromeClient(new WebChromeClient(){
            @Override public void onPermissionRequest(PermissionRequest request){request.deny();}
        });
        web.addJavascriptInterface(new Bridge(),"Native");
        applyAppearance("desk");
        web.loadUrl(ORIGIN+"index.html");
        WORK.execute(()->{try{Schedules.apply(this,repository(this).settings());}catch(Exception ignored){}});
    }
    static class LocalPages extends WebViewClient {
        final Context context;
        LocalPages(Context c){context=c;}
        @Override public WebResourceResponse shouldInterceptRequest(WebView v,WebResourceRequest r){
            Uri u=r.getUrl();
            if(!"https".equals(u.getScheme()) || !"appassets.androidplatform.net".equals(u.getHost()) || !"GET".equals(r.getMethod()))return deny();
            String path=u.getPath();
            if(path==null || path.contains("..") || path.contains("\\") || path.length()>200)return deny();
            if(path.equals("/"))path="/index.html";
            String mime=path.endsWith(".html")?"text/html":path.endsWith(".js")?"application/javascript":path.endsWith(".css")?"text/css":path.endsWith(".ttf")?"font/ttf":path.endsWith(".png")?"image/png":"text/plain";
            try {return new WebResourceResponse(mime,"UTF-8",context.getAssets().open(path.substring(1)));}catch(Exception e){return deny();}
        }
        private static WebResourceResponse deny(){return new WebResourceResponse("text/plain","UTF-8",403,"Blocked",Collections.emptyMap(),new ByteArrayInputStream(new byte[0]));}
        @Override public boolean shouldOverrideUrlLoading(WebView v,WebResourceRequest r){return !r.getUrl().toString().equals(ORIGIN+"index.html");}
        @Override public void onPageFinished(WebView v,String url){if(context instanceof MainActivity){MainActivity activity=(MainActivity)context;activity.ready=true;activity.offerNotifications();}}
    }
    void offerNotifications(){
        if(Build.VERSION.SDK_INT>=33 && !getSharedPreferences("onboarding",MODE_PRIVATE).getBoolean("notificationsAsked",false)){
            getSharedPreferences("onboarding",MODE_PRIVATE).edit().putBoolean("notificationsAsked",true).apply();
            if(checkSelfPermission("android.permission.POST_NOTIFICATIONS")!=PackageManager.PERMISSION_GRANTED)requestPermissions(new String[]{"android.permission.POST_NOTIFICATIONS"},40);
        }
    }
    @Override public void onRequestPermissionsResult(int code,String[] permissions,int[] grants){super.onRequestPermissionsResult(code,permissions,grants);if(web!=null && ready)web.evaluateJavascript("window.appResume && window.appResume()",null);}
    static Intent shareIntent(JSONObject args)throws Exception {
        String url=args.getString("url"),title=args.optString("title","简报");Uri uri=Uri.parse(url);
        if(url.length()>4096||title.length()>500||!Arrays.asList("https","http").contains(uri.getScheme())||uri.getHost()==null)throw new Exception("分享链接格式无效");
        return new Intent(Intent.ACTION_SEND).setType("text/plain").putExtra(Intent.EXTRA_TEXT,title+"\n"+url);
    }
    void applyAppearance(String theme) {
        if(!Arrays.asList("desk","sky","stars","plain").contains(theme))return;
        boolean dark="stars".equals(theme);
        int color=Color.parseColor(dark?"#0a1429":"sky".equals(theme)?"#dff3ff":"plain".equals(theme)?"#ffffff":"#f4eddf");
        getWindow().setStatusBarColor(color);getWindow().setNavigationBarColor(color);
        if(frame!=null)frame.setBackgroundColor(color);if(web!=null)web.setBackgroundColor(color);
        if(Build.VERSION.SDK_INT>=30){
            android.view.WindowInsetsController controller=getWindow().getInsetsController();
            int light=android.view.WindowInsetsController.APPEARANCE_LIGHT_STATUS_BARS|android.view.WindowInsetsController.APPEARANCE_LIGHT_NAVIGATION_BARS;
            if(controller!=null)controller.setSystemBarsAppearance(dark?0:light,light);
        }else{
            int light=android.view.View.SYSTEM_UI_FLAG_LIGHT_STATUS_BAR|android.view.View.SYSTEM_UI_FLAG_LIGHT_NAVIGATION_BAR;
            int flags=getWindow().getDecorView().getSystemUiVisibility();getWindow().getDecorView().setSystemUiVisibility(dark?flags&~light:flags|light);
        }
    }
    class Bridge {
        @JavascriptInterface public boolean copySelection(String text) {
            if (text == null || text.isEmpty()) return false;
            try {
                getSystemService(ClipboardManager.class).setPrimaryClip(ClipData.newPlainText("知更简报", text));
                return true;
            } catch (RuntimeException unavailable) { return false; }
        }
        @JavascriptInterface public void readSelection(String text, String token) {
            runOnUiThread(() -> {
                if (!isDestroyed() && hasWindowFocus()) speech.read(text, token);
            });
        }
        @JavascriptInterface public void stopReading() { runOnUiThread(speech::stop); }
        @JavascriptInterface public void appearance(String theme){runOnUiThread(()->applyAppearance(theme));}
        @JavascriptInterface public void request(String id,String action,String arguments){
            if(id==null || id.length()>100 || arguments==null || (arguments.length()>100000 && !"shuffle".equals(action)))return;
            WORK.execute(()->{
                JSONObject result=new JSONObject();
                try {
                    JSONObject args=new JSONObject(arguments);
                    JSONObject data;
                    if("openUrl".equals(action)) {
                        Uri uri=Uri.parse(args.getString("url"));
                        if(!Arrays.asList("https","http").contains(uri.getScheme()) || uri.getHost()==null)throw new Exception("链接格式无效");
                        runOnUiThread(()->{try{startActivity(new Intent(Intent.ACTION_VIEW,uri));}catch(Exception e){}});
                        data=new JSONObject().put("opened",true);
                    } else if("share".equals(action)) {
                        Intent share=shareIntent(args);
                        runOnUiThread(()->{try{startActivity(Intent.createChooser(share,"分享简报"));}catch(Exception ignored){}});
                        data=new JSONObject().put("opened",true);
                    } else if("notifications".equals(action)) {
                        runOnUiThread(()->{
                            if(Build.VERSION.SDK_INT>=33 && checkSelfPermission("android.permission.POST_NOTIFICATIONS")!=PackageManager.PERMISSION_GRANTED)requestPermissions(new String[]{"android.permission.POST_NOTIFICATIONS"},40);
                            else startActivity(new Intent("android.settings.APP_NOTIFICATION_SETTINGS").putExtra("android.provider.extra.APP_PACKAGE",getPackageName()));
                        });
                        data=new JSONObject().put("requested",true);
                    } else {
                        final long[] lastDelta={0};final boolean[] firstText={true};
                        java.util.function.Consumer<String> progress="chat".equals(action)?text->{
                            long now=android.os.SystemClock.elapsedRealtime();
                            if(!text.isEmpty()&&!firstText[0]&&now-lastDelta[0]<40)return;
                            if(!text.isEmpty())firstText[0]=false;lastDelta[0]=now;
                            String update="window.nativeChatDelta && window.nativeChatDelta("+JSONObject.quote(id)+","+JSONObject.quote(text)+");";
                            runOnUiThread(()->{if(!isDestroyed())web.evaluateJavascript(update,null);});
                        } : "fetch".equals(action) ? row -> {
                            String update = "window.nativeBrief && window.nativeBrief(" + JSONObject.quote(id) + "," + JSONObject.quote(row) + ");";
                            runOnUiThread(() -> { if (!isDestroyed()) web.evaluateJavascript(update, null); });
                        } : null;
                        data=repository(MainActivity.this).request(action,args,progress);
                        if ("article".equals(action)) {
                            JSONObject article=data.getJSONObject("article");
                            if (article.optString("sourceText").equals(article.optString("summary"))) article.remove("sourceText");
                        }
                        if("saveSettings".equals(action)&&(args.has("morning")||args.has("evening")||args.has("notifications")))Schedules.apply(MainActivity.this,data.getJSONObject("settings"));
                        if(data.has("settings"))data.put("notificationsGranted",((NotificationManager)getSystemService(NOTIFICATION_SERVICE)).areNotificationsEnabled());
                    }
                    result.put("ok",true).put("data",data);
                }catch(Exception e){try{result.put("ok",false).put("error",e.getMessage()==null?"操作未完成，请重试":e.getMessage());}catch(Exception ignored){}}
                String code="window.nativeResult && window.nativeResult("+JSONObject.quote(id)+","+JSONObject.quote(result.toString())+");";
                runOnUiThread(()->{if(!isDestroyed())web.evaluateJavascript(code,null);});
            });
        }
    }
    // WebView still owns the selection handles. Hide its competing floating
    // toolbar only while the reader's copy/translate/speak toolbar is present.
    @Override public void onActionModeStarted(ActionMode mode) {
        super.onActionModeStarted(mode);
        if (web==null || mode.getType()!=ActionMode.TYPE_FLOATING) return;
        selectionMode=mode;
        web.removeCallbacks(keepToolbarClear);
        web.postDelayed(keepToolbarClear,70);
    }
    private void syncSelectionMenu() {
        ActionMode mode=selectionMode;
        if(mode==null || isDestroyed())return;
        web.evaluateJavascript("window.readingSelectionActive && window.readingSelectionActive()",value->{
            if(selectionMode!=mode || isDestroyed() || !"true".equals(value))return;
            mode.hide(2500);
            web.postDelayed(keepToolbarClear,1900);
        });
    }
    @Override public void onActionModeFinished(ActionMode mode) {
        if(mode==selectionMode){selectionMode=null;web.removeCallbacks(keepToolbarClear);}
        super.onActionModeFinished(mode);
    }
    @Override protected void onResume(){super.onResume();if(web!=null && ready)web.evaluateJavascript("window.appResume && window.appResume()",null);}
    @Override public void onBackPressed(){web.evaluateJavascript("window.onNativeBack ? window.onNativeBack() : false",r->{if("false".equals(r))moveTaskToBack(true);});}
    @Override protected void onPause(){if(speech!=null)speech.stop();super.onPause();}
    @Override protected void onDestroy(){if(speech!=null)speech.close();if(web!=null){web.removeJavascriptInterface("Native");web.destroy();}super.onDestroy();}
}
