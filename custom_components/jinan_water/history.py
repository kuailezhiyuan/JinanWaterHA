"""按户号和日期合并水务日记录，同一 HA 实例共用一个 Store。"""

from __future__ import annotations

import asyncio
import logging

from homeassistant.helpers.storage import Store

from .const import STORAGE_KEY, STORAGE_VERSION, MAX_HISTORY_DAYS

_LOGGER = logging.getLogger(__name__)

# 参与「零值保护」的字段：接口若返回 0，而本地已有非 0 值，则保留本地的值
_ZERO_GUARD_FIELDS = ("value", "ZhiDu", "value3")


def normalize_record_date(value):
    """把接口返回的日期规范化为 YYYY-MM-DD。

    接口会返回形如 "2026-09-02 00" 的字符串（末尾带 " 00" 后缀），
    这里统一去掉后缀并截取日期部分；无法识别时返回 None。
    """
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    if text.endswith(" 00"):
        text = text[:-3].strip()
    if len(text) < 10:
        return None
    date_part = text[:10]
    # 简单校验：YYYY-MM-DD
    parts = date_part.split("-")
    if len(parts) != 3 or not all(part.isdigit() for part in parts):
        return None
    return date_part


def _is_zero(value):
    """判断数值是否为 0（None / 非数字 / 0 均视为「空值」）。"""
    if value is None:
        return True
    try:
        return float(value) == 0
    except (TypeError, ValueError):
        _LOGGER.exception("无法解析水表数值，保留已有记录")
        return True


class DailyHistoryStore:
    """日用水历史的本地持久化存储器。

    协调器每次同步时调用 async_merge()：
    传入接口返回的原始记录列表，拿回「本地历史 ∪ 接口数据」的完整记录列表。

    落盘文件（由 Store 管理）：<config>/.storage/jinan_water/daily_history.json
    """

    def __init__(self, hass):
        self.hass = hass
        self._store = Store(hass, STORAGE_VERSION, STORAGE_KEY)
        self._data = None
        self._lock = asyncio.Lock()

    @property
    def path(self):
        """返回历史文件的绝对路径（供日志 / 诊断使用）。"""
        return self.hass.config.path(".storage", STORAGE_KEY)

    async def async_load(self):
        """读取存储内容（首次调用时从磁盘加载，之后走内存缓存）。"""
        if self._data is None:
            loaded = await self._store.async_load()
            self._data = loaded if isinstance(loaded, dict) else {}
        return self._data

    async def async_merge(self, gs, records, today):
        """把接口返回的日用水记录并入本地历史。

        :param gs: 户号
        :param records: 接口返回的原始日用水记录列表（可能为空）
        :return: 合并后的完整记录列表，按日期升序排列
        """
        async with self._lock:
            data = await self.async_load()

            bucket = data.get(gs)
            if not isinstance(bucket, dict):
                bucket = {}
                data[gs] = bucket

            changed = False

            # 未结束的自然日不落盘，防止次日断网时把临时值当成最终读数。
            cutoff = today.isoformat()
            for record in records:
                if not isinstance(record, dict):
                    continue
                key = normalize_record_date(record.get("date"))
                if not key or key >= cutoff:
                    continue

                item = {
                    "date": key,
                    **{k: record[k] for k in _ZERO_GUARD_FIELDS if k in record},
                }
                previous = bucket.get(key)

                if previous is None:
                    bucket[key] = item
                    changed = True
                    continue

                # 零值保护：接口返回 0 时不覆盖本地已有的非 0 值
                for field in _ZERO_GUARD_FIELDS:
                    if _is_zero(item.get(field)) and not _is_zero(previous.get(field)):
                        item[field] = previous.get(field)

                if item != previous:
                    bucket[key] = item
                    changed = True

            # 裁剪超期记录（按日期保留最新的 MAX_HISTORY_DAYS 条）
            if len(bucket) > MAX_HISTORY_DAYS:
                for stale_key in sorted(bucket)[:-MAX_HISTORY_DAYS]:
                    bucket.pop(stale_key, None)
                changed = True

            if changed:
                await self._store.async_save(data)
                _LOGGER.debug(
                    "户号 %s 日用水历史已更新并写入 %s，累计 %d 条记录",
                    gs,
                    self.path,
                    len(bucket),
                )

            return [bucket[key] for key in sorted(bucket)]
