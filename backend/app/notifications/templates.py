"""Fixed wording for every notification. The LLM never writes or chooses these."""
from typing import Any

from app.rules.rule_engine import show_money, show_period


def _leave(p: dict[str, Any]) -> str:
    return "\n".join(
        f"{i['days']} {i['leave_type']}: {show_period(i['start'], i['end'])}" for i in p["items"]
    )


def _claim(p: dict[str, Any]) -> str:
    merchant = f" at {p['merchant']}" if p["merchant"] else ""
    return (f"{p['category']}{merchant}, {show_period(p['expense_date'], p['expense_date'])}\n"
            f"Claimed {show_money(p['claimed'])}, payable {show_money(p['eligible'])}, "
            f"over the limit {show_money(p['flagged'])}")


def _checks(p: dict[str, Any]) -> str:
    return "\n".join(f"Please check: {c['note']} ({c['clause_id']})" for c in p.get("checks", []))


def _reason(p: dict[str, Any]) -> str:
    return f"Reason: {p['reason']}" if p.get("reason") else ""


def _note(p: dict[str, Any]) -> str:
    return f"Note: {p['note']}" if p.get("note") else ""


# template -> title, and the parts of the message
TEMPLATES = {
    "leave_submitted": ("{employee} asked for leave", (_leave, _reason, _checks)),
    "leave_cancelled": ("{employee} cancelled a leave request", (_leave,)),
    "leave_approved": ("{manager} approved your leave", (_leave, _note)),
    "leave_rejected": ("{manager} rejected your leave", (_leave, _note)),
    "leave_fyi": ("{employee} will be on leave", (_leave,)),
    "claim_submitted": ("{employee} sent an expense claim", (_claim, _checks)),
    "claim_approved": ("{manager} approved your expense claim", (_claim, _note)),
    "claim_rejected": ("{manager} rejected your expense claim", (_claim, _note)),
}

# Added to every email
EMAIL_FOOTER = (
    "This email is from PolicyPilot, a demo project and not a real business. Acme Tech and its "
    "policies are made up, so no real leave or money is involved. All emails from this demo go "
    "to the project owner only."
)


def render(template: str, payload: dict[str, Any]) -> tuple[str, str]:
    """Title and message for a notification."""
    title, parts = TEMPLATES[template]
    texts = [part(payload) for part in parts]
    return title.format(**payload), "\n".join(t for t in texts if t)
