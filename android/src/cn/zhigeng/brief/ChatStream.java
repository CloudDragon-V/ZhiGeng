package cn.zhigeng.brief;

import org.json.JSONArray;
import org.json.JSONObject;
import org.json.JSONTokener;
import java.io.*;
import java.nio.charset.StandardCharsets;
import java.nio.charset.CodingErrorAction;
import java.util.function.Consumer;

/** SSE transport decoder. Only the reply string is previewed; actions remain untrusted until complete. */
final class ChatStream {
    private final String provider;
    private final Consumer<String> progress;
    private final StringBuilder raw = new StringBuilder();
    private String shown = "";
    private boolean stopped, complete;
    private JSONObject finalPayload;
    private ChatStream(String provider, Consumer<String> progress) { this.provider=provider; this.progress=progress; }
    static JSONObject read(InputStream input,String provider,Consumer<String> progress) throws Exception {
        ChatStream parser=new ChatStream(provider,progress);
        Reader reader=new BufferedReader(new InputStreamReader(input,StandardCharsets.UTF_8.newDecoder().onMalformedInput(CodingErrorAction.REPORT)));
        StringBuilder line=new StringBuilder(), data=new StringBuilder(); int count=0, ch;boolean previousCR=false;
        while((ch=reader.read())!=-1) {
            if(++count>2500000 || line.length()>262144) throw new IOException("流式回复过长");
            if(count==1&&ch==0xfeff)continue;
            if(ch=='\n'&&previousCR){previousCR=false;continue;}
            previousCR=ch=='\r';
            if(ch=='\n'||ch=='\r') {
                String value=line.toString(); line.setLength(0);
                if(value.isEmpty()) { if(data.length()>0) {parser.event(data.toString());data.setLength(0);if(parser.complete)break;} }
                else if(value.startsWith("data:")) {String part=value.substring(5);if(part.startsWith(" "))part=part.substring(1);if(data.length()>0)data.append('\n');data.append(part);}
            } else line.append((char)ch);
        }
        if(!parser.complete)throw new IOException("回复连接中断，尚未完成");
        return parser.finalPayload;
    }
    private void append(String text) throws Exception {
        raw.append(text); if(raw.length()>50000)throw new IOException("回复内容过长");
        String reply=replyPrefix(raw.toString());
        if(reply.length()>10000)throw new IOException("回复内容过长");
        if(!reply.startsWith(shown))throw new IOException("流式回复内容不一致");
        if(!reply.equals(shown)) {shown=reply; if(progress!=null)progress.accept(reply);}
    }
    private void event(String data) throws Exception {
        if("[DONE]".equals(data)) {
            if(!"deepseek".equals(provider)||!stopped)throw new IOException("回复未完整结束");
            finalPayload=payload(raw.toString());complete=true;return;
        }
        JSONObject event=new JSONObject(data);
        if(event.has("error"))throw new IOException("AI 流式回复失败");
        if("deepseek".equals(provider)) {
            JSONArray choices=event.optJSONArray("choices");if(choices==null)throw new IOException("流式回复格式异常");
            if(choices.length()==0)return;
            if(choices.length()!=1)throw new IOException("流式回复选项异常");
            JSONObject choice=choices.getJSONObject(0), delta=choice.optJSONObject("delta");
            if(choice.optInt("index",0)!=0)throw new IOException("流式回复序号异常");
            if(delta!=null) {
                if(delta.has("tool_calls")||!delta.optString("refusal","").isEmpty())throw new IOException("AI 未能完成本次回复");
                Object text=delta.opt("content");if(text instanceof String) {if(stopped&&!((String)text).isEmpty())throw new IOException("回复结束后仍收到正文");append((String)text);}
            }
            if(!choice.isNull("finish_reason")) {if(!"stop".equals(choice.optString("finish_reason")))throw new IOException("回复未完整生成");stopped=true;}
        } else {
            String type=event.optString("type");
            if("response.output_text.delta".equals(type))append(event.getString("delta"));
            else if("response.completed".equals(type)) {
                JSONObject response=event.getJSONObject("response");if(!"completed".equals(response.optString("status")))throw new IOException("回复未完整生成");
                StringBuilder text=new StringBuilder();JSONArray outputs=response.getJSONArray("output");
                for(int i=0;i<outputs.length();i++){JSONArray parts=outputs.getJSONObject(i).optJSONArray("content");if(parts==null)continue;
                    for(int j=0;j<parts.length();j++){JSONObject part=parts.getJSONObject(j);if("refusal".equals(part.optString("type")))throw new IOException("AI 未能完成回复");if("output_text".equals(part.optString("type")))text.append(part.getString("text"));}}
                if(!text.toString().equals(raw.toString()))throw new IOException("流式回复与最终结果不一致");
                finalPayload=payload(text.toString());complete=true;
            } else if(type.equals("error")||type.equals("response.failed")||type.equals("response.incomplete")||type.startsWith("response.refusal"))throw new IOException("AI 回复未完成");
        }
    }
    private JSONObject payload(String text)throws Exception {
        JSONTokener parser=new JSONTokener(text);Object parsed=parser.nextValue();
        if(!(parsed instanceof JSONObject)||parser.nextClean()!=0)throw new IOException("回复包含未完成或多余内容");
        JSONObject value=(JSONObject)parsed;
        if(!(value.opt("reply") instanceof String)||!shown.equals(value.getString("reply")))throw new IOException("流式回复与最终正文不一致");
        return value;
    }
    // Parse root object keys, ignoring nested keys, and decode a possibly incomplete string.
    static String replyPrefix(String json) {
        int i=0;while(i<json.length()&&Character.isWhitespace(json.charAt(i)))i++;
        if(i>=json.length()||json.charAt(i++)!='{')return "";
        while(i<json.length()) {
            while(i<json.length()&&(Character.isWhitespace(json.charAt(i))||json.charAt(i)==','))i++;
            if(i>=json.length()||json.charAt(i)!='"')return "";
            int keyStart=i, keyEnd=endString(json,i);if(keyEnd<0)return "";
            String key;try{key=new JSONArray("["+json.substring(keyStart,keyEnd+1)+"]").getString(0);}catch(Exception e){return "";}
            i=keyEnd+1;while(i<json.length()&&Character.isWhitespace(json.charAt(i)))i++;if(i>=json.length()||json.charAt(i++)!=':')return "";
            while(i<json.length()&&Character.isWhitespace(json.charAt(i)))i++;
            if("reply".equals(key))return i<json.length()&&json.charAt(i)=='"'?decodePrefix(json,i+1):"";
            int depth=0;boolean string=false,escape=false;
            while(i<json.length()) {char c=json.charAt(i);if(string){if(escape)escape=false;else if(c=='\\')escape=true;else if(c=='"')string=false;}
                else if(c=='"')string=true;else if(c=='{'||c=='[')depth++;else if(c=='}'||c==']'){if(depth==0)return "";depth--;}else if(c==','&&depth==0){i++;break;}i++;}
        }return "";
    }
    private static int endString(String s,int start){boolean escape=false;for(int i=start+1;i<s.length();i++){char c=s.charAt(i);if(escape)escape=false;else if(c=='\\')escape=true;else if(c=='"')return i;}return -1;}
    private static String decodePrefix(String s,int i){StringBuilder out=new StringBuilder();while(i<s.length()){char c=s.charAt(i++);if(c=='"')break;if(c=='\\'){if(i>=s.length())break;c=s.charAt(i++);if(c=='u'){if(i+4>s.length())break;try{c=(char)Integer.parseInt(s.substring(i,i+4),16);}catch(Exception e){break;}i+=4;}else switch(c){case 'n':c='\n';break;case 'r':c='\r';break;case 't':c='\t';break;case 'b':c='\b';break;case 'f':c='\f';break;case '"':case '\\':case '/':break;default:return out.toString();}}out.append(c);}if(out.length()>0&&Character.isHighSurrogate(out.charAt(out.length()-1)))out.setLength(out.length()-1);return out.toString();}
}
