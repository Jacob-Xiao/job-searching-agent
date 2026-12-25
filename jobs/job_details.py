"""Read a bounded public detail page. No cookies, credentials or redirects."""

import http.client
import ipaddress
import re
import socket
import ssl
from dataclasses import dataclass
from html import unescape
from urllib.parse import parse_qs, urlencode, urlsplit

from .contracts import CITIES
from .deepseek import private_text

SITES = {
    "job.veryeast.cn": ("最佳东方", r"/\d+/\d+"),
    "careers.marriott.com": (
        "万豪",
        r"/(?:zh-cn/)?(?:[\w-]|%[0-9A-Fa-f]{2})+/job/P\d+-\d+-\d+",
    ),
    "careers.mandarinoriental.com": ("文华东方", r"/jobs/[\w-]+"),
    "careers.ihg.com": ("洲际酒店集团", r"/[a-z]{2}-[a-z]{2}/job-details/?"),
    "www.liepin.com": ("猎聘", r"/(?:job|a)/\d+\.shtml"),
    "www.zhipin.com": ("BOSS 直聘", r"/job_detail/[\w-]+\.html"),
    "www.zhaopin.com": ("智联招聘", r"/jobdetail/[\w.-]+\.htm"),
    "jobs.51job.com": ("前程无忧", r"/[\w-]+/\d+\.html"),
}


def destination(raw: str) -> tuple[str, str] | None:
    if len(raw) > 1200 or not raw.isascii() or re.search(r"[\s\\\x00-\x1f]", raw):
        return None
    try:
        url = urlsplit(raw)
    except ValueError:
        return None
    site = SITES.get(url.netloc)
    if url.scheme != "https" or not site or not re.fullmatch(site[1], url.path):
        return None
    if re.search(r"%(?:2e|2f|5c|25|00)", url.path, re.IGNORECASE):
        return None
    # Drop fragments and tracking parameters. IHG needs its job reference.
    clean = f"https://{url.netloc}{url.path}"
    if url.netloc == "careers.ihg.com":
        refs = parse_qs(url.query).get("jobref", [])
        if len(refs) != 1 or not re.fullmatch(
            r"[\w ().&+'/-]{1,180}\|IHG_[a-z]{2}_[A-Z]{2}\|(?:[A-Z]?\d+|[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12})",
            refs[0],
        ):
            return None
        clean += "?" + urlencode({"jobref": refs[0]})
    return site[0], clean


CLOSED = re.compile(
    r"已关闭|已下线|已过期|停止招聘|职位失效|招聘结束|停止招募|职位已结束|job-expired|no longer available|position (?:is )?closed|job has expired",
    re.IGNORECASE,
)


def locations(text: str) -> list[str]:
    return [
        name
        for name, code in CITIES.items()
        if name in text or re.search(r"\b" + code[3:] + r"\b", text, re.IGNORECASE)
    ]


def short_title(title: str) -> str:
    title = re.split(
        r"】|招聘_|_.*招聘信息| \| | - (?:智联|最佳东方)| - [A-Za-z ]+, China", title
    )[0]
    return re.sub(r"^【?\s*(?:上海|杭州|北京|深圳|广州)?\s*|招聘$", "", title).strip()


@dataclass(frozen=True)
class Detail:
    status: str
    title: str = ""
    city: str = ""
    company: str = ""


class PublicPage(http.client.HTTPSConnection):
    def connect(self) -> None:
        if self.host not in SITES or self.port != 443:
            raise ValueError
        addr = socket.getaddrinfo(self.host, 443, type=socket.SOCK_STREAM)[0][4][0]
        ip = ipaddress.ip_address(addr)
        if not ip.is_global or ip.is_multicast:
            raise ValueError
        with socket.create_connection((str(ip), 443), timeout=3) as sock:
            self.sock = ssl.create_default_context().wrap_socket(
                sock, server_hostname=self.host
            )


def _field(html: str, pattern: str) -> str:
    match = re.search(pattern, html, re.IGNORECASE)
    return unescape(match[1]).strip() if match else ""


def extract(host: str, html: str) -> Detail:
    # Only inspect the primary posting, not recommendations further down.
    title = _field(html, r"<title[^>]*>([^<]{1,250})</title>")
    if (
        CLOSED.search(title)
        or "www/job-expired" in html[:50000]
        or re.search(
            r">\s*(?:该职位)?(?:已下线|停止招聘|职位已关闭|职位已过期|已停止招聘)\s*<",
            html[:50000],
        )
    ):
        return Detail("closed")
    if (
        not title
        or private_text(title)
        or re.search(
            "验证|登录|页面不存在|访问受限|captcha|access denied|just a moment|sign in",
            title,
            re.IGNORECASE,
        )
    ):
        return Detail("unavailable")
    company = city = ""
    job = short_title(title)
    if host == "www.zhaopin.com":
        city = _field(html, r'class="workCity-link"[^>]*>([^<]{1,30})<')
        if not city:
            city = _field(html, r'"positionWorkCity"\s*:\s*"([^"]{1,30})"')
        company = _field(title, r"招聘_(.{2,100}?)招聘\s*[-_]")
    elif host == "www.liepin.com":
        city = _field(title, r"【(\S{2,10}?)\s+")
        company = _field(title, r"】[-_](.{2,100}?)" + re.escape(city) + "招聘信息")
    else:
        company = _field(
            html,
            r'"hiringOrganization"\s*:\s*\{[^{}]{0,200}?"name"\s*:\s*"([^"]{2,100})"',
        )
        city = _field(html, r'"addressLocality"\s*:\s*"([^"]{1,40})"')
        if not city:
            city = _field(
                html, r"(?:工作地区|工作地点|工作城市)[：:]\s*([^<\n|]{1,40})"
            )
    if not city:
        city = "、".join(locations(title.split("】")[0]))
    if not job or private_text(company) or private_text(city):
        return Detail("unavailable")
    if re.search(r"猎头|保密|匿名|人力资源|未披露", company):
        company = ""
    return Detail("ok", job, city, company)


def verify(link: str) -> Detail:
    target = destination(link)
    if not target or target[1] != link:
        return Detail("invalid")
    url = urlsplit(link)
    conn = PublicPage(url.netloc, timeout=3)
    try:
        path = url.path + ("?" + url.query if url.query else "")
        conn.request(
            "GET",
            path,
            headers={"User-Agent": "JobScout/0.1 local preview", "Accept": "text/html"},
        )
        response = conn.getresponse()
        if response.status in (404, 410):
            return Detail("closed")
        if response.status != 200 or response.headers.get_content_type() != "text/html":
            return Detail("unavailable")
        # Main job metadata is at the start; don't download recommendation lists.
        page = response.read(256_000)
        return extract(url.netloc, page.decode("utf-8", "replace"))
    except (OSError, http.client.HTTPException, ValueError):
        return Detail("unavailable")
    finally:
        conn.close()
