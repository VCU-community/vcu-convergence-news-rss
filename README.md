# VCU Convergence News RSS

This project converts the three newest articles on [VCU Convergence News](https://convergence.vcu.edu/news/) into an RSS 2.0 feed for Beekeeper/commUNity.

## Public addresses

- Status page: `https://vcu-community.github.io/vcu-convergence-news-rss/`
- RSS feed: `https://vcu-community.github.io/vcu-convergence-news-rss/rss.xml`
- Source page: `https://convergence.vcu.edu/news/`

These GitHub Pages addresses will work after the repository is created and its first deployment succeeds.

## How it works

Every six hours, GitHub Actions:

1. Runs the fixture-based test suite.
2. Downloads the server-rendered Convergence News page.
3. Locates the dedicated news catalog and its article snippets.
4. Validates every article's title, link, ISO date, and description.
5. Removes duplicate article URLs and sorts articles by publication date.
6. Writes the three newest articles to `public/rss.xml`.
7. Validates the generated RSS and deploys `public/` to GitHub Pages.

If fetching, parsing, testing, or validation fails, the workflow stops before deployment. The last successful Pages deployment remains available.

## Extraction contract

| Field | Rule |
|---|---|
| Outer container | `cwtk-discovery-catalog#news` |
| Repeating item | `provost-news-article-snippet[data-cwtk="discoverable"]` |
| Title and link | `article h1 a` |
| Date | Listing-page `time[datetime]`, strict `YYYY-MM-DD` |
| Description | First nonempty paragraph in the item that does not contain `<time>` |
| GUID | Absolute article URL |
| Sort | Publication date, newest first |
| Output limit | Three unique articles |
| Timezone | `America/New_York`; date-only values use midnight |
| Pagination | None; all current articles are server-rendered on one page |
| Images | Not included in RSS |

The listing page is intentionally the date source. At least one individual article page has contained a malformed machine-readable date while the listing retained the correct ISO date.

## Repository setup

1. Create a public repository named `vcu-convergence-news-rss` under `VCU-Community`.
2. Add these files to the repository's `main` branch.
3. Open **Settings → Pages**.
4. Under **Build and deployment**, select **GitHub Actions** as the source.
5. Open **Actions**, select **Test and publish RSS feed**, and run it manually.
6. Confirm that the status page and direct `rss.xml` URL open.
7. Validate the feed with the W3C Feed Validation Service before connecting it to commUNity.

## Local commands

The project uses only the Python standard library.

```bash
python -m unittest -v
python generate_feed.py
```

Generated files are written to `public/`, which is intentionally excluded from Git.

## Maintenance

- Repository owner: `VCU-Community`
- Source owner: VCU Convergence
- Selector contract verified: August 20, 2026
- Refresh schedule: every six hours at minute 17
- Expected feed count: three articles
- Beekeeper destination: commUNity
- Known limitation: source markup changes require a parser and fixture update

When a workflow fails, first check the live source page for an outage, a renamed news catalog, missing fields, or changed date markup. Do not weaken validation only to make a failed deployment pass.
