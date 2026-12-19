package cn.zhigeng.brief;

import android.speech.tts.TextToSpeech;
import android.speech.tts.UtteranceProgressListener;
import android.speech.tts.Voice;
import android.webkit.WebView;
import java.util.Locale;
import java.util.Set;
import org.json.JSONObject;

/** Only an installed, offline voice receives selected text. All state lives on the UI thread. */
final class SelectionSpeech {
    private final WebView web;
    private TextToSpeech engine;
    private boolean initialized, closed;
    private String token, text, utterance;
    private int position, generation;

    SelectionSpeech(WebView web) { this.web = web; }

    void read(String value, String request) {
        if (closed || request == null || value == null || value.isEmpty()) return;
        stop();
        token = request;
        text = value;
        position = 0;
        if (initialized) { start(); return; }
        if (engine != null) return;
        try {
            engine = new TextToSpeech(web.getContext().getApplicationContext(),
                    status -> web.post(() -> initialize(status)));
        } catch (RuntimeException error) { finish("unavailable"); }
    }

    private void initialize(int status) {
        if (closed) return;
        if (status != TextToSpeech.SUCCESS) {
            if (engine != null) engine.shutdown();
            engine = null;
            finish("unavailable");
            return;
        }
        engine.setOnUtteranceProgressListener(new UtteranceProgressListener() {
            @Override public void onStart(String id) { }
            @Override public void onDone(String id) { web.post(() -> { if (id.equals(utterance)) next(); }); }
            @Override public void onError(String id) { web.post(() -> { if (id.equals(utterance)) finish("unavailable"); }); }
        });
        initialized = true;
        if (token != null) start();
    }

    static Locale language(String text) {
        int han = 0, latin = 0;
        for (int i=0; i<text.length() && i<2048; i++) {
            char c = text.charAt(i);
            if (c>='\u3400' && c<='\u9fff') han++;
            if (c>='A' && c<='Z' || c>='a' && c<='z') latin++;
        }
        return han * 3 >= latin ? Locale.SIMPLIFIED_CHINESE : Locale.US;
    }

    private void start() {
        try {
            Locale locale = language(text);
            Voice best = null;
            Set<Voice> voices = engine.getVoices();
            if (voices != null) for (Voice voice : voices) {
                if (voice.isNetworkConnectionRequired() || !locale.getLanguage().equals(voice.getLocale().getLanguage())) continue;
                if (voice.getFeatures()!=null && voice.getFeatures().contains(TextToSpeech.Engine.KEY_FEATURE_NOT_INSTALLED)) continue;
                if (best == null || locale.getCountry().equals(voice.getLocale().getCountry())) best = voice;
                if (locale.getCountry().equals(best.getLocale().getCountry())) break;
            }
            if (best == null || engine.setVoice(best) != TextToSpeech.SUCCESS) { finish("unavailable"); return; }
            notifyPage("speaking");
            next();
        } catch (RuntimeException error) { finish("unavailable"); }
    }

    static int boundary(String value, int from, int limit) {
        int end = Math.min(value.length(), from+limit);
        if (end == value.length()) return end;
        for (int i=end; i>from+limit/2; i--)
            if ("。！？.!?\n".indexOf(value.charAt(i-1)) >= 0) return i;
        return Character.isHighSurrogate(value.charAt(end-1)) ? end-1 : end;
    }

    private void next() {
        if (position >= text.length()) { finish("done"); return; }
        int end = boundary(text, position, TextToSpeech.getMaxSpeechInputLength());
        String part = text.substring(position, end);
        position = end;
        utterance = "read-"+(++generation);
        try {
            if (engine.speak(part, TextToSpeech.QUEUE_FLUSH, null, utterance) == TextToSpeech.ERROR) finish("unavailable");
        } catch (RuntimeException error) { finish("unavailable"); }
    }

    private void notifyPage(String state) {
        if (token != null && !closed) web.evaluateJavascript("window.selectionSpeechState && window.selectionSpeechState("
                + JSONObject.quote(token) + "," + JSONObject.quote(state) + ")", null);
    }

    private void finish(String state) {
        notifyPage(state);
        token = text = utterance = null;
    }

    void stop() {
        if (token == null) return;
        finish("done");
        if (initialized) engine.stop();
    }

    void close() {
        closed = true;
        stop();
        if (engine != null) engine.shutdown();
    }
}
