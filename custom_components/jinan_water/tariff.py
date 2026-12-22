"""按户号、用水日期和已结算账单计算费用。"""

from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal, ROUND_DOWN
from itertools import groupby, pairwise

from .const import MAX_HISTORY_DAYS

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

    def portions(self, used, amount):
        """按档返回本次用量和对应单价。"""
        for limit, price in zip(self.limits, self.prices):
            part = max(D(0), min(amount, limit - used))
            yield part, price
            amount -= part
            used += part
        yield amount, self.prices[-1]

    def charge(self, used, amount):
        return sum(qty * price for qty, price in self.portions(used, amount))


CITY_LIMITS = (D(144), D(288))
PRESETS = {
    "city": Rate(CITY_LIMITS, (D("4.20"), D("7"), D("12.60"))),
    "changqing": Rate((D(180), D(360)), (D("3.90"), D("6.10"), D("10.50"))),
    "rural": Rate(CITY_LIMITS, (D("2.09"), D("3.12"), D("4.14"))),
    "sewer": Rate(CITY_LIMITS, (D("2.94"), D("3.97"), D("4.99"))),
}


def plan_for(data, gs):
    return data.get("tariffs", {}).get(gs, {"plan": "auto"})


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


def settled_bills(invoices, today):
    return sorted(
        (
            (date.fromisoformat(b["r1"][:10]), b)
            for b in invoices
            if b.get("r1")
            and b["r1"][:10] <= today.isoformat()
            and b.get("sl") is not None
            and b.get("zje") is not None
        ),
        key=lambda item: item[0],
    )


def _spread(result, dates, amount):
    """均分到千分之一立方米，尾差留在最后一天。"""
    share = (amount / len(dates)).quantize(D("0.001"), rounding=ROUND_DOWN)
    result.update(dict.fromkeys(dates, share))
    result[dates[-1]] += amount - share * len(dates)


def estimate_usage(invoices, records, days, today):
    """仅补有日记录的已结算账期，不改动原始读数。"""
    readings = {r["date"]: r.get("ZhiDu") for r in records}
    estimates = {}
    for (start, _), (end, bill) in pairwise(settled_bills(invoices, today)):
        if end == today or start < today - MAX_HISTORY_DAYS * DAY:
            continue
        period = [start + i * DAY for i in range(1, (end - start).days + 1)]
        missing = [d for d in period if d not in days]
        if not missing or len(missing) == len(period):
            continue
        balance = D(str(bill["sl"])) - sum(days[d] for d in period if d in days)
        if balance < 0:
            continue
        if len(missing) == 1 or not balance:
            _spread(estimates, missing, balance)
            continue

        # 止度为当日结束读数，缺口后的第一天要扣除当天用量。
        parts = {}
        for known, group in groupby(period, key=lambda d: d in days):
            if known:
                continue
            gap = list(group)
            before, after = gap[0] - DAY, gap[-1] + DAY
            left = (
                bill.get("qd") if before == start else readings.get(before.isoformat())
            )
            right = bill.get("zd") if after > end else readings.get(after.isoformat())
            if left is None or right is None:
                continue
            amount = D(str(right)) - D(str(left)) - (days[after] if after <= end else 0)
            if amount.is_finite() and amount >= 0:
                _spread(parts, gap, amount)
        rest = [d for d in missing if d not in parts]
        residual = balance - sum(parts.values())
        if residual < 0 or (not rest and residual):
            continue
        if rest:
            _spread(parts, rest, residual)
        estimates.update(parts)
    return estimates


def _billing_month(end, bill):
    month = bill.get("smDate")
    return date.fromisoformat(month[:7] + "-01") if month else end.replace(day=1)


def _next_month(months):
    """最近三个账单月的间隔一致时，才预测下一期。"""
    if len(months) < 3:
        return None
    a, b, c = [m.year * 12 + m.month - 1 for m in months[-3:]]
    if c - b != b - a or c <= b:
        return None
    year, month = divmod(c + (c - b), 12)
    return date(year, month + 1, 1)


def calculate(account, invoices, days, rule, today):
    """按账单月归属阶梯，按实际用水日向能源面板分配费用。"""
    if rule["plan"] == "auto":
        key = detect(account)
        rule = {"plan": key} if key else None
    info = {"plan": NAMES[rule["plan"]] if rule else "请确认水价方案"}
    costs = {}
    previous = None
    months = []
    billed = {}
    billed_cost = D(0)
    for end, bill in settled_bills(invoices, today):
        month = _billing_month(end, bill)
        months.append(month)
        if month.year == today.year:
            billed_cost += D(str(bill["zje"]))
        quantity = D(str(bill["sl"]))
        billed[month.year] = billed.get(month.year, D(0)) + quantity
        rate = bill_rate(bill)
        cursor = end
        remaining = quantity
        remaining_fee = D(str(bill["zje"]))
        while cursor in days and (previous is None or cursor > previous):
            amount = days[cursor]
            if amount > remaining:
                break
            remaining -= amount
            if rate:
                # 对累计费用取整到分，再求日差，避免分摊尾差累积。
                fee = rate.charge(D(0), remaining).quantize(D("0.01"))
                costs[cursor] = remaining_fee - fee
                remaining_fee = fee
            elif not quantity and not amount:
                costs[cursor] = D(0)
            cursor -= DAY
        previous = end

    used = billed.get(today.year, D(0))
    info.update(
        billing_year=today.year, annual=float(used), billed_cost=float(billed_cost)
    )
    next_month = _next_month(months)
    if next_month and next_month >= today.replace(day=1):
        info["next_month"] = next_month.isoformat()[:7]
    else:
        next_month = None

    # 未出账只用于预测，不能提前消耗已出账阶梯额度。
    start = previous + DAY if previous else date(today.year, 1, 1)
    pending = sorted(d for d in days if d >= start)
    complete = len(pending) == max(0, (today - start).days)
    info["complete"] = complete
    if previous and start <= today:
        info["unbilled_start"] = start.isoformat()
    if complete:
        pending_usage = sum((days[d] for d in pending), D(0))
        info["unbilled_usage"] = float(pending_usage)

    if rule:
        rate = rate_for(rule, today)
        index = sum(used >= limit for limit in rate.limits)
        info.update(
            limits=list(map(float, rate.limits)),
            prices=list(map(float, rate.prices)),
            price=float(rate.prices[index]),
        )
        if rate.limits:
            info["tier"] = index + 1
            if index < len(rate.limits):
                info["remaining"] = float(rate.limits[index] - used)

        # 跨年账期从预计出账年的第一档开始，最终以实际账单覆盖。
        estimate_rate = rate_for(rule, next_month or today)
        running = billed.get((next_month or today).year, D(0))
        if complete:
            info["unbilled_parts"] = [
                {"tier": i, "usage": float(qty), "price": float(price)}
                for i, (qty, price) in enumerate(
                    estimate_rate.portions(running, pending_usage), 1
                )
                if qty
            ]
        expected = start
        for day in pending:
            if day != expected and estimate_rate.limits:
                break
            costs[day] = estimate_rate.charge(running, days[day])
            running += days[day]
            expected = day + DAY
        if complete:
            info["unbilled"] = float(sum(costs[d] for d in pending))
    return info, {d.isoformat(): float(v) for d, v in costs.items()}
