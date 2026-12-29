"""Bounded RP evidence. Both identities and page semantics come from the archive tools."""

import hashlib
import http.client
import importlib.util
import json
import random
import time
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import urlsplit


def load(name):
    spec = importlib.util.spec_from_file_location(name, Path(__file__).parents[1] / (name + ".py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


archive = load("archive-rp-history")
importer = load("import-rp-history")
CHANNELS = {**archive.CHANNELS, "2": "RockIt!"}
MINUTE = timedelta(minutes=1)
MAX_BYTES = 2_000_000
MAX_ROWS = 2000
MAX_PAGES = 16


class Incomplete(Exception):
    """A safe reason code, never an upstream response."""


class PartialHistory(Incomplete):
    """Contiguous recent evidence that needs another backward page budget."""

    def __init__(self, rows):
        super().__init__("coverage_limit")
        self.rows = rows


def digest(value):
    return hashlib.sha256(importer.canonical(value).encode()).hexdigest()


@dataclass(frozen=True)
class Broadcast:
    record: dict
    key: str
    at: datetime
    duration: int
    valid: bool

    @classmethod
    def parse(cls, record, channel):
        key, issues = importer.source_play(record, channel)
        data = record["data"]
        duration = str(data.get("duration", ""))
        ms = int(duration) if duration.isascii() and duration.isdigit() and len(duration) <= 9 else 0
        valid = (
            not issues
            and len(record["song_id"]) <= 18
            and type(data.get("year")) in (str, int, type(None))
            and all(
                len(str(data.get(field, ""))) <= 255 for field in ("artist", "title", "album", "year")
            )
            and "\x00" not in importer.canonical(record)
            and "\\u0000" not in importer.canonical(record)
        )
        return cls(record, key, datetime.fromisoformat(record["broadcast_at"]), ms, valid)

    @property
    def event(self):
        return self.record["event_id"]

    @property
    def identity(self):
        return tuple(self.record["data"].get(k) for k in ("artist", "title", "album"))

    @property
    def end(self):
        return self.at + timedelta(milliseconds=self.duration or 1_200_000)

    def matches(self, row):
        return row["channel"] == self.record["channel"] and (
            str(row["rp_song_id"]) == self.record["song_id"]
            or self.identity == (row["artist"], row["title"], row["album"])
        )


def request(url):
    parsed = urlsplit(url)
    conn = http.client.HTTPSConnection("api.radioparadise.com", timeout=5)
    deadline = time.monotonic() + 15
    try:
        conn.request(
            "GET", parsed.path + "?" + parsed.query, headers={"User-Agent": "RPTrackerRecovery/1.0"}
        )
        reply = conn.getresponse()
        body = bytearray()
        while len(body) <= MAX_BYTES:
            if time.monotonic() >= deadline:
                raise TimeoutError
            block = reply.read1(65536)
            if not block:
                break
            body.extend(block)
        if len(body) > MAX_BYTES or reply.length or time.monotonic() >= deadline:
            raise Incomplete("oversize_or_truncated")
        return reply.status, dict((k.lower(), v) for k, v in reply.getheaders()), body
    finally:
        conn.close()


class Provider:
    def __init__(self, guard, wait, throttle, interval=1):
        self.guard, self.wait, self.throttle = guard, wait, throttle
        self.remaining, self.interval, self.next = 48, interval, 0

    def page(self, url):
        for attempt in (1, 2, 3):
            if self.remaining <= 0:
                raise Incomplete("provider_budget")
            self.wait(max(0, self.next - time.monotonic()))
            self.guard()
            self.remaining -= 1
            self.next = time.monotonic() + self.interval
            try:
                status, headers, body = request(url)
            except (OSError, http.client.HTTPException):
                status, headers = 503, {}
            if status == 200:
                try:
                    response = json.loads(body)
                    if not isinstance(response, dict) or not isinstance(response.get("song"), list):
                        raise ValueError
                    return response, hashlib.sha256(body).hexdigest()
                except (ValueError, UnicodeError) as error:
                    raise Incomplete("invalid_response") from error
            if status < 500 and status not in (408, 425, 429):
                raise Incomplete("request_refused")
            try:
                delay = archive.retry_delay(headers, attempt) + random.random()
                if delay > 86400:
                    # Do not retry earlier than Retry-After, even across service restarts.
                    delay = min(delay, 315360000)
            except (ValueError, OverflowError):
                delay = 86400
            if delay > 12 or status == 429 or (attempt == 3 and "retry-after" in headers):
                self.remaining = 0
                self.throttle(delay)
                raise Incomplete("provider_throttled")
            if attempt < 3:
                self.wait(delay)
        raise Incomplete("provider_unavailable")

    def history(self, channel, start, now, cache):
        # Join a previously validated contiguous suffix only on a full canonical overlap.
        old = [Broadcast.parse(r, channel) for r in cache]
        by_event = {b.event: b for b in old}
        by_at = {b.at: b for b in old}
        found, cursor = [], None
        seen = set()
        joined = False
        for _ in range(MAX_PAGES):
            url = archive.request_url(channel, cursor)
            page, checksum = self.page(url)
            try:
                rows = archive.normalize_page(page, channel, cursor, url, now.isoformat())
                if not rows or len(rows) > 500:
                    raise Incomplete("insufficient_history")
                for row in rows:
                    row["response_sha256"] = checksum
                    b = Broadcast.parse(row, channel)
                    if "\\u0000" in importer.canonical(row):
                        raise Incomplete("invalid_history")
                    if b.at > now or (found and b.at > found[-1].at):
                        raise Incomplete("unordered_time")
                    if b.key in seen:
                        raise Incomplete("duplicate_boundary")
                    seen.add(b.key)
                    for previous in (by_event.get(b.event), by_at.get(b.at)):
                        if previous and previous.key != b.key:
                            raise Incomplete("changed_source")
                    found.append(b)
                cursor = found[-1].event
            except (KeyError, TypeError, ValueError, OverflowError) as error:
                raise Incomplete("invalid_history") from error
            if found[0].end + MINUTE < now:
                raise Incomplete("stale_history")
            if found[-1].at <= start:
                break
            if not joined and old and len(found) >= 2 and all(b.event in by_event for b in found[-2:]):
                overlap = [b.key for b in old if found[-1].at <= b.at <= found[-2].at]
                if overlap != [found[-1].key, found[-2].key]:
                    raise Incomplete("changed_source")
                suffix = [b for b in old if b.at < found[-1].at]
                found.extend(reversed(suffix))
                seen.update(b.key for b in suffix)
                cursor = found[-1].event
                joined = True
                if found[-1].at <= start:
                    break
            if len(found) > MAX_ROWS:
                raise Incomplete("row_limit")
        if len(found) > MAX_ROWS:
            raise Incomplete("row_limit")
        result = list(reversed(found))
        # Evidence must cover the transition, including the lower boundary.
        while len(result) > 1 and result[1].at < start:
            result.pop(0)
        if any(b.at > a.end + MINUTE for a, b in zip(result, result[1:])):
            raise Incomplete("source_hole")
        if result[0].at > start:
            raise PartialHistory(result)
        return result
