import pytest

from fa_coach2.config import Settings
from fa_coach2.db import Database
from tests2.fakes import FakeApi, FakeClock, FakeModel


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock()


@pytest.fixture
def api() -> FakeApi:
    return FakeApi()


@pytest.fixture
def model() -> FakeModel:
    return FakeModel()


@pytest.fixture
def db_path(tmp_path):
    return tmp_path / "coach2.db"


@pytest.fixture
def db(db_path) -> Database:
    """A fresh v2 database file; `Database(db_path)` again opens the same one, like a restart."""
    database = Database(db_path)
    yield database
    database.close()


@pytest.fixture
def settings(tmp_path) -> Settings:
    return Settings(telegram_token="x", allowed_user_id=1, state_dir=tmp_path)
