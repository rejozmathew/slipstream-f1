from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import Event

import pytest
from fastapi.testclient import TestClient

from slipstream.api import create_app
from slipstream.pirelli.ingest import PirelliIngestionReport, PirelliIngestionService


def test_diagnostics_expose_completed_refresh_and_next_background_check(
    tmp_path, monkeypatch
):
    source = Path(__file__).parent / "fixtures" / "openf1" / "session-9165.json"
    (tmp_path / "race.json").write_bytes(source.read_bytes())
    monkeypatch.setenv("SLIPSTREAM_PIRELLI_SEED", "0")
    monkeypatch.setenv("SLIPSTREAM_PIRELLI_BACKFILL", "0")
    monkeypatch.setenv("SLIPSTREAM_PIRELLI_REFRESH", "1")
    refreshed = Event()

    async def refresh(_service, _target, *, now):
        refreshed.set()
        return PirelliIngestionReport(("release-1",), ("ignored-session-report",), ())

    monkeypatch.setattr(PirelliIngestionService, "refresh", refresh)
    now = datetime(2023, 9, 17, 10, tzinfo=UTC)
    with TestClient(create_app(tmp_path, public_live=False, now=lambda: now)) as client:
        assert refreshed.wait(5)
        diagnostics = client.get("/api/v1/diagnostics").json()["pirelli"]
        assert diagnostics["enabled"] and diagnostics["taskRunning"]
        assert datetime.fromisoformat(diagnostics["lastCheckAt"]) == now
        assert datetime.fromisoformat(diagnostics["nextCheckAt"]) == now + timedelta(
            minutes=30
        )
        meeting = diagnostics["meetings"]["1219"]
        assert meeting["last_attempt_at"] == meeting["last_success_at"]
        assert meeting["last_reason"]
        assert meeting["last_error"] is None
        assert meeting["normalized_releases"] == 1
        assert meeting["skipped_releases"] == 1
        assert meeting["last_outcome"] == "NO_STRATEGY_OPTIONS"


@pytest.mark.parametrize(
    ("discovered", "expected_outcome"), [(0, "NO_ARTICLES"), (1, "NO_USABLE_RELEASE")]
)
def test_diagnostics_distinguish_empty_sweep_from_skipped_article(
    tmp_path, monkeypatch, discovered, expected_outcome
):
    source = Path(__file__).parent / "fixtures" / "openf1" / "session-9165.json"
    (tmp_path / "race.json").write_bytes(source.read_bytes())
    monkeypatch.setenv("SLIPSTREAM_PIRELLI_SEED", "0")
    monkeypatch.setenv("SLIPSTREAM_PIRELLI_BACKFILL", "0")
    refreshed = Event()
    skips = (("no_applicable_facts", 1),) if discovered else ()

    async def refresh(_service, _target, *, now):
        refreshed.set()
        return PirelliIngestionReport(
            (), ("article",) if discovered else (), (),
            discovered_releases=discovered,
            skip_reasons=skips,
        )

    monkeypatch.setattr(PirelliIngestionService, "refresh", refresh)
    now = datetime(2023, 9, 17, 10, tzinfo=UTC)
    with TestClient(create_app(tmp_path, public_live=False, now=lambda: now)) as client:
        assert refreshed.wait(5)
        meeting = client.get("/api/v1/diagnostics").json()["pirelli"]["meetings"]["1219"]
        assert meeting["last_outcome"] == expected_outcome
        assert meeting["last_completed_at"] == meeting["last_attempt_at"]
        assert meeting["last_success_at"] is None
        assert meeting["strategy_options"] == 0
        assert meeting["discovered_releases"] == discovered
        assert meeting["skip_reasons"] == dict(skips)
