import asyncio
from datetime import date
from decimal import Decimal as D

import pytest

from custom_components.jinan_water.config_flow import JinanWaterConfigFlow
from custom_components.jinan_water.tariff import (
    PRESETS,
    calculate,
    detect,
    rate_for,
)

CITY = {"plan": "city"}
AUTO = {"plan": "auto"}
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
    assert detect(dict(ACCOUNT, dj=price)) == key
    rate = PRESETS[key]
    assert (
        rate.charge(D(limit) - D(".5"), D(1))
        == (D(str(price)) + D(str(next_price))) / 2
    )
    assert rate.charge(rate.limits[1], D(1)) == rate.prices[-1]


def test_uncertain_plan_and_partial_bills():
    for account in (
        {},
        dict(ACCOUNT, sljs=5),
        dict(ACCOUNT, jtbz=False),
        dict(ACCOUNT, dj=99),
    ):
        assert detect(account) is None
    bill = {"r1": "2025-12-31", "mx": [{"xmmc": "二阶基本水费", "xmsl": 2}]}
    bill.update(sl=2, zje=11.2)
    bill["mx"][0]["xmje"] = 8.4
    info, _ = calculate(ACCOUNT, [bill], {}, AUTO, date(2026, 1, 1))
    assert info["price"] == 4.2
    info, costs = calculate({}, [], {date(2026, 1, 1): D(5)}, AUTO, date(2026, 1, 2))
    assert "price" not in info and not costs


def test_crossing_multiple_limits_and_year():
    assert rate_for(CITY, date(2025, 12, 31)).prices[2] == D("9.80")
    assert rate_for(CITY, date(2026, 1, 1)).prices[2] == D("12.6")
    rule = {
        "plan": "custom",
        "limit1": 2,
        "limit2": 4,
        "price1": 1,
        "price2": 2,
        "price3": 4,
    }
    info, costs = calculate({}, [], {date(2026, 1, 1): D(5)}, rule, date(2026, 1, 2))
    assert costs == {"2026-01-01": 10}
    assert info["tier"] == 1 and info["remaining"] == 2
    assert info["annual"] == 0 and info["unbilled_usage"] == 5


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
    info, costs = calculate({}, [bill], days, CITY, date(2026, 1, 4))
    assert costs == {"2026-01-01": 8.4, "2026-01-02": 16.1, "2026-01-03": 4.2}
    assert info["annual"] == 5 and info["remaining"] == 139 and info["unbilled"] == 4.2


def test_gap_and_flat():
    days = {date(2026, 1, i): D(1) for i in (1, 2, 4)}
    info, costs = calculate({}, [], days, CITY, date(2026, 1, 5))
    assert "unbilled" not in info and "2026-01-04" not in costs
    flat = {"plan": "flat", "price1": 3}
    info, costs = calculate({}, [], days, flat, date(2026, 1, 5))
    assert list(costs.values()) == [3, 3, 3]
    assert info["price"] == 3 and "tier" not in info


def test_configuration_per_account():
    async def run():
        flow = JinanWaterConfigFlow()
        flow._phone_num = "test"
        step = await flow._start_tariffs({"selected_gs": ["a", "b"]})
        assert step["description_placeholders"]["gs"] == "a"
        assert list(step["data_schema"].schema) == ["plan"]
        step = await flow.async_step_tariff(CITY)
        assert step["description_placeholders"]["gs"] == "b"
        step = await flow.async_step_tariff({"plan": "flat"})
        assert list(step["data_schema"].schema) == ["price1"]
        result = await flow.async_step_rates(step["data_schema"]({"price1": 3.6}))
        assert result["data"]["tariffs"] == {
            "a": CITY,
            "b": {"plan": "flat", "price1": 3.6},
        }

        await flow._start_tariffs({"selected_gs": ["a"]})
        step = await flow.async_step_tariff({"plan": "custom"})
        invalid = await flow.async_step_rates(
            step["data_schema"](
                dict(limit1=12, limit2=10, price1=1, price2=2, price3=3)
            )
        )
        assert invalid["errors"]["base"] == "invalid_tiers"

    asyncio.run(run())


def test_year_boundary_and_tariff_change():
    days = {date(2025, 12, 31): D(1), date(2026, 1, 1): D(1)}
    bill = {"r1": "2025-12-30", "sl": 144, "zje": 604.8}
    info, costs = calculate(ACCOUNT, [bill], days, AUTO, date(2026, 1, 2))
    assert costs == {"2025-12-31": 4.2, "2026-01-01": 4.2}
    assert info["annual"] == 0 and info["unbilled"] == 8.4
    assert "next_month" not in info and info["unbilled_usage"] == 2


def test_late_reading_preserves_billed_usage():
    bill = {"r1": "2026-12-06", "sl": 107, "zje": 449.4}
    days = {date(2026, 12, 7): D(7), date(2026, 12, 9): D(1)}
    info, costs = calculate(ACCOUNT, [bill], days, AUTO, date(2026, 12, 10))
    assert info["annual"] == 107
    assert not info["complete"]
    assert "unbilled" not in info and "unbilled_usage" not in info
    assert info["tier"] == 1 and info["remaining"] == 37
    assert "2026-12-09" not in costs


def test_estimates_preserve_billed_totals_and_use_meter_deltas():
    from custom_components.jinan_water.tariff import estimate_usage

    today = date(2026, 1, 8)
    bills = [
        {"r1": "2025-12-31", "sl": 0, "zje": 0},
        {"r1": "2026-01-06", "sl": 9, "zje": 37.8, "qd": 100, "zd": 109},
    ]
    days = {date(2026, 1, 3): D(2), date(2026, 1, 6): D(1)}
    records = [
        {"date": day.isoformat(), "ZhiDu": reading}
        for day, reading in zip(days, [104, 109])
    ]
    estimates = estimate_usage(bills, records, days, today)
    assert estimates == {
        date(2026, 1, d): D(v) for d, v in [(1, 1), (2, 1), (4, 2), (5, 2)]
    }
    info, costs = calculate(ACCOUNT, bills, days | estimates, AUTO, today)
    assert info["annual"] == 9 and not info["complete"]
    assert sum(D(str(x)) for x in costs.values()) == D("37.80")
    assert len(days) == 2
    days[date(2026, 1, 4)] = D(3)
    corrected = estimate_usage(bills, records, days, today)
    assert sum((days | corrected).values()) == 9
    assert date(2026, 1, 4) not in corrected and corrected[date(2026, 1, 5)] == 1


def test_gap_with_no_readings_and_rounding():
    from custom_components.jinan_water.tariff import estimate_usage

    today = date(2026, 1, 5)
    bills = [
        {"r1": "2025-12-31", "sl": 0, "zje": 0},
        {"r1": "2026-01-04", "sl": 2, "zje": 8.4},
    ]
    days = {date(2026, 1, 4): D(1)}
    estimates = estimate_usage(bills, [], days, today)
    assert list(estimates.values()) == [D(".333"), D(".333"), D(".334")]
    _, costs = calculate(ACCOUNT, bills, days | estimates, AUTO, today)
    assert sum(D(str(x)) for x in costs.values()) == D("8.40")
    days.update({date(2026, 1, 1): D(".2"), date(2026, 1, 2): D(".1")})
    assert estimate_usage(bills, [], days, today) == {date(2026, 1, 3): D(".7")}
    assert not estimate_usage(bills, [], {}, today)
    assert not estimate_usage(bills[1:], [], days, today)
    assert not estimate_usage(bills, [], {date(2026, 1, 4): D(3)}, today)


def test_billing_year_and_pending_period():
    bills = [
        {"r1": f"2026-{month:02}-06", "sl": amount, "zje": amount * D("4.2")}
        for month, amount in zip(range(2, 13, 2), [30, 25, 3, 2, 20, 27])
    ]
    days = {date(2026, 12, d): D(d % 2) for d in range(7, 22)}
    info, _ = calculate(ACCOUNT, bills, days, AUTO, date(2026, 12, 22))
    assert info["annual"] == 107 and info["billed_cost"] == 449.4
    assert info["remaining"] == 37 and info["next_month"] == "2027-02"
    assert info["unbilled_start"] == "2026-12-07"
    assert info["unbilled_usage"] == 8 and info["unbilled"] == 33.6


def test_bill_month_controls_tier_reset():
    bills = [
        {"r1": f"2025-{month:02}-29", "sl": 48, "zje": 201.6} for month in (8, 10, 12)
    ]
    days = {date(2025, 12, 30): D(1)}
    info, costs = calculate(ACCOUNT, bills, days, AUTO, date(2025, 12, 31))
    assert info["tier"] == 2 and info["unbilled_usage"] == 1
    assert costs["2025-12-30"] == 4.2
    assert info["unbilled_parts"] == [{"tier": 1, "usage": 1, "price": 4.2}]
    assert info["next_month"] == "2026-02"
    bills.append({"r1": "2025-12-31", "smDate": "2026-01", "sl": 1, "zje": 4.2})
    info, _ = calculate(ACCOUNT, bills, days, AUTO, date(2026, 1, 1))
    assert info["annual"] == 1 and info["tier"] == 1
    assert "next_month" not in info


def test_pending_tier_split_matches_daily_cost():
    bills = [{"r1": "2026-08-06", "sl": 139, "zje": 583.8}]
    days = {date(2026, 8, 7): D(6), date(2026, 8, 8): D(6)}
    info, costs = calculate(ACCOUNT, bills, days, AUTO, date(2026, 8, 9))
    assert info["tier"] == 1 and info["remaining"] == 5
    assert info["unbilled_parts"] == [
        {"tier": 1, "usage": 5, "price": 4.2},
        {"tier": 2, "usage": 7, "price": 7},
    ]
    assert sum(costs.values()) == info["unbilled"] == 70
