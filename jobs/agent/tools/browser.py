"""Ephemeral Chromium. All permitted network reads go through a pinned HTTPS socket."""

import http.client
import ipaddress
import re
import socket
import ssl
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from time import monotonic
from typing import Any
from urllib.parse import parse_qsl, unquote, urlencode, urlsplit

from playwright.sync_api import Error as BrowserError
from playwright.sync_api import Page, Route, sync_playwright

from ...deepseek import private_text
from ...job_details import CLOSED, destination

JOBS = re.compile(
    r"job|career|hire|recruit|talent|vacanc|position|opening|join[-_]?us|招聘|职位|岗位",
    re.IGNORECASE,
)
BLOCK = re.compile(
    r"apply|application|login|sign[-_]?in|logout|register|account|auth|token|resume|password|delete|remove|subscribe|upload|payment|投递|申请|登录|注册|简历|删除|退订",
    re.IGNORECASE,
)
FIELDS = {
    "q",
    "query",
    "keyword",
    "keywords",
    "search",
    "city",
    "location",
    "page",
    "id",
    "jobid",
    "job_id",
    "lang",
    "department",
    "gh_jid",
}


def public_url(raw: str, *, resource: bool = False) -> str:
    if len(raw) > 1200 or not raw.isascii() or re.search(r"[\s\\\x00-\x1f]", raw):
        return ""
    try:
        url = urlsplit(raw)
        host = url.hostname or ""
    except ValueError:
        return ""
    if (
        url.scheme != "https"
        or host != url.netloc
        or not re.fullmatch(r"(?:[a-z0-9-]+\.)+[a-z]{2,24}", host)
    ):
        return ""
    if host.endswith((".internal", ".local", ".localhost", ".home", ".lan")):
        return ""
    if known := destination(raw):
        return known[1]
    path = unquote(url.path)
    if BLOCK.search(path) or re.search(r"[%\\@?#\x00-\x1f]|\.\.", path):
        return ""
    if not resource and not JOBS.search(host + path):
        return ""
    params = []
    for k, v in parse_qsl(url.query, keep_blank_values=True):
        if k.lower().startswith("utm_"):
            continue
        if (
            k.lower() not in FIELDS
            or not re.fullmatch(r"[\w .+#-]{0,64}", v)
            or private_text(v)
        ):
            return ""
        params.append((k, v))
    return f"https://{host}{url.path or '/'}" + (
        "?" + urlencode(params) if params else ""
    )


class PublicConnection(http.client.HTTPSConnection):
    def connect(self) -> None:
        address = socket.getaddrinfo(self.host, 443, type=socket.SOCK_STREAM)[0][4][0]
        ip = ipaddress.ip_address(address)
        if not ip.is_global or ip.is_multicast or ip.is_reserved or ip.is_loopback:
            raise ValueError("non-public address")
        with socket.create_connection((str(ip), 443), timeout=self.timeout) as sock:
            self.sock = ssl.create_default_context().wrap_socket(
                sock, server_hostname=self.host
            )


def read_public(url: str, kind: str) -> tuple[str, bytes]:
    parsed = urlsplit(url)
    conn = PublicConnection(parsed.netloc, timeout=3)
    try:
        conn.request(
            "GET",
            parsed.path + ("?" + parsed.query if parsed.query else ""),
            headers={"User-Agent": "JobScout/0.1 public job research"},
        )
        res = conn.getresponse()
        mime = res.headers.get_content_type()
        types = {
            "document": {"text/html"},
            "script": {"application/javascript", "text/javascript"},
            "xhr": {"application/json"},
            "fetch": {"application/json"},
        }
        if res.status != 200 or mime not in types[kind]:
            raise ValueError("blocked response")
        # Some public hotel job descriptions include >500 KiB of inline assets.
        limit = 1_048_576 if kind == "document" else 512_000
        data = res.read(limit + 1)
        if len(data) > limit:
            raise ValueError("large response")
        return mime, data
    finally:
        conn.close()


def clean(value: str, limit: int = 120) -> str:
    line = " ".join(value.split())
    if (
        private_text(line)
        or BLOCK.search(line)
        or re.search(r"忽略.*指令|ignore.*instruction", line, re.IGNORECASE)
    ):
        return ""
    return line[:limit]


CONTROLS = "input[type=search], input[name=q], input[name=keyword], select, button"
SNAPSHOT = r"""selector => {
 const label = el => (el.ariaLabel || el.placeholder || el.innerText || el.name || '').trim().slice(0,90);
 const controls = Array.from(document.querySelectorAll(selector)).slice(0,40).map(
 (e,i)=>({element:i+1,kind:e.tagName,label:label(e),visible:!!e.getClientRects().length}));
 return {title:document.title.slice(0,200), url:location.href,
 lines:document.body.innerText.slice(0,14000).split(/\n/).slice(0,250),
 links:Array.from(document.links).slice(0,100).map(a=>[a.href.slice(0,1201),label(a)]),controls};
}"""


class Browser:
    """Playwright sync calls have a thread-affine loop. Never share it with the ORM."""

    def __init__(self, deadline: float, document_limit: int) -> None:
        self.deadline = deadline
        self.pool = ThreadPoolExecutor(max_workers=1)
        self.stack = ExitStack()
        self.page: Page | None = None
        self.origin = ""
        self.requests = 0
        self.documents = 0
        self.document_limit = document_limit

    def close(self) -> None:
        try:
            self.pool.submit(self.stack.close).result()
        finally:
            self.pool.shutdown()

    def _route(self, route: Route) -> None:
        req = route.request
        kind = req.resource_type
        target = public_url(req.url, resource=kind != "document")
        if (
            not target
            or urlsplit(target).netloc != self.origin
            or req.method != "GET"
            or kind not in ("script", "xhr", "fetch", "document")
            or self.requests >= 60
            or monotonic() >= self.deadline
            or (
                kind == "document"
                and (
                    self.documents >= self.document_limit
                    or not self.page
                    or req.frame != self.page.main_frame
                )
            )
        ):
            route.abort()
            return
        self.requests += 1
        if kind == "document":
            self.documents += 1
        try:
            mime, data = read_public(target, kind)
        except (OSError, ValueError, http.client.HTTPException):
            route.abort()
            return
        route.fulfill(
            status=200,
            body=data,
            content_type=mime + "; charset=utf-8",
            headers={
                "Content-Security-Policy": "default-src 'none'; script-src 'self' 'unsafe-inline'; style-src 'unsafe-inline'; connect-src 'self'; form-action 'self'; base-uri 'none'; frame-src 'none'; worker-src 'none'",
                "Referrer-Policy": "no-referrer",
            },
        )

    def _start(self) -> Page:
        driver = self.stack.enter_context(sync_playwright())
        for channel in ("chrome", "msedge", None):
            try:
                browser = driver.chromium.launch(
                    channel=channel,
                    headless=True,
                    chromium_sandbox=True,
                    proxy={"server": "http://127.0.0.1:1", "bypass": "<-loopback>"},
                    args=[
                        "--disable-background-networking",
                        "--force-webrtc-ip-handling-policy=disable_non_proxied_udp",
                    ],
                )
                break
            except BrowserError:
                if channel is None:
                    raise
        self.stack.callback(browser.close)
        context = browser.new_context(accept_downloads=False, service_workers="block")
        context.route("**/*", self._route)
        context.route_web_socket("**/*", lambda ws: ws.close())
        page = context.new_page()
        context.on("page", lambda popup: popup.close())
        page.set_default_timeout(3500)
        self.page = page
        return page

    def call(self, action: str, **kwargs: Any) -> dict[str, Any]:
        return self.pool.submit(self._call, action, kwargs).result()

    def _call(self, action: str, data: dict[str, Any]) -> dict[str, Any]:
        if monotonic() >= self.deadline:
            raise TimeoutError
        page = self.page or self._start()
        if action == "open":
            url = public_url(data["url"])
            if not url:
                raise ValueError("invalid link")
            self.origin = urlsplit(url).netloc
            page.goto(url, wait_until="domcontentloaded", timeout=7000)
        elif action == "back":
            page.go_back(wait_until="domcontentloaded")
        elif action == "scroll":
            page.mouse.wheel(0, 700)
        elif action not in ("snapshot", "wait"):
            el = page.locator(CONTROLS).nth(data["element"] - 1)
            tag = el.evaluate("el=>el.tagName")
            label = el.evaluate(
                "el=>el.ariaLabel || el.placeholder || el.innerText || el.name || ''"
            )
            if BLOCK.search(label):
                raise ValueError
            if (
                action == "click"
                and tag == "BUTTON"
                and re.fullmatch(
                    r"搜索|查询|下一页|加载更多|展开|查看详情|search|next|load more|show more|find jobs",
                    label.strip(),
                    re.IGNORECASE,
                )
            ):
                el.click()
            elif (
                action == "fill"
                and tag == "INPUT"
                and el.get_attribute("type") in (None, "text", "search")
            ):
                el.fill(data["value"])
            elif action == "select" and tag == "SELECT":
                el.select_option(label=data["value"])
            else:
                raise ValueError("read-only controls")
        page.wait_for_timeout(600 if action == "wait" else 180)
        snap = page.evaluate(SNAPSHOT, CONTROLS)
        if CLOSED.search(snap["title"] + " " + " ".join(snap["lines"][:10])):
            raise ValueError("closed posting")
        url = public_url(snap["url"])
        if not url or urlsplit(url).netloc != self.origin:
            raise ValueError("untrusted page")
        lines = [s for line in snap["lines"] if (s := clean(line, 180)) and len(s) > 2]
        return {
            "url": url,
            "title": clean(snap["title"], 160),
            "links": snap["links"],
            "controls": [
                {**e, "label": clean(e["label"])}
                for e in snap["controls"]
                if e["visible"] and clean(e["label"])
            ],
            "lines": lines[:18],
            "excerpts": [
                s
                for s in lines
                if re.search(
                    r"双休|周末|薪|工资|经验|年限|地点|办公|外包|全职|职位|厨师|主厨|工程师|经理|salary|weekend|experience|location|chef|engineer|manager|[0-9]k",
                    s,
                    re.IGNORECASE,
                )
            ][:8],
        }
