"""The day's bundle of non-urgent messages (coach-control ticket 06): sent
once a day from the evening reminder time, after every other job of the tick
has added to it (the evening recap, measurement reminders). See
`messaging.bundle` and `messaging.send_bundle`."""

import datetime

from .. import messaging
from ..registry import registry


@registry.job("day-bundle", order=1000)  # last: the other jobs of the tick add to it first
async def day_bundle(coach, now: datetime.datetime) -> None:
    messaging.send_bundle(coach, now)
