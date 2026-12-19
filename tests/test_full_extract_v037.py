"""Offline fixtures for the structure of a public NPR/AP story and JSON-LD leads."""
import json
import unittest

from zhigeng.article_content import extract_article_html


LEAD = ("The public library opened its old map room on Saturday after several months of repairs. "
        "Volunteers spent the winter cleaning and indexing the collection.")
ENDING = ("The last drawer held a hand-drawn trail map from a retired surveyor. "
          "Her family donated the original field notes to the library last year.")


def markup(body):
    data = {"@graph": [{"@type": "NewsArticle", "articleBody": body}]}
    return '<script type="application/ld+json">' + json.dumps(data) + '</script>'


class FullExtractionTests(unittest.TestCase):
    def test_npr_story_body_keeps_paragraphs_subheads_inline_links_and_last_sentence(self):
        # Mirrors the order and wrappers on NPR nx-s1-6076829, with invented prose.
        lines = [LEAD]
        parts = ['<p>' + LEAD.replace("old map room", '<a class="internallink">old map room</a>') + '</p>']
        for i in range(2, 20):
            if i in (8, 13, 17):
                lines.append(f"Section {i}")
                parts.append(f'<h3 class="edTag"><strong>{lines[-1]}</strong></h3>')
            if i in (2, 19):
                parts.append('<div class="bucketwrap internallink insettwocolumn">'
                             '<h3 class="slug"><a>World</a></h3><h3>A different story</h3></div>')
            lines.append(f"The index for shelf {i} included a description of each map and its original date.")
            parts.append(f'<p>{lines[-1]}</p>')
        page = f"""
        <article class="story">
          <div class="storytitle"><h1>New Maps</h1></div><div id="story-meta">Author and date</div>
          <div id="storytext" class="storytext storylocation linkLocation">
            <div class="bucketwrap image large"><div class="credit-caption">
              <p>Photo caption</p><span>Photo credit</span>
            </div></div>
            <aside class="ad-wrap backstage">Advertisement</aside>
            <div class="sponsor-message">Sponsor Message</div>
            {''.join(parts)}
            <aside class="mid-story-recommendations-mount-piano">Also read</aside>
            <p>{ENDING}</p>
          </div>
          <div class="anti-fraud-message">Interview payment notice</div><div class="tags">Libraries</div>
        </article>"""
        expected = "\n".join([*lines, ENDING])
        self.assertEqual(len(expected.splitlines()), 23)
        for prefix in ("", markup(LEAD)):
            with self.subTest(has_json=bool(prefix)):
                self.assertEqual(extract_article_html(prefix + page), (expected, "source_full_text"))

    def test_story_photo_filter_does_not_drop_other_publishers_figure_explanations(self):
        fig = "<figure><figcaption>Map symbols</figcaption></figure>"
        page = f'<p>{LEAD}</p>{fig}<p>{ENDING}</p>'
        for marker in ('class="storytext"', 'id="storytext"'):
            self.assertEqual(extract_article_html(f'<div {marker}>{page}</div>')[0], LEAD + "\n" + ENDING)
        self.assertIn("Map symbols", extract_article_html(f"<article>{page}</article>")[0])

    def test_jsonld_lead_never_displaces_a_matching_continuation(self):
        article = f"<article><p>{LEAD}</p><p>{ENDING}</p></article>"
        for lead in (LEAD, LEAD[:-5] + "…", LEAD.replace("Saturday ", "Saturday\n")):
            self.assertEqual(extract_article_html(markup(lead) + article), (LEAD + "\n" + ENDING, "source_full_text"))

    def test_rewritten_standfirst_yields_to_a_substantially_longer_marked_body(self):
        teaser = LEAD.replace("The public library", "A community library")
        for marker in ('itemprop="articleBody"', 'class="article-body"', 'id="story-body"'):
            page = f'<article><h1>Library update</h1><div {marker}><p>{LEAD}</p><p>{ENDING}</p></div></article>'
            self.assertEqual(extract_article_html(markup(teaser) + page)[0], LEAD + "\n" + ENDING)

    def test_full_jsonld_survives_teasers_headings_and_large_unrelated_wrappers(self):
        full = LEAD + "\n" + ENDING
        for page in (f"<article><p>{LEAD}</p></article>",
                     f"<article><h1>Front page</h1><p>{LEAD}</p><p>{ENDING}</p></article>",
                     f"<main><p>{full}</p>" + "".join(f"<p>{i}. {LEAD}</p>" for i in range(8)) + "</main>"):
            self.assertEqual(extract_article_html(markup(full) + page), (full, "source_full_text"))

    def test_nested_recommendations_are_not_promoted_to_main_article(self):
        card = f'<div class="article-body"><p>{ENDING}</p><p>{LEAD}</p></div>'
        for panel in (f'<aside>{card}</aside>', f'<div class="recommendations">{card}</div>',
                      f'<div hidden>{card}</div>', f'<div class="bucketwrap internallink">{card}</div>'):
            page = f'<article><div id="storytext"><p>{LEAD}</p>{panel}</div></article>'
            self.assertEqual(extract_article_html(page)[0], LEAD)


if __name__ == "__main__":
    unittest.main()
