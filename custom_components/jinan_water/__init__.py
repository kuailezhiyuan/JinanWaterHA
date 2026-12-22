"""济南水务 Home Assistant 集成 - 初始化模块

本模块只负责集成生命周期（setup / unload / options）与数据协调器的编排；
具体的接口请求与数据清洗已抽离到 api.py（JinanWaterApi）。
"""

import logging
from datetime import timedelta

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.event import async_track_utc_time_change
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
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
    SERVICE_REFRESH_DATA,
)

_LOGGER = logging.getLogger(__name__)
PLATFORMS = ["sensor", "button"]
INVOICE_FIELDS = ("xzsl", "xzje", "zje", "qd", "zd", "r1", "xzrq", "sl", "nlsl", "mx")


async def async_setup(hass: HomeAssistant, config):
    """集成初始化入口。

    除初始化数据外，还负责把随集成分发的前端卡片（www/jinan-water-card.js）
    自动注册到 HA：注册 HTTP 静态路径 + 写入 Lovelace 资源表。
    这样用户装完集成重启后就能直接用卡片，不用再手工复制 js、手工添加资源 URL。
    """
    hass.data.setdefault(DOMAIN, {})

    try:
        await async_setup_card(hass)
    except Exception as error:  # 卡片注册失败不应影响集成本体可用
        _LOGGER.warning("注册前端卡片资源失败（不影响集成本体）: %s", error)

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
    hass.services.async_register(DOMAIN, SERVICE_REFRESH_DATA, refresh)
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
        _LOGGER.warning("移除前端卡片资源失败: %s", error)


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
        self.history = DailyHistoryStore(hass)
        self._synced = {}
        # 最近一次成功同步的时间（UTC，带时区），供「上次同步时间」传感器读取。
        # 自行记录而不依赖 HA 内部属性（不同 HA 版本该属性所在位置不同）。
        self.last_sync_time = None
        # 「集成状态」诊断实体所需：本轮各接口失败记录 + 最近一次全量成功/任意失败时间
        self.api_failures = []
        self.last_full_success_time = None
        self.last_any_failure_time = None
        _LOGGER.info("协调器初始化完成")

    def async_update_listeners(self):
        """通知所有监听者更新。"""
        _LOGGER.info("通知 %d 个监听者更新", len(self._listeners))
        super().async_update_listeners()

    async def async_update_data(self):
        """数据更新方法（编排各接口数据，组装为按户号索引的合并字典）。"""
        data = self.entry.data
        phone_num = data[CONF_PHONE_NUM]
        selected_gs = data.get(CONF_SELECTED_GS, [])

        try:
            # 每轮更新开始前清空上一轮的接口失败记录，保证状态只反映本轮结果
            self.api.failures.clear()
            # 步骤 1: 获取账户级数据
            account_list = await self.api.fetch_account_list(phone_num)

            # 步骤 2: 过滤出用户选择的户号
            account_data = {}
            for item in account_list:
                gs = item.get("gs")
                if gs in selected_gs:
                    account_data[gs] = item

            today = dt_util.now(JINAN).date()
            merged_data = {}
            for gs in selected_gs:
                account = account_data.get(gs, {})
                merged = merged_data[gs] = dict(account)
                invoices = await self.api.fetch_invoice_list(gs)
                previous = (self.data or {}).get(gs, {})
                if invoices is None:
                    # 查询失败不能当成没有账单，否则会把已结算的水费改写为估算值。
                    for key in (
                        *INVOICE_FIELDS,
                        ORDER_DETAIL_KEY,
                        "tariff",
                        "daily_cost",
                    ):
                        if key in previous:
                            merged[key] = previous[key]
                else:
                    if invoices:
                        merged.update(
                            {
                                k: invoices[0][k]
                                for k in INVOICE_FIELDS
                                if k in invoices[0]
                            }
                        )
                    merged[ORDER_DETAIL_KEY] = self.api.transform_invoice_records(
                        invoices
                    )

                # 启动时覆盖本地保留期。平时重查最近 30 天，长时间断网则向前延伸。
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
                    records = await self.history.async_merge(gs, records)
                except Exception:
                    _LOGGER.exception("户号 %s 日用水历史合并失败", gs)
                    merged[YIBIAO_DATA_KEY] = records
                    continue
                merged[YIBIAO_DATA_KEY] = records
                days = daily_usage(records, today)
                if invoices:
                    try:
                        estimates = estimate_usage(invoices, records, days, today)
                        days.update(estimates)
                        merged["estimated_usage"] = estimates
                    except Exception:
                        _LOGGER.exception("户号 %s 补算已出账日用水失败", gs)
                merged["daily_usage"] = days
                try:
                    await async_import_usage(self.hass, gs, days, self._synced)
                except Exception:
                    _LOGGER.exception("户号 %s 导入每日用水统计失败", gs)
                if invoices is None:
                    continue
                try:
                    info, costs = calculate(
                        account, invoices, days, plan_for(data, gs, today), today
                    )
                    merged["tariff"] = info
                    merged["daily_cost"] = costs
                    await async_import_cost(self.hass, gs, costs, self._synced)
                except Exception:
                    _LOGGER.exception("户号 %s 计算或导入水费失败", gs)

            # 汇总本轮各接口调用结果，供「集成状态」诊断实体使用
            self.api_failures = list(self.api.failures)
            current_time = dt_util.utcnow()
            if self.api_failures:
                self.last_any_failure_time = current_time
            else:
                self.last_full_success_time = current_time
            self.last_sync_time = current_time
            return merged_data

        except UpdateFailed:
            # 未知异常导致整体失败：仍把已记录的接口失败同步给状态实体
            self.api_failures = list(self.api.failures)
            raise
        except Exception as error:
            self.api_failures = list(self.api.failures)
            raise UpdateFailed(f"获取水务数据时出错: {error}")
