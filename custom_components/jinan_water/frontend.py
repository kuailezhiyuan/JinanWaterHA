"""注册和移除随集成分发的仪表盘卡片。"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant

from .const import (
    CARD_JS_FILENAME,
    CARD_URL_PATH,
    DOMAIN,
)

_LOGGER = logging.getLogger(__name__)

# 随集成分发的卡片目录：custom_components/jinan_water/www/
CARD_DIR = Path(__file__).parent / "www"
CARD_FILE = CARD_DIR / CARD_JS_FILENAME


async def async_setup_card(hass: HomeAssistant) -> None:
    """在 Lovelace 就绪后注册卡片资源（由 __init__.async_setup 调用）。

    启动时 Lovelace 可能还没加载完（自定义集成的 setup 时机不保证），
    所以这里先检查；没就绪就监听 `component_loaded` 事件，并以
    「HA 启动完成」作兜底。
    （注：原先用的 `helpers.start.async_when_setup` 已在 HA 2026.x 被移除，
    现在改用官方事件 + `async_at_started` 组合，语义等价。）
    """
    if _is_lovelace_ready(hass):
        await async_register_card(hass)
        return

    from homeassistant.const import EVENT_COMPONENT_LOADED
    from homeassistant.helpers.start import async_at_started

    done = {"registered": False}
    unsub_loaded: Any = None

    async def _register_once() -> None:
        """注册且只注册一次，先到者赢（component_loaded 或 started 兜底）。"""
        if done["registered"]:
            return
        done["registered"] = True
        if unsub_loaded is not None:
            unsub_loaded()
        await async_register_card(hass)

    async def _on_component_loaded(event: Any) -> None:
        if event.data.get("component") == "lovelace":
            await _register_once()

    unsub_loaded = hass.bus.async_listen(EVENT_COMPONENT_LOADED, _on_component_loaded)

    async def _on_started(_hass: HomeAssistant) -> None:
        # 兜底：极端情况下 Lovelace 没被加载（被 exclude 等），
        # 资源表走不通时 extra_js_url 仍能完成注册
        await _register_once()

    async_at_started(hass, _on_started)
    _LOGGER.debug("Lovelace 尚未加载，已挂起卡片资源注册，等 Lovelace 就绪后执行")


def _is_lovelace_ready(hass: HomeAssistant) -> bool:
    """Lovelace 是否已加载（hass.data 注入或组件已注册都算）。"""
    return "lovelace" in hass.data or "lovelace" in hass.config.components


async def async_register_card(hass: HomeAssistant) -> bool:
    """注册卡片：静态路径 + Lovelace 资源。返回是否至少成功了一种方式。"""
    from homeassistant.loader import async_get_integration

    version = (await async_get_integration(hass, DOMAIN)).version
    # 带版本号：升级后 URL 变化，浏览器会重新拉取而不是用旧缓存
    url = f"{CARD_URL_PATH}?v={version}"

    if not await _async_register_static_paths(hass):
        return False

    if await _async_add_lovelace_resource(hass, url):
        return True

    # 资源表不可用（YAML 模式等）→ 退回官方公开 API
    return _async_add_extra_js_url(hass, url)


# ------------------------------------------------------------------
async def _async_register_static_paths(hass: HomeAssistant) -> bool:
    """把集成自带的卡片挂到 HA 静态路径。"""
    try:
        from homeassistant.components.http import StaticPathConfig

        await hass.http.async_register_static_paths(
            [
                StaticPathConfig(CARD_URL_PATH, str(CARD_FILE), True),
                StaticPathConfig(
                    f"/{DOMAIN}/icon.png",
                    str(CARD_DIR.parent / "brand" / "icon.png"),
                    True,
                ),
            ]
        )
        return True
    except Exception as err:  # noqa: BLE001 - 静态路径失败不应拖垮集成
        _LOGGER.exception("注册卡片静态路径 %s 失败: %s", CARD_URL_PATH, err)
        return False


# ------------------------------------------------------------------
# 4. Lovelace 资源表
# ------------------------------------------------------------------


def _is_card_resource(url: str) -> bool:
    return url.split("?", 1)[0].rstrip("/") == CARD_URL_PATH


def _async_get_resources(hass: HomeAssistant) -> Any | None:
    """YAML 模式下资源表不可写。"""
    lovelace = hass.data.get("lovelace")
    resources = lovelace.resources if lovelace else None
    # 没有 store = 资源表不可写（YAML 模式）
    if resources is None or getattr(resources, "store", None) is None:
        return None
    return resources


async def _async_add_lovelace_resource(hass: HomeAssistant, url: str) -> bool:
    """把卡片 URL 写进 Lovelace 资源表（GUI 模式下用户看到的那张表）。

    返回 False 表示这张表不可用（未加载 / YAML 模式），调用方应改走 extra_js_url。
    """
    resources = _async_get_resources(hass)
    if resources is None:
        _LOGGER.debug(
            "Lovelace 资源表不可用或不可写（YAML 模式），改用 extra_module_url"
        )
        return False

    try:
        if not resources.loaded:
            await resources.async_load()

        matched = [
            item
            for item in resources.async_items()
            if _is_card_resource(item.get("url", ""))
        ]

        if not matched:
            await resources.async_create_item({"res_type": "module", "url": url})
            _LOGGER.info("已自动添加卡片资源：%s", url)
            return True

        # 只保留一条，其余重复项删掉，避免同一张卡片被加载多次
        for item in matched[1:]:
            _LOGGER.info("删除重复的卡片资源：%s", item.get("url"))
            await resources.async_delete_item(item["id"])

        keep = matched[0]
        if keep.get("url") != url:
            _LOGGER.info("更新卡片资源：%s -> %s", keep.get("url"), url)
            await resources.async_update_item(
                keep["id"], {"res_type": "module", "url": url}
            )
        return True
    except Exception as err:  # noqa: BLE001
        _LOGGER.exception("写入 Lovelace 资源表失败，将改用 extra_module_url: %s", err)
        return False


async def async_remove_card(hass: HomeAssistant) -> bool:
    """卸载最后一个条目时移除本集成的卡片资源。"""
    resources = _async_get_resources(hass)
    if resources is None:
        return False

    try:
        if not resources.loaded:
            await resources.async_load()

        matched = [
            item
            for item in resources.async_items()
            if _is_card_resource(item.get("url", ""))
        ]
        for item in matched:
            _LOGGER.info("移除卡片资源：%s", item.get("url"))
            await resources.async_delete_item(item["id"])

        if matched:
            _LOGGER.info("已移除 %d 条卡片资源", len(matched))
        return bool(matched)
    except Exception as err:  # noqa: BLE001
        _LOGGER.exception("移除卡片资源失败（可到「仪表盘 → 资源」手工删除）: %s", err)
        return False


# ------------------------------------------------------------------
# 5. 兜底：frontend 的 extra_module_url（官方公开 API）
# ------------------------------------------------------------------


def _async_add_extra_js_url(hass: HomeAssistant, url: str) -> bool:
    """用 HA 官方公开 API 注册模块，覆盖 YAML 模式等资源表不可写的场景。"""
    try:
        from homeassistant.components.frontend import add_extra_js_url

        add_extra_js_url(hass, url)
        _LOGGER.info("已通过 extra_module_url 注册卡片：%s", url)
        return True
    except Exception as err:  # noqa: BLE001
        _LOGGER.exception("注册卡片前端资源失败，需手工添加资源 %s: %s", url, err)
        return False
