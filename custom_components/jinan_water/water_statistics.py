"""济南水务的日用水统计。日期按水务公司所在时区计算。"""

import logging
import re
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from homeassistant.const import UnitOfVolume
from homeassistant.util.unit_conversion import VolumeConverter

from .const import DOMAIN

JINAN = ZoneInfo("Asia/Shanghai")
_LOGGER = logging.getLogger(__name__)


def daily_usage(records, today: date) -> dict[date, Decimal]:
    """只使用已结束的自然日，保留真实的零用量。"""
    days = {}
    for record in records:
        try:
            day = date.fromisoformat(record["date"])
        except (KeyError, TypeError, ValueError):
            _LOGGER.exception("解析水务日记录日期失败")
            continue
        if day >= today:
            continue
        value = str(record.get("value")).strip()
        if not re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", value):
            _LOGGER.warning("跳过 %s 无效的日用水量 %r", day, value)
            continue
        days[day] = Decimal(value)
    return days


def statistic_updates(days, rows):
    """保留本地历史窗口以外的增量，补录或修正后重算后续累计值。"""
    previous = Decimal(0)
    usage = {}
    existing = {}
    for row in sorted(rows, key=lambda row: row["start"]):
        start = datetime.fromtimestamp(row["start"], UTC)
        total = Decimal(str(row["sum"]))
        usage[start] = total - previous
        existing[start] = total
        previous = total

    # HA 按小时起点记账。把全天总量记在当地最后一小时，不虚构小时分布。
    for day, amount in days.items():
        start = datetime.combine(day, time(23), JINAN).astimezone(UTC)
        usage[start] = amount

    # 在首个用水日前建立基线，让第一天也能计算差值。
    first = min(usage)
    if not existing or first == datetime.combine(min(days), time(23), JINAN):
        usage[first - timedelta(days=1)] = Decimal(0)
    total = Decimal(0)
    updates = []
    for start, amount in sorted(usage.items()):
        total += amount
        if existing.get(start) != total:
            updates.append({"start": start, "sum": float(total)})
    return updates


async def async_import_usage(hass, gs, days, synced):
    await _import_series(
        hass,
        f"{DOMAIN}:water_{gs}",
        f"济南水务 {gs} 每日用水量",
        days,
        UnitOfVolume.CUBIC_METERS,
        VolumeConverter.UNIT_CLASS,
        synced,
    )


async def async_import_cost(hass, gs, costs, synced):
    days = {
        date.fromisoformat(day): Decimal(str(value)) for day, value in costs.items()
    }
    await _import_series(
        hass,
        f"{DOMAIN}:cost_{gs}",
        f"济南水务 {gs} 每日水费",
        days,
        "CNY",
        None,
        synced,
    )


async def _import_series(hass, statistic_id, name, days, unit, unit_class, synced):
    """按户号更新独立的外部统计，不改变原有账期实体。"""
    if not days or "recorder" not in hass.config.components:
        return
    prior = synced.get(statistic_id, {})
    changed = {day: value for day, value in days.items() if prior.get(day) != value}
    if not changed:
        return
    # 未启用 Recorder 时不加载其可选数据库依赖。
    from homeassistant.components.recorder import get_instance
    from homeassistant.components.recorder.models import (
        StatisticMeanType,
        StatisticMetaData,
    )
    from homeassistant.components.recorder.statistics import (
        async_add_external_statistics,
        get_last_statistics,
    )

    # 每天最多一条，额外读取变更前的累计值作为起点。
    count = (datetime.now(JINAN).date() - min(changed)).days + 2
    history = await get_instance(hass).async_add_executor_job(
        get_last_statistics, hass, count, statistic_id, False, {"sum"}
    )
    updates = statistic_updates(changed, history.get(statistic_id, []))
    if not updates:
        synced[statistic_id] = days
        return
    metadata = StatisticMetaData(
        source=DOMAIN,
        statistic_id=statistic_id,
        name=name,
        mean_type=StatisticMeanType.NONE,
        has_sum=True,
        unit_of_measurement=unit,
    )
    # HA 2025.8 的 Recorder 会把未知字段直接传给数据库模型。
    if "unit_class" in StatisticMetaData.__annotations__:
        metadata["unit_class"] = unit_class
    async_add_external_statistics(hass, metadata, updates)
    synced[statistic_id] = days
