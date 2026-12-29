"""Bounded RP evidence. Both identities and page semantics come from the archive tools."""

import hashlib
import http.client
import importlib.util
import json
import random
import time
from dataclasses import dataclass, replace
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
MAX_TIME_SHIFT = timedelta(milliseconds=500)
REFRESH_FIELDS = frozenset({"listener_rating", "ratings_num", "ratings_dist", "play_time"})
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
    refreshed_at: datetime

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
        at = datetime.fromisoformat(record["broadcast_at"])
        return cls(record, key, at, ms, valid, at)

    @classmethod
    def from_cache(cls, record, channel):
        # Timing uncertainty belongs to the cache only, never to archive provenance.
        if "refreshed_at" not in record:
            return cls.parse(record, channel)
        original = record.copy()
        refreshed_at = datetime.fromisoformat(original.pop("refreshed_at"))
        return cls.parse(original, channel).with_refresh_time(refreshed_at)

    def cache_record(self):
        if self.refreshed_at == self.at:
            return self.record
        return dict(self.record, refreshed_at=self.refreshed_at.isoformat())

    def with_refresh_time(self, at):
        if abs(at - self.at) > MAX_TIME_SHIFT:
            raise Incomplete("changed_source")
        return replace(self, refreshed_at=at)

    def reconcile(self, fresh):
        # Keep the exact first payload, station time and importer key together.
        # Compare every refresh to that baseline so small shifts cannot accumulate.
        if fresh.key == self.key:
            return self.with_refresh_time(self.at)
        if not self.valid or not fresh.valid or self.stable_data() != fresh.stable_data():
            raise Incomplete("changed_source")
        return self.with_refresh_time(fresh.at)

    def stable_data(self):
        return importer.canonical({k: v for k, v in self.record["data"].items() if k not in REFRESH_FIELDS})

    @property
    def earliest(self):
        return min(self.at, self.refreshed_at)

    @property
    def latest(self):
        return max(self.at, self.refreshed_at)

    @property
    def event(self):
        return self.record["event_id"]

    @property
    def identity(self):
        return tuple(self.record["data"].get(k) for k in ("artist", "title", "album"))

    @property
    def end(self):
        return self.at + timedelta(milliseconds=self.duration or 1_200_000)

    @property
    def earliest_end(self):
        return self.earliest + (self.end - self.at)

    @property
    def latest_end(self):
        return self.latest + (self.end - self.at)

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
        old = [Broadcast.from_cache(r, channel) for r in cache]
        cached_events = {b.event for b in old}
        if len(cached_events) != len(old) or any(a.latest >= b.earliest for a, b in zip(old, old[1:])):
            raise Incomplete("changed_source")
        unmatched = len(old)
        found, cursor = [], None
        seen = set()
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
                    if b.at > now:
                        raise Incomplete("unordered_time")
                    # The intersection must be a contiguous sequence of events.
                    # Time proximity alone cannot identify a replacement record.
                    if b.event in cached_events:
                        if not unmatched or old[unmatched - 1].event != b.event:
                            raise Incomplete("changed_source")
                        unmatched -= 1
                        b = old[unmatched].reconcile(b)
                    elif unmatched and b.at <= old[-1].latest:
                        raise Incomplete("changed_source")
                    if b.key in seen:
                        raise Incomplete("duplicate_boundary")
                    if found and b.latest > found[-1].earliest:
                        raise Incomplete("unordered_time")
                    seen.add(b.key)
                    found.append(b)
                cursor = found[-1].event
            except (KeyError, TypeError, ValueError, OverflowError) as error:
                raise Incomplete("invalid_history") from error
            if found[0].earliest_end + MINUTE < now:
                raise Incomplete("stale_history")
            if found[-1].latest <= start:
                break
            if unmatched and len(old) - unmatched >= 2:
                suffix = old[:unmatched]
                found.extend(reversed(suffix))
                seen.update(b.key for b in suffix)
                unmatched = 0
                cursor = found[-1].event
                if found[-1].latest <= start:
                    break
            if len(found) > MAX_ROWS:
                raise Incomplete("row_limit")
        if len(found) > MAX_ROWS:
            raise Incomplete("row_limit")
        result = list(reversed(found))
        # Evidence must cover the transition, including the lower boundary.
        while len(result) > 1 and result[1].latest < start:
            result.pop(0)
        if any(a.latest >= b.earliest for a, b in zip(result, result[1:])):
            raise Incomplete("changed_source")
        if any(b.latest > a.earliest_end + MINUTE for a, b in zip(result, result[1:])):
            raise Incomplete("source_hole")
        if result[0].latest > start:
            raise PartialHistory(result)
        return result
