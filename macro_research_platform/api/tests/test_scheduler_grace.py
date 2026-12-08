"""Daily, weekly and monthly scheduled jobs survive the Mac sleeping through their time (api/main.py)."""
import re
from pathlib import Path

SRC = (Path(__file__).resolve().parents[1] / "main.py").read_text()


def _cron_jobs():
    for m in re.finditer(r'add_job\((?:[^()]|\((?:[^()]|\([^()]*\))*\))*\)', SRC):
        body = m.group(0)
        if "CronTrigger" in body:
            jid = re.search(r"id=['\"]([^'\"]+)", body)
            yield (jid.group(1) if jid else "?"), body


def test_every_calendar_job_declares_its_grace_window():
    # the 10-minute default skipped jobs for the whole day: overnight the machine wakes only every 15–18 minutes
    missing = [jid for jid, body in _cron_jobs() if "misfire_grace_time" not in body]
    assert missing == [], f"calendar jobs without a misfire grace window: {missing}"
    assert len(list(_cron_jobs())) >= 20


def test_post_close_grace_ends_before_midnight_utc():
    from api.main import _grace_to_midnight
    assert _grace_to_midnight(21, 15) == 2 * 3600 + 40 * 60          # 21:15 → 23:55
    assert _grace_to_midnight(22, 45) == 70 * 60
    assert _grace_to_midnight(23, 58) == 600                          # never below the old default
