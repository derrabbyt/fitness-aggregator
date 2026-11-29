"""The chat log (spec, "Chat log"): every message the user sends and every
reply the coach gives to it is kept in `chat_log`, never trimmed, for audits.
The model's window (`chat_history`, test_chat.py) is separate and short."""

from fa_coach import chat_log
from fakes import reply


def logged(coach) -> list[tuple[str, str]]:
    return [(e["role"], e["text"]) for e in chat_log.entries(coach)]


async def test_every_chat_message_and_reply_is_kept_beyond_the_models_window(coach, model, clock):
    for i in range(30):
        model.script(reply(f"answer {i}"))
        await coach.on_message(f"question {i}")
        clock.advance(hours=5)  # 30 exchanges over about six days

    entries = logged(coach)
    assert len(entries) == 60
    assert entries[:2] == [("user", "question 0"), ("assistant", "answer 0")]
    assert entries[-2:] == [("user", "question 29"), ("assistant", "answer 29")]
    assert model.requests[-1].history[0].text != "question 0"  # the model only saw the recent part


async def test_entries_carry_the_time_of_the_message(coach, model, clock):
    model.script(reply("ok"))
    await coach.on_message("hi")

    assert [e["at"] for e in chat_log.entries(coach)] == [clock.now().isoformat(timespec="seconds")] * 2


async def test_phase_start_messages_and_replies_are_logged(coach, model):
    model.script(reply("Here is what I read from your history. What's your step goal?"))

    await coach.on_message("start reverse")

    assert logged(coach) == [
        ("user", "start reverse"),
        ("assistant", "Here is what I read from your history. What's your step goal?"),
    ]


async def test_commands_and_their_replies_are_logged(coach, outbox):
    await coach.on_message("/profile")

    assert logged(coach) == [("user", "/profile"), ("assistant", outbox.texts[-1])]


async def test_messages_the_coach_sends_on_its_own_are_not_replies(coach):
    coach.say("Evening recap: all logged.")

    assert logged(coach) == []
