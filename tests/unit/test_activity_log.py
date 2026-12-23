"""Where the activity log is stored and how long it is kept."""

import json
from datetime import datetime, timedelta

import pytest

from inventree_smart_parts.services import activity_logger as log


@pytest.fixture(autouse=True)
def log_file(tmp_path, monkeypatch):
    path = tmp_path / "data" / "smart_parts_activity.jsonl"
    path.parent.mkdir()
    monkeypatch.setattr(log, "_log_file", lambda: str(path))
    monkeypatch.setattr(log, "_retention_days", lambda: 30)
    monkeypatch.setattr(log, "_pruned", None)
    return path


def entry(message, days_ago):
    timestamp = datetime.now() - timedelta(days=days_ago)
    return json.dumps(
        {"timestamp": timestamp.isoformat(), "level": "INFO", "message": message}
    )


def messages(**kwargs):
    return [found["message"] for found in log.get_logs(**kwargs)]


def test_entries_have_user_and_source():
    log.log_activity("info", "Part created", "Details", user="ada", source="API")
    assert log.get_logs()[0] | {"timestamp": ""} == {
        "timestamp": "",
        "level": "INFO",
        "user": "ada",
        "source": "API",
        "message": "Part created",
        "details": "Details",
    }


def test_filters():
    log.log_activity("INFO", "one", user="ada")
    log.log_activity("ERROR", "two", user="ada")
    log.log_activity("INFO", "three", user="bob")

    assert messages() == ["three", "two", "one"]
    assert messages(limit=1) == ["three"]
    assert messages(user="Ada") == ["two", "one"]
    assert messages(level_filter="error", user="ada") == ["two"]
    assert log.count_logs() == 3


def test_entries_are_kept_for_the_retention_time(log_file):
    log_file.write_text(f"{entry('old', 31)}\n{entry('newer', 29)}\nbroken\n")
    log.log_activity("INFO", "now")
    assert messages() == ["now", "newer"]


def test_zero_days_keep_everything(log_file, monkeypatch):
    monkeypatch.setattr(log, "_retention_days", lambda: 0)
    log_file.write_text(entry("old", 5000) + "\n")
    log.log_activity("INFO", "now")
    assert messages() == ["now", "old"]


def test_searches_do_not_push_out_older_entries():
    for number in range(600):
        log.log_activity("INFO", str(number))
    assert log.count_logs() == 600


def test_log_of_an_older_version_is_kept(log_file, tmp_path, monkeypatch):
    old = tmp_path / "old.jsonl"
    old.write_text(entry("before the update", 1) + "\n")
    monkeypatch.setattr(log, "_OLD_LOG_FILE", str(old))

    assert messages() == ["before the update"]
    log.log_activity("INFO", "now")
    assert messages() == ["now", "before the update"]
