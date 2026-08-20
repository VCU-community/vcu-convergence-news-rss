#!/usr/bin/env python3
"""Generate the VCU Convergence News RSS feed and status page."""

from __future__ import annotations

import sys
from dataclasses import dataclass
from datetime import date, datetime, time, timezone
from email.utils import format_datetime
from html import escape
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urljoin, urlparse
from urllib.request import Request, urlopen
from xml.etree import ElementTree as ET
from zoneinfo import ZoneInfo


SOURCE_URL = "https://convergence.vcu.edu/news/"
FEED_URL = "https://vcu-community.github.io/vcu-convergence-news-rss/rss.xml"
SITE_URL = "https://vcu-community.github.io/vcu-convergence-news-rss/"
FEED_TITLE = "VCU Convergence News"
FEED_DESCRIPTION = "The three newest articles from VCU Convergence News."
ITEM_LIMIT = 3
TIMEZONE = ZoneInfo("America/New_York")
OUTPUT_DIR = Path("public")
USER_AGENT = (
    "VCU-commUNity-Convergence-RSS/1.0 "
    "(+https://vcu-community.github.io/vcu-convergence-news-rss/)"
)
ATOM_NAMESPACE = "http://www.w3.org/2005/Atom"


class FeedGenerationError(RuntimeError):
    """Raised when publishing would produce an incomplete or misleading feed."""


@dataclass(frozen=True)
class Article:
    title: str
    link: str
    published: datetime
    description: str


def normalize_text(parts: list[str]) -> str:
    return " ".join("".join(parts).split())


class ConvergenceNewsParser(HTMLParser):
    """Parse server-rendered article snippets from the Convergence news catalog."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.catalog_found = False
        self.in_catalog = False
        self.current: dict[str, object] | None = None
        self.in_heading = False
        self.capture_title = False
        self.current_paragraph: list[str] | None = None
        self.paragraph_has_time = False
        self.articles: list[dict[str, str]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attributes = dict(attrs)

        if tag == "cwtk-discovery-catalog" and attributes.get("id") == "news":
            self.catalog_found = True
            self.in_catalog = True
            return

        if (
            self.in_catalog
            and tag == "provost-news-article-snippet"
            and attributes.get("data-cwtk") == "discoverable"
        ):
            if self.current is not None:
                raise FeedGenerationError("Nested news article snippets were found.")
            self.current = {
                "title_parts": [],
                "href": "",
                "date": "",
                "description": "",
            }
            return

        if self.current is None:
            return

        if tag == "h1":
            self.in_heading = True
        elif tag == "a" and self.in_heading:
            self.current["href"] = attributes.get("href") or ""
            self.capture_title = True
        elif tag == "p":
            self.current_paragraph = []
            self.paragraph_has_time = False
        elif tag == "time":
            self.current["date"] = attributes.get("datetime") or ""
            if self.current_paragraph is not None:
                self.paragraph_has_time = True

    def handle_endtag(self, tag: str) -> None:
        if tag == "cwtk-discovery-catalog":
            self.in_catalog = False
            return

        if self.current is None:
            return

        if tag == "a" and self.capture_title:
            self.capture_title = False
        elif tag == "h1":
            self.in_heading = False
            self.capture_title = False
        elif tag == "p" and self.current_paragraph is not None:
            paragraph = normalize_text(self.current_paragraph)
            if paragraph and not self.paragraph_has_time and not self.current["description"]:
                self.current["description"] = paragraph
            self.current_paragraph = None
            self.paragraph_has_time = False
        elif tag == "provost-news-article-snippet":
            raw = {
                "title": normalize_text(self.current["title_parts"]),  # type: ignore[arg-type]
                "href": str(self.current["href"]),
                "date": str(self.current["date"]),
                "description": str(self.current["description"]),
            }
            missing = [name for name, value in raw.items() if not value]
            if missing:
                raise FeedGenerationError(
                    "A news article is missing required field(s): " + ", ".join(missing)
                )
            self.articles.append(raw)
            self.current = None

    def handle_data(self, data: str) -> None:
        if self.current is None:
            return
        if self.capture_title:
            title_parts = self.current["title_parts"]
            assert isinstance(title_parts, list)
            title_parts.append(data)
        if self.current_paragraph is not None:
            self.current_paragraph.append(data)


def parse_date(value: str) -> datetime:
    try:
        parsed = date.fromisoformat(value)
    except ValueError as exc:
        raise FeedGenerationError(f"Invalid article date: {value!r}") from exc
    return datetime.combine(parsed, time.min, tzinfo=TIMEZONE)


def parse_articles(html: str, source_url: str = SOURCE_URL) -> list[Article]:
    parser = ConvergenceNewsParser()
    parser.feed(html)
    parser.close()

    if not parser.catalog_found:
        raise FeedGenerationError("The expected Convergence news catalog was not found.")
    if not parser.articles:
        raise FeedGenerationError("No Convergence news articles were found.")

    source = urlparse(source_url)
    articles: list[Article] = []
    for raw in parser.articles:
        link = urljoin(source_url, raw["href"])
        parsed_link = urlparse(link)
        if (
            parsed_link.scheme not in {"http", "https"}
            or parsed_link.netloc != source.netloc
            or not parsed_link.path.startswith("/news/articles/")
        ):
            raise FeedGenerationError(f"Unexpected article link: {link}")
        articles.append(
            Article(
                title=raw["title"],
                link=link,
                published=parse_date(raw["date"]),
                description=raw["description"],
            )
        )
    return articles


def select_articles(articles: list[Article], limit: int = ITEM_LIMIT) -> list[Article]:
    if limit < 1:
        raise FeedGenerationError("The item limit must be at least one.")

    unique: list[Article] = []
    seen_links: set[str] = set()
    for article in articles:
        if article.link not in seen_links:
            seen_links.add(article.link)
            unique.append(article)

    selected = sorted(unique, key=lambda item: item.published, reverse=True)[:limit]
    if len(selected) != limit:
        raise FeedGenerationError(
            f"Expected {limit} unique articles but found only {len(selected)}."
        )
    return selected


def fetch_source(url: str = SOURCE_URL) -> str:
    request = Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urlopen(request, timeout=30) as response:
            if response.status != 200:
                raise FeedGenerationError(f"Source returned HTTP {response.status}.")
            content_type = response.headers.get_content_type()
            if content_type != "text/html":
                raise FeedGenerationError(
                    f"Expected HTML from source but received {content_type}."
                )
            return response.read().decode(response.headers.get_content_charset() or "utf-8")
    except FeedGenerationError:
        raise
    except Exception as exc:
        raise FeedGenerationError(f"Could not download {url}: {exc}") from exc


def build_rss(articles: list[Article], built_at: datetime | None = None) -> bytes:
    built_at = built_at or datetime.now(timezone.utc)
    if built_at.tzinfo is None:
        raise FeedGenerationError("Feed build time must be timezone-aware.")

    ET.register_namespace("atom", ATOM_NAMESPACE)
    rss = ET.Element("rss", {"version": "2.0"})
    channel = ET.SubElement(rss, "channel")
    ET.SubElement(channel, "title").text = FEED_TITLE
    ET.SubElement(channel, "link").text = SOURCE_URL
    ET.SubElement(channel, "description").text = FEED_DESCRIPTION
    ET.SubElement(channel, "language").text = "en-us"
    ET.SubElement(channel, "lastBuildDate").text = format_datetime(built_at)
    ET.SubElement(channel, "generator").text = "VCU commUNity webpage-to-RSS generator"
    ET.SubElement(channel, "ttl").text = "360"
    ET.SubElement(
        channel,
        f"{{{ATOM_NAMESPACE}}}link",
        {"href": FEED_URL, "rel": "self", "type": "application/rss+xml"},
    )

    for article in articles:
        item = ET.SubElement(channel, "item")
        ET.SubElement(item, "title").text = article.title
        ET.SubElement(item, "link").text = article.link
        ET.SubElement(item, "guid", {"isPermaLink": "true"}).text = article.link
        ET.SubElement(item, "pubDate").text = format_datetime(article.published)
        ET.SubElement(item, "description").text = article.description

    ET.indent(rss, space="  ")
    return ET.tostring(rss, encoding="utf-8", xml_declaration=True)


def validate_rss(xml_data: bytes, expected_count: int = ITEM_LIMIT) -> None:
    try:
        root = ET.fromstring(xml_data)
    except ET.ParseError as exc:
        raise FeedGenerationError(f"Generated RSS is not valid XML: {exc}") from exc

    if root.tag != "rss" or root.get("version") != "2.0":
        raise FeedGenerationError("Generated document is not RSS 2.0.")
    channel = root.find("channel")
    if channel is None:
        raise FeedGenerationError("Generated RSS is missing its channel.")

    for field in ("title", "link", "description", "language", "lastBuildDate", "generator", "ttl"):
        if not (channel.findtext(field) or "").strip():
            raise FeedGenerationError(f"Generated RSS channel is missing {field}.")

    self_link = channel.find(f"{{{ATOM_NAMESPACE}}}link")
    if self_link is None or self_link.get("href") != FEED_URL:
        raise FeedGenerationError("Generated RSS has an incorrect Atom self-link.")

    items = channel.findall("item")
    if len(items) != expected_count:
        raise FeedGenerationError(
            f"Generated RSS contains {len(items)} items; expected {expected_count}."
        )

    guids: set[str] = set()
    for item in items:
        for field in ("title", "link", "guid", "pubDate", "description"):
            if not (item.findtext(field) or "").strip():
                raise FeedGenerationError(f"Generated RSS item is missing {field}.")
        guid = item.findtext("guid") or ""
        if guid in guids:
            raise FeedGenerationError(f"Generated RSS contains duplicate GUID: {guid}")
        guids.add(guid)


def build_status_page(articles: list[Article], built_at: datetime) -> str:
    article_rows = "\n".join(
        "        <li>"
        f'<a href="{escape(article.link, quote=True)}">{escape(article.title)}</a> '
        f"— {article.published.strftime('%B %-d, %Y')}"
        "</li>"
        for article in articles
    )
    return f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{escape(FEED_TITLE)} RSS</title>
  <style>
    body {{ margin: 0 auto; max-width: 48rem; padding: 2rem; font: 1rem/1.6 system-ui, sans-serif; color: #222; }}
    h1 {{ line-height: 1.2; }}
    a {{ color: #006894; }}
    code {{ background: #f2f2f2; padding: .1rem .3rem; }}
  </style>
</head>
<body>
  <main>
    <h1>{escape(FEED_TITLE)} RSS</h1>
    <p>This page publishes the three newest articles from
      <a href="{escape(SOURCE_URL, quote=True)}">VCU Convergence News</a>.</p>
    <p><a href="rss.xml">Open the RSS feed</a></p>
    <h2>Current feed items</h2>
    <ol>
{article_rows}
    </ol>
    <p>Last generated: <time datetime="{built_at.isoformat()}">{escape(format_datetime(built_at))}</time></p>
  </main>
</body>
</html>
"""


def generate(output_dir: Path = OUTPUT_DIR) -> list[Article]:
    html = fetch_source()
    articles = select_articles(parse_articles(html))
    built_at = datetime.now(timezone.utc)
    rss = build_rss(articles, built_at)
    validate_rss(rss)

    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "rss.xml").write_bytes(rss)
    (output_dir / "index.html").write_text(
        build_status_page(articles, built_at), encoding="utf-8"
    )
    return articles


def main() -> int:
    try:
        articles = generate()
    except FeedGenerationError as exc:
        print(f"Feed generation failed: {exc}", file=sys.stderr)
        return 1

    print(f"Generated {len(articles)} articles in {OUTPUT_DIR}/rss.xml")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
