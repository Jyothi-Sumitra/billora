from email.message import EmailMessage
import smtplib
from typing import Callable
from fastapi import HTTPException
import httpx
from app.core.config import get_settings

# Optional callback used by automated tests (e.g., to capture sent OTPs/reset links)
_TEST_MAIL_HOOK: Callable[[str, str, str, str], None] | None = None


def set_test_mail_hook(fn: Callable[[str, str, str, str], None] | None) -> None:
    global _TEST_MAIL_HOOK
    _TEST_MAIL_HOOK = fn


def is_email_configured() -> bool:
    if _TEST_MAIL_HOOK is not None:
        return True
    s = get_settings()
    return bool((s.resend_api_key and (s.resend_from or s.smtp_from or s.support_email)) or (s.smtp_host and s.smtp_user and s.smtp_password))


def send_email(to_email: str, subject: str, html_body: str, text_body: str) -> None:
    if _TEST_MAIL_HOOK is not None:
        _TEST_MAIL_HOOK(to_email, subject, html_body, text_body)
        return

    s = get_settings()
    if s.resend_api_key:
        sender = s.resend_from or s.smtp_from or s.support_email
        try:
            resp = httpx.post(
                "https://api.resend.com/emails",
                headers={"Authorization": f"Bearer {s.resend_api_key}", "Content-Type": "application/json"},
                json={"from": sender, "to": [to_email], "subject": subject, "html": html_body, "text": text_body},
                timeout=10.0,
            )
            if resp.status_code >= 400:
                raise HTTPException(502, f"Email provider error: {resp.text}")
            return
        except HTTPException:
            raise
        except Exception as exc:
            raise HTTPException(502, f"Failed to send email via Resend: {exc}")

    if s.smtp_host and s.smtp_user and s.smtp_password:
        sender = s.smtp_from or s.smtp_user
        msg = EmailMessage()
        msg["Subject"] = subject
        msg["From"] = sender
        msg["To"] = to_email
        msg.set_content(text_body)
        msg.add_alternative(html_body, subtype="html")
        try:
            with smtplib.SMTP(s.smtp_host, s.smtp_port, timeout=12) as server:
                if s.smtp_use_tls:
                    server.starttls()
                server.login(s.smtp_user, s.smtp_password)
                server.send_message(msg)
            return
        except Exception as exc:
            raise HTTPException(502, f"Failed to send email via SMTP: {exc}")

    raise HTTPException(
        503,
        "Email delivery is not configured on the server yet. Configure SMTP (SMTP_HOST, SMTP_USER, SMTP_PASSWORD) or RESEND_API_KEY in environment variables.",
    )


def send_email_best_effort(to_email: str, subject: str, html_body: str, text_body: str) -> bool:
    if not is_email_configured():
        return False
    try:
        send_email(to_email, subject, html_body, text_body)
        return True
    except Exception:
        return False


def send_registration_otp_email(to_email: str, full_name: str, otp: str) -> None:
    subject = "Verify your Solution Ultimate account (OTP)"
    text = f"Hello {full_name},\n\nYour verification code is: {otp}\n\nThis code expires in 10 minutes. Do not share it with anyone."
    html = (
        f"<p>Hello {full_name},</p>"
        f"<p>Your Solution Ultimate email verification code is:</p>"
        f"<h2 style='letter-spacing:4px;color:#175ea8'>{otp}</h2>"
        f"<p>This code expires in <strong>10 minutes</strong>.</p>"
    )
    send_email(to_email, subject, html, text)


def send_password_reset_email(to_email: str, reset_url: str) -> None:
    subject = "Reset your Solution Ultimate password (expires in 30 minutes)"
    text = (
        f"We received a request to reset your Solution Ultimate password.\n\n"
        f"Open this unique link within 30 minutes:\n{reset_url}\n\n"
        f"If you did not request this, you can safely ignore this email."
    )
    html = (
        "<p>We received a request to reset your Solution Ultimate password.</p>"
        f"<p><a href='{reset_url}' style='display:inline-block;padding:10px 18px;background:#175ea8;color:#fff;text-decoration:none;border-radius:6px'>Reset Password</a></p>"
        f"<p>Or copy this link into your browser (valid for <strong>30 minutes</strong>):<br/><code>{reset_url}</code></p>"
    )
    send_email(to_email, subject, html, text)


def send_failed_attempts_warning_email(to_email: str, attempts: int, client_ip: str) -> bool:
    subject = "Security Alert: Multiple failed login attempts on Solution Ultimate"
    text = (
        f"Security notice: There have been {attempts} consecutive wrong password attempts on your Solution Ultimate account ({to_email}) from IP {client_ip}.\n\n"
        "If this was not you, reset your password immediately from Security Settings or the Login page."
    )
    html = (
        f"<p><strong>Security notice:</strong> There have been <strong>{attempts} consecutive wrong password attempts</strong> "
        f"on your Solution Ultimate account (<code>{to_email}</code>) from IP <code>{client_ip}</code>.</p>"
        "<p>If this was not you, reset your password immediately.</p>"
    )
    return send_email_best_effort(to_email, subject, html, text)


def send_account_locked_email(to_email: str, attempts: int, client_ip: str) -> bool:
    subject = "Security Alert: Account sign-in blocked for 1 hour"
    text = (
        f"Your Solution Ultimate account ({to_email}) has been temporarily blocked for 1 hour after {attempts} wrong password attempts from IP {client_ip}.\n\n"
        "You can wait 1 hour or reset your password via your registered email after the block period."
    )
    html = (
        f"<p><strong>Account Temporarily Blocked (1 Hour):</strong> We detected <strong>{attempts} wrong password attempts</strong> "
        f"on <code>{to_email}</code> from IP <code>{client_ip}</code>.</p>"
        "<p>Sign-in is blocked for the next <strong>1 hour</strong> to protect your business data.</p>"
    )
    return send_email_best_effort(to_email, subject, html, text)
