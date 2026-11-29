import asyncio
import logging
import re
import smtplib
import ssl
from email.message import EmailMessage
from email.utils import formataddr, parseaddr
from html import escape

import httpx

from app.core.config import settings

logger = logging.getLogger(__name__)


def _sender() -> tuple:
    """(display name, address) for the From header."""
    address = settings.EMAIL_FROM or settings.SMTP_USER
    return settings.EMAIL_FROM_NAME, address


def _recipients(value) -> list:
    return [value] if isinstance(value, str) else list(value or [])


def _plain(html: str) -> str:
    return re.sub(r"\s+\n", "\n", re.sub(r"<[^>]+>", "", html or "")).strip()


def _send_resend(payload: dict) -> bool:
    import resend
    resend.api_key = settings.RESEND_API_KEY
    response = resend.Emails.send(payload)
    logger.info("Email sent via Resend", extra={"email_id": response.get("id")})
    return True


def _send_brevo(payload: dict) -> bool:
    name, address = _sender()
    body = {
        "sender": {"name": name, "email": address},
        "to": [{"email": r} for r in _recipients(payload["to"])],
        "subject": payload["subject"],
        "htmlContent": payload.get("html") or "",
        "textContent": payload.get("text") or _plain(payload.get("html", "")),
    }
    if payload.get("reply_to"):
        body["replyTo"] = {"email": parseaddr(payload["reply_to"])[1] or payload["reply_to"]}
    resp = httpx.post("https://api.brevo.com/v3/smtp/email", json=body, timeout=15,
                      headers={"api-key": settings.BREVO_API_KEY, "accept": "application/json"})
    if resp.status_code >= 300:
        raise RuntimeError(f"Brevo HTTP {resp.status_code}: {resp.text[:200]}")
    return True


def _send_smtp(payload: dict) -> bool:
    name, address = _sender()
    msg = EmailMessage()
    msg["From"] = formataddr((name, address))
    msg["To"] = ", ".join(_recipients(payload["to"]))
    msg["Subject"] = payload["subject"]
    if payload.get("reply_to"):
        msg["Reply-To"] = payload["reply_to"]
    msg.set_content(payload.get("text") or _plain(payload.get("html", "")))
    if payload.get("html"):
        msg.add_alternative(payload["html"], subtype="html")
    context = ssl.create_default_context()
    if settings.SMTP_PORT == 465:
        with smtplib.SMTP_SSL(settings.SMTP_HOST, settings.SMTP_PORT, context=context, timeout=20) as server:
            server.login(settings.SMTP_USER, settings.SMTP_PASSWORD)
            server.send_message(msg)
    else:
        with smtplib.SMTP(settings.SMTP_HOST, settings.SMTP_PORT, timeout=20) as server:
            server.starttls(context=context)
            server.login(settings.SMTP_USER, settings.SMTP_PASSWORD)
            server.send_message(msg)
    return True


_PROVIDERS = {"resend": _send_resend, "brevo": _send_brevo, "smtp": _send_smtp}


def _send_email_api(payload):
    """Send one email with the configured provider. Never raises; returns success."""
    provider = settings.email_provider
    if not provider:
        logger.warning("Email not sent: no email provider configured (RESEND_API_KEY, BREVO_API_KEY or SMTP_HOST)")
        return False
    try:
        return _PROVIDERS[provider](payload)
    except Exception as e:
        logger.error("Email via %s failed: %s", provider, e)
        return False

async def send_manager_to_employee_alert(
    manager_name: str,
    manager_email: str,
    employee_emails: list,
    project_name: str,
    risk_data: dict,
    pr_url: str
):
    if not employee_emails:
        logger.warning("⚠️ No employee emails assigned. Skipping.")
        return

    # 1. Construct the HTML Body
    html_content = f"""
    <div style="font-family: sans-serif; max-width: 600px; border: 1px solid #eee; padding: 20px;">
        <h2 style="color: #e11d48;">High Risk Code Detected</h2>
        <p>Hello Team,</p>
        <p>A new Pull Request in <strong>{project_name}</strong> has been flagged with a 
           <span style="font-weight: bold; color: #e11d48;">Risk Score of {risk_data['risk_score']}/10</span>.</p>
        
        <div style="background: #f8fafc; padding: 15px; border-radius: 8px; margin: 20px 0;">
            <p style="margin: 0;"><strong>AI Analysis:</strong> {risk_data['reason']}</p>
        </div>

        <p><a href="{pr_url}" style="background: #4f46e5; color: white; padding: 10px 20px; text-decoration: none; border-radius: 6px; display: inline-block;">
            Review Code on GitHub
        </a></p>

        <p style="font-size: 12px; color: #94a3b8; margin-top: 30px;">
            Authorized by Project Manager: {manager_name}
        </p>
    </div>
    """

    # 2. Prepare Payload
    # Note: 'from' must be 'onboarding@resend.dev' until you verify your own domain.
    # It works perfectly for testing.
    payload = {
        "from": formataddr(_sender()),
        "to": employee_emails,
        "reply_to": manager_email,
        "subject": f"🚨 SECURITY ALERT: High Risk in {project_name}",
        "html": html_content
    }

    # 3. Send via Background Thread (Fast & Non-blocking)
    logger.info(f"📤 Sending email via API to {len(employee_emails)} recipients...")
    await asyncio.to_thread(_send_email_api, payload)


async def send_password_reset_email(email: str, reset_url: str) -> bool:
    """Send a one-time password reset link without logging its secret URL."""
    if not settings.email_provider:
        logger.error("Password reset email is unavailable: no email provider is configured")
        return False

    safe_url = escape(reset_url, quote=True)
    payload = {
        "from": formataddr(_sender()),
        "to": [email],
        "subject": "Reset your NovaScan password",
        "html": f"""
        <div style="font-family: Inter, Arial, sans-serif; max-width: 560px; margin: 0 auto; color: #111827;">
          <div style="padding: 28px; border: 1px solid #e5e7eb; border-radius: 16px;">
            <p style="margin: 0 0 8px; color: #6366f1; font-weight: 700;">NOVASCAN</p>
            <h1 style="font-size: 22px; margin: 0 0 12px;">Reset your password</h1>
            <p style="line-height: 1.6; color: #4b5563;">We received a request to reset the password for your account. This link expires in 30 minutes and can only be used once.</p>
            <p style="margin: 24px 0;"><a href="{safe_url}" style="display: inline-block; padding: 12px 18px; border-radius: 9px; background: #4f46e5; color: #fff; text-decoration: none; font-weight: 600;">Choose a new password</a></p>
            <p style="font-size: 13px; line-height: 1.6; color: #6b7280;">If you didn’t request a reset, you can ignore this email. Your password will remain unchanged.</p>
          </div>
        </div>
        """,
        "text": f"Reset your NovaScan password using this link (expires in 30 minutes): {reset_url}\n\nIf you didn’t request a reset, ignore this email.",
    }
    return await asyncio.to_thread(_send_email_api, payload)


def render_email(heading: str, paragraphs: list, cta_label: str = None, cta_url: str = None,
                 footer: str = None, extra_html: str = "") -> str:
    """Branded HTML email. ``paragraphs`` are plain text and are escaped."""
    body = "".join(f'<p style="line-height: 1.6; color: #4b5563;">{escape(str(p))}</p>' for p in paragraphs if p)
    button = ""
    if cta_label and cta_url:
        button = (f'<p style="margin: 24px 0;"><a href="{escape(cta_url, quote=True)}" style="display: inline-block; '
                  f'padding: 12px 18px; border-radius: 9px; background: #4f46e5; color: #fff; text-decoration: none; '
                  f'font-weight: 600;">{escape(cta_label)}</a></p>')
    foot = f'<p style="font-size: 13px; line-height: 1.6; color: #6b7280;">{escape(footer)}</p>' if footer else ""
    return f"""
    <div style="font-family: Inter, Arial, sans-serif; max-width: 560px; margin: 0 auto; color: #111827;">
      <div style="padding: 28px; border: 1px solid #e5e7eb; border-radius: 16px;">
        <p style="margin: 0 0 8px; color: #6366f1; font-weight: 700;">NOVASCAN</p>
        <h1 style="font-size: 22px; margin: 0 0 12px;">{escape(heading)}</h1>
        {body}{extra_html}{button}{foot}
      </div>
    </div>
    """


async def send_email(to: list, subject: str, html: str, text: str) -> bool:
    """Send one transactional email. Returns False when email isn't configured."""
    if not settings.email_provider:
        logger.warning("Email not sent: no email provider is configured")
        return False
    payload = {"from": formataddr(_sender()), "to": list(to), "subject": subject,
               "html": html, "text": text}
    return await asyncio.to_thread(_send_email_api, payload)


async def send_invite_email(email: str, org_name: str, inviter: str, role: str, accept_url: str) -> bool:
    html = render_email(
        f"Join {org_name} on NovaScan",
        [f"{inviter} invited you to join {org_name} as {role}.",
         "NovaScan reviews pull requests for risk and keeps the audit trail your compliance team needs."],
        "Accept invitation", accept_url,
        footer="This invitation expires in 7 days. If you weren't expecting it, you can ignore this email.",
    )
    text = f"{inviter} invited you to join {org_name} on NovaScan as {role}. Accept: {accept_url} (expires in 7 days)"
    return await send_email([email], f"You're invited to {org_name} on NovaScan", html, text)
