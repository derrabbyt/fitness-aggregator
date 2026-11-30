"""The chat log (spec, "Chat log"): every message the user sends and every
message the coach sends (replies, its own messages from jobs, answers to
taps) is kept in `chat_log`, never trimmed, for audits. Edits aren't logged.
The model's window (`chat_history`, test_chat.py) is separate and short."""

from fa_coach import chat_log
from fa_coach.registry import Registry
from fakes import FakeTranscriber, reply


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


def own_messages_registry() -> Registry:
    """A job that sends a recap and edits it, and a button that answers a tap."""
    registry = Registry()

    @registry.job("recap")
    async def recap(coach, now):
        coach.say("Evening recap: all logged.", ref="recap")
        coach.edit("recap", "Evening recap: all logged (edited).")

    @registry.button("ok")
    async def ok(coach, ref_id, now):
        coach.say(f"Done: {ref_id}.")

    return registry


async def test_messages_the_coach_sends_on_its_own_are_logged_with_their_send_time(make_coach, clock):
    coach = make_coach(registry=own_messages_registry())
    clock.advance(hours=11)  # 20:00

    await coach.run_due_jobs()

    assert chat_log.entries(coach) == [
        {"at": clock.now().isoformat(timespec="seconds"), "role": "assistant", "text": "Evening recap: all logged."},
    ]  # the edit isn't logged


async def test_answers_to_taps_are_logged(make_coach):
    coach = make_coach(registry=own_messages_registry())

    await coach.on_button("ok", "card-1")

    assert logged(coach) == [("assistant", "Done: card-1.")]


async def test_a_voice_note_is_logged_as_the_users_text(make_coach, model):
    coach = make_coach(transcriber=FakeTranscriber("how am I doing?"))
    model.script(reply("On track."))

    await coach.on_voice(b"ogg bytes")

    assert logged(coach) == [("user", "how am I doing?"), ("assistant", "On track.")]
