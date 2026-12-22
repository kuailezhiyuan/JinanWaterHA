"""账单与日记录独立更新时的回归测试。"""

import asyncio
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from custom_components.jinan_water import JinanWaterCoordinator
from custom_components.jinan_water.api import JinanWaterApi
from custom_components.jinan_water.water_statistics import JINAN


def make_coordinator(**kwargs):
    coordinator = object.__new__(JinanWaterCoordinator)
    coordinator.__dict__.update(kwargs)
    coordinator._lock = asyncio.Lock()
    return coordinator


def test_invoice_failure_keeps_last_cost_and_still_updates_water():
    async def run():
        api = JinanWaterApi(None, None)
        api.fetch_account_list = AsyncMock(
            return_value=[{"gs": "a", "dj": 4.2, "sljs": 4, "jtbz": True}]
        )
        api._call_api = AsyncMock(
            side_effect=[
                {"data": [{"r1": "2026-01-01", "sl": 2, "zje": 10}]},
                TimeoutError("invoice service unavailable"),
            ]
        )
        days = [{"date": "2026-01-01", "value": 2}]
        api.fetch_yibiao_data = AsyncMock(
            side_effect=[days, days + [{"date": "2026-01-02", "value": 1}]]
        )
        coordinator = make_coordinator(
            api=api,
            entry=SimpleNamespace(data={"selected_gs": ["a"], "phone_num": "test"}),
            history=SimpleNamespace(
                async_merge=AsyncMock(side_effect=lambda gs, rows, today: rows)
            ),
            hass=None,
            data=None,
            _synced={},
        )
        with (
            patch(
                "custom_components.jinan_water.dt_util.now",
                return_value=datetime(2026, 1, 3, tzinfo=JINAN),
            ),
            patch("custom_components.jinan_water.async_import_cost") as cost,
            patch("custom_components.jinan_water.async_import_usage") as water,
        ):
            coordinator.data = await JinanWaterCoordinator.async_update_data(
                coordinator
            )
            assert coordinator.data["a"]["daily_cost"] == {"2026-01-01": 10}
            after = await JinanWaterCoordinator.async_update_data(coordinator)
            assert cost.await_count == 1
            assert water.await_count == 2
            assert after["a"]["daily_cost"] == {"2026-01-01": 10}
            assert after["a"]["failures"][0]["interface"] == "invoice_list"

    asyncio.run(run())


def test_empty_bills_are_distinct_from_missing_response_data():
    api = JinanWaterApi(None, None)
    api._call_api = AsyncMock(side_effect=[{"data": []}, {"data": None}])
    assert asyncio.run(api.fetch_invoice_list("a")) == []
    assert asyncio.run(api.fetch_invoice_list("a")) is None
    assert len(api.failures) == 1


def test_refresh_schedule_and_unload():
    from unittest.mock import Mock
    from custom_components.jinan_water import async_setup_entry

    async def run():
        hass = Mock(data={"jinan_water": {}})
        hass.config_entries.async_forward_entry_setups = AsyncMock()
        entry = Mock(entry_id="test")
        with (
            patch("custom_components.jinan_water.JinanWaterCoordinator") as cls,
            patch("custom_components.jinan_water.async_track_utc_time_change") as timer,
        ):
            coordinator = cls.return_value
            coordinator.async_config_entry_first_refresh = AsyncMock()
            coordinator.async_refresh = AsyncMock()
            assert await async_setup_entry(hass, entry)
            coordinator.async_config_entry_first_refresh.assert_awaited_once()
            assert timer.call_args.kwargs == {"hour": [0, 12], "minute": 0, "second": 0}
            entry.async_on_unload.assert_any_call(timer.return_value)
            await timer.call_args.args[1](None)
            coordinator.async_refresh.assert_awaited_once()
            hass.services.async_register.assert_not_called()

    asyncio.run(run())


def test_restart_backfills_then_uses_short_window():
    from datetime import timedelta
    import json
    from unittest.mock import Mock
    from custom_components.jinan_water.history import DailyHistoryStore
    from custom_components.jinan_water.const import MAX_HISTORY_DAYS

    async def run():
        today = datetime(2026, 12, 22, tzinfo=JINAN)
        start = today.date() - timedelta(days=143)
        api = JinanWaterApi(None, None)
        api.fetch_account_list = AsyncMock(return_value=[{"gs": "a"}])
        api.fetch_invoice_list = AsyncMock(return_value=[])
        windows = []

        async def request(url, body):
            params = json.loads(body)
            if "KaiShiRQ" in params:
                windows.append((params["KaiShiRQ"], params["JieShuRQ"]))
                return {"jsonData": [{"InfoName": "YibiaoSLInfo"}]}
            return {
                "data": [
                    {"date": f"{start + timedelta(days=i)} 00", "value": 1}
                    for i in range(1, 144)
                    if i != 42
                    and (start + timedelta(days=i)).isoformat() > windows[-1][0]
                ]
            }

        api._call_api = request
        hass = Mock()
        hass.config.components = set()
        with patch("custom_components.jinan_water.history.Store") as store:
            history = DailyHistoryStore(hass)
            store.return_value.async_load = AsyncMock(
                return_value={
                    "a": {start.isoformat(): {"date": start.isoformat(), "value": 1}}
                }
            )
            store.return_value.async_save = AsyncMock()
        coordinator = make_coordinator(
            api=api,
            history=history,
            entry=SimpleNamespace(data={"selected_gs": ["a"], "phone_num": "test"}),
            data=None,
            hass=hass,
            _synced={},
        )
        with patch("custom_components.jinan_water.dt_util.now", return_value=today):
            for _ in range(2):
                coordinator.data = await JinanWaterCoordinator.async_update_data(
                    coordinator
                )
                days = coordinator.data["a"]["daily_usage"]
                assert len(days) == 142 and start in days and today.date() not in days
                assert start + timedelta(days=42) not in days
            with patch(
                "custom_components.jinan_water.dt_util.now",
                return_value=today + timedelta(days=65),
            ):
                await JinanWaterCoordinator.async_update_data(coordinator)
        assert windows == [
            (
                (today.date() - timedelta(days=MAX_HISTORY_DAYS)).isoformat(),
                "2026-12-22",
            ),
            ("2026-11-22", "2026-12-22"),
            ("2026-12-21", "2027-02-25"),
        ]

    asyncio.run(run())


def test_real_reading_replaces_estimate_in_card_and_statistics():
    from datetime import date
    from custom_components.jinan_water.sensor import UsageDetailSensor

    async def run():
        bills = [
            {"r1": "2025-12-31", "sl": 0, "zje": 0},
            {"r1": "2026-01-03", "sl": 4, "zje": 16.8},
        ]
        records = [{"date": "2026-01-03", "value": 1}]
        api = JinanWaterApi(None, None)
        api.fetch_invoice_list = AsyncMock(return_value=bills)
        api.fetch_account_list = AsyncMock(return_value=[{"gs": "a"}])
        api.fetch_yibiao_data = AsyncMock(return_value=records)
        coordinator = make_coordinator(
            api=api,
            history=SimpleNamespace(
                async_merge=AsyncMock(side_effect=lambda gs, rows, today: rows)
            ),
            entry=SimpleNamespace(data={"selected_gs": ["a"], "phone_num": "test"}),
            data=None,
            hass=None,
            _synced={},
        )
        sensor = object.__new__(UsageDetailSensor)
        sensor.coordinator = coordinator
        sensor._gs = "a"
        with (
            patch(
                "custom_components.jinan_water.dt_util.now",
                return_value=datetime(2026, 1, 4, tzinfo=JINAN),
            ),
            patch("custom_components.jinan_water.async_import_cost") as cost,
            patch("custom_components.jinan_water.async_import_usage") as water,
        ):
            for expected in ([1.5, 1.5, 1], [2, 1, 1]):
                coordinator.data = await JinanWaterCoordinator.async_update_data(
                    coordinator
                )
                graph = sensor.extra_state_attributes["graph"]
                assert [row["value"] for row in graph] == expected
                assert graph[1]["estimated"]
                assert bool(graph[0].get("estimated")) == (len(records) == 1)
                assert water.await_args.args[2][date(2026, 1, 1)] == expected[0]
                assert round(sum(cost.await_args.args[2].values()), 2) == 16.8
                assert all("estimated" not in row for row in records)
                if len(records) == 1:
                    records.append({"date": "2026-01-01", "value": 2})

    asyncio.run(run())
