"""Email delivery through Gmail-style SMTP and the Brevo API."""
import httpx

from app.core.config import settings
from app.services.delivery import email_service


class FakeSMTP:
    sent = []

    def __init__(self, host, port, context=None, timeout=None):
        self.host, self.port = host, port

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def login(self, user, password):
        self.login_as = (user, password)

    def send_message(self, msg):
        FakeSMTP.sent.append((self.host, self.port, self.login_as, msg))


def test_smtp_ssl_sends_html_and_text(monkeypatch):
    for key, value in {"RESEND_API_KEY": None, "BREVO_API_KEY": None, "SMTP_HOST": "smtp.gmail.com", "SMTP_PORT": 465,
                       "SMTP_USER": "me@gmail.com", "SMTP_PASSWORD": "app-pass", "EMAIL_FROM": None}.items():
        monkeypatch.setattr(settings, key, value)
    FakeSMTP.sent = []
    monkeypatch.setattr(email_service.smtplib, "SMTP_SSL", FakeSMTP)
    assert settings.email_provider == "smtp"
    ok = email_service._send_email_api({"to": ["a@acme.io"], "subject": "Hi", "html": "<p>Hello</p>", "text": "Hello"})
    assert ok
    host, port, login, msg = FakeSMTP.sent[0]
    assert (host, port, login) == ("smtp.gmail.com", 465, ("me@gmail.com", "app-pass"))
    assert msg["To"] == "a@acme.io" and "me@gmail.com" in msg["From"]
    assert {p.get_content_type() for p in msg.iter_parts()} == {"text/plain", "text/html"}


def test_brevo_api(monkeypatch):
    monkeypatch.setattr(settings, "RESEND_API_KEY", None)
    monkeypatch.setattr(settings, "BREVO_API_KEY", "xkeysib-test")
    monkeypatch.setattr(settings, "EMAIL_FROM", "alerts@novascan.me")
    calls = []

    def fake_post(url, json=None, headers=None, timeout=None):
        calls.append((url, json, headers))
        return httpx.Response(201, json={"messageId": "1"})
    monkeypatch.setattr(email_service.httpx, "post", fake_post)
    assert email_service._send_email_api({"to": ["a@acme.io"], "subject": "Hi", "html": "<b>x</b>"})
    url, body, headers = calls[0]
    assert url.endswith("/v3/smtp/email") and headers["api-key"] == "xkeysib-test"
    assert body["sender"]["email"] == "alerts@novascan.me" and body["textContent"] == "x"


def test_no_provider_returns_false(monkeypatch):
    for key in ("RESEND_API_KEY", "BREVO_API_KEY", "SMTP_HOST"):
        monkeypatch.setattr(settings, key, None)
    assert email_service._send_email_api({"to": ["a@acme.io"], "subject": "x", "html": "y"}) is False


def test_smtp_failure_is_reported_not_raised(monkeypatch):
    monkeypatch.setattr(settings, "RESEND_API_KEY", None)
    monkeypatch.setattr(settings, "BREVO_API_KEY", None)
    monkeypatch.setattr(settings, "SMTP_HOST", "smtp.gmail.com")
    monkeypatch.setattr(settings, "SMTP_PASSWORD", "x")

    def boom(*a, **k):
        raise OSError("Network is unreachable")
    monkeypatch.setattr(email_service.smtplib, "SMTP_SSL", boom)
    assert email_service._send_email_api({"to": ["a@acme.io"], "subject": "x", "html": "y"}) is False
