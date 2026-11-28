"""The bot's toolsets: a tracker-only user (BOT_HEVY=off) gets no Hevy tools."""

from fa_bot.agent import INSTRUCTIONS, TOOLS_END, TOOLS_HEVY, TOOLS_MFP, build_agent


def _toolset_ids(agent) -> set[str]:
    return {getattr(t, "id", None) or getattr(getattr(t, "wrapped", None), "id", None) for t in agent.toolsets}


def test_default_bot_has_mfp_and_hevy_tools():
    agent, _ = build_agent("test", "http://api:8001")
    assert {"mfp", "hevy"} <= _toolset_ids(agent)


def test_tracker_only_bot_has_no_hevy_tools():
    agent, _ = build_agent("test", "http://api:8001", hevy=False)
    assert "mfp" in _toolset_ids(agent)
    assert "hevy" not in _toolset_ids(agent)


def test_instructions_name_hevy_only_when_offered():
    without = INSTRUCTIONS.format(tools=TOOLS_MFP + TOOLS_END, today="Mon 2026-11-30", yesterday="2026-11-29")
    with_hevy = INSTRUCTIONS.format(
        tools=TOOLS_MFP + TOOLS_HEVY + TOOLS_END, today="Mon 2026-11-30", yesterday="2026-11-29"
    )
    assert "hevy" not in without.lower()
    assert "hevy_*" in with_hevy
