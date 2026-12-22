"""实体、明细和按户号刷新回归测试。"""

import asyncio
import json
from datetime import date, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from custom_components.jinan_water import JinanWaterCoordinator, sensor
from custom_components.jinan_water.api import JinanWaterApi
from custom_components.jinan_water.button import JinanWaterRefreshButton
from custom_components.jinan_water.water_statistics import JINAN


def entity(cls, data):
    instance = object.__new__(cls)
    instance._gs = "a"
    instance.coordinator = SimpleNamespace(data={"a": data})
    return instance


def test_yesterday_is_not_the_latest_or_the_previous_available_day():
    yesterday = date(2026, 12, 21)
    data = {
        "daily_usage": {yesterday: 1},
        "yibiao_data": [
            {"date": "2026-12-20", "value": 3, "ZhiDu": 14},
            {"date": "2026-12-21", "value": 1, "ZhiDu": 15, "ChaoBiaoHM": "private"},
            {"date": "2026-12-22", "value": 0, "ZhiDu": 16},
        ],
    }
    with patch.object(sensor, "datetime") as clock:
        clock.now.return_value = datetime(2026, 12, 22, tzinfo=JINAN)
        assert entity(sensor.YesterdayUsageSensor, data).native_value == 1
        assert entity(sensor.YesterdayMeterSensor, data).native_value == 15
        assert entity(sensor.LatestReadingDate, data).native_value == yesterday
        usage = entity(sensor.UsageDetailSensor, data)
        assert usage.native_value == 1
        assert len(usage.extra_state_attributes["graph"]) == 1
        assert "private" not in json.dumps(usage.extra_state_attributes)
        data["daily_usage"].clear()
        data["yibiao_data"].pop(1)
        assert entity(sensor.YesterdayUsageSensor, data).native_value is None
        assert entity(sensor.YesterdayMeterSensor, data).native_value is None


def test_payment_and_bill_fields():
    items = [
        {"xmmc": k, "xmje": 1}
        for k in (
            "一阶基本水费",
            "二阶基本水费",
            "三阶基本水费",
            "水资源税",
            "污水处理费",
        )
    ]
    bills = JinanWaterApi(None, None).transform_invoice_records(
        [
            {
                "hm": "private",
                "mp": "private",
                "bm": "private",
                "mx": items,
                "xzrq": "0001-01-01T00:00:00",
            },
            {"xzbz": "paid", "xzrq": None},
        ]
    )
    assert "private" not in json.dumps(bills)
    data = {"order_detail": bills}
    assert entity(sensor.OrderDetailSensor, data).native_value == 2
    assert [
        x["name"]
        for x in entity(sensor.CurrentFeeSensor, data).extra_state_attributes["明细"]
    ] == [i["xmmc"] for i in items]
    payment = entity(sensor.PaymentDateSensor, data)
    assert payment.native_value == "未缴费"
    bills.pop(0)
    assert payment.native_value is None
    bills.clear()
    assert payment.native_value is None
    assert entity(sensor.PaymentDateSensor, {}).native_value is None
    for cls in (sensor.UsageDetailSensor, sensor.OrderDetailSensor):
        assert "graph" in cls._unrecorded_attributes
    for cls in (
        sensor.AddressSensor,
        sensor.UserNameSensor,
        sensor.CustomerRepSensor,
        sensor.CustomerRepPhoneSensor,
    ):
        assert not entity(cls, {}).entity_registry_enabled_default
    assert entity(sensor.MeterReadingEndSensor, {}).state_class is None


def test_targeted_refresh_and_statistics_failure():
    async def run():
        api = JinanWaterApi(None, None)
        api.fetch_account_list = AsyncMock(return_value=[{"gs": "a"}, {"gs": "b"}])
        api.fetch_invoice_list = AsyncMock(
            return_value=[
                {"r1": "2026-01-01", "sl": 2, "zje": 8.4},
                {"r1": "2026-01-03", "sl": 1, "zje": 4.2},
            ]
        )
        api.fetch_yibiao_data = AsyncMock(
            return_value=[{"date": "2026-01-01", "value": 2}]
        )
        coordinator = object.__new__(JinanWaterCoordinator)
        coordinator.__dict__.update(
            api=api,
            entry=SimpleNamespace(
                data={"selected_gs": ["a", "b"], "phone_num": "test"}
            ),
            _lock=asyncio.Lock(),
            history=SimpleNamespace(
                async_merge=AsyncMock(side_effect=lambda gs, rows, today: rows)
            ),
            data={"b": {"last_sync_time": "untouched"}},
            hass=None,
            _synced={},
        )
        coordinator.async_set_updated_data = Mock()
        button = object.__new__(JinanWaterRefreshButton)
        button.coordinator = coordinator
        button._gs = "a"
        with (
            patch(
                "custom_components.jinan_water.dt_util.now",
                return_value=datetime(2026, 1, 4, tzinfo=JINAN),
            ),
            patch(
                "custom_components.jinan_water.async_import_usage",
                side_effect=RuntimeError("recorder unavailable"),
            ),
            patch("custom_components.jinan_water.async_import_cost") as cost,
        ):
            await button.async_press()
            result = coordinator.async_set_updated_data.call_args.args[0]
            assert result["b"] is coordinator.data["b"]
            api.fetch_invoice_list.assert_awaited_once_with("a")
            assert api.fetch_yibiao_data.await_count == 1
            cost.assert_awaited_once()
            assert result["a"]["sl"] == 1
            assert result["a"]["tariff"]["billed_cost"] == 12.6
            status = entity(sensor.IntegrationStatusSensor, result["a"])
            assert status.native_value == "异常"
            assert status.extra_state_attributes["failed_steps"] == ["water_statistics"]
            assert status.extra_state_attributes["last_success_time"] is None

    asyncio.run(run())


def test_incomplete_day_does_not_turn_into_yesterday_when_offline():
    from custom_components.jinan_water.history import DailyHistoryStore

    async def run():
        with patch("custom_components.jinan_water.history.Store") as store:
            history = DailyHistoryStore(Mock())
            store.return_value.async_load = AsyncMock(return_value={})
            store.return_value.async_save = AsyncMock()
            records = [
                {"date": "2026-12-21 00", "value": 1, "ID": 123},
                {"date": "2026-12-22 00", "value": 0},
            ]
            await history.async_merge("a", records, date(2026, 12, 22))
            assert await history.async_merge("a", [], date(2026, 12, 23)) == [
                {"date": "2026-12-21", "value": 1}
            ]

    asyncio.run(run())
