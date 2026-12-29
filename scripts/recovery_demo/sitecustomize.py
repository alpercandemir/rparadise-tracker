"""Only mounted in the isolated test container. Production has no test switches."""

import http.client
import os
import threading
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

from recovery import config, history, mail_http, writer

config.now = lambda: datetime.fromisoformat(Path("/state/clock").read_text())


# Limit the fake transport to playlist requests. Health and metrics use normal HTTP.
class FixtureConnection(http.client.HTTPConnection):
    def __init__(self, *args, **kwargs):
        super().__init__("fixture", 8080, timeout=3)


history.http = SimpleNamespace(
    client=SimpleNamespace(HTTPSConnection=FixtureConnection, HTTPException=http.client.HTTPException)
)
history.Provider.__init__.__defaults__ = (0,)

real_wait = threading.Event.wait


def short_wait(self, timeout=None):
    # The worker pauses between polls and retries with Event.wait. Scenarios wait for the
    # result in real time, so run those pauses ten times faster. None still waits forever.
    return real_wait(self, None if timeout is None else timeout / 10)


threading.Event.wait = short_wait


def mail_connection(host, timeout):
    assert host == "000form.com"
    return http.client.HTTPSConnection("fixture", 8443, timeout=timeout)


mail_http.HTTPSConnection = mail_connection


real_apply = writer.apply


def crash_after_commit(*args):
    if Path("/state/stale").exists():
        # Change the approved digest outside the transaction to simulate a stale plan.
        args[0].execute("update recovery.incident set digest='stale' where state='apply'")
    real_apply(*args)
    if Path("/state/crash").exists():
        os._exit(17)


writer.apply = crash_after_commit
