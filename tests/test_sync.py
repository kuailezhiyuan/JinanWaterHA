"""账单与日记录独立更新时的回归测试。"""

import asyncio
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from custom_components.jinan_water import JinanWaterCoordinator
from custom_components.jinan_water.api import JinanWaterApi
from custom_components.jinan_water.water_statistics import JINAN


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
        coordinator = SimpleNamespace(
            api=api,
            entry=SimpleNamespace(data={"selected_gs": ["a"], "phone_num": "test"}),
            history=SimpleNamespace(
                async_merge=AsyncMock(side_effect=lambda gs, rows: rows)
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
            assert coordinator.api_failures[0]["interface"] == "invoice_list"

    asyncio.run(run())


def test_empty_bills_are_distinct_from_missing_response_data():
    api = JinanWaterApi(None, None)
    api._call_api = AsyncMock(side_effect=[{"data": []}, {"data": None}])
    assert asyncio.run(api.fetch_invoice_list("a")) == []
    assert asyncio.run(api.fetch_invoice_list("a")) is None
    assert len(api.failures) == 1
