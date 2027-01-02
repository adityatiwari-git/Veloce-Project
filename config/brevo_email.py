"""Brevo HTTPS mail delivery for Veloce account verification and password resets."""

import json
from email.utils import parseaddr
from urllib.request import Request, urlopen

from django.core.mail.backends.base import BaseEmailBackend
from django.core.validators import validate_email


def _address(value):
    """Convert a Django mailbox string to a Brevo address object."""
    name, address = parseaddr(str(value))
    validate_email(address)
    return {"email": address, **({"name": name} if name else {})}


class BrevoEmailBackend(BaseEmailBackend):
    """Deliver supported Django messages via Brevo's transactional REST API."""

    def __init__(self, api_key="", timeout=15, **kwargs):
        super().__init__(**kwargs)
        self.api_key = api_key
        self.timeout = timeout

    def _payload(self, message):
        if message.attachments or message.extra_headers:
            raise ValueError("Brevo recovery email does not support attachments or custom headers.")
        payload = {
            "sender": _address(message.from_email),
            "to": [_address(value) for value in message.to],
            "subject": message.subject,
            "textContent": message.body,
        }
        for key in ("cc", "bcc"):
            if getattr(message, key):
                payload[key] = [_address(value) for value in getattr(message, key)]
        if message.reply_to:
            if len(message.reply_to) != 1:
                raise ValueError("Brevo supports a single reply-to mailbox.")
            payload["replyTo"] = _address(message.reply_to[0])
        for alternative in getattr(message, "alternatives", []):
            if alternative[1] != "text/html":
                raise ValueError("Unsupported email alternative.")
            payload["htmlContent"] = alternative[0]
        if message.content_subtype == "html":
            payload["htmlContent"] = payload.pop("textContent")
        return payload

    def _send(self, message):
        if not self.api_key or not message.to:
            raise ValueError("Brevo key and recipient are required.")
        request = Request(
            "https://api.brevo.com/v3/smtp/email",
            data=json.dumps(self._payload(message)).encode("utf-8"),
            headers={"api-key": self.api_key, "Accept": "application/json", "Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urlopen(request, timeout=self.timeout) as response:
                if response.status != 201:
                    raise RuntimeError("Unexpected Brevo status.")
        except Exception:
            # Do not include provider responses, credentials, recipients or verification URLs in errors.
            raise RuntimeError("Brevo transactional email delivery failed.") from None

    def send_messages(self, email_messages):
        """Return the number of accepted messages; do not retry ambiguous submissions."""
        sent = 0
        for message in email_messages or ():
            if not message.recipients():
                continue
            try:
                self._send(message)
                sent += 1
            except Exception:
                if not self.fail_silently:
                    raise
        return sent
