"""The web page's Setup tab (coach-web ticket 10): the `setup` view lists the
sections, each with a one-line summary. The envelope says whether a phase is
active and whether a phase setup is open in Telegram; every section is a
part in its own module with its own detail view and edit commands:

    @registry.view_part("setup", "<key>", schema="web_setup_summary", order=...)
    def summary(coach, query, now): return {"summary": "..."}
    @registry.view("setup/<key>", schema="web_setup_<key>")
    @registry.web_command("setup/<key>")

So adding a section means adding a module (and a schema), not editing this
one. The frontend shows a section without a part as "coming soon".

Edits run the chat tools (`views.run_tool`): the tool's input schema, then the
tool itself, so values are validated the same way as in chat and a refusal
comes back as the same reason (HTTP 400). Nothing here changes targets, the
phase or the MFP goal directly: a setup value goes through chat's
`record_setup_value` (`record`), so one that moves targets becomes its card
in Telegram ("sent to Telegram for your tap") and the rest apply at once;
starting a phase stays in Telegram. Each value with a change since the
phase start shows its undo (`setup_undo.undo_of`, `setup/revert`).
"""

import datetime
from typing import Any

from .. import phases, views
from ..registry import registry

NO_PHASE = "No phase is active. Start one in Telegram with “start reverse”."
SETUP_OPEN = "A phase setup is open in Telegram. Finish or cancel it there first."


@registry.view("setup", schema="web_setup")
def setup(coach, query: dict[str, str], now: datetime.datetime) -> dict[str, Any]:
    return {"phase_active": phases.active(coach) is not None, "setup_open": phases.open_setup(coach) is not None}


# --- helpers for the section modules -------------------------------------------------


def editable(coach) -> bool:
    """Whether setup values can be edited from the web: a phase is active and
    no phase setup is open (chat would record the value into that setup)."""
    return phases.active(coach) is not None and phases.open_setup(coach) is None


def require_editable(coach) -> dict[str, Any]:
    """The active phase, or a 409 saying why nothing can be edited now."""
    if phases.open_setup(coach) is not None:
        raise views.WebError(409, SETUP_OPEN)
    phase = phases.active(coach)
    if phase is None:
        raise views.WebError(409, NO_PHASE)
    return phase


SENT = "Sent to Telegram for your tap. Nothing changes until you approve it there."
WAITING = "That change is already waiting for your tap in Telegram."
APPLIED = "Saved. Applies from today."


async def record(coach, key: str, value: Any, now: datetime.datetime) -> dict[str, Any]:
    """A setup value changed on the page: chat's `record_setup_value`, so a
    value that moves targets becomes the same card in Telegram and the rest
    apply directly (coach-control 09). Returns the `outcome` for the page."""
    require_editable(coach)
    result = await views.run_tool(coach, "record_setup_value", {"key": key, "value": value}, now)
    return outcome(result, APPLIED)


def outcome(result: dict[str, Any], applied: str) -> dict[str, Any]:
    """What a setup tool's result means for the page: {status: applied |
    sent (a card went to Telegram) | waiting (the same change already has
    one), message, proposal_id?}. No room for carbs is refused (400) with
    the options, as chat offers them."""
    p = result.get("proposal")
    if result.get("applied") is False:
        raise views.WebError(400, " ".join([result["problem"], *(o["text"] for o in result.get("options", []))]))
    if p is not None:
        status, message = ("waiting", WAITING) if p.get("referenced") else ("sent", SENT)
        out = {"status": status, "message": message, "proposal_id": p["id"]}
        advice = [a["text"].rstrip(".") for a in p.get("advice", [])]
    else:
        out = {"status": "applied", "message": applied}
        advice = [a["text"] for a in result.get("advice", [])]
    if advice:  # the user's call: said, never refused
        out.update(advice=advice, message=f"{out['message']} The coach advises against it: {'; '.join(advice)}.")
    return out


def setup_range(coach, key: str) -> dict[str, Any]:
    """{min, max?} of a phase-setup value from phase_setup.schema.json: its
    hard limits only (an exclusive minimum as `min_exclusive`). A sensible
    range (`advised`) is advice in the answer, never a limit."""
    props = coach.skills.schema("phase_setup")["properties"]
    rule = props["logistics"]["properties"][key.split(".", 1)[1]] if key.startswith("logistics.") else props[key]
    out: dict[str, Any] = {"min": rule.get("minimum", rule.get("exclusiveMinimum"))}
    if "maximum" in rule:
        out["max"] = rule["maximum"]
    if "exclusiveMinimum" in rule:
        out["min_exclusive"] = True
    return out

