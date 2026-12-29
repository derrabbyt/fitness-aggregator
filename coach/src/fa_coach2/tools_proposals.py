"""The agent's proposal tools: propose, apply_proposal, decline_proposal, set_directly.

    tools = build_proposal_tools(db, api, outbox)

`propose` sends the proposal to the user itself (with a ✅ Apply button,
callback data "apply:<id>"); the button is handled in main.py.
"""

from typing import Any

from . import proposals, targets
from .agent import Tool
from .db import Database

CHANGES = {
    "type": "object",
    "description": (
        "What to set. Any of: targets {" + ", ".join(targets.TARGET_FIELDS) + "} (only the fields that change); "
        "phase_start {kind: " + "|".join(targets.PHASE_KINDS) + ", start_date: YYYY-MM-DD, goal_rate_kg_week?, "
        "note?} (the running phase ends the day before); phase_end {end_date?: YYYY-MM-DD, default today}."),
    "properties": {
        "targets": {"type": "object"},
        "phase_start": {"type": "object"},
        "phase_end": {"type": "object"},
    },
}


def build_proposal_tools(db: Database, api: Any, outbox: Any) -> list[Tool]:
    async def propose(args, now):
        pid = proposals.create(db, now, args["text"], args["changes"], args.get("calculation"))
        await outbox(args["text"], buttons=[("✅ Apply", f"apply:{pid}")])
        return f"proposal {pid} sent to the user with an Apply button (any older open proposal is superseded)"

    async def apply_proposal(args, now):
        return await proposals.apply(db, api, now, args["id"], args.get("changes"), source="user")

    async def decline_proposal(args, now):
        return proposals.decline(db, now, args["id"], args.get("why"))

    async def set_directly(args, now):
        pid = proposals.create(db, now, f"Direct instruction: {args['why']}", args["changes"])
        return await proposals.apply(db, api, now, pid, source="user")

    pid = {"type": "integer", "description": "the proposal id"}
    return [
        Tool("propose",
             "Propose a change to the targets or the phase. Sends `text` to the user as its own message with an "
             "Apply button, so don't repeat it in your reply. Supersedes any open proposal. Nothing changes until "
             "the user approves.",
             {"type": "object", "required": ["text", "changes", "calculation"], "properties": {
                 "text": {"type": "string", "description": "the proposal for the user: what changes and why"},
                 "changes": CHANGES,
                 "calculation": {"type": "object",
                                 "description": "how it was worked out: inputs, the script or method, the result"},
             }}, propose),
        Tool("apply_proposal",
             "Apply an open proposal when the user approved it in chat (any form of yes). If they adjusted it "
             "(\"ok but 100 less\"), pass `changes`: the full changes as they should be applied, replacing the "
             "proposal's own. Applies once; reports the MFP goal outcome, tell the user.",
             {"type": "object", "required": ["id"], "properties": {"id": pid, "changes": CHANGES}}, apply_proposal),
        Tool("decline_proposal", "Mark an open proposal declined when the user says no.",
             {"type": "object", "required": ["id"], "properties": {
                 "id": pid, "why": {"type": "string", "description": "the user's reason, if given"}}},
             decline_proposal),
        Tool("set_directly",
             "Apply a change the user directly instructed (\"set my base to 2400\"): their instruction is the "
             "approval. Recorded as an approved proposal; supersedes any open one.",
             {"type": "object", "required": ["changes", "why"], "properties": {
                 "changes": CHANGES, "why": {"type": "string", "description": "the user's instruction, briefly"}}},
             set_directly),
    ]

