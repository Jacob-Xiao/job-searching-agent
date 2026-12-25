"""Read only the approved public China/UTC+8 scope. No user query leaves the app."""

import http.client
import ipaddress
import json
import re
import socket
import ssl
from collections.abc import Mapping
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from typing import Any
from urllib.parse import urlsplit

HOST = "himalayas.app"
SCOPE = "/jobs/api/search?country=CN&timezone=UTC%2B8&page="
POST = re.compile(r"/companies/[\w.-]+/jobs/[\w.-]+/?", re.ASCII)
LIMIT = 2_000_000


def permitted_url(link: object) -> bool:
    if not isinstance(link, str) or not link.startswith("https://himalayas.app/"):
        return False
    if any(ord(c) <= 32 for c in link) or "\\" in link:
        return False
    parts = urlsplit(link)
    return bool(
        POST.fullmatch(parts.path)
        and not parts.fragment
        and not parts.query
        and not {".", ".."}.intersection(parts.path.split("/"))
    )


def valid_pair(guid: object, link: object) -> bool:
    return (
        isinstance(guid, str)
        and permitted_url(guid)
        and link in (guid, guid + "?utm_source=api")
    )


def eligible(row: Mapping[str, Any]) -> bool:
    countries = row.get("locationRestrictions")
    offsets = row.get("timezoneRestrictions")
    return (
        row.get("isClosed") is not True
        and row.get("isListed") is not False
        and isinstance(countries, list)
        and isinstance(offsets, list)
        and (not countries or "China" in countries)
        and (not offsets or 8 in offsets)
    )


class PublicHTTPS(http.client.HTTPSConnection):
    def connect(self) -> None:
        # Connect to the address we checked, keeping hostname verification and SNI.
        if (
            self.host not in (HOST, "feeds.yubhub.co", "storage.stapply.ai")
            or self.port != 443
        ):
            raise ValueError("unapproved host")
        addr = socket.getaddrinfo(self.host, 443, type=socket.SOCK_STREAM)[0][4][0]
        ip = ipaddress.ip_address(addr)
        if not ip.is_global or ip.is_multicast:
            raise ValueError("non-public target")
        with socket.create_connection((str(ip), 443), timeout=7) as sock:
            self.sock = ssl.create_default_context().wrap_socket(
                sock, server_hostname=self.host
            )


class JobStatus(ValueError):
    def __init__(self, code: int):
        super().__init__(f"HTTP {code}")
        self.code = code


def age(meta: dict[str, Any]) -> int:
    value = int(meta.get("age") or 0)
    if value < 0:
        raise ValueError("invalid response age")
    if meta.get("date"):
        when = parsedate_to_datetime(meta["date"])
        if when.tzinfo is None:
            raise ValueError("response date without zone")
        value = max(value, int((datetime.now(UTC) - when).total_seconds()))
    return value


def request(path: str) -> tuple[dict[str, Any], dict[str, Any]]:
    if path not in {SCOPE + "1", SCOPE + "2"} and not (
        path.startswith("/jobs/api/companies/")
        and permitted_url("https://" + HOST + path.removeprefix("/jobs/api"))
    ):
        raise ValueError("unapproved scope")
    conn = PublicHTTPS(HOST, timeout=7)
    try:
        conn.request(
            "GET",
            path,
            headers={
                "User-Agent": "JSA/0.1 (read-only local evaluation)",
                "Accept": "application/json",
            },
        )
        resp = conn.getresponse()
        if resp.status in (404, 410, 429):
            raise JobStatus(resp.status)
        if resp.status != 200 or resp.headers.get_content_type() != "application/json":
            raise ValueError(f"HTTP {resp.status}")
        body = resp.read(LIMIT + 1)
        if not body or len(body) > LIMIT:
            raise ValueError("size")
        obj = json.loads(body)
        if not isinstance(obj, dict):
            raise TypeError("schema")
        return obj, {
            "status": resp.status,
            "date": resp.getheader("Date"),
            "age": resp.getheader("Age"),
            "bytes": len(body),
        }
    finally:
        conn.close()


def page(number: int = 1) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    result, info = request(SCOPE + str(number))
    rows = result.get("jobs")
    if not isinstance(rows, list) or not all(isinstance(x, dict) for x in rows):
        raise ValueError("schema")
    return rows, info
