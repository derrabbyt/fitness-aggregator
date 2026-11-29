"""Voice notes: the transcript is handled as typed text, and the reply quotes
what the coach heard (spec, "Voice")."""

from fa_coach.registry import Registry
from fakes import FakeTranscriber, reply


def echo_registry(heard: list[str]) -> Registry:
    registry = Registry()

    @registry.text()
    async def echo(coach, text, now):
        heard.append(text)
        coach.say(f"Noted: {text}")
        return True

    return registry


async def test_a_voice_note_is_handled_as_the_text_it_says(make_coach, outbox):
    heard: list[str] = []
    transcriber = FakeTranscriber("I'm sick today")
    coach = make_coach(registry=echo_registry(heard), transcriber=transcriber)

    await coach.on_voice(b"ogg bytes")

    assert transcriber.notes == [b"ogg bytes"]
    assert heard == ["I'm sick today"]
    assert outbox.texts == ['🎤 "I\'m sick today"\nNoted: I\'m sick today']


async def test_a_failed_transcription_says_so(make_coach, outbox):
    heard: list[str] = []
    transcriber = FakeTranscriber(error=RuntimeError("whisper-cli failed"))
    coach = make_coach(registry=echo_registry(heard), transcriber=transcriber)

    await coach.on_voice(b"ogg bytes")

    assert heard == []
    assert outbox.texts == ["🎤 I couldn't transcribe that voice note. Please type it instead."]


async def test_a_note_with_nothing_understood_says_so(make_coach, outbox):
    heard: list[str] = []
    coach = make_coach(registry=echo_registry(heard), transcriber=FakeTranscriber("  \n "))

    await coach.on_voice(b"ogg bytes")

    assert heard == []
    assert outbox.texts == ["🎤 I couldn't understand that voice note."]


async def test_the_chat_answers_a_voice_note_like_typed_text(make_coach, model, outbox):
    coach = make_coach(transcriber=FakeTranscriber("how am I doing?"))
    model.script(reply("Your weight is trending up as planned."))

    await coach.on_voice(b"ogg bytes")

    assert model.requests[0].input == {"message": "how am I doing?"}
    assert outbox.texts == ['🎤 "how am I doing?"\nYour weight is trending up as planned.']
    model.script(reply("ok"))
    await coach.on_message("thanks")
    assert outbox.texts[-1] == "ok"  # typed text gets no quote


async def test_without_a_transcriber_voice_notes_are_declined(coach, outbox):
    await coach.on_voice(b"ogg bytes")

    assert outbox.texts == ["🎤 I can't take voice notes here. Please type it instead."]
