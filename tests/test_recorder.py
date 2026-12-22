import asyncio
from datetime import UTC, date, datetime
from decimal import Decimal

from homeassistant import config_entries, loader, setup
from homeassistant.components.recorder import get_instance
from homeassistant.components.recorder.statistics import statistics_during_period
from homeassistant.core import HomeAssistant

from custom_components.jinan_water.water_statistics import async_import_usage


async def run(path):
    h = HomeAssistant(path)
    h.config.skip_pip = True
    loader.async_setup(h)
    from homeassistant.helpers import frame, recorder

    recorder.async_initialize_recorder(h)
    frame.async_setup(h)
    h.config_entries = config_entries.ConfigEntries(h, {})
    await h.config_entries.async_initialize()
    await h.config.async_set_time_zone("Asia/Shanghai")
    assert await setup.async_setup_component(
        h,
        "recorder",
        {"recorder": {"db_url": "sqlite:///" + path + "/test.db", "auto_purge": False}},
    )
    try:
        await h.async_start()
        r = get_instance(h)
        for i in [1, 1, 2]:
            await async_import_usage(
                h,
                "123",
                {date(2026, 1, 1): Decimal(i), date(2026, 1, 2): Decimal("0.45")},
            )
            await h.async_add_executor_job(r.block_till_done)
            data = await r.async_add_executor_job(
                statistics_during_period,
                h,
                datetime(2025, 12, 31, 16, tzinfo=UTC),
                datetime(2026, 1, 2, 16, tzinfo=UTC),
                {"jinan_water:water_123"},
                "day",
                None,
                {"sum", "change"},
            )
            assert [round(x["change"], 3) for x in data["jinan_water:water_123"]] == [
                i,
                0.45,
            ]
    finally:
        await h.async_stop()


def test_daily_statistics_in_recorder(tmp_path):
    asyncio.run(run(str(tmp_path)))
