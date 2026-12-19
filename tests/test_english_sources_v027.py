import unittest
from html import escape
from unittest.mock import patch
from zhigeng.sources import parse_rss
from zhigeng.article_content import needs_article_content
from zhigeng.store import ENGLISH_SOURCES
from zhigeng.ai import prepare_articles, INSTRUCTIONS
from zhigeng.brief_presentation import display_summary

def feed(text, full_text=''):
    return ('<rss><channel><item><title>Learning with examples</title>'
            '<link>https://www.bbc.co.uk/programmes/test-english</link>'
            '<description>' + escape(text) + '</description>'
            '<content>' + escape(full_text) + '</content></item></channel></rss>').encode()

class EnglishSourceTests(unittest.TestCase):
    def test_podcast_retains_lesson_and_discards_promotion(self):
        for source, tail in zip(ENGLISH_SOURCES[:2], ['6 Minute English now has a VIDEO VERSION!', 'TRANSCRIPT AND WORKSHEET']):
            lesson = 'Learn how to use have to, be meant to and the second conditional. ' * 5
            row = parse_rss(feed(lesson + tail + ' Subscribe and follow us.'), dict(source, id=1))[0]
            self.assertEqual(row['summary'], lesson.strip())
            self.assertEqual(row['content_scope'], 'podcast_description')
            self.assertFalse(needs_article_content(row))
            prepared = prepare_articles([row])[0]
            self.assertEqual(prepared['content_scope'], 'podcast_description')
            self.assertNotIn('Subscribe', prepared['summary'])
            self.assertIn('不能声称听过音频', INSTRUCTIONS)

    def test_older_podcast_promotional_paragraphs_are_removed(self):
        lesson = ('Beth and Neil discuss what they collect and the grammar of quantities.\n'
                  "Learn to use 'absolutely loads of', 'some' and 'only a few'.")
        tails = [
            'Get a free transcript and quiz at bbclearningenglish.com.',
            'Learn English from authentic BBC programme clips. Get a free worksheet for this episode.',
            'Read along with this podcast with the free transcript, and practise the vocabulary using the quiz.',
            'As always, find a free transcript, worksheet and quiz for this episode on our website:',
            '✔️ Find a free worksheet, transcript and interactive quiz to help you learn:',
            'Find a full transcript and worksheet for this episode at: https://www.bbc.co.uk/learningenglish',
            'Have you signed up to our email newsletter yet? Get weekly tips here:',
            'Subscribe to our newsletters here: https://www.bbc.co.uk/send/u178220599',
            'You can find a quiz and worksheet to test what you have learned here:',
            "To practise what you've learnt in this episode, try the free quiz.",
            "Have you tried our podcast 'Real Easy English'? Find a transcript here:",
            'Find our other podcasts by searching BBC Learning English in your podcast app.',
            'Check out this video series about conditionals - all videos come with a free worksheet:',
            'LEARN ABOUT TENSES:\nhttps://www.bbc.co.uk/learningenglish/english/features/tenses_with_georgie',
            'Listen to natural English conversations with Real Easy English: https://www.bbc.co.uk/learningenglish',
            'Listen to Hannah’s podcast What in the World https://www.bbc.co.uk/programmes/example',
        ]
        for source in ENGLISH_SOURCES[:2]:
            for tail in tails:
                with self.subTest(source=source['name'], tail=tail):
                    row = parse_rss(feed(lesson + '\n' + tail + '\nSubscribe to our newsletter.'), dict(source, id=1))[0]
                    self.assertEqual(row['summary'], lesson)

    def test_lesson_paragraphs_and_vocabulary_are_preserved(self):
        lesson = ('We discuss why people subscribe to newspapers and read a newsletter.\n'
                  "Learn about reported speech, and how to use 'may' or 'might' to speculate.\n"
                  'A transcript records spoken words; a worksheet helps students practise.')
        row = parse_rss(feed(lesson), dict(ENGLISH_SOURCES[0], id=1))[0]
        self.assertEqual(row['summary'], lesson)

    def test_extended_content_drops_the_same_promotional_tail(self):
        lesson = 'We explain how the second conditional describes imaginary situations. ' * 6
        text = lesson + '\nGet a free worksheet and transcript for this episode.\nSubscribe to our newsletter.'
        row = parse_rss(feed('Learn about the second conditional.', text), dict(ENGLISH_SOURCES[1], id=1))[0]
        self.assertEqual(row['source_content'], lesson.strip())
        self.assertEqual(row['content_scope'], 'podcast_description')

    def test_ordinary_rss_is_not_trimmed_by_learning_source_rule(self):
        text = 'An article discusses the phrase TRANSCRIPT AND WORKSHEET as its actual topic.'
        row = parse_rss(feed(text), dict(ENGLISH_SOURCES[2], id=2))[0]
        self.assertIn('TRANSCRIPT AND WORKSHEET', row['summary'])
        self.assertNotEqual(row['content_scope'], 'podcast_description')

    def test_kept_body_above_generation_upper_bound_still_displays_without_short_original(self):
        body = '这份已有正文解释了研究步骤与实验记录，保留了具体时间、对象、条件和后续观察。' * 130
        self.assertGreater(len(body), 4000)
        row = dict(title='研究记录与观察方法', summary='', ai_summary=body)
        self.assertEqual(display_summary(row), body)

    def test_forced_edit_does_not_replace_podcast_with_thin_landing_page(self):
        import tempfile
        from pathlib import Path
        from zhigeng.store import Store, now_iso
        from zhigeng.engine import Engine
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(Path(tmp))
            row = parse_rss(feed('Learn the second conditional for imaginary situations. ' * 7), dict(ENGLISH_SOURCES[1], id=1))[0]
            store.put_items([row])
            with patch('zhigeng.engine.fetch_article_content', side_effect=AssertionError('Podcast landing page should not replace lesson')):
                result, report = Engine(store)._complete_article_material([row], lambda _: None, force=True)
            self.assertEqual(result[0]['summary'], row['summary'])

if __name__ == '__main__': unittest.main()
