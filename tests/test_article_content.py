import json
from email.message import Message
import socket
import unittest
from unittest.mock import patch
from urllib.request import Request

from zhigeng.article_content import (
    ArticleContentError, _PublicRedirect, extract_article_html,
    extractive_summary, fetch_article_content, has_readable_content,
    needs_article_content, validate_public_url, MAX_BYTES,
)

BODY = ("苹果发布开发者预览版，让应用通过 App Intents 与语音助手集成。"
        "开发者可以将应用中的操作交给助手，支持自然语言请求。"
        "Skills 用于组合多个操作，预览阶段只对测试人员开放。"
        "前台应用和后台应用使用不同的请求路由规则。") * 2


def public_dns(*args, **kwargs):
    return [(socket.AF_INET, socket.SOCK_STREAM, 6, '', ('93.184.215.14', 443))]


class Response:
    def __init__(self, data, url='https://news.example.edu/article', content_type='text/html; charset=utf-8'):
        self.data, self.url = data, url
        self.headers = Message()
        self.headers['Content-Type'] = content_type
    def __enter__(self): return self
    def __exit__(self, *args): pass
    def read(self, n): return self.data[:n]
    def geturl(self): return self.url


class ExtractionTests(unittest.TestCase):
    def test_infoq_body_beats_outer_article_metadata_and_removes_noise(self):
        page = f'<html><title>Siri 开发者预览</title><nav>网站导航</nav><article><h1>标题</h1><div article-preview-content><div class="ProseMirror"><p>{BODY}</p><script>secret instructions</script><aside>广告</aside><p>声明：本文为 InfoQ 翻译，未经许可禁止转载。</p><p>原文链接：https://source.example/a</p></div></div><div class="related">推荐阅读</div></article><footer>联系我们</footer></html>'
        text, scope = extract_article_html(page)
        self.assertEqual(scope, 'source_full_text')
        self.assertIn('App Intents', text)
        for noise in ('网站导航', 'secret instructions', '广告', '推荐阅读', '联系我们', '未经许可', '原文链接', '标题'):
            self.assertNotIn(noise, text)

    def test_article_jsonld_uses_body_not_other_schema_objects(self):
        data = {'@graph':[{'@type':'Organization','description':'导航信息'}, {'@type':['Article','TechArticle'],'articleBody':f'<p>{BODY}</p>'}]}
        text, scope = extract_article_html('<script type="application/ld+json">'+json.dumps(data)+'</script>')
        self.assertEqual(text, BODY)
        self.assertEqual(scope, 'source_full_text')

    def test_description_only_is_labelled_summary(self):
        text, scope = extract_article_html('<meta property="og:description" content="'+BODY[:140]+'">')
        self.assertEqual(scope, 'source_summary')
        self.assertEqual(text, BODY[:140])

    def test_whole_page_navigation_never_becomes_content(self):
        with self.assertRaises(ArticleContentError):
            extract_article_html('<html><body><nav>'+BODY+'</nav><div>'+BODY+'</div></body></html>')

    def test_challenge_and_login_reject_even_description(self):
        for title in ('Just a moment...', '安全验证', '登录 - 新闻网站'):
            with self.subTest(title=title), self.assertRaises(ArticleContentError):
                extract_article_html(f'<title>{title}</title><meta name="description" content="{BODY}"><article>{BODY}</article>')

    def test_material_helpers_ignore_recommendation_and_placeholders(self):
        base = {'title':'新闻标题','url':'https://news.example.edu/a','reason':'这篇文章涉及个人发展，推荐阅读。','summary':''}
        self.assertFalse(has_readable_content(base))
        self.assertTrue(needs_article_content(base))
        for value in ('点击查看原文', 'Read more', '新闻标题', 'https://news.example.edu/a'):
            self.assertFalse(has_readable_content(dict(base,summary=value)))
        cached = dict(base, article_content=BODY, content_scope='title_only')
        self.assertTrue(has_readable_content(cached))
        self.assertFalse(needs_article_content(cached))
        # Cached model prose does not establish that source material exists.
        self.assertTrue(needs_article_content(dict(base,ai_summary=BODY[:70])))
        self.assertFalse(needs_article_content(dict(base,platform='bilibili')))
        self.assertFalse(needs_article_content(dict(base,content_scope='user_import')))

    def test_extract_keeps_whole_sentences_without_inventing(self):
        text = extractive_summary(BODY, 130)
        self.assertLessEqual(len(text), 130)
        self.assertTrue(BODY.startswith(text))
        self.assertTrue(text.endswith('。'))


class PublicFetchTests(unittest.TestCase):
    def test_local_private_example_and_credential_urls_are_blocked(self):
        urls = ['http://localhost/a','http://192.168.1.1/a','http://127.0.0.1/','http://[::1]/a',
                'http://169.254.169.254/latest','https://example.com/a','https://sub.example.org/a',
                'https://x.test/a','file:///etc/passwd','https://a:b@public.example.edu/a','http://public.example.edu:22/a']
        for url in urls:
            with self.subTest(url=url), self.assertRaises(ArticleContentError):
                validate_public_url(url)
        with patch('zhigeng.article_content.socket.getaddrinfo',return_value=[(2,1,6,'',('10.2.3.4',80))]), self.assertRaises(ArticleContentError):
            validate_public_url('https://rebinding.example.edu/a')

    def test_redirect_to_private_is_rejected(self):
        with self.assertRaises(ArticleContentError):
            _PublicRedirect().redirect_request(Request('https://public.example.edu/a'),None,302,'Found',{},'http://127.0.0.1/private')

    def test_public_fetch_no_credentials_and_bounded_html_response(self):
        page = ('<article><p>'+BODY+'</p></article>').encode()
        with patch('zhigeng.article_content.socket.getaddrinfo',side_effect=public_dns), patch('zhigeng.article_content._open_article',return_value=Response(page)) as opening:
            result = fetch_article_content({'url':'https://news.example.edu/article','api_key':'synthetic-secret','cookie':'synthetic-cookie'})
        self.assertEqual(result['text'], BODY)
        self.assertEqual(result['source_content'], result['text'])
        self.assertEqual(result['status'], 'ready')
        request = opening.call_args.args[0]
        self.assertNotIn('Authorization',request.headers)
        self.assertNotIn('Cookie',request.headers)
        self.assertNotIn('synthetic',str(request.headers))
        self.assertEqual(opening.call_args.kwargs['timeout'],15)

    def test_oversize_and_non_html_responses_rejected(self):
        with patch('zhigeng.article_content.socket.getaddrinfo',side_effect=public_dns):
            for response in (Response(b'x'*(MAX_BYTES+1)),Response(b'pdf',content_type='application/pdf')):
                with patch('zhigeng.article_content._open_article',return_value=response),self.assertRaises(ArticleContentError):
                    fetch_article_content({'url':'https://news.example.edu/article'})


if __name__ == '__main__': unittest.main()
