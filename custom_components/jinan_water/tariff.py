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


def plan_for(data, gs, today):
    """读取每户方案，旧版日期列表只取已生效的最后一项。"""
    rule = data.get("tariffs", {}).get(gs, {"plan": "auto"})
    if isinstance(rule, list):
        rule = next(
            (r for r in reversed(rule) if r["effective"] <= today.isoformat()),
            {"plan": "auto"},
        )
        return {k: v for k, v in rule.items() if k != "effective"}
    return rule


def detect(account):
    """只识别正常人口基数、首档单价唯一匹配的阶梯户。"""
    if account.get("jtbz") is not True or account.get("sljs") not in (4, "4"):
        return None
    if account.get("dj") is None:
        return None
    price = D(str(account["dj"]))
    matches = [key for key, rate in PRESETS.items() if rate.prices[0] == price]
    return matches[0] if len(matches) == 1 else None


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


def calculate(account, invoices, days, rule, today):
    """账单按抄表日归属；从账期末向前匹配连续日记录，避免重复计算。"""
    bills = sorted(
        (
            b
            for b in invoices
            if b.get("r1") and b.get("sl") is not None and b.get("zje") is not None
        ),
        key=lambda b: b["r1"],
    )
    if rule["plan"] == "auto":
        key = detect(account)
        rule = {"plan": key} if key else None
    info = {"plan": NAMES[rule["plan"]] if rule else "请确认水价方案"}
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

    # 缺日时仍保留所有已知用量，只暂停依赖完整累计量的阶梯估算。
    unbilled_days = sorted(d for d in days if previous is None or d > previous)
    first = date(today.year, 1, 1)
    start = max(first, previous + DAY) if previous else first
    known = [d for d in unbilled_days if d >= first]
    used = billed.get(today.year, D(0)) + sum(days[d] for d in known)
    complete = len(known) == (today - start).days
    info["complete"] = complete
    if known or today.year in billed or complete:
        info["annual"] = float(used)
    if rule:
        for year, dates in groupby(unbilled_days, key=lambda d: d.year):
            year_total = billed.get(year, D(0))
            expected = (
                previous + DAY
                if previous and previous.year == year
                else date(year, 1, 1)
            )
            for day in dates:
                if day != expected and rule["plan"] != "flat":
                    break
                costs[day] = rate_for(rule, day).charge(year_total, days[day])
                year_total += days[day]
                expected = day + DAY
        rate = rate_for(rule, today)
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
        if (
            complete
            and all(d in costs for d in unbilled_days)
            and (previous is None or len(unbilled_days) == (today - previous).days - 1)
        ):
            info["unbilled"] = float(sum(costs[d] for d in unbilled_days))
    return info, {d.isoformat(): float(v) for d, v in costs.items()}
