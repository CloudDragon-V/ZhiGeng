package cn.zhigeng.brief;

import android.util.AtomicFile;
import java.io.File;
import java.io.FileOutputStream;
import java.nio.charset.StandardCharsets;
import org.json.JSONObject;

/** The introductory translation travels with the brief. Keep the rest out of
 * the frequently rewritten index and reuse each completed passage on retries. */
final class ArticleTranslation {
    interface Translator { String translate(String passage) throws Exception; }
    private final File directory;
    ArticleTranslation(File files) { directory=new File(files,"translations"); }

    JSONObject read(String source,String intro,Translator translator) throws Exception {
        JSONObject result=new JSONObject();
        if (source.length()<=intro.length() || !source.startsWith(intro)) return result;
        StringBuilder tail=new StringBuilder();
        for (int offset=intro.length();offset<source.length();) {
            while (offset<source.length() && Character.isWhitespace(source.charAt(offset))) offset++;
            if (offset>=source.length()) break;
            String part=ReadingText.nextTranslation(source,offset);
            if (part.isEmpty()) break;
            AtomicFile file=new AtomicFile(new File(directory,Feeds.id(part)+".zh"));
            String translated="";
            try {
                translated=new String(file.readFully(),StandardCharsets.UTF_8);
            } catch (java.io.IOException missing) { }
            if (translated.isEmpty()) {
                if (translator==null) return result.put("translationIncomplete",true);
                translated=translator.translate(part);
                FileOutputStream stream=null;
                try {
                    stream=file.startWrite();
                    stream.write(translated.getBytes(StandardCharsets.UTF_8));
                    file.finishWrite(stream);
                } catch (Exception error) {
                    if (stream!=null) file.failWrite(stream);
                    throw error;
                }
            }
            if (tail.length()>0) tail.append('\n');
            tail.append(translated);
            offset+=part.length();
        }
        return result.put("translationTail",tail.toString());
    }
}
