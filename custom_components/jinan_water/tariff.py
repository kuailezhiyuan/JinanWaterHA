"""按户号、用水日期和已结算账单计算费用。"""

from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from itertools import groupby

D = Decimal
DAY = timedelta(days=1)
NAMES = {
    "auto": "自动识别",
    "city": "济南城区居民",
    "changqing": "长清区居民",
    "rural": "起步区农村（未集中处理污水）",
    "sewer": "起步区农村（集中处理污水）",
    "custom": "自定义阶梯水价",
    "flat": "非阶梯水价",
}


@dataclass(frozen=True)
class Rate:
    limits: tuple[Decimal, ...]
    prices: tuple[Decimal, ...]

    def charge(self, used, amount):
        """对本次新增用量分段计价，保留小数吨。"""
        cost = D(0)
        for limit, price in zip(self.limits, self.prices):
            part = max(D(0), min(amount, limit - used))
            cost += part * price
            amount -= part
            used += part
        return cost + amount * self.prices[-1]


CITY_LIMITS = (D(144), D(288))
PRESETS = {
    "city": Rate(CITY_LIMITS, (D("4.20"), D("7"), D("12.60"))),
    "changqing": Rate((D(180), D(360)), (D("3.90"), D("6.10"), D("10.50"))),
    "rural": Rate(CITY_LIMITS, (D("2.09"), D("3.12"), D("4.14"))),
    "sewer": Rate(CITY_LIMITS, (D("2.94"), D("3.97"), D("4.99"))),
}


def detect(account, bills):
    """只在居民阶梯标志与已知首档价格一致时推荐方案。"""
    if account.get("jtbz") is not True or account.get("sljs") not in (4, "4"):
        return None
    if account.get("dj") is None:
        return None
    price = D(str(account["dj"]))
    candidates = [key for key, rate in PRESETS.items() if rate.prices[0] == price]
    if len(candidates) != 1:
        return None
    key = candidates[0]
    # 已跨档的完整结算年度能核对首档额度。多人口等特殊情形交给用户确认。
    for _, entries in groupby(bills, key=lambda b: b["r1"][:4]):
        items = list(entries)
        if any(
            b.get("jtbz") is False or b.get("sljs") not in (None, 0, 4) for b in items
        ):
            return None
        details = [x for b in items for x in b.get("mx") or []]
        if any(
            b.get("dj") is not None and D(str(b["dj"])) not in PRESETS[key].prices
            for b in items
            if b["r1"][:4] >= "2026"
        ):
            return None
        if any(x["xmmc"] == "二阶基本水费" for x in details):
            first = sum(
                D(str(x["xmsl"])) for x in details if x["xmmc"] == "一阶基本水费"
            )
            if first != PRESETS[key].limits[0]:
                return None
    return key


def rate_for(rule, day):
    key = rule["plan"]
    if key == "flat":
        return Rate((), (D(str(rule["price1"])),))
    if key == "custom":
        return Rate(
            tuple(D(str(rule[f"limit{i}"])) for i in (1, 2)),
            tuple(D(str(rule[f"price{i}"])) for i in (1, 2, 3)),
        )
    if key == "city" and day.year < 2026:
        return Rate(CITY_LIMITS, (D("4.20"), D("5.60"), D("9.80")))
    return PRESETS[key]


def bill_rate(bill):
    """从已出账的各档数量和金额重建账期内的分段到户单价。"""
    amount = D(str(bill["sl"]))
    total = D(str(bill["zje"]))
    if amount <= 0 or total < 0:
        return None
    levels = ("一阶基本水费", "二阶基本水费", "三阶基本水费")
    parts = sorted(
        (levels.index(x["xmmc"]), D(str(x["xmsl"])), D(str(x["xmje"])))
        for x in bill.get("mx") or []
        if x["xmmc"] in levels and x["xmsl"] > 0
    )
    if not parts or sum(x[1] for x in parts) != amount:
        return Rate((), (total / amount,))
    extra = (total - sum(x[2] for x in parts)) / amount
    limits, prices = [], []
    used = D(0)
    for _, quantity, fee in parts:
        used += quantity
        limits.append(used)
        prices.append(fee / quantity + extra)
    return Rate(tuple(limits[:-1]), tuple(prices))


def calculate(account, invoices, days, rules, today):
    """账单按抄表日归属；从账期末向前匹配连续日记录，避免重复计算。"""
    bills = sorted(
        (
            b
            for b in invoices
            if b.get("r1") and b.get("sl") is not None and b.get("zje") is not None
        ),
        key=lambda b: b["r1"],
    )
    automatic = detect(account, bills)

    def resolve(day):
        rule = next(
            (r for r in reversed(rules) if r["effective"] <= day.isoformat()),
            {"plan": "auto"},
        )
        if rule["plan"] == "auto":
            return {"plan": automatic} if automatic else None
        return rule

    current = resolve(today)
    info = {"plan": NAMES[current["plan"]] if current else "请确认水价方案"}
    costs = {}
    previous = None
    billed = {}
    for bill in bills:
        end = date.fromisoformat(bill["r1"][:10])
        if end >= today:
            break
        quantity = D(str(bill["sl"]))
        billed[end.year] = billed.get(end.year, D(0)) + quantity
        rate = bill_rate(bill)
        cursor = end
        remaining = quantity
        while cursor in days and (previous is None or cursor > previous):
            amount = days[cursor]
            if amount > remaining:
                break
            remaining -= amount
            if rate:
                costs[cursor] = rate.charge(remaining, amount)
            elif not quantity and not amount:
                costs[cursor] = D(0)
            cursor -= DAY
        previous = end

    # 每个日历年独立累进。缺少日记录时，只有固定单价还能可靠计算。
    unbilled_days = [d for d in sorted(days) if previous is None or d > previous]
    used = billed.get(today.year, D(0))
    cursor = (
        previous + DAY
        if previous and previous.year == today.year
        else date(today.year, 1, 1)
    )
    for year, dates in groupby(unbilled_days, key=lambda d: d.year):
        year_total = billed.get(year, D(0))
        expected = (
            previous + DAY if previous and previous.year == year else date(year, 1, 1)
        )
        for day in dates:
            amount = days[day]
            rule = resolve(day)
            if rule and (day == expected or rule["plan"] == "flat"):
                costs[day] = rate_for(rule, day).charge(year_total, amount)
            if day == expected:
                year_total += amount
                expected += DAY
        if year == today.year:
            used, cursor = year_total, expected

    complete = cursor == today
    if current:
        rate = rate_for(current, today)
        info.update(
            limits=list(map(float, rate.limits)), prices=list(map(float, rate.prices))
        )
        if complete or not rate.limits:
            index = sum(used >= limit for limit in rate.limits)
            info["price"] = float(rate.prices[index])
            if rate.limits:
                info["tier"] = index + 1
                if index < len(rate.limits):
                    info["remaining"] = float(rate.limits[index] - used)
    if complete:
        info["annual"] = float(used)
        if (
            current
            and all(day in costs for day in unbilled_days)
            and (previous is None or len(unbilled_days) == (today - previous).days - 1)
        ):
            info["unbilled"] = float(sum(costs[d] for d in unbilled_days))
    return info, {d.isoformat(): float(v) for d, v in costs.items()}
