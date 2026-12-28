from collections.abc import Iterator
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

CHICAGO = ZoneInfo("America/Chicago")
FIRST_FRIDAY = {
    "BTCUSDT": date(2020, 1, 3),
    "ETHUSDT": date(2020, 1, 3),
    "SOLUSDT": date(2025, 3, 21),
    "XRPUSDT": date(2025, 5, 23),
}
EXTENDED = {
    date.fromisoformat(day) for day in (
        "2020-04-10", "2020-07-03", "2020-11-27", "2020-12-25",
        "2021-01-01", "2021-04-02", "2021-11-26", "2021-12-24",
        "2022-04-15", "2022-11-25", "2022-12-23", "2022-12-30",
        "2023-04-07", "2023-11-24", "2023-12-22", "2023-12-29",
        "2024-03-29", "2024-11-29",
        "2025-04-18", "2025-07-04", "2025-11-28",
        "2026-04-03",
    )
}


def events(symbol: str) -> Iterator[tuple[datetime, datetime]]:
    friday = FIRST_FRIDAY[symbol]
    while friday < date(2026, 5, 29):
        if friday not in EXTENDED:
            sunday = friday + timedelta(days=2)
            close = datetime.combine(friday, time(16), CHICAGO)
            reopen = datetime.combine(sunday, time(17), CHICAGO)
            yield close.astimezone(UTC), reopen.astimezone(UTC)
        friday += timedelta(weeks=1)
