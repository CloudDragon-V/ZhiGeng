package cn.zhigeng.brief;

import java.util.ArrayList;
import java.util.List;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/** Local editing of AI opinions only. Never apply to source text or summaries. */
final class AppraisalStyle {
    private static final Pattern FORMAT=Pattern.compile("[\\s\\u200b-\\u200f\\u2060\\ufeff*_`]");
    private static final Pattern[] TEMPLATES={
        Pattern.compile("并不(?:必然|一定)?(?:意味着|是|代表|等(?:同)?于|能|说明|表示|表明|证明)|并非|绝非|不(?:必然)?(?:意味着|代表|等(?:同)?于|表示|表明)|不能(?:直接)?(?:说明|证明)|未必(?:意味着|代表|说明|表明|证明|等于)|不能据此|不能(?:由此|因此)(?:推出|推断|断定|证明|说明)|不(?:一定|见得)(?:意味着|代表|说明|等于)"),
        Pattern.compile("而(?:不是|非)|不是[^。！？!?；;\\n]{0,180}而(?:是|在)|不在(?:于)?[^。！？!?；;\\n]{0,180}而在"),
        Pattern.compile("(?:不只是|不仅(?:仅)?)[^。！？!?；;\\n]{0,180}(?:更是|更|而是)|真正重要的是"),
        Pattern.compile("不(?:要|应|能)(?:简单|直接)?(?:把|将)[^。！？!?；;\\n]{0,100}(?:当作|当成|等同于)"),
        Pattern.compile("(?:但|不过|然而)[^。！？!?；;\\n]{0,12}(?:没有(?:给出|提供)|仍(?:需|待)|还要看)"),
        Pattern.compile("值得注意的是|需要指出的是|理性看待|保持关注|仅供参考|不构成(?:任何)?(?:投资|医疗|法律)?建议")
    };
    private static final Pattern TAIL=Pattern.compile("[,，]\\s*(?:而\\s*不\\s*是|而\\s*非)");
    private static final Pattern CONDITIONAL=Pattern.compile("如果|假如|假设|若|即使|虽然|尽管|只要|除非|当|为了|一旦|是否|不但|不是|不只是|不仅");
    private static final Pattern QUOTES=Pattern.compile("[“”‘’\"'「」『』]");
    private static final Pattern NUMBERED=Pattern.compile("(?m)^[ \\t]*(\\d+)(?:[.．](?=[ \\t]|【)[ \\t]*|[、)）][ \\t]*)(?=\\S)");
    static boolean hasTemplates(String text){
        String comparable=FORMAT.matcher(text==null?"":text).replaceAll("");
        for(Pattern pattern:TEMPLATES)if(pattern.matcher(comparable).find())return true;
        return false;
    }
    private static String cleanOpinion(String text){
        if(!hasTemplates(text))return text.trim();
        StringBuilder kept=new StringBuilder();
        for(String sentence:sentences(text)){
            if(!hasTemplates(sentence)){kept.append(sentence);continue;}
            Matcher tail=TAIL.matcher(sentence);
            if(tail.find()&&!QUOTES.matcher(sentence).find()){
                String prefix=sentence.substring(0,tail.start()).trim();
                int characters=prefix.replaceAll("[^\\p{L}\\p{N}_]","").length();
                if(characters>=8&&!CONDITIONAL.matcher(prefix).find()&&!hasTemplates(prefix))kept.append(prefix.replaceFirst("[，,；;：: ]+$","")).append('。');
            }
        }
        String result=kept.toString().trim().replaceAll("\\n[ \\t]*\\n(?:[ \\t]*\\n)+","\n\n");
        return hasTemplates(result)?"":result;
    }
    private static List<String> sentences(String text){
        List<String> result=new ArrayList<>();List<Character> stack=new ArrayList<>();int start=0;
        String opening="“‘「『\"",closing="”’」』\"";
        for(int i=0;i<text.length();i++){
            char character=text.charAt(i);int position=opening.indexOf(character);
            if(!stack.isEmpty()&&character==stack.get(stack.size()-1))stack.remove(stack.size()-1);
            else if(position>=0)stack.add(closing.charAt(position));
            if(stack.isEmpty()&&"。！？!?；;\n".indexOf(character)>=0){result.add(text.substring(start,i+1));start=i+1;}
        }
        if(start<text.length())result.add(text.substring(start));return result;
    }
    static String clean(String value){
        String text=value==null?"":value.trim();if(text.isEmpty()||!hasTemplates(text))return text;
        Matcher numbered=NUMBERED.matcher(text);List<Integer> starts=new ArrayList<>(),ends=new ArrayList<>();int expected=1;boolean valid=true;
        while(numbered.find()){
            if((starts.isEmpty()&&!text.substring(0,numbered.start()).trim().isEmpty())||!numbered.group(1).equals(String.valueOf(expected++)))valid=false;
            starts.add(numbered.start());ends.add(numbered.end());
        }
        List<String> parts=new ArrayList<>();
        if(valid&&!starts.isEmpty())for(int i=0;i<starts.size();i++){
            String part=text.substring(ends.get(i),i+1<starts.size()?starts.get(i+1):text.length()).trim();
            if(part.isEmpty()){valid=false;break;}parts.add(part);
        }
        boolean isNumbered=valid&&!parts.isEmpty();if(!isNumbered){parts.clear();parts.add(text);}
        List<String> cleaned=new ArrayList<>();for(String part:parts){String result=cleanOpinion(part);if(!result.isEmpty())cleaned.add(result);}
        if(cleaned.isEmpty())return "";
        if(isNumbered&&cleaned.size()>1){StringBuilder result=new StringBuilder();for(int i=0;i<cleaned.size();i++){if(i>0)result.append("\n\n");result.append(i+1).append(". ").append(cleaned.get(i));}return result.toString();}
        return cleaned.get(0);
    }
}
