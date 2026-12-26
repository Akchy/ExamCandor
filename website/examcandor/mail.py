"""Emails with one-time codes. They never contain anything about an exam or a student."""

import html
import re
import smtplib
import ssl
from dataclasses import dataclass, field
from email.headerregistry import Address
from email.message import EmailMessage

ADDRESS = r"[a-z0-9._%+'-]{1,64}@[a-z0-9-]+(\.[a-z0-9-]+)+"


@dataclass
class Mail:
    host: str
    port: int
    sender: str
    security: str = "starttls"  # starttls, tls, or none for a mail server that takes no password
    user: str = ""
    password: str = field(default="", repr=False)

    def send(self, message: EmailMessage) -> None:
        message["From"] = Address("ExamCandor", addr_spec=self.sender)
        safe = ssl.create_default_context()
        with (smtplib.SMTP_SSL(self.host, self.port, timeout=15, context=safe) if self.security == "tls"
              else smtplib.SMTP(self.host, self.port, timeout=15)) as s:
            if self.security == "starttls":
                s.starttls(context=safe)
            if self.user:
                s.login(self.user, self.password)
            s.send_message(message)


def from_env(env) -> Mail | None:
    """The mail server from the settings SMTP_*, or None: then the admin gets each code to pass on."""
    get = lambda name, usual="": env.get(f"SMTP_{name}") or usual  # noqa: E731
    if not get("HOST"):
        return None
    m = Mail(get("HOST"), int(get("PORT", "587")) if get("PORT", "587").isdecimal() else 0, get("FROM").lower(), get("SECURITY", "starttls"),
             get("USER"), get("PASSWORD"))
    if not m.port or not re.fullmatch(ADDRESS, m.sender) or m.security not in ("starttls", "tls", "none"):
        raise SystemExit("Check the mail settings: SMTP_FROM must be an address, SMTP_PORT a number, and SMTP_SECURITY starttls, tls or none.")
    if m.security == "none" and m.user:
        raise SystemExit("SMTP_SECURITY=none would send the mail password unprotected. Use starttls or tls.")
    return m


def demo_address(env) -> str:
    """Where "Ask for a demo" on the public first page writes to, from the setting DEMO_EMAIL. Empty: the page has no such button."""
    address = (env.get("DEMO_EMAIL") or "").strip().lower()
    if address and not re.fullmatch(ADDRESS, address):
        raise SystemExit("DEMO_EMAIL must be an email address.")
    return address


def with_code(person: dict, code: str, by: str, site: str, days: int) -> EmailMessage:
    """person: full_name, email, username, role and last_login"""
    new = not person["last_login"]
    why = f"{by} added you to ExamCandor as a {person['role']}." if new else f"{by} made a new one-time code for you. Your old password no longer works."
    if new and person["role"] == "admin":
        why = f"{by} added you to ExamCandor as an admin."
    end = f"It works once, for {days} days. With it, you choose your own password."
    careful = "Did you not expect this? Ignore this email, or tell your administrator. Nobody will ever ask you for this code."
    m = EmailMessage()
    m["Subject"] = "Your account for ExamCandor" if new else "A new code for ExamCandor"
    m["To"] = Address(person["full_name"], addr_spec=person["email"])
    m.set_content(f"Hello {person['full_name']},\n\n{why}\n\nWebsite: {site}/welcome\nUsername: {person['username']}\nOne-time code: {code}\n\n"
                  f"{end}\n\n{careful}\n")
    x = html.escape
    m.add_alternative(f"""<!DOCTYPE html><html lang="en"><body style="margin:0;padding:24px;font:15px/1.5 system-ui,sans-serif;color:#0b0b0b;background:#fff">
<div style="max-width:560px"><p>Hello {x(person['full_name'])},</p><p>{x(why)}</p>
<p>Website: <a href="{x(site)}/welcome">{x(site)}/welcome</a><br>Username: <b>{x(person['username'])}</b></p>
<p style="margin-bottom:4px;color:#5f5e5a">Your one-time code</p>
<p style="margin-top:0;padding:18px;border-radius:12px;background:#eeede8;text-align:center;font:600 28px/1.2 monospace;letter-spacing:.12em">{x(code)}</p>
<p>{x(end)}</p><p style="color:#5f5e5a">{x(careful)}</p></div></body></html>""", subtype="html")
    return m
