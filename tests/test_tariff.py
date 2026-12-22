import asyncio
from datetime import date
from decimal import Decimal as D

import pytest

from custom_components.jinan_water.config_flow import JinanWaterConfigFlow
from custom_components.jinan_water.tariff import PRESETS, calculate, detect, rate_for

CITY = {"plan": "city", "effective": "2026-01-01"}
ACCOUNT = {"sljs": 4, "jtbz": True, "dj": 4.2}


@pytest.mark.parametrize(
    "key,price,limit,next_price",
    [
        ("city", 4.2, 144, 7),
        ("changqing", 3.9, 180, 6.1),
        ("sewer", 2.94, 144, 3.97),
        ("rural", 2.09, 144, 3.12),
    ],
)
def test_regions(key, price, limit, next_price):
    assert detect(dict(ACCOUNT, dj=price), []) == key
    rate = PRESETS[key]
    assert (
        rate.charge(D(limit) - D(".5"), D(1))
        == (D(str(price)) + D(str(next_price))) / 2
    )
    assert rate.charge(rate.limits[1], D(1)) == rate.prices[-1]


def test_uncertain_plan_and_conflicting_bills():
    for account in (
        {},
        dict(ACCOUNT, sljs=5),
        dict(ACCOUNT, jtbz=False),
        dict(ACCOUNT, dj=99),
    ):
        assert detect(account, []) is None
    bill = {"r1": "2025-12-31", "mx": [{"xmmc": "二阶基本水费", "xmsl": 2}]}
    assert detect(ACCOUNT, [bill]) is None
    info, costs = calculate({}, [], {date(2026, 1, 1): D(5)}, [], date(2026, 1, 2))
    assert "price" not in info and not costs


def test_crossing_multiple_limits_and_year():
    assert rate_for(CITY, date(2025, 12, 31)).prices[2] == D("9.80")
    assert rate_for(CITY, date(2026, 1, 1)).prices[2] == D("12.6")
    rule = {
        "plan": "custom",
        "effective": "2026-01-01",
        "limit1": 2,
        "limit2": 4,
        "price1": 1,
        "price2": 2,
        "price3": 4,
    }
    info, costs = calculate({}, [], {date(2026, 1, 1): D(5)}, [rule], date(2026, 1, 2))
    assert costs == {"2026-01-01": 10}
    assert info["tier"] == 3 and "remaining" not in info


def test_settled_and_unbilled_are_disjoint():
    bill = {
        "sl": 5,
        "zje": 24.5,
        "r1": "2026-01-02T00:00:00",
        "mx": [
            {"xmmc": "一阶基本水费", "xmsl": 3, "xmje": 8.4},
            {"xmmc": "二阶基本水费", "xmsl": 2, "xmje": 9.1},
        ],
    }
    days = {date(2026, 1, i): D(v) for i, v in enumerate((2, 3, 1), 1)}
    info, costs = calculate({}, [bill], days, [CITY], date(2026, 1, 4))
    assert costs == {"2026-01-01": 8.4, "2026-01-02": 16.1, "2026-01-03": 4.2}
    assert info["annual"] == 6 and info["remaining"] == 138 and info["unbilled"] == 4.2


def test_gap_flat_and_effective_date():
    days = {date(2026, 1, i): D(1) for i in (1, 2, 4)}
    info, costs = calculate({}, [], days, [CITY], date(2026, 1, 5))
    assert "unbilled" not in info and "2026-01-04" not in costs
    flat = {"plan": "flat", "price1": 3, "effective": "2026-01-02"}
    info, costs = calculate({}, [], days, [CITY, flat], date(2026, 1, 5))
    assert list(costs.values()) == [4.2, 3, 3]
    assert info["price"] == 3 and "tier" not in info


def test_configuration_per_account():
    async def run():
        flow = JinanWaterConfigFlow()
        flow._phone_num = "test"
        step = await flow._start_tariffs({"selected_gs": ["a", "b"]})
        assert step["description_placeholders"]["gs"] == "a"
        invalid = await flow.async_step_tariff(
            {"plan": "custom", "limit1": 12, "limit2": 10}
        )
        assert invalid["errors"]["base"] == "invalid_tiers"
        step = await flow.async_step_tariff(step["data_schema"]({"plan": "city"}))
        assert step["description_placeholders"]["gs"] == "b"
        result = await flow.async_step_tariff(
            step["data_schema"](
                {"plan": "flat", "price1": 3.6, "effective": "2026-01-02"}
            )
        )
        plans = result["data"]["tariffs"]
        assert plans["a"][0]["plan"] == "city"
        assert plans["b"][0]["price1"] == 3.6

    asyncio.run(run())


def test_year_boundary_and_tariff_change():
    days = {date(2025, 12, 31): D(1), date(2026, 1, 1): D(1)}
    bill = {"r1": "2025-12-30", "sl": 144, "zje": 604.8}
    info, costs = calculate(ACCOUNT, [bill], days, [], date(2026, 1, 2))
    assert costs == {"2025-12-31": 5.6, "2026-01-01": 4.2}
    assert info["annual"] == 1 and info["unbilled"] == 9.8
