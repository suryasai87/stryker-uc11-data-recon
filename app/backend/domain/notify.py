"""Notification service: an outbox in Lakebase + channel adapters.

* Teams adapter: POSTs an Adaptive Card to ``TEAMS_WEBHOOK_URL`` — used only when configured.
* Email adapter: SMTP (``SMTP_HOST``/``SMTP_PORT``/``SMTP_USER``/``SMTP_PASSWORD``/``SMTP_FROM``) — only when configured.
* Otherwise a message is marked ``SIMULATED`` (it is still fully rendered and visible in the in-app Outbox).
Routing comes from ``alert_route`` (severity → channel → recipient: an email, ``role:<ROLE>`` or ``team:<owner team>``).
Every message has a dedupe key, so re-ingesting a run never duplicates notifications. Failed sends retry up to 3
times. The outbox keeps the newest 90 delivered messages (pending ones are never purged).
"""
from __future__ import annotations

import json
import logging
import smtplib
import urllib.request
from email.message import EmailMessage
from typing import Any

from psycopg.types.json import Jsonb

from backend.core import lakebase
from backend.core.config import get_settings

log = logging.getLogger("recon.notify")
MAX_ATTEMPTS = 3
KEEP = 90
DEFAULT_ROUTES = [("CRITICAL", "TEAMS", "team:Data Reliability on-call"), ("CRITICAL", "EMAIL", "role:DATA_STEWARD"),
                  ("HIGH", "TEAMS", "team:Data Reliability on-call"), ("MEDIUM", "IN_APP", "role:DATA_ENGINEER"),
                  ("REMINDER", "EMAIL", "owner"), ("ESCALATION", "EMAIL", "role:DATA_STEWARD"),
                  ("RUN", "IN_APP", "role:VIEWER")]


def seed_routes(conn) -> int:
    n = conn.execute("SELECT count(*) FROM alert_route").fetchone()[0]
    if n:
        return 0
    for sev, ch, rcpt in DEFAULT_ROUTES:
        conn.execute("INSERT INTO alert_route (severity, channel, recipient) VALUES (%s, %s, %s) ON CONFLICT DO NOTHING",
                     (sev, ch, rcpt))
    return len(DEFAULT_ROUTES)


def routes(conn, severity: str) -> list[dict]:
    return lakebase.fetch_all(conn, "SELECT channel, recipient FROM alert_route WHERE active AND severity = %s "
                                    "ORDER BY route_id", (severity,))


def enqueue(conn, *, kind: str, severity: str | None, route_key: str, subject: str, body: str, payload: dict,
            dedupe: str, ref_type: str, ref_id: str, owner: str | None = None) -> int:
    """Insert one message per route of `route_key`; returns how many were new."""
    created = 0
    for r in routes(conn, route_key):
        recipient = owner if r["recipient"] == "owner" else r["recipient"]
        if not recipient:
            recipient = "role:DATA_ENGINEER"
        cur = conn.execute(
            "INSERT INTO notification_outbox (kind, severity, channel, recipient, subject, body, payload, dedupe_key, "
            "ref_type, ref_id) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s) ON CONFLICT (dedupe_key) DO NOTHING",
            (kind, severity, r["channel"], recipient, subject[:300], body[:4000], Jsonb(payload),
             f"{dedupe}|{r['channel']}|{recipient}"[:400], ref_type, ref_id))
        created += cur.rowcount
    return created


def _resolve_emails(conn, recipient: str) -> list[str]:
    if "@" in recipient and not recipient.startswith(("role:", "team:")):
        return [recipient]
    if recipient.startswith("role:"):
        role = recipient.split(":", 1)[1]
        rows = lakebase.fetch_all(conn, "SELECT DISTINCT email FROM app_user_role WHERE revoked_at IS NULL AND role = %s",
                                  (role,))
        emails = [r["email"] for r in rows]
        if role in ("DATA_STEWARD", "RECON_ADMIN") or not emails:
            emails += list(get_settings().platform_admins)
        return sorted(set(emails))
    return []


def _teams_card(msg: dict, app_url: str | None) -> dict:
    facts = [{"title": k, "value": str(v)} for k, v in (msg.get("payload") or {}).items()
             if k in ("dataset_id", "layer_pair", "severity", "run_id", "checks", "status")]
    body: list[dict[str, Any]] = [
        {"type": "TextBlock", "size": "Medium", "weight": "Bolder", "text": msg["subject"], "wrap": True},
        {"type": "TextBlock", "text": msg.get("body") or "", "wrap": True},
        {"type": "FactSet", "facts": facts}]
    card = {"type": "AdaptiveCard", "$schema": "http://adaptivecards.io/schemas/adaptive-card.json", "version": "1.4",
            "body": body}
    if app_url:
        card["actions"] = [{"type": "Action.OpenUrl", "title": "Open in the reconciliation app",
                            "url": f"{app_url}/triage"}]
    return {"type": "message", "attachments": [{"contentType": "application/vnd.microsoft.card.adaptive", "content": card}]}


def _send(conn, msg: dict) -> tuple[str, str | None]:
    s = get_settings()
    if msg["channel"] == "IN_APP":
        return "SENT", None
    if msg["channel"] == "TEAMS":
        if not s.teams_webhook:
            return "SIMULATED", "TEAMS_WEBHOOK_URL is not configured — rendered here instead"
        data = json.dumps(_teams_card(msg, None)).encode()
        req = urllib.request.Request(s.teams_webhook, data=data, headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=10) as resp:  # noqa: S310 — configured webhook
            if resp.status >= 300:
                raise RuntimeError(f"Teams webhook answered {resp.status}")
        return "SENT", None
    to = _resolve_emails(conn, msg["recipient"])
    if not s.smtp_host:
        return "SIMULATED", f"SMTP is not configured — would email {', '.join(to) or msg['recipient']}"
    if not to:
        return "FAILED", f"no email address resolves for {msg['recipient']}"
    em = EmailMessage()
    em["Subject"] = msg["subject"]
    em["From"] = s.smtp_from or (s.smtp_user or "recon@localhost")
    em["To"] = ", ".join(to)
    em.set_content(msg.get("body") or "")
    with smtplib.SMTP(s.smtp_host, s.smtp_port, timeout=15) as smtp:
        smtp.starttls()
        if s.smtp_user and s.smtp_password:
            smtp.login(s.smtp_user, s.smtp_password)
        smtp.send_message(em)
    return "SENT", None


def dispatch(limit: int = 50) -> dict:
    """Deliver PENDING (and retryable FAILED) messages. Never raises."""
    sent = simulated = failed = 0
    try:
        with lakebase.connection() as conn:
            msgs = lakebase.fetch_all(conn, "SELECT * FROM notification_outbox WHERE status = 'PENDING' OR "
                                            "(status = 'FAILED' AND attempts < %s) ORDER BY id LIMIT %s",
                                      (MAX_ATTEMPTS, limit))
            for m in msgs:
                try:
                    status, note = _send(conn, m)
                except Exception as exc:  # noqa: BLE001 — record and retry later
                    status, note = "FAILED", f"{type(exc).__name__}: {str(exc)[:300]}"
                conn.execute("UPDATE notification_outbox SET status = %s, attempts = attempts + 1, last_error = %s, "
                             "sent_at = CASE WHEN %s IN ('SENT','SIMULATED') THEN now() ELSE sent_at END WHERE id = %s",
                             (status, note, status, m["id"]))
                sent += status == "SENT"
                simulated += status == "SIMULATED"
                failed += status == "FAILED"
            conn.execute("DELETE FROM notification_outbox WHERE id IN (SELECT id FROM notification_outbox "
                         "WHERE status IN ('SENT','SIMULATED','FAILED') ORDER BY id DESC OFFSET %s)", (KEEP,))
    except Exception as exc:  # noqa: BLE001
        log.info("dispatch skipped: %s", getattr(exc, "detail", exc))
        return {"error": str(getattr(exc, "detail", exc))}
    return {"sent": sent, "simulated": simulated, "failed": failed}


def retry(message_id: int) -> dict:
    with lakebase.connection() as conn:
        rows = lakebase.fetch_all(conn, "UPDATE notification_outbox SET status = 'PENDING', attempts = 0, last_error = NULL "
                                        "WHERE id = %s RETURNING id", (message_id,))
    if not rows:
        from backend.core.errors import NotFound

        raise NotFound(f"message {message_id} does not exist")
    return dispatch()


def channels() -> dict:
    s = get_settings()
    return {"teams": "configured" if s.teams_webhook else "simulated",
            "email": f"smtp {s.smtp_host}" if s.smtp_host else "simulated", "in_app": "enabled"}
