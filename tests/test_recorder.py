import asyncio
from datetime import UTC, date, datetime
from decimal import Decimal

from homeassistant import config_entries, loader, setup
from homeassistant.components.energy import data as energy
from homeassistant.components.energy import validate
from homeassistant.components.recorder import get_instance
from homeassistant.components.recorder.statistics import statistics_during_period
from homeassistant.core import HomeAssistant

from custom_components.jinan_water.water_statistics import (
    async_import_cost,
    async_import_usage,
)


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
        synced = {}
        for i in [1, 1, 2]:
            await async_import_usage(
                h,
                "123",
                {date(2026, 1, 1): Decimal(i), date(2026, 1, 2): Decimal("0.45")},
                synced,
            )
            await async_import_cost(
                h, "123", {"2026-01-01": i * 4.2, "2026-01-02": 1.89}, synced
            )
            await h.async_add_executor_job(r.block_till_done)
            data = await r.async_add_executor_job(
                statistics_during_period,
                h,
                datetime(2025, 12, 31, 16, tzinfo=UTC),
                datetime(2026, 1, 2, 16, tzinfo=UTC),
                {"jinan_water:water_123", "jinan_water:cost_123"},
                "day",
                None,
                {"sum", "change"},
            )
            assert [round(x["change"], 3) for x in data["jinan_water:water_123"]] == [
                i,
                0.45,
            ]
            assert [round(x["change"], 3) for x in data["jinan_water:cost_123"]] == [
                i * 4.2,
                1.89,
            ]
        manager = await energy.async_get_manager(h)
        await manager.async_update(
            {
                "energy_sources": [
                    {
                        "type": "water",
                        "stat_energy_from": "jinan_water:water_123",
                        "stat_cost": "jinan_water:cost_123",
                        "number_energy_price": None,
                        "entity_energy_price": None,
                    }
                ]
            }
        )
        result = await validate.async_validate(h)
        assert result.as_dict()["energy_sources"] == [[]]
    finally:
        await h.async_stop()


def test_daily_statistics_in_recorder(tmp_path):
    asyncio.run(run(str(tmp_path)))
