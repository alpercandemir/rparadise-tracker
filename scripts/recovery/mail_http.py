"""Bounded HTTPS submissions. Never log recipient paths, credentials or response bodies."""

import json
from http.client import HTTPException, HTTPSConnection

MAX_REPLY = 16_384


class Rejected(OSError):
    """No message was submitted, or the provider explicitly rejected it."""


class Unconfirmed(OSError):
    """A send may have completed. Never immediately forward via another provider."""


def submit(host, path, body, content_type):
    connection = HTTPSConnection(host, timeout=6)
    uncertain = False
    try:
        connection.connect()
        uncertain = True
        headers = {"Content-Type": content_type, "Accept": "application/json"}
        connection.request("POST", path, body, headers)
        response = connection.getresponse()
        status = response.status
        if not 200 <= status < 500 or 300 <= status < 400 or status == 408:
            raise ValueError
        if status >= 400:
            uncertain = False
        data = response.read(MAX_REPLY + 1)
        if len(data) > MAX_REPLY or response.length:
            raise ValueError
        result = json.loads(data)
        if not isinstance(result, dict):
            raise ValueError
        return status, result
    except (OSError, HTTPException, ValueError, RecursionError) as error:
        failure = Unconfirmed if uncertain else Rejected
        raise failure("Mail gateway request failed") from error
    finally:
        connection.close()
