import unittest
from datetime import datetime, timezone
from pathlib import Path
from xml.etree import ElementTree as ET

from generate_feed import (
    ATOM_NAMESPACE,
    FEED_URL,
    FeedGenerationError,
    build_rss,
    parse_articles,
    select_articles,
    validate_rss,
)


FIXTURE = Path(__file__).parent / "tests" / "fixtures" / "convergence_news.html"


class ParserTests(unittest.TestCase):
    def setUp(self):
        self.html = FIXTURE.read_text(encoding="utf-8")

    def test_parses_only_news_catalog_articles(self):
        articles = parse_articles(self.html)
        self.assertEqual(4, len(articles))
        self.assertEqual("Newest & most unusual story", articles[0].title)
        self.assertNotIn("Navigation link", [article.title for article in articles])

    def test_converts_relative_article_links_to_absolute_urls(self):
        article = parse_articles(self.html)[0]
        self.assertEqual(
            "https://convergence.vcu.edu/news/articles/newest.html", article.link
        )

    def test_parses_every_observed_iso_date(self):
        dates = [article.published.date().isoformat() for article in parse_articles(self.html)]
        self.assertEqual(
            ["2026-08-12", "2026-07-06", "2026-05-06", "2026-04-20"],
            dates,
        )

    def test_rejects_missing_catalog(self):
        with self.assertRaisesRegex(FeedGenerationError, "catalog"):
            parse_articles("<html><body><p>No news here</p></body></html>")

    def test_rejects_missing_required_field(self):
        html = """
        <cwtk-discovery-catalog id="news">
          <provost-news-article-snippet data-cwtk="discoverable">
            <article><div><h1><a href="/news/articles/a.html">A</a></h1>
            <p><time datetime="2026-08-12">August 12, 2026</time></p></div></article>
          </provost-news-article-snippet>
        </cwtk-discovery-catalog>
        """
        with self.assertRaisesRegex(FeedGenerationError, "description"):
            parse_articles(html)

    def test_rejects_malformed_date(self):
        html = self.html.replace('datetime="2026-08-12"', 'datetime="2026-08-224"', 1)
        with self.assertRaisesRegex(FeedGenerationError, "Invalid article date"):
            parse_articles(html)


class SelectionTests(unittest.TestCase):
    def setUp(self):
        self.articles = parse_articles(FIXTURE.read_text(encoding="utf-8"))

    def test_deduplicates_sorts_and_limits(self):
        mixed = [self.articles[2], self.articles[0], self.articles[1], self.articles[0]]
        selected = select_articles(mixed, limit=3)
        self.assertEqual(
            ["2026-08-12", "2026-07-06", "2026-05-06"],
            [article.published.date().isoformat() for article in selected],
        )
        self.assertEqual(3, len({article.link for article in selected}))

    def test_fails_when_expected_count_is_not_available(self):
        with self.assertRaisesRegex(FeedGenerationError, "Expected 3"):
            select_articles(self.articles[:2], limit=3)


class RssTests(unittest.TestCase):
    def setUp(self):
        parsed = parse_articles(FIXTURE.read_text(encoding="utf-8"))
        self.articles = select_articles(parsed, limit=3)
        self.rss = build_rss(
            self.articles, datetime(2026, 8, 20, 16, 0, tzinfo=timezone.utc)
        )

    def test_builds_well_formed_rss_with_required_fields(self):
        validate_rss(self.rss, expected_count=3)
        root = ET.fromstring(self.rss)
        channel = root.find("channel")
        self.assertIsNotNone(channel)
        self.assertEqual(3, len(channel.findall("item")))
        self_link = channel.find(f"{{{ATOM_NAMESPACE}}}link")
        self.assertEqual(FEED_URL, self_link.get("href"))

    def test_preserves_special_characters_as_text(self):
        root = ET.fromstring(self.rss)
        first = root.find("channel/item")
        self.assertEqual("Newest & most unusual story", first.findtext("title"))
        self.assertIn("curly “quotes”", first.findtext("description"))

    def test_guid_is_the_stable_article_url(self):
        root = ET.fromstring(self.rss)
        for item in root.findall("channel/item"):
            self.assertEqual(item.findtext("link"), item.findtext("guid"))
            self.assertEqual("true", item.find("guid").get("isPermaLink"))


if __name__ == "__main__":
    unittest.main()
