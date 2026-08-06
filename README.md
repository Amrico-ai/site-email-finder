# Site Email Finder

An Apify Actor that checks a company's own website for a real, published email
address - a `mailto:` link or plain-text address on the homepage or a likely
contact/about page. No guessing, no paid lookups, no JavaScript execution,
never a full crawl.

This wraps my standalone [SiteEmailScraper](../SiteEmailScraper) script for a
single domain per call, which is what makes it a clean tool for an AI agent to
call once per company instead of me running the batch script by hand.

## Input

| Field | Required | Description |
|---|---|---|
| `domain` | yes | A bare domain, e.g. `"acme.com"` (not a full URL) |

## Output

```json
{
    "domain": "apify.com",
    "email": "support@apify.com",
    "source": "text_on_domain",
    "page": "https://apify.com/"
}
```

`source` is one of `mailto_on_domain` (highest confidence - a clickable email
link on the business's own site), `text_on_domain` (plain-text match in the
page body), `off_domain_found_on_site` (an email was found but on a different
domain, e.g. a personal Gmail listed as contact), or `not_found`.

## How it works

Fetches the homepage, then up to 6 more likely pages in order (`/contact-us`,
`/contact`, `/about-us`, `/about`, `/team`, `/our-team`, ...), stopping at the
first page with an email. Never follows links, never runs JavaScript - a
deliberate speed/simplicity tradeoff. Filters out common false positives:
font-license emails embedded in `@font-face` CSS comments, and responsive-image
filenames like `hero@1.2x-1.avif` that a naive regex would otherwise match.

## Why this exists

Full writeup: [Making my site-email-finder a tool my AI agent calls on its own](#) -
part of Apify's Content Program.
