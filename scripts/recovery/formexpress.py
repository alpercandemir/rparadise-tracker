"""000form Express forwards a form to one verified recipient without an account."""

from urllib.parse import quote, urlencode

from . import mail_http

HOST = "000form.com"


class VerificationRequired(mail_http.Rejected):
    """The destination inbox must confirm the forwarding address before delivery."""


class RedirectUnconfirmed(mail_http.Unconfirmed):
    """The relay returned a browser URL without acknowledging delivery."""


def prepare():
    # A POST would trigger a message. Preflight only checks the TLS connection.
    conn = mail_http.HTTPSConnection(HOST, timeout=6)
    try:
        conn.connect()
    except OSError as error:
        raise mail_http.Rejected("Cannot connect to 000form") from error
    finally:
        conn.close()


def send(recipient, subject, body, check):
    path = "/f/" + quote(recipient, safe="@")
    # Use the Express example's non-interactive form setting. Never visit a response URL.
    fields = urlencode(
        {"name": "Radio Paradise Tracker", "_subject": subject, "message": body, "_captcha": "false"}
    )
    check()
    status, result = mail_http.submit(HOST, path, fields, "application/x-www-form-urlencoded")
    if status >= 400 or result.get("success") is False:
        reason = f"{result.get('error', '')} {result.get('message', '')}".lower()
        if "not verified" in reason or "verify your email" in reason:
            raise VerificationRequired("Confirm the 000form Express recipient")
        raise mail_http.Rejected("000form rejected the message")
    if result.get("success") is not True:
        if "redirect" in result:
            raise RedirectUnconfirmed("000form returned a redirect without an acknowledgement")
        raise mail_http.Unconfirmed("Missing 000form acknowledgement")
