"""The skills put the user in control (ticket coach-control 04): every undo the
chat names is a tool the chat model really gets, "you choose" and "yes to all"
have rules, coach-core explains how code computes, and no skill keeps the old
refusals."""

import re
from pathlib import Path

from fakes import reply

TOOLS_MD = Path(__file__).resolve().parents[1] / "coach-skills" / "schemas" / "TOOLS.md"


async def _chat_tools(coach, model) -> set[str]:
    model.script(reply("ok"))
    await coach.on_message("hi")
    return {t["name"] for t in model.requests[0].tools}


def _rule(skill: str, rule_id: str) -> str:
    """The text of one `- **RULE-ID** – …` item, up to the next rule or heading."""
    m = re.search(rf"\*\*{rule_id}\*\*(.*?)(?=\n- \*\*[A-Z]+-|\n#|\Z)", skill, re.S)
    assert m, f"{rule_id} missing"
    return m.group(1)


async def test_every_undo_the_chat_names_is_a_tool_the_chat_model_gets(coach, model):
    tools = await _chat_tools(coach, model)
    undo = _rule(coach.skills.skill("coach-chat"), "CC-UNDO")

    named = set(re.findall(r"`([a-z_]+)`", undo)) & {
        "unmark_baseline_reset", "revert_setup_value", "delete_context_note", "set_session_status",
        "classify_exercises", "set_exercise_paused", "update_coach_profile", "update_training_plan",
        "record_setup_value", "propose_change", "request_phase_end"}
    assert {"unmark_baseline_reset", "revert_setup_value", "delete_context_note", "set_session_status",
            "classify_exercises", "set_exercise_paused"} <= named
    assert named <= tools


async def test_every_tool_the_chat_model_gets_is_in_the_tools_contract(coach, model):
    documented = set(re.findall(r"`([a-z_]+)`", TOOLS_MD.read_text()))

    assert await _chat_tools(coach, model) - documented == set()


def test_you_choose_and_yes_to_all_have_rules(coach):
    chat = coach.skills.skill("coach-chat")
    start = coach.skills.skill("phase-start")

    you_choose = _rule(chat, "CC-YOU-CHOOSE")
    assert "record_setup_value" in you_choose and "estimate" in you_choose
    assert "estimate" in _rule(start, "PS-YOU-CHOOSE")
    assert "every" in _rule(start, "PS-YES")


def test_coach_core_explains_how_code_computes(coach):
    core = coach.skills.skill("coach-core")
    section = core.split("## How code computes", 1)[1].split("\n## ", 1)[0].lower()

    for words in ("all-in", "base maintenance", "step", "rest day", "myfitnesspal goal"):
        assert words in section, words


def test_no_skill_keeps_the_old_refusals(coach):
    for name in ("coach-core", "coach-chat", "phase-start", "phase-cut", "phase-review", "context-log"):
        text = coach.skills.skill(name).lower()
        for refusal in ("fixed for this phase", "only through a proposal", "can't pick",
                        "never fill a setup value with a guess", "blocked by a guardrail"):
            assert refusal not in text, (name, refusal)
