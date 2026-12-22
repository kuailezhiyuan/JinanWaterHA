import asyncio
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from custom_components.jinan_water import water_statistics as water
from custom_components.jinan_water.api import JinanWaterApi
from custom_components.jinan_water.sensor import YearlyUsageSensor


def rows(points):
    return [dict(start=p["start"].timestamp(), sum=p["sum"]) for p in points]


def test_closed_days_and_invalid_input():
    records = [
        {"date": "2026-01-01", "value": 0},
        {"date": "2026-01-02", "value": "0.32"},
        {"date": "2026-01-02", "value": "0.34"},
        {"date": "2026-01-03", "value": 1},
        {"date": "2026-01-04", "value": 2},
        {"date": "2025-02-29", "value": 9},
        *({"date": "2025-12-31", "value": val} for val in [None, -1, "NaN", "inf"]),
    ]
    assert water.daily_usage(records, date(2026, 1, 3)) == {
        date(2026, 1, 1): Decimal(0),
        date(2026, 1, 2): Decimal("0.34"),
    }


def test_local_day_baseline_and_idempotence():
    days = {date(2026, 1, 1): Decimal("0.1"), date(2025, 12, 31): Decimal("0.2")}
    points = water.statistic_updates(days, [])
    assert [p["sum"] for p in points] == [0, 0.2, 0.3]
    assert points[1]["start"] == datetime(2025, 12, 31, 15, tzinfo=UTC)
    assert water.statistic_updates(days, rows(points)) == []


def test_gap_correction_and_rolling_window():
    day = date(2026, 1, 1)
    points = water.statistic_updates(
        {day: Decimal(1), day + timedelta(days=2): Decimal(3)}, []
    )
    updates = water.statistic_updates(
        {day + timedelta(days=1): Decimal(2)}, rows(points)
    )
    assert [p["sum"] for p in updates] == [3, 6]
    assert [
        p["sum"] for p in water.statistic_updates({day: Decimal("0.5")}, rows(points))
    ] == [0.5, 3.5]
    assert (
        water.statistic_updates({day + timedelta(days=3): Decimal(1)}, rows(points))[0][
            "sum"
        ]
        == 5
    )


def test_yearly_coverage():
    sensor = object.__new__(YearlyUsageSensor)
    sensor._gs = "1"
    data = {}
    sensor.coordinator = SimpleNamespace(data={"1": {"daily_usage": data}})
    with patch("custom_components.jinan_water.sensor.datetime") as clock:
        clock.now.return_value = datetime(2026, 1, 4, tzinfo=water.JINAN)
        assert sensor.native_value is None
        data.update({date(2025, 12, 31): Decimal(5), date(2026, 1, 2): Decimal(0)})
        assert sensor.native_value is None
        data[date(2026, 1, 3)] = Decimal("0.45")
        sensor.gs_data["tariff"] = {"annual": 107.45, "complete": False}
        assert sensor.native_value == 107.45
        assert sensor.extra_state_attributes == {
            "complete": False,
            "recorded_days": 2,
            "missing_days": 1,
        }


def test_external_statistics_per_account():
    hass = SimpleNamespace(config=SimpleNamespace(components={"recorder"}))
    recorder = Mock(async_add_executor_job=AsyncMock(return_value={}))
    days = {date(2026, 1, 1): Decimal(1)}
    with (
        patch("homeassistant.components.recorder.get_instance", return_value=recorder),
        patch(
            "homeassistant.components.recorder.statistics.async_add_external_statistics"
        ) as send,
    ):
        synced = {}
        for gs in ("123", "456"):
            asyncio.run(water.async_import_usage(hass, gs, days, synced))
            _, metadata, points = send.call_args.args
            assert metadata["statistic_id"] == f"jinan_water:water_{gs}"
            assert metadata["has_sum"] and metadata["unit_of_measurement"] == "m³"
            assert points[-1]["sum"] == 1
        asyncio.run(water.async_import_usage(hass, "123", days, synced))
        assert recorder.async_add_executor_job.await_count == 2
        hass.config.components.clear()
        asyncio.run(water.async_import_usage(hass, "123", days, {}))
        assert send.call_count == 2


def test_failed_first_request_does_not_leak_or_mask_error(caplog):
    api = JinanWaterApi(None, None)
    api._call_api = AsyncMock(side_effect=TimeoutError("private request"))
    assert (
        asyncio.run(api.fetch_yibiao_data("123", date(2026, 1, 1), date(2026, 1, 31)))
        == []
    )
    (failure,) = api.failures
    assert set(failure) == {"time", "interface", "gs", "error"}
    assert failure["error"] == "TimeoutError"
    assert "private request" not in caplog.text
    assert "TimeoutError" in caplog.text


def test_incremental_window_keeps_prior_sum():
    today = datetime.now(water.JINAN).date()
    yesterday = today - timedelta(days=1)
    prior = yesterday - timedelta(days=1)
    hass = SimpleNamespace(config=SimpleNamespace(components={"recorder"}))
    key = "jinan_water:water_123"
    history = {key: rows(water.statistic_updates({prior: Decimal(100)}, []))[-1:]}
    recorder = Mock(async_add_executor_job=AsyncMock(return_value=history))
    with (
        patch("homeassistant.components.recorder.get_instance", return_value=recorder),
        patch(
            "homeassistant.components.recorder.statistics.async_add_external_statistics"
        ) as send,
    ):
        asyncio.run(
            water.async_import_usage(
                hass,
                "123",
                {prior: Decimal(100), yesterday: Decimal(2)},
                {key: {prior: Decimal(100)}},
            )
        )
        assert recorder.async_add_executor_job.call_args.args[2] == 3
        assert [p["sum"] for p in send.call_args.args[2]] == [102]
