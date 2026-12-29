"""The web's HTTP routing: views, refresh, commands, photos and errors,
through `Web.handle` (no port), plus one request through the Starlette app."""

import json

import pytest
from starlette.testclient import TestClient

from fa_coach2 import web
from fa_coach2.web import Web, build_app


@pytest.fixture
def app(db, clock, tmp_path):
    synced = []

    async def refresh(now):
        synced.append(now)
        db.execute("INSERT INTO mfp_days (date, kcal, complete, food_entries, synced_at)"
                   " VALUES ('2026-12-07', 1800, 0, 3, 't')")

    w = Web(db=db, state_dir=tmp_path, refresh=refresh, now=clock.now)
    w.synced = synced
    return w


def body(response) -> dict:
    return json.loads(response.body)


async def test_a_view_is_served_as_json(app):
    r = await app.handle("GET", "/api/coach/home", {"day": "2026-12-06"})

    assert r.status_code == 200
    assert body(r)["date"] == "2026-12-06"


async def test_details_are_views_too(app):
    for name in ("home/weight", "home/steps", "home/food"):
        r = await app.handle("GET", f"/api/coach/{name}")
        assert r.status_code == 200, name


async def test_an_unknown_view_is_not_found(app):
    r = await app.handle("GET", "/api/coach/nope")

    assert (r.status_code, body(r)) == (404, {"error": "There is no view 'nope'."})


@pytest.mark.parametrize("day", ["2026-12-08", "yesterday"])
async def test_a_future_or_bad_day_is_refused(app, day):
    r = await app.handle("GET", "/api/coach/home", {"day": day})

    assert r.status_code == 400 and "error" in body(r)


async def test_refresh_syncs_then_returns_the_view(app, clock):
    r = await app.handle("POST", "/api/coach/refresh/home")

    assert app.synced == [clock.now()]
    assert body(r)["food"]["kcal"]["eaten"] == 1800


async def test_refresh_of_an_unknown_view_doesnt_sync(app):
    r = await app.handle("POST", "/api/coach/refresh/nope")

    assert r.status_code == 404 and app.synced == []


async def test_commands_run_under_the_callers_lock_and_refresh_does_not_wait(app, monkeypatch):
    ran = []

    async def run(call):
        ran.append("locked")
        return await call()

    async def note(db, payload, now):
        return {}

    monkeypatch.setitem(web.COMMANDS, "setup/note", note)
    app.run = run
    await app.handle("POST", "/api/coach/refresh/home")
    assert ran == []  # a Refresh doesn't wait for the lock (a background sync may hold it)

    await app.handle("POST", "/api/coach/setup/note", body=b"{}")
    assert ran == ["locked"]


async def test_a_command_gets_the_json_body(app, monkeypatch):
    async def note(db, payload, now):
        return {"saved": payload["text"]}

    monkeypatch.setitem(web.COMMANDS, "setup/note", note)

    r = await app.handle("POST", "/api/coach/setup/note", body=b'{"text": "hi"}')

    assert body(r) == {"saved": "hi"}


@pytest.mark.parametrize(("raw", "error"), [(b"{", "The body isn't JSON."),
                                            (b"[1]", "The body must be a JSON object.")])
async def test_a_command_needs_a_json_object(app, monkeypatch, raw, error):
    monkeypatch.setitem(web.COMMANDS, "setup/note", lambda db, payload, now: {})

    r = await app.handle("POST", "/api/coach/setup/note", body=raw)

    assert (r.status_code, body(r)) == (400, {"error": error})


async def test_an_unknown_command_is_not_found(app):
    r = await app.handle("POST", "/api/coach/setup/nope", body=b"{}")

    assert r.status_code == 404


async def test_a_crash_is_a_500_with_a_plain_error(app, monkeypatch):
    def broken(db, query, now):
        raise KeyError("x")

    monkeypatch.setitem(web.VIEWS, "broken", broken)

    r = await app.handle("GET", "/api/coach/broken")

    assert r.status_code == 500
    assert body(r) == {"error": "That failed (KeyError). Details are in the coach's log."}


async def test_other_methods_arent_served(app):
    assert (await app.handle("PUT", "/api/coach/home")).status_code == 405


async def test_a_photo_is_served_privately(app, db, tmp_path):
    for n in (1, 2):
        (tmp_path / "photos" / "2026-12-06").mkdir(parents=True, exist_ok=True)
        (tmp_path / "photos" / "2026-12-06" / f"{n}.jpg").write_bytes(b"jpeg%d" % n)
        db.execute("INSERT INTO photos (date, path, received_at) VALUES ('2026-12-06', ?, 't')",
                   (f"photos/2026-12-06/{n}.jpg",))

    r = await app.handle("GET", "/api/coach/photos/2026-12-06/2")

    assert (r.status_code, r.body, r.media_type) == (200, b"jpeg2", "image/jpeg")
    assert r.headers["cache-control"] == "private, max-age=86400"


@pytest.mark.parametrize("path", ["photos/2026-12-06/1", "photos/2026-12-06/0", "photos/2026-12-06/x"])
async def test_a_missing_photo_is_not_found(app, path):
    r = await app.handle("GET", f"/api/coach/{path}")

    assert (r.status_code, body(r)) == (404, {"error": "There is no such photo."})


async def test_a_photo_outside_the_state_dir_is_not_served(app, db, tmp_path):
    (tmp_path.parent / "secret.jpg").write_bytes(b"x")
    db.execute("INSERT INTO photos (date, path, received_at) VALUES ('2026-12-06', '../secret.jpg', 't')")

    assert (await app.handle("GET", "/api/coach/photos/2026-12-06/1")).status_code == 404


def test_the_app_serves_the_routes_over_http(app):
    with TestClient(build_app(app)) as client:
        assert client.get("/api/coach/home", params={"day": "2026-12-06"}).json()["date"] == "2026-12-06"
        assert client.post("/api/coach/refresh/home").status_code == 200
        assert client.get("/api/coach/nope").status_code == 404
