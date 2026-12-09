from datetime import datetime, timezone
from zoneinfo import ZoneInfo

DAILY_UNIT_CAP = 3000
DAILY_SEARCH_CAP = 80
SEARCH_UNITS_FROM_MAIN = 0
COSTS = {"videos": 1, "channels": 1, "commentThreads": 1, "videoCategories": 1,
         "search": SEARCH_UNITS_FROM_MAIN}

_PT = ZoneInfo("America/Los_Angeles")


class QuotaExceeded(Exception):
    pass


class QuotaGuard:
    def __init__(self, conn, unit_cap=DAILY_UNIT_CAP, search_cap=DAILY_SEARCH_CAP,
                 now=lambda: datetime.now(timezone.utc)):
        self.conn = conn
        self.unit_cap = unit_cap
        self.search_cap = search_cap
        self.now = now

    def quota_day(self):
        return self.now().astimezone(_PT).strftime("%Y-%m-%d")

    def _used(self, day=None):
        row = self.conn.execute(
            "SELECT units, searches FROM quota_usage WHERE quota_day=?",
            (day or self.quota_day(),)).fetchone()
        return (row["units"], row["searches"]) if row else (0, 0)

    def units_used(self):
        return self._used()[0]

    def searches_used(self):
        return self._used()[1]

    def remaining_units(self):
        return max(self.unit_cap - self.units_used(), 0)

    def remaining_searches(self):
        return max(self.search_cap - self.searches_used(), 0)

    def spend(self, method):
        cost = COSTS[method]
        day = self.quota_day()  # read once: check and write must use the same day
        is_search = method == "search"
        # BEGIN IMMEDIATE: check and write are atomic across processes/guards.
        self.conn.commit()
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            units, searches = self._used(day)
            if units + cost > self.unit_cap or (is_search and searches + 1 > self.search_cap):
                raise QuotaExceeded(f"{method}: daily quota cap reached")
            self.conn.execute(
                "INSERT INTO quota_usage(quota_day, units, searches) VALUES(?,?,?) "
                "ON CONFLICT(quota_day) DO UPDATE SET units=units+excluded.units, "
                "searches=searches+excluded.searches",
                (day, cost, 1 if is_search else 0))
            self.conn.commit()
        except BaseException:
            self.conn.rollback()
            raise
