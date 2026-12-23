#!/usr/bin/env python3
"""
hiring-intent-scanner: fetch.py

Searches current job postings for roles that signal buying intent, groups them
by employer, and ranks the employers with a transparent intent score.

Postings come from The Jobs API (https://thejobsapi.com), which collects them
from job boards, employer career sites and applicant tracking systems.
The US demo needs no key.

Usage:
    python3 scripts/fetch.py Engineer --demo --stdout
    python3 scripts/fetch.py "Head of Developer Relations" "Growth Engineer"
    python3 scripts/fetch.py "RevOps Manager" --country US --window 7d
    python3 scripts/fetch.py "Growth Engineer" --keywords "fintech OR payments"
    python3 scripts/fetch.py --roles-file roles.txt --output results.json
    python3 scripts/fetch.py "Growth Engineer" --dry-run
    python3 scripts/fetch.py "Growth Engineer" --fixture evals/fixtures/sample-response.json --stdout

Output: JSON written to --output (default: hiring-intent-YYYY-MM-DD.json)
        or printed to stdout with --stdout

Environment:
    THEJOBSAPI_KEY   required for account searches -- https://thejobsapi.com/sign-up
                     not needed with --demo, --fixture or --dry-run

Account searches use plan requests and job records. Each run
is bounded by --max-jobs and --max-requests.
"""

from __future__ import annotations

import argparse
import http.client
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone

DEMO_URL = "https://api.thejobsapi.com/v1/demo/jobs"
API_URL = "https://api.thejobsapi.com/v1/jobs"
USER_AGENT = "opendirectory-hiring-intent-scanner/1.0"

SIGN_UP_URL = "https://thejobsapi.com/sign-up"
PRICING_URL = "https://thejobsapi.com/pricing"
KEYS_URL = "https://thejobsapi.com/dashboard/keys"
ERRORS_URL = "https://thejobsapi.com/docs/errors"
SOURCES_URL = "https://thejobsapi.com/sources"

COUNTRIES = ("US", "CA", "GB", "AU", "DE")
WINDOWS = ("1h", "24h", "7d", "30d", "6m")

PAGE_SIZE = 100            # job records asked for per request, at most
DEFAULT_MAX_JOBS = 200     # job records one run may spend
DEFAULT_MAX_REQUESTS = 10  # HTTP requests one run may spend, retries included
MAX_JOBS_CEILING = 5000
MAX_REQUESTS_CEILING = 200
MAX_RETRIES = 2            # per page, for rate limits and 502/503/504
MAX_WAIT_SECONDS = 30      # never sleep longer than this on Retry-After
TIMEOUT_SECONDS = 30
MAX_TITLE_QUERY = 2000     # the API's limit for `title`
MAX_KEYWORDS = 500         # the API's limit for `q`
MAX_POSTINGS_PER_COMPANY = 10
EXCERPT_CHARS = 1200

# "Lead" counts as seniority, but not in "lead generation" or "lead gen".
LEADERSHIP_RE = re.compile(
    r"\b(head|vp|svp|evp|vice president|director|chief|principal|founding|lead(?!\s+gen))\b",
    re.IGNORECASE,
)


class ScanError(Exception):
    """A failure the user can act on. `partial_ok` means earlier pages are still usable."""

    def __init__(self, message: str, partial_ok: bool = False):
        super().__init__(message)
        self.partial_ok = partial_ok


# ---------------------------------------------------------------------------
# HTTP
# ---------------------------------------------------------------------------

class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Refuse redirects so the Authorization header never reaches another host."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


_opener = urllib.request.build_opener(_NoRedirect)


def http_get(url: str, headers: dict, timeout: int = TIMEOUT_SECONDS):
    req = urllib.request.Request(url, headers=headers, method="GET")
    try:
        with _opener.open(req, timeout=timeout) as resp:
            return resp.status, dict(resp.headers.items()), resp.read()
    except urllib.error.HTTPError as e:
        with e:
            return e.code, dict(e.headers.items()) if e.headers else {}, e.read()
    except (urllib.error.URLError, http.client.HTTPException, OSError) as e:
        # Not retried: a request that timed out may already have been counted.
        reason = getattr(e, "reason", e)
        raise ScanError(f"Could not reach The Jobs API ({type(reason).__name__}). "
                        "Check your connection and try again.", partial_ok=True)


def clean_text(value, limit: int = 300) -> str:
    if not isinstance(value, str):
        return ""
    value = re.sub(r"[\x00-\x1f\x7f]+", " ", value)
    value = re.sub(r"\s+", " ", value).strip()
    return value[:limit]


def header(headers: dict, name: str) -> str:
    for k, v in (headers or {}).items():
        if str(k).lower() == name.lower():
            return str(v)
    return ""


def parse_problem(body: bytes) -> dict:
    try:
        data = json.loads(body.decode("utf-8", errors="replace"))
        return data if isinstance(data, dict) else {}
    except (ValueError, AttributeError):
        return {}


def retry_after_seconds(headers: dict, fallback: float) -> float:
    raw = header(headers, "Retry-After").strip()
    try:
        seconds = float(raw)
    except ValueError:
        return fallback
    if seconds != seconds or seconds < 0:  # NaN or negative
        return fallback
    return seconds


def error_for_status(status: int, body: bytes, country: str) -> ScanError:
    problem = parse_problem(body)
    detail = clean_text(problem.get("detail"))
    if status == 400:
        return ScanError(f"The Jobs API rejected the search (400): {detail or 'a parameter is invalid'}. "
                         "See https://thejobsapi.com/docs/jobs for the accepted values.")
    if status == 401:
        return ScanError("The Jobs API rejected the key (401). Check THEJOBSAPI_KEY, or create a new key at "
                         f"{KEYS_URL}.")
    if status == 402:
        return ScanError("The free trial has ended and no plan is active (402). Choose a plan at "
                         f"{PRICING_URL}.")
    if status == 403:
        return ScanError(f"Your plan does not include {country} jobs, or access is suspended (403). "
                         f"See the plans at {PRICING_URL}.")
    return ScanError(f"The Jobs API answered with an unexpected status ({status}). See {ERRORS_URL}.",
                     partial_ok=True)


# ---------------------------------------------------------------------------
# Fetching
# ---------------------------------------------------------------------------

def build_title_query(roles: list[str]) -> str:
    phrases = []
    for role in roles:
        phrase = re.sub(r"\s+", " ", role.replace('"', " ")).strip()
        if phrase:
            phrases.append(f'"{phrase}"')
    query = " OR ".join(phrases)
    if len(query) > MAX_TITLE_QUERY:
        raise ScanError(f"The role list is too long for one search ({len(query)} characters, "
                        f"limit {MAX_TITLE_QUERY}). Split it into smaller runs.")
    return query


def build_params(title_query: str, country: str, window: str, keywords: str,
                 remote_only: bool, descriptions: bool) -> dict:
    params = {"title": title_query, "country": country, "window": window}
    if keywords:
        params["q"] = keywords
    if remote_only:
        params["remote"] = "true"
    if descriptions:
        params["description"] = "text"
    return params


def fetch_jobs(api_key: str | None, params: dict, max_jobs: int, max_requests: int,
               get=http_get, sleep=time.sleep, log=lambda msg: None) -> dict:
    """
    Pages through /v1/jobs until the cursor is null or a bound is reached.

    A page can be short or empty while next_cursor is still set, so only a null
    cursor means the results are finished. Returns raw job records plus usage
    and the reason the run stopped. Raises ScanError when nothing was collected.
    """
    headers = {
        "Accept": "application/json",
        "User-Agent": USER_AGENT,
    }
    endpoint = DEMO_URL if api_key is None else API_URL
    if api_key is not None:
        headers["Authorization"] = f"Bearer {api_key}"
    sample = None
    country = params.get("country", "US")
    jobs: list = []
    requests_made = 0
    records_received = 0
    cursor = None
    seen_cursors = set()
    stop_reason = "complete"
    flags: list[str] = []

    while True:
        remaining = max_jobs - len(jobs)
        if remaining <= 0:
            stop_reason = "max_jobs"
            break

        query = dict(params, limit=str(min(PAGE_SIZE, remaining)))
        if cursor is not None:
            query["cursor"] = cursor
        url = f"{endpoint}?{urllib.parse.urlencode(query)}"

        page = None
        attempt = 0
        failure = None
        while True:
            if requests_made >= max_requests:
                stop_reason = "max_requests"
                break
            requests_made += 1
            try:
                status, resp_headers, body = get(url, headers, TIMEOUT_SECONDS)
            except ScanError as e:
                failure = e
                break

            if status == 200:
                try:
                    page = json.loads(body.decode("utf-8", errors="replace"))
                except ValueError:
                    page = None
                if not isinstance(page, dict) or not isinstance(page.get("jobs"), list):
                    page = None
                    failure = ScanError("The Jobs API returned a response this script could not read. "
                                        f"See {ERRORS_URL}.", partial_ok=True)
                break

            if status == 429:
                problem = parse_problem(body)
                if problem.get("quota_exceeded"):
                    kind = clean_text(str(problem.get("quota_exceeded")), 20)
                    failure = ScanError(
                        f"Your plan's {kind} allowance for this period is used up (429). It resets at the end "
                        f"of the period, or you can choose a larger plan at {PRICING_URL}. Not retrying.",
                        partial_ok=True)
                    break
                wait = retry_after_seconds(resp_headers, fallback=2.0 * (attempt + 1))
                reason = "rate limit reached (429)"
            elif status in (502, 503, 504):
                wait = retry_after_seconds(resp_headers, fallback=2.0 * (attempt + 1))
                reason = f"The Jobs API is temporarily unavailable ({status})"
            else:
                failure = error_for_status(status, body, country)
                break

            if attempt >= MAX_RETRIES or wait > MAX_WAIT_SECONDS or requests_made >= max_requests:
                failure = ScanError(f"Stopped: {reason} and it did not clear after {attempt + 1} "
                                    f"attempt(s). Try again later. See {ERRORS_URL}.", partial_ok=True)
                break
            attempt += 1
            log(f"  {reason}; waiting {wait:.0f}s before retry {attempt}/{MAX_RETRIES}")
            sleep(wait)

        if failure is not None:
            if jobs and failure.partial_ok:
                stop_reason = "error_after_partial_results"
                flags.append(f"Stopped early, results are partial: {failure}")
                break
            raise failure
        if page is None:  # request bound reached before this page could be read
            break

        if endpoint == DEMO_URL and sample is None:
            sample = page.get("sample")
            if not isinstance(sample, dict) or not isinstance(sample.get("size"), int):
                raise ScanError("The demo response is missing its sample size.")
        records_received += len(page["jobs"])
        jobs.extend(page["jobs"][:remaining])
        log(f"  page {len(seen_cursors) + 1}: {len(page['jobs'])} job record(s)")

        next_cursor = page.get("next_cursor")
        if next_cursor is None:
            stop_reason = "complete"
            break
        if isinstance(next_cursor, bool) or not isinstance(next_cursor, (str, int)) or str(next_cursor) == "":
            stop_reason = "bad_cursor"
            flags.append("Stopped early: the API returned a cursor this script could not use.")
            break
        next_cursor = str(next_cursor)
        if next_cursor in seen_cursors:
            stop_reason = "bad_cursor"
            flags.append("Stopped early: the API returned the same cursor twice.")
            break
        seen_cursors.add(next_cursor)
        cursor = next_cursor

    if stop_reason == "max_jobs":
        flags.append(f"Stopped at the --max-jobs bound ({max_jobs}). More postings may match; "
                     "narrow the search or raise the bound.")
    elif stop_reason == "max_requests":
        flags.append(f"Stopped at the --max-requests bound ({max_requests}). More postings may match; "
                     "narrow the search or raise the bound.")

    return {
        "jobs": jobs,
        "sample": sample,
        "requests_made": requests_made,
        "job_records_returned": records_received,
        "stop_reason": stop_reason,
        "flags": flags,
    }


# ---------------------------------------------------------------------------
# Normalizing
# ---------------------------------------------------------------------------

def http_url(value) -> str | None:
    if not isinstance(value, str):
        return None
    value = value.strip()
    if re.match(r"^https?://[^\s<>\"']+$", value, re.IGNORECASE):
        return value
    return None


def parse_time(value) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def format_salary(salary) -> str | None:
    """The employer's stated figure, in its own currency and period. Never converted."""
    if not isinstance(salary, dict):
        return None
    numbers = []
    for key in ("min", "max"):
        value = salary.get(key)
        if isinstance(value, (int, float)) and not isinstance(value, bool) and value > 0:
            numbers.append(value)
    if not numbers:
        return None
    low, high = min(numbers), max(numbers)
    amount = f"{low:,.10g}" if low == high else f"{low:,.10g} to {high:,.10g}"
    currency = clean_text(salary.get("currency"), 8)
    period = clean_text(salary.get("period"), 8).lower()
    text = f"{currency} {amount}".strip()
    return f"{text} per {period}" if period else text


def normalize_job(raw, descriptions: bool = False) -> dict | None:
    """None when the record has no title, employer or link to cite."""
    if not isinstance(raw, dict):
        return None
    title = clean_text(raw.get("title"), 200)
    company = clean_text(raw.get("organization"), 200)
    url = http_url(raw.get("url")) or http_url(raw.get("apply_url"))
    job_id = raw.get("id")
    if not title or not company or not url:
        return None
    if isinstance(job_id, bool) or not isinstance(job_id, (str, int)) or str(job_id) == "":
        return None

    locations = []
    raw_locations = raw.get("locations")
    if isinstance(raw_locations, list):
        for loc in raw_locations:
            label = clean_text(loc.get("label"), 120) if isinstance(loc, dict) else ""
            if label and label not in locations:
                locations.append(label)

    employment_types = raw.get("employment_types")
    posted = parse_time(raw.get("posted_at"))
    first_seen = parse_time(raw.get("first_seen_at"))

    job = {
        "id": str(job_id),
        "title": title,
        "company": company,
        "url": url,
        "apply_url": http_url(raw.get("apply_url")),
        "posted_at": posted.isoformat() if posted else None,
        "first_seen_at": first_seen.isoformat() if first_seen else None,
        "locations": locations,
        "remote": raw.get("remote") if isinstance(raw.get("remote"), bool) else None,
        "work_arrangement": clean_text(raw.get("work_arrangement"), 40) or None,
        "employment_types": [clean_text(t, 40) for t in employment_types if isinstance(t, str)]
        if isinstance(employment_types, list) else [],
        "salary": format_salary(raw.get("salary")),
        "source": clean_text(raw.get("source"), 60) or None,
        "source_type": clean_text(raw.get("source_type"), 60) or None,
    }
    if descriptions:
        job["description_excerpt"] = clean_text(raw.get("description_text"), EXCERPT_CHARS) or None
    return job


def company_key(name: str) -> str:
    key = re.sub(r"\s+", " ", name.casefold()).strip()
    return key.rstrip(".,")


def words(text: str) -> str:
    return " " + re.sub(r"[^a-z0-9]+", " ", text.casefold()).strip() + " "


def match_role(title: str, roles: list[str]) -> str | None:
    title_words = words(title)
    for role in sorted(roles, key=len, reverse=True):
        if words(role) in title_words:
            return role
    return None


# ---------------------------------------------------------------------------
# Scoring
# ---------------------------------------------------------------------------

def posting_time(job: dict) -> datetime | None:
    return parse_time(job.get("posted_at")) or parse_time(job.get("first_seen_at"))


def score_company(postings: list[dict], now: datetime) -> dict:
    """
    0-100, from four parts that are all visible in the output:
      role breadth   15 per distinct requested role matched, up to 45
      open roles      5 per distinct matching title, up to 20
      recency        20 if the newest posting is at most 7 days old, 14 up to 14 days,
                      8 up to 30 days, 2 if older or undated
      leadership     15 if any matching title is a leadership or founding role
    """
    roles = sorted({p["matched_role"] for p in postings if p.get("matched_role")})
    titles = {p["title"].casefold() for p in postings}

    ages = []
    for p in postings:
        when = posting_time(p)
        if when is not None:
            ages.append(max((now - when).total_seconds() / 86400.0, 0.0))
    newest_days = round(min(ages), 1) if ages else None

    breadth = min(max(len(roles), 1), 3) * 15
    volume = min(len(titles), 4) * 5
    if newest_days is None:
        recency = 2
    elif newest_days <= 7:
        recency = 20
    elif newest_days <= 14:
        recency = 14
    elif newest_days <= 30:
        recency = 8
    else:
        recency = 2
    leadership = 15 if any(LEADERSHIP_RE.search(p["title"]) for p in postings) else 0

    score = breadth + volume + recency + leadership
    tier = "hot" if score >= 60 else "warm" if score >= 40 else "watch"
    return {
        "intent_score": score,
        "tier": tier,
        "score_breakdown": {"role_breadth": breadth, "open_roles": volume,
                            "recency": recency, "leadership": leadership},
        "roles_matched": roles,
        "distinct_titles": len(titles),
        "newest_posting_days": newest_days,
    }


def build_report(raw_jobs: list, roles: list[str], now: datetime, descriptions: bool = False) -> dict:
    seen_ids, seen_urls = set(), set()
    malformed = duplicates = 0
    groups: dict[str, dict] = {}

    for raw in raw_jobs:
        job = normalize_job(raw, descriptions)
        if job is None:
            malformed += 1
            continue
        if job["id"] in seen_ids or job["url"] in seen_urls:
            duplicates += 1
            continue
        seen_ids.add(job["id"])
        seen_urls.add(job["url"])
        job["matched_role"] = match_role(job["title"], roles)
        group = groups.setdefault(company_key(job["company"]), {"company": job["company"], "postings": []})
        group["postings"].append(job)

    companies = []
    for group in groups.values():
        postings = sorted(
            group["postings"],
            key=lambda p: (posting_time(p) or datetime.min.replace(tzinfo=timezone.utc)),
            reverse=True,
        )
        entry = {"company": group["company"]}
        entry.update(score_company(postings, now))
        entry["postings_total"] = len(postings)
        entry["postings"] = [{k: v for k, v in p.items() if k != "company"}
                             for p in postings[:MAX_POSTINGS_PER_COMPANY]]
        entry["postings_omitted"] = max(len(postings) - MAX_POSTINGS_PER_COMPANY, 0)
        companies.append(entry)

    companies.sort(key=lambda c: (-c["intent_score"], -c["postings_total"], c["company"].casefold()))
    kept = sum(c["postings_total"] for c in companies)
    return {
        "companies": companies,
        "stats": {
            "postings_kept": kept,
            "duplicates_removed": duplicates,
            "malformed_skipped": malformed,
            "companies": len(companies),
            "hot": sum(1 for c in companies if c["tier"] == "hot"),
            "warm": sum(1 for c in companies if c["tier"] == "warm"),
            "watch": sum(1 for c in companies if c["tier"] == "watch"),
        },
    }


# ---------------------------------------------------------------------------
# Fixture mode (offline)
# ---------------------------------------------------------------------------

def fixture_getter(path: str):
    """Serves a saved response through the same paging code."""
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    pages = data.get("pages") if isinstance(data, dict) and "pages" in data else [data]
    if not isinstance(pages, list) or not pages:
        raise ScanError(f"{path} is not a saved response: expected one page or a 'pages' list.")
    queue = list(pages)

    def get(url, headers, timeout=TIMEOUT_SECONDS):
        page = queue.pop(0) if queue else {"jobs": [], "next_cursor": None}
        return 200, {}, json.dumps(page).encode("utf-8")

    return get


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def read_roles(args) -> list[str]:
    roles = list(args.roles or [])
    if args.roles_file:
        with open(args.roles_file, encoding="utf-8") as f:
            roles += [line for line in f if line.strip() and not line.lstrip().startswith("#")]
    cleaned, seen = [], set()
    for role in roles:
        role = re.sub(r"\s+", " ", role.replace('"', " ")).strip()
        if role and role.casefold() not in seen:
            seen.add(role.casefold())
            cleaned.append(role)
    return cleaned


def normalize_country(value: str) -> str:
    country = value.strip().upper()
    if country == "UK":
        country = "GB"
    if country not in COUNTRIES:
        raise ScanError(f"Country '{clean_text(value, 20)}' is not covered. The Jobs API covers "
                        f"{', '.join(COUNTRIES)} (one country per search). See {SOURCES_URL}.")
    return country


def read_key() -> str:
    key = os.environ.get("THEJOBSAPI_KEY", "").strip()
    if not key:
        raise ScanError(
            "THEJOBSAPI_KEY is not set. Start a free 14-day trial at "
            f"{SIGN_UP_URL} and set THEJOBSAPI_KEY in your environment. For one US title add --demo, or use "
            "--fixture evals/fixtures/sample-response.json.")
    if not re.fullmatch(r"[\x21-\x7e]+", key):
        raise ScanError("THEJOBSAPI_KEY contains spaces or characters that cannot be sent in a header. "
                        f"Copy the key again from {KEYS_URL}.")
    return key


def bounded(name: str, value: int, ceiling: int) -> int:
    if value < 1 or value > ceiling:
        raise ScanError(f"--{name} must be between 1 and {ceiling}.")
    return value


def run(args, now: datetime | None = None, get=None, sleep=time.sleep, log=None) -> dict:
    log = log or (lambda msg: print(msg, file=sys.stderr))
    now = now or datetime.now(tz=timezone.utc)

    roles = read_roles(args)
    if not roles:
        raise ScanError('No roles given. Example: python3 scripts/fetch.py "Head of Developer Relations" '
                        '"Growth Engineer"')
    country = normalize_country(args.country)
    if args.demo and (len(roles) != 1 or country != "US" or args.keywords or args.window is not None):
        raise ScanError("--demo accepts one US title without --keywords or --window.")
    window = args.window
    if window is None and not args.demo:
        window = "30d"
    if not args.demo and window not in WINDOWS:
        raise ScanError(f"--window must be one of {', '.join(WINDOWS)}.")
    keywords = re.sub(r"\s+", " ", args.keywords or "").strip()
    if len(keywords) > MAX_KEYWORDS:
        raise ScanError(f"--keywords is too long ({len(keywords)} characters, limit {MAX_KEYWORDS}).")
    max_jobs = bounded("max-jobs", args.max_jobs, MAX_JOBS_CEILING)
    max_requests = bounded("max-requests", args.max_requests, MAX_REQUESTS_CEILING)

    if args.demo:
        title_query = roles[0]
        params = {"title": title_query}
        if args.remote_only:
            params["remote"] = "true"
    else:
        title_query = build_title_query(roles)
        params = build_params(title_query, country, window, keywords, args.remote_only, args.descriptions)
    query = {
        "roles": roles,
        "title_query": title_query,
        "country": country,
        "window": window,
        "keywords": keywords or None,
        "remote_only": bool(args.remote_only),
        "descriptions": bool(args.descriptions),
        "max_jobs": max_jobs,
        "max_requests": max_requests,
    }

    if args.dry_run:
        if args.demo:
            return {"mode": "dry_run", "query": query, "note": "Demo preview. No requests or plan usage."}
        return {"mode": "dry_run", "query": query,
                "note": f"Nothing was requested. A live run would spend at most {max_requests} request(s) "
                        f"and {max_jobs} job record(s) of your plan."}

    if args.demo:
        mode, key = "demo", None
        get = get or http_get
    elif args.fixture:
        mode, key = "fixture", "fixture-mode-no-key"
        get = fixture_getter(args.fixture)
    else:
        mode, key = "live", read_key()
        get = get or http_get

    scope = "daily US sample" if args.demo else f"{country} postings from the last {window}"
    log(f"Searching {scope} for {len(roles)} role(s) "
        f"({mode}; at most {max_requests} request(s), {max_jobs} job record(s))...")
    fetched = fetch_jobs(key, params, max_jobs, max_requests, get=get, sleep=sleep, log=log)
    report = build_report(fetched["jobs"], roles, now, args.descriptions)

    flags = list(fetched["flags"])
    if report["stats"]["malformed_skipped"]:
        flags.append(f"{report['stats']['malformed_skipped']} record(s) skipped: no title, employer or link.")
    if args.demo:
        flags.append(f"Free sample of {fetched['sample']['size']} US jobs. No account usage.")
    if mode == "fixture":
        flags.append("Offline sample data: these employers and postings are invented, not live results.")

    return {
        "generated_at": now.isoformat(),
        "mode": mode,
        **({"sample": fetched["sample"]} if args.demo else {}),
        "source": "The Jobs API (https://thejobsapi.com/): job boards, employer career sites "
                  "and applicant tracking systems.",
        "query": query,
        "usage": {"requests_made": fetched["requests_made"],
                  "job_records_returned": fetched["job_records_returned"]},
        "stop_reason": fetched["stop_reason"],
        "stats": report["stats"],
        "data_quality_flags": flags,
        "companies": report["companies"],
    }


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description="Find employers hiring for roles that signal buying intent, using The Jobs API "
                    "(https://thejobsapi.com).")
    p.add_argument("roles", nargs="*", help='job titles to look for, e.g. "Head of Developer Relations"')
    p.add_argument("--roles-file", help="file with one job title per line")
    p.add_argument("--country", default="US", help="US (default), CA, GB, AU or DE; one per run")
    p.add_argument("--window", help="only jobs first seen within 1h, 24h, 7d, 30d (default) or 6m")
    p.add_argument("--keywords", default="", help='narrow by words in the posting, e.g. "fintech OR payments"')
    p.add_argument("--remote-only", action="store_true", help="remote jobs only")
    p.add_argument("--descriptions", action="store_true",
                   help=f"include the first {EXCERPT_CHARS} characters of each job description")
    p.add_argument("--max-jobs", type=int, default=DEFAULT_MAX_JOBS,
                   help=f"job records this run may spend (default {DEFAULT_MAX_JOBS})")
    p.add_argument("--max-requests", type=int, default=DEFAULT_MAX_REQUESTS,
                   help=f"requests this run may spend, retries included (default {DEFAULT_MAX_REQUESTS})")
    p.add_argument("--dry-run", action="store_true", help="show the search and its bounds without requesting anything")
    source = p.add_mutually_exclusive_group()
    source.add_argument("--demo", action="store_true", help="search one title in the daily US sample without a key")
    source.add_argument("--fixture", help="read a saved response from this file instead of calling the API (no key needed)")
    p.add_argument("--output", help="output file (default: hiring-intent-YYYY-MM-DD.json)")
    p.add_argument("--stdout", action="store_true", help="print JSON to stdout instead of writing a file")
    return p


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    try:
        result = run(args)
    except ScanError as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 1
    except (OSError, ValueError) as e:
        print(f"ERROR: could not read an input file ({type(e).__name__}).", file=sys.stderr)
        return 1

    text = json.dumps(result, indent=2, ensure_ascii=False)
    if args.stdout or result["mode"] == "dry_run":
        print(text)
        return 0

    path = args.output or f"hiring-intent-{datetime.now(tz=timezone.utc).strftime('%Y-%m-%d')}.json"
    try:
        with open(path, "w", encoding="utf-8") as f:
            f.write(text + "\n")
    except OSError as e:
        print(f"ERROR: could not write {path} ({type(e).__name__}). Use --output or --stdout.", file=sys.stderr)
        return 1
    stats = result["stats"]
    print(f"\n{stats['companies']} employer(s) from {stats['postings_kept']} posting(s): "
          f"{stats['hot']} hot, {stats['warm']} warm, {stats['watch']} watch", file=sys.stderr)
    print(f"Used {result['usage']['requests_made']} request(s) and "
          f"{result['usage']['job_records_returned']} job record(s).", file=sys.stderr)
    for flag in result["data_quality_flags"]:
        print(f"Note: {flag}", file=sys.stderr)
    print(f"Saved to: {path}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
