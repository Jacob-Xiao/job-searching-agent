"""M0 read-only sampling. No credentials, raw bodies, job exports or auto-redirects."""

import argparse
import collections
import concurrent.futures
import csv
import datetime as dt
import gzip
import hashlib
import html
import json
import re
import ssl
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

ROOT = Path(__file__).resolve().parent
REGIONS = ("BJ", "SH", "US", "RM")
FIELDS = (
    "title",
    "place",
    "body",
    "pay",
    "years",
    "skill",
    "size",
    "link",
    "published",
)
NOW = time.time()
SIZE_LIMIT = 32_000_000


def read(name):
    with (ROOT / name).open(encoding="utf-8-sig") as stream:
        return list(csv.DictReader(stream))


COMPANIES = read("companies.csv")
QUERIES = read("queries.csv")
BOARDS = {
    "gh": "https://boards-api.greenhouse.io/v1/boards/{}/jobs?content=true",
    "ash": "https://api.ashbyhq.com/posting-api/job-board/{}?includeCompensation=true",
    "lever": "https://api.lever.co/v0/postings/{}?mode=json&limit=100&skip=0",
}
EXTRA = {
    "hima": "https://himalayas.app/jobs/api?limit=20",
    "rem": "https://remotive.com/api/remote-jobs",
    "usajobs": "https://data.usajobs.gov/api/search?ResultsPerPage=1",
    "adzuna": "https://api.adzuna.com/v1/api/jobs/us/search/1?results_per_page=1",
    "bjdata": "https://data.beijing.gov.cn/zyml/ajg/srlsbj/466e22a6b0314b4298864dcfb1a50803.htm",
    "shgov": "https://www.shanghai.gov.cn/nw17239/20261221/b2799e17bb7c4eeea8c8f637a9a40c2a.html",
    "szdata": "https://opendata.sz.gov.cn/data/dataSet/toDataDetails/29200_03001304",
}
PORTALS = {
    "talent.baidu.com",
    "jobs.bytedance.com",
    "www.nio.cn",
    "careers.tencent.com",
}
DETAIL = {
    "job-boards.greenhouse.io",
    "boards.greenhouse.io",
    "jobs.lever.co",
    "jobs.ashbyhq.com",
    "himalayas.app",
    "remotive.com",
}


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def is_url(s):
    return (
        isinstance(s, str) and s.startswith("https://") and bool(urlsplit(s).hostname)
    )


def get(url, evidence, cap=None):
    cap = cap or SIZE_LIMIT
    start = time.monotonic()
    evidence["time"] = dt.datetime.now(dt.UTC).isoformat(timespec="seconds")
    try:
        req = Request(
            url,
            headers={
                "User-Agent": "JSA-M0/0.2 (public job availability evaluation)",
                "Accept-Encoding": "gzip",
            },
        )
        with build_opener(NoRedirect()).open(req, timeout=15) as res:
            evidence.update(
                http=res.status,
                mime=res.headers.get_content_type(),
                date=res.headers.get("Date"),
                age=res.headers.get("Age"),
            )
            data = res.read(cap + 1)
            if len(data) > cap:
                raise ValueError("size")
            if res.headers.get("Content-Encoding") == "gzip":
                import io

                with gzip.GzipFile(fileobj=io.BytesIO(data)) as stream:
                    data = stream.read(cap + 1)
            if len(data) > cap:
                raise ValueError("size")
            evidence.update(bytes=len(data), digest=hashlib.sha256(data).hexdigest())
            return data.decode("utf-8-sig", errors="replace")
    except HTTPError as exc:
        evidence.update(http=exc.code)
        exc.close()
    except URLError as exc:
        reason = exc.reason
        evidence["error"] = (
            reason.reason if isinstance(reason, ssl.SSLError) else type(reason).__name__
        )
    except (OSError, ValueError) as exc:
        evidence["error"] = type(exc).__name__
    finally:
        evidence["ms"] = round((time.monotonic() - start) * 1000)
    return None


def regions(loc, remote=False):
    if remote or re.search(r"\bremote\b|远程", loc, re.IGNORECASE):
        return {"RM"}
    out = set()
    if re.search(r"\bBeijing\b|北京", loc, re.IGNORECASE):
        out.add("BJ")
    if re.search(r"\bShanghai\b|上海", loc, re.IGNORECASE):
        out.add("SH")
    if re.search(
        r"\b(US|USA|United States|California|San Francisco|New York|Washington DC|"
        r"Seattle|Boston|Chicago|Los Angeles|San Diego|Austin|Denver|Palo Alto|"
        r"Mountain View|San Jose|San Mateo|Atlanta|Houston|Miami)\b",
        loc,
        re.IGNORECASE,
    ) or re.search(
        r",\s*(AL|AK|AZ|AR|CA|CO|CT|DC|DE|FL|GA|HI|ID|IL|IN|IA|KS|KY|LA|ME|MD|MA|MI|MN|"
        r"MS|MO|MT|NE|NV|NH|NJ|NM|NY|NC|ND|OH|OK|OR|PA|RI|SC|SD|TN|TX|UT|VT|VA|WA|WV|WI|WY)\b",
        loc,
    ):
        out.add("US")
    return out


def unpack(provider, obj):
    rows = obj if provider == "lever" else obj.get("jobs")
    if not isinstance(rows, list) or any(not isinstance(x, dict) for x in rows):
        raise ValueError("schema")
    if provider == "gh" and obj.get("meta", {}).get("total", len(rows)) != len(rows):
        raise ValueError("count")
    if provider == "rem" and obj.get("job-count", len(rows)) != len(rows):
        raise ValueError("count")
    return rows


def complete(provider, rows, ok):
    return bool(
        ok
        and rows
        and (
            provider in ("gh", "ash", "rem")
            or (provider == "lever" and len(rows) < 100)
        )
    )


def listed(provider, item):
    if provider == "ash":
        return item.get("isListed") is True
    if provider == "gh":
        return item.get("internal_job_id") is not None
    if provider == "hima":
        return not item.get("expiryDate") or float(item["expiryDate"]) > NOW
    return True


def normalize(p, j):
    title = str(j.get("title") or j.get("text") or "").strip()
    body = html.unescape(
        str(j.get("content") or j.get("descriptionPlain") or j.get("description") or "")
    )
    body = " ".join(re.sub(r"<[^>]*>", " ", body).split())
    loc = j.get("location")
    if p == "lever" and not loc:
        loc = (j.get("categories") or {}).get("location", "")
    if isinstance(loc, dict):
        loc = loc.get("name")
    if p == "hima":
        loc = ", ".join(j.get("locationRestrictions") or [])
    if p == "rem":
        loc = j.get("candidate_required_location")
    loc = str(loc or "")
    remote = p in ("hima", "rem") or str(j.get("workplaceType")).lower() == "remote"
    url = next(
        (
            j.get(k)
            for k in ["absolute_url", "jobUrl", "hostedUrl", "url", "guid"]
            if j.get(k)
        ),
        "",
    )
    sal = (
        (j.get("compensation") or {}).get("scrapeableCompensationSalarySummary")
        or j.get("salary")
        or ""
    )
    pay = bool(
        j.get("minSalary")
        or j.get("maxSalary")
        or (j.get("salaryRange") or {}).get("min")
        or (j.get("salaryRange") or {}).get("max")
        or re.search(r"\d", str(sal))
    )
    identifier = str(j.get("id") or url)
    with_lists = (
        body + " " + " ".join(str(i.get("content", "")) for i in j.get("lists", []))
    )
    return {
        "money_hint": bool(
            re.search(
                r"(?:USD|CNY|RMB|[$￥¥])\s?\d|\d+\s*(?:万元|元/月|元/年)",
                with_lists,
                re.IGNORECASE,
            )
        ),
        "years_full": bool(
            re.search(
                r"\b\d{1,2}\s*(?:\+|[-–]\s*\d+)?\s*(?:years?|yrs?)\b|\d+\s*年",
                with_lists,
                re.IGNORECASE,
            )
        ),
        "title": title,
        "place": loc,
        "pay": pay,
        "body": len(body) >= 80,
        "years": bool(
            re.search(
                r"\b\d{1,2}\s*(?:\+|[-–]\s*\d+)?\s*(?:years?|yrs?)\b|\d+\s*年",
                body,
                re.IGNORECASE,
            )
        ),
        "skill": bool(
            re.search(
                r"\b(python|java|sql|aws|golang|linux|excel|sap|salesforce|"
                r"javascript|typescript|kubernetes|react|tableau|docker|crm|erp|"
                r"c#|c\+\+|power bi|figma|autocad|cad|solidworks|six sigma)\b",
                body,
                re.IGNORECASE,
            )
        ),
        "size": False,
        "link": is_url(url),
        "published": bool(j.get("publishedAt") or j.get("publication_date")),
        "area": regions(loc, remote),
        "key": identifier,
        "url": url,
        "route": j.get("applyUrl") or j.get("applicationLink") or url,
        "org": str(j.get("companyName") or j.get("company_name") or ""),
        "world": bool(re.fullmatch(r"worldwide|anywhere|global", loc, re.IGNORECASE)),
    }


def quality(items):
    return {"n": len(items), **{f: sum(bool(x[f]) for x in items) for f in FIELDS}}


def sample(provider, name, url, output):
    meta = {"kind": provider, "name": name, "endpoint": url}
    raw = get(url, meta)
    items = []
    if raw and provider in (*BOARDS, "hima", "rem"):
        try:
            obj = json.loads(raw)
            rows = unpack(provider, obj)
            meta.update(rows=len(rows), full=complete(provider, rows, True))
            good = [normalize(provider, j) for j in rows if listed(provider, j)]
            seen = set()
            for x in good:
                if x["key"] and x["key"] not in seen:
                    seen.add(x["key"])
                    x.update(provider=provider, board=name)
                    items.append(x)
            meta.update(
                filtered=len(rows) - len(good),
                missing_id=sum(not x["key"] for x in good),
                repeated=sum(bool(x["key"]) for x in good) - len(items),
                ids=hashlib.sha256(json.dumps(sorted(seen)).encode()).hexdigest(),
                stats=quality(items),
                areas={r: sum(r in x["area"] for x in items) for r in REGIONS},
            )
        except (ValueError, KeyError, TypeError, AttributeError) as exc:
            meta.update(error=type(exc).__name__, full=False)
            items = []
    elif raw:
        meta["page"] = bool(re.search(r"<(?:html|title)\b", raw, re.IGNORECASE))
    output.append((meta, items))


def batch(group):
    out = []
    if group in BOARDS:
        for c in COMPANIES:
            if c["provider"] == group:
                token = c["site"]
                if not re.fullmatch(r"[a-zA-Z0-9-]+", token):
                    raise ValueError("invalid board")
                sample(group, c["name"], BOARDS[group].format(quote(token)), out)
                time.sleep(1.1)
    elif group == "portal":
        for c in COMPANIES:
            if (
                c["provider"] == group
                and is_url(c["site"])
                and urlsplit(c["site"]).netloc in PORTALS
            ):
                sample(group, c["name"], c["site"], out)
    else:
        sample(group, group, EXTRA[group], out)
    return out


def count_hits(items):
    counts = {}
    for q in QUERIES:
        scope = [x for x in items if q["region"] in x["area"]]
        keyword = [x for x in scope if q["title_keyword"] in x["title"].casefold()]
        hits = [x for x in scope if re.search(q["pattern"], x["title"], re.IGNORECASE)]
        counts[q["id"]] = {
            "literal": len(keyword),
            "expanded": len(hits),
            "linked": sum(x["link"] for x in hits),
            "world": sum(x["world"] for x in hits),
            "channels": dict(collections.Counter(x["provider"] for x in hits)),
        }
    return counts


def detail(x):
    url = x["url"]
    info = {}
    if not is_url(url) or urlsplit(url).netloc not in DETAIL:
        return "other_host"
    host = urlsplit(url).netloc
    if host == "himalayas.app":
        if not re.fullmatch(r"/companies/[\w.-]+/jobs/[\w.-]+", urlsplit(url).path):
            return "unsupported_path"
        url = "https://himalayas.app/jobs/api" + urlsplit(url).path
    elif host == "remotive.com":
        return "feed_only"
    elif not re.fullmatch(r"/[\w.-]+/(?:jobs/)?[\w.-]+/?", urlsplit(url).path):
        return "unsupported_path"
    body = get(url, info, 3_000_000)
    if not body:
        return str(info.get("http") or info.get("error") or "empty")
    if host == "himalayas.app":
        try:
            post = json.loads(body)["job"]
            if post.get("guid") == x["url"] and is_url(post.get("applicationLink")):
                return "api_open"
        except (KeyError, ValueError, TypeError):
            pass
        return "no_confirmation"
    if re.search(
        r"job (is no longer|has been (?:closed|filled))|no longer accepting applications",
        body,
        re.IGNORECASE,
    ):
        return "closed_text"
    clean = re.sub(
        r"\s+",
        " ",
        html.unescape(
            re.sub(r"(?is)<(?:script|style)\b.*?</(?:script|style)>|<[^>]+>", " ", body)
        ),
    ).casefold()
    if " ".join(x["title"].casefold().split()) not in clean:
        return "title_unverified"
    if re.search(
        r"\bapply (?:now|for this job|for this position)\b|submit application|申请职位|提交申请",
        clean,
    ):
        return "title_and_cta"
    return "title_only"


def audit(items):
    def order(x):
        return hashlib.sha256((x["board"] + "|" + x["key"]).encode()).hexdigest()

    # Select before checking the position or status page. No positive-only replacements.
    chosen = {}
    ordered = sorted(items, key=order)
    per_provider = {}
    per_query = {}
    for g in ("gh", "ash", "lever", "hima", "rem"):
        per_provider[g] = [order(x) for x in ordered if x["provider"] == g][:10]
    for q in QUERIES:
        matches = [
            x
            for x in ordered
            if q["region"] in x["area"]
            and re.search(q["pattern"], x["title"], re.IGNORECASE)
        ]
        per_query[q["id"]] = [order(x) for x in matches[:3]]
    needed = {k for ks in [*per_provider.values(), *per_query.values()] for k in ks}
    for x in ordered:
        if order(x) in needed:
            chosen[order(x)] = x
    buckets = collections.defaultdict(list)
    for k, x in chosen.items():
        buckets[urlsplit(x["url"]).netloc].append(k)

    def verify(pair):
        host, keys = pair
        stopped = False
        for k in keys:
            x = chosen[k]
            status = "paused" if stopped else detail(x)
            x["status"] = status
            if status in ("429", "403"):
                stopped = True
            if (
                not stopped
                and host in DETAIL
                and status not in ("unsupported_path", "feed_only")
            ):
                time.sleep(2)

    with concurrent.futures.ThreadPoolExecutor(4) as pool:
        list(pool.map(verify, buckets.items()))
    for q, ks in per_query.items():
        for num, k in enumerate(ks, 1):
            x = chosen[k]
            print(
                "QA",
                q,
                num,
                x["board"],
                x["status"],
                " ".join(x["title"].split())[:80],
                "|",
                x["place"][:64],
            )

    def totals(groups):
        return {
            g: dict(collections.Counter(chosen[k]["status"] for k in ks))
            for g, ks in groups.items()
        }

    return {
        "by_query": totals(per_query),
        "by_provider": totals(per_provider),
        "unique": dict(collections.Counter(x["status"] for x in chosen.values())),
    }


def diagnostics(items):
    def details(xs):
        return {
            "n": len(xs),
            "salary_text_hint": sum(x["money_hint"] for x in xs),
            "years_including_lists": sum(x["years_full"] for x in xs),
            "route_url": sum(is_url(x["route"]) for x in xs),
            "exact_link_duplicates": len(xs) - len({x["url"] for x in xs}),
            "world_explicit": sum(x["world"] for x in xs),
            "china_location": sum(
                bool(
                    re.search(
                        r"\bChina\b|中国|\bBeijing\b|\bShanghai\b",
                        x["place"],
                        re.IGNORECASE,
                    )
                )
                for x in xs
            ),
            "multi_area": sum(len(x["area"]) > 1 for x in xs),
            "largest": collections.Counter(x["board"] for x in xs).most_common(2),
        }

    return {
        **{
            g: details([x for x in items if x["provider"] == g])
            for g in (*BOARDS, "hima", "rem")
        },
        **{r: details([x for x in items if r in x["area"]]) for r in REGIONS},
        "all": details(items),
        "cn": details([x for x in items if {"BJ", "SH"} & x["area"]]),
    }


def run(args):
    global SIZE_LIMIT
    if args.large:
        SIZE_LIMIT = 96_000_000
    dest = Path(args.out)
    if dest.exists() or dest.suffix != ".json":
        raise ValueError("use a new .json output path")
    groups = [*BOARDS, "hima", "rem"]
    if args.discovery:
        groups.extend(["portal", "usajobs", "adzuna"])
    with concurrent.futures.ThreadPoolExecutor(5) as pool:
        observed = [result for results in pool.map(batch, groups) for result in results]
    all_items = [item for _, items in observed for item in items]
    result = {
        "start": dt.datetime.fromtimestamp(NOW, dt.UTC).isoformat(),
        "inputs": {
            f: hashlib.sha256((ROOT / f).read_bytes()).hexdigest()
            for f in ("companies.csv", "queries.csv")
        },
        "sources": [m for m, _ in observed],
        "region": {
            r: quality([x for x in all_items if r in x["area"]]) for r in REGIONS
        },
        "provider": {
            g: quality([x for x in all_items if x["provider"] == g]) for g in groups[:5]
        },
        "cross_site_candidates": sum(bool(x["url"]) for x in all_items)
        - len({x["url"].split("?")[0] for x in all_items if x["url"]}),
        "queries": count_hits(all_items),
    }
    result["max_bytes"] = SIZE_LIMIT
    result["diagnostics"] = diagnostics(all_items)
    if args.review:
        result["review"] = audit(all_items)
    with dest.open("x", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
        f.write("\n")
    print(json.dumps(result["region"], ensure_ascii=False))
    for m, _ in observed:
        print(
            m["name"],
            m.get("http"),
            m.get("error", ""),
            m.get("rows", "-"),
            m.get("areas", ""),
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", required=True)
    parser.add_argument("--discovery", action="store_true")
    parser.add_argument("--review", action="store_true")
    parser.add_argument("--large", action="store_true")
    run(parser.parse_args())
