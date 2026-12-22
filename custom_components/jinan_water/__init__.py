"""济南水务 Home Assistant 集成 - 初始化模块

本模块只负责集成生命周期（setup / unload / options）与数据协调器的编排；
具体的接口请求与数据清洗已抽离到 api.py（JinanWaterApi）。
"""

import asyncio
import logging
from datetime import timedelta

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.event import async_track_utc_time_change
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from homeassistant.util import dt as dt_util

from .api import JinanWaterApi
from .frontend import async_remove_card, async_setup_card
from .history import DailyHistoryStore
from .tariff import calculate, estimate_usage, plan_for
from .water_statistics import JINAN, async_import_cost, async_import_usage, daily_usage
from .const import (
    DOMAIN,
    MAX_HISTORY_DAYS,
    CONF_PHONE_NUM,
    CONF_SELECTED_GS,
    YIBIAO_DATA_KEY,
    ORDER_DETAIL_KEY,
)

_LOGGER = logging.getLogger(__name__)
PLATFORMS = ["sensor", "button"]
INVOICE_FIELDS = ("zje", "qd", "zd", "r1", "sl")


async def async_setup(hass: HomeAssistant, config):
    """集成初始化入口。

    除初始化数据外，还负责把随集成分发的前端卡片（www/jinan-water-card.js）
    自动注册到 HA：注册 HTTP 静态路径 + 写入 Lovelace 资源表。
    这样用户装完集成重启后就能直接用卡片，不用再手工复制 js、手工添加资源 URL。
    """
    hass.data[DOMAIN] = {"history": DailyHistoryStore(hass)}

    try:
        await async_setup_card(hass)
    except Exception as error:  # 卡片注册失败不应影响集成本体可用
        _LOGGER.exception("注册前端卡片资源失败（不影响集成本体）: %s", error)

    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry):
    """配置条目设置入口。"""
    coordinator = JinanWaterCoordinator(hass, entry)
    await coordinator.async_config_entry_first_refresh()
    hass.data[DOMAIN][entry.entry_id] = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    async def refresh(_):
        await coordinator.async_refresh()

    # 北京时间 08:00 和 20:00，独立于 HA 所在时区和上次手动刷新的时间。
    entry.async_on_unload(
        async_track_utc_time_change(hass, refresh, hour=[0, 12], minute=0, second=0)
    )
    entry.async_on_unload(entry.add_update_listener(async_update_options))
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry):
    """卸载配置条目。"""
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unload_ok:
        hass.data[DOMAIN].pop(entry.entry_id)
    return unload_ok


async def async_update_options(hass: HomeAssistant, entry: ConfigEntry):
    """选项更新回调。"""
    await hass.config_entries.async_reload(entry.entry_id)


async def async_remove_entry(hass: HomeAssistant, entry: ConfigEntry):
    """删除配置条目后的清理钩子（HA 官方 hook）。

    只有最后一个条目被删掉时才移除卡片资源——多账号场景下删其中一个，卡片还得继续能用。
    注：HA 调用本函数时该 entry 已经从 hass.config_entries 里摘掉了，
    所以 async_entries(DOMAIN) 为空就代表这是最后一个。
    """
    if hass.config_entries.async_entries(DOMAIN):
        _LOGGER.debug("仍有其它配置条目，保留卡片资源")
        return

    try:
        await async_remove_card(hass)
    except Exception as error:  # 清理失败不影响条目删除
        _LOGGER.exception("移除前端卡片资源失败: %s", error)


class JinanWaterCoordinator(DataUpdateCoordinator):
    """济南水务数据更新协调器（仅做数据流编排，具体请求见 JinanWaterApi）。"""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry):
        super().__init__(
            hass,
            _LOGGER,
            name=DOMAIN,
            update_method=self.async_update_data,
        )
        self.entry = entry
        self.api = JinanWaterApi(hass, entry.data)
        self.history = hass.data[DOMAIN]["history"]
        self._lock = asyncio.Lock()
        self._synced = {}

    async def async_refresh_account(self, gs):
        """按钮只更新对应户号，其余户号保持原有数据和同步状态。"""
        self.async_set_updated_data(await self.async_update_data([gs]))

    async def async_update_data(self, selected=None):
        async with self._lock:
            data = self.entry.data
            self.api.failures.clear()
            accounts = await self.api.fetch_account_list(data[CONF_PHONE_NUM])
            by_gs = {account["gs"]: account for account in accounts}
            today = dt_util.now(JINAN).date()
            result = dict(self.data or {})
            for gs in selected or data[CONF_SELECTED_GS]:
                previous = result.get(gs, {})
                account = by_gs.get(gs, {})
                merged = {
                    k: account[k]
                    for k in (
                        "hm",
                        "mp",
                        "keHuDaiBiao",
                        "keHuDaiBiaoDH",
                        "yue",
                        "qfje",
                        "wyj",
                    )
                    if k in account
                }
                await self._sync_household(gs, account, merged, previous, today)
                failures = [f for f in self.api.failures if f["gs"] in (gs, None)]
                now = dt_util.utcnow()
                merged.update(
                    failures=failures,
                    last_sync_time=now,
                    last_success_time=previous.get("last_success_time")
                    if failures
                    else now,
                    last_failure_time=now
                    if failures
                    else previous.get("last_failure_time"),
                )
                result[gs] = merged
            return result

    async def _sync_household(self, gs, account, merged, previous, today):
        invoices = await self.api.fetch_invoice_list(gs)
        if invoices is None:
            # 账单查询失败时保留上次的费用，水量仍可更新。
            for key in (*INVOICE_FIELDS, ORDER_DETAIL_KEY, "tariff", "daily_cost"):
                if key in previous:
                    merged[key] = previous[key]
        else:
            invoices.sort(key=lambda bill: bill.get("r1") or "", reverse=True)
            if invoices:
                merged.update(
                    {k: invoices[0][k] for k in INVOICE_FIELDS if k in invoices[0]}
                )
            merged[ORDER_DETAIL_KEY] = self.api.transform_invoice_records(invoices)

        known = previous.get("daily_usage")
        lookback = (
            min(MAX_HISTORY_DAYS, max(30, (today - max(known)).days))
            if known
            else MAX_HISTORY_DAYS
        )
        records = await self.api.fetch_yibiao_data(
            gs, today - timedelta(days=lookback), today
        )
        try:
            records = await self.history.async_merge(gs, records, today)
        except Exception as error:
            self.api.record_failure("daily_history", gs, error)
            return
        merged[YIBIAO_DATA_KEY] = records
        days = daily_usage(records, today)
        try:
            if invoices is None:
                estimates = {
                    d: v
                    for d, v in previous.get("estimated_usage", {}).items()
                    if d not in days
                }
            else:
                estimates = estimate_usage(invoices, records, days, today)
            days.update(estimates)
            merged["estimated_usage"] = estimates
        except Exception as error:
            self.api.record_failure("estimate_usage", gs, error)
        merged["daily_usage"] = days
        try:
            await async_import_usage(self.hass, gs, days, self._synced)
        except Exception as error:
            self.api.record_failure("water_statistics", gs, error)
        if invoices is None:
            return
        try:
            info, costs = calculate(
                account, invoices, days, plan_for(self.entry.data, gs), today
            )
            merged.update(tariff=info, daily_cost=costs)
            await async_import_cost(self.hass, gs, costs, self._synced)
        except Exception as error:
            self.api.record_failure("daily_cost", gs, error)
