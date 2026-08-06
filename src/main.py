"""
Site Email Finder - Apify Actor

Wraps my standalone SiteEmailScraper script as an Actor that takes one
company domain and returns the real, published email address on that
business's own website - a mailto: link or plain-text address on the
homepage or a likely contact/about page. No guessing, no paid lookups,
no JavaScript execution, never a full crawl.

This is the same scraping logic I use locally against lead lists, just
wrapped for a single domain per call instead of a domains.txt batch file -
which is what makes it a clean, unambiguous tool for an AI agent to call
once per company instead of me running the batch script by hand.
"""

import json
import logging
import os
import re
import ssl
import urllib.request

from apify_client import ApifyClient

logging.basicConfig(level=logging.INFO, format="%(message)s")
log = logging.getLogger(__name__)
logging.getLogger("apify_client").setLevel(logging.WARNING)

TIMEOUT = 6
MAX_PAGES_PER_DOMAIN = 7  # home + up to 6 more, never a crawl - stops at first hit
CONTACT_PATHS = [
    "/contact-us", "/contact", "/contact-us.html", "/pages/contact",
    "/about-us", "/about", "/team", "/our-team", "/meet-the-team", "/staff",
]

EMAIL_RE = re.compile(r"[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}")
MAILTO_RE = re.compile(r'mailto:([a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,})', re.IGNORECASE)

# Junk emails that show up in themes/plugins/share widgets, not real contacts.
# Font foundries specifically: @font-face CSS often embeds a license-attribution
# email in comments, which a naive scrape picks up as if it were the business's
# own contact - seen in practice (impallari@gmail.com, info@indiantypefoundry.com).
JUNK_HINTS = ("example.com", "sentry.io", "wixpress.com", "godaddy.com",
              "schema.org", "yoursite.com", "domain.com", "email.com", "test.com",
              "mystore.com", "yourstore.myshopify.com", "sentry-next.wixpress.com",
              "myfonts.com", "fonts.com", "fontshop.com", "houseind.com",
              "latofonts.com", "latinotype.com", "indiantypefoundry.com")

# Responsive-image srcset filenames look like emails to a naive regex -
# "hero@1.2x-1.avif" matches [x]@[y].[2+ letters] perfectly. Reject any match
# whose "TLD" is actually a file extension.
NOT_A_TLD = {
    "png", "jpg", "jpeg", "gif", "webp", "svg", "ico", "avif", "bmp", "tif", "tiff",
    "css", "js", "mjs", "json", "woff", "woff2", "ttf", "eot", "otf", "mp4", "webm",
}


def _looks_like_email(addr: str) -> bool:
    tld = addr.rsplit(".", 1)[-1].lower() if "." in addr else ""
    return tld not in NOT_A_TLD


def _fetch(url: str) -> str:
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    req = urllib.request.Request(url, headers={
        "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                      "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120 Safari/537.36"
    })
    with urllib.request.urlopen(req, timeout=TIMEOUT, context=ctx) as resp:
        raw = resp.read(500_000)  # cap read size, don't pull huge pages
        return raw.decode("utf-8", errors="ignore")


def _clean_domain(d: str) -> str:
    d = (d or "").strip().lower()
    d = re.sub(r"^https?://", "", d)
    d = re.sub(r"^www\.", "", d)
    return d.rstrip("/")


def _extract_emails(html: str, domain: str):
    """Return (on_domain_mailto, off_domain_mailto, on_domain_text, off_domain_text)."""
    on_mailto, off_mailto, on_text, off_text = [], [], [], []
    for m in MAILTO_RE.findall(html):
        email = m.lower()
        if any(h in email for h in JUNK_HINTS) or not _looks_like_email(email):
            continue
        (on_mailto if email.endswith("@" + domain) else off_mailto).append(email)
    for m in EMAIL_RE.findall(html):
        email = m.lower()
        if any(h in email for h in JUNK_HINTS) or not _looks_like_email(email):
            continue
        (on_text if email.endswith("@" + domain) else off_text).append(email)
    return on_mailto, off_mailto, on_text, off_text


def scrape_domain(domain: str) -> dict:
    domain = _clean_domain(domain)
    result = {"domain": domain, "email": "", "source": "not_found", "page": ""}
    if not domain:
        return result

    pages_tried = 0
    for scheme in ("https://", "http://"):
        home_url = f"{scheme}{domain}/"
        try:
            html = _fetch(home_url)
        except Exception as exc:
            log.info(f"   ({scheme.rstrip('://')} fetch failed: {exc})")
            continue
        pages_tried += 1
        on_m, off_m, on_t, off_t = _extract_emails(html, domain)
        if on_m:
            result.update(email=on_m[0], source="mailto_on_domain", page=home_url)
            return result
        if on_t:
            result.update(email=on_t[0], source="text_on_domain", page=home_url)
            return result
        best_off = off_m or off_t
        if best_off:
            result.update(email=best_off[0], source="off_domain_found_on_site", page=home_url)
        break  # got a real fetch, don't try the other scheme too

    if pages_tried and not result["email"]:
        for path in CONTACT_PATHS:
            if pages_tried >= MAX_PAGES_PER_DOMAIN:
                break
            try:
                html = _fetch(f"https://{domain}{path}")
            except Exception:
                continue
            pages_tried += 1
            on_m, off_m, on_t, off_t = _extract_emails(html, domain)
            if on_m:
                result.update(email=on_m[0], source="mailto_on_domain", page=f"https://{domain}{path}")
                return result
            if on_t:
                result.update(email=on_t[0], source="text_on_domain", page=f"https://{domain}{path}")
                return result

    return result


# -- Apify I/O ----------------------------------------------------------------

def read_input(client: ApifyClient) -> dict:
    kv_id = os.environ.get("APIFY_DEFAULT_KEY_VALUE_STORE_ID", "")
    key = os.environ.get("APIFY_INPUT_KEY", "INPUT")
    if kv_id:
        record = client.key_value_store(kv_id).get_record(key)
        return record["value"] if record else {}
    local = os.path.join(os.path.dirname(__file__), "INPUT.json")
    if os.path.exists(local):
        with open(local, encoding="utf-8") as f:
            return json.load(f)
    return {}


def push_result(client: ApifyClient, item: dict) -> None:
    dataset_id = os.environ.get("APIFY_DEFAULT_DATASET_ID", "")
    if dataset_id:
        client.dataset(dataset_id).push_items(json.dumps([item]))
    else:
        print(json.dumps(item, ensure_ascii=True))


def main():
    token = os.environ.get("APIFY_TOKEN", "")
    client = ApifyClient(token)
    inp = read_input(client)

    domain = (inp.get("domain") or "").strip()
    if not domain:
        log.error("❌ Missing required input: domain (e.g. \"acme.com\").")
        raise SystemExit(1)

    log.info(f"🔎 Checking {domain} for a published contact email...")
    result = scrape_domain(domain)

    if result["email"]:
        log.info(f"✅ Found: {result['email']}  (source: {result['source']}, page: {result['page']})")
    else:
        log.info("⚠️  No published email found in the homepage or likely contact/about pages.")

    push_result(client, result)


if __name__ == "__main__":
    main()
