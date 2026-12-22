"""济南水务 Home Assistant 集成 - API 客户端模块

本模块封装所有济南水务后端接口的认证、HTTP 请求与原始数据清洗（字段重命名/筛选）。
__init__.py 中的协调器只负责编排数据流，不再直接处理 HTTP 细节，可读性、可测试性更好。
"""

import json
import logging
import traceback
import urllib.parse

from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.update_coordinator import UpdateFailed
from homeassistant.util import dt as dt_util

from .const import (
    API_BASE_URL,
    API_ENDPOINT,
    API_ENDPOINT_FAPIAO,
    APPLICATION_ID,
    CONF_OPENID,
    CONF_UNIONID,
    API_ENDPOINT_GetDataList,
    API_ENDPOINT_GetYiBiaoInfo,
)

_LOGGER = logging.getLogger(__name__)

# ============================================================
# 账单实体只暴露卡片展示所需的字段。
INVOICE_FIELD_MAP = {
    "id": "id",
    "r1": "read_date",
    "smDate": "bill_month",
    "sl": "used_current",
    "zje": "total_amount",
    "qd": "read_last",
    "zd": "read_current",
    "sljs": "person_base",
    "yyzd": "pay_channel",
    "jffs": "pay_type",
}
INVOICE_MX_FIELD_MAP = {
    "xmmc": "name",
    "xmsl": "total",
    "xmdj": "unit_price",
    "xmje": "amount",
}


def _transform_invoice_record(raw):
    result = {dst: raw[src] for src, dst in INVOICE_FIELD_MAP.items() if src in raw}
    paid_at = raw.get("xzrq")
    if paid_at == "0001-01-01T00:00:00":
        paid_at = None
    result["write_off_time"] = paid_at
    result["unpaid"] = not paid_at and not raw.get("xzbz")
    result["detail"] = [
        {dst: item[src] for src, dst in INVOICE_MX_FIELD_MAP.items() if src in item}
        for item in raw.get("mx") or []
    ]
    return result


class JinanWaterApi:
    """济南水务 API 客户端。

    封装认证头构造、HTTP 请求发送、以及各业务接口的调用与原始数据解析。
    协调器持有一个该实例，编排数据流时直接调用对应方法。
    """

    def __init__(self, hass, data):
        self.hass = hass
        self.data = data
        # 接口调用失败记录（供「集成状态」诊断实体读取）。每次协调器更新前会被清空。
        self.failures = []

    def record_failure(self, interface, gs, error):
        """只保留诊断所需的错误类型，不保存请求内容或服务端原文。"""
        # aiohttp 的异常文本可能包含带手机号的 URL，只记录类型、状态码和堆栈。
        _LOGGER.error(
            "水务同步步骤 %s 失败 (%s, HTTP %s)\n%s",
            interface,
            type(error).__name__,
            getattr(error, "status", None),
            "".join(traceback.format_tb(error.__traceback__)),
        )
        self.failures.append(
            {
                "interface": interface,
                "gs": gs,
                "error": type(error).__name__,
                "time": dt_util.utcnow(),
            }
        )

    def _get_auth_headers(self):
        """构造通用的 API 认证请求头。"""
        user_info = {"ApplicationId": APPLICATION_ID}
        return {
            "openid": self.data[CONF_OPENID],
            "unionid": self.data[CONF_UNIONID],
            "cookie": f"UserInfo={urllib.parse.quote(json.dumps(user_info))}",
            "Content-Type": "application/json",
        }

    async def _call_api(self, url, body="{}"):
        """发送请求，不把认证信息附加到异常对象。"""
        session = async_get_clientsession(self.hass)
        async with session.post(
            url, headers=self._get_auth_headers(), data=body
        ) as response:
            if response.status != 200:
                response.raise_for_status()
                raise UpdateFailed(f"水务接口返回意外状态码 {response.status}")
            result = await response.json()
            if not (result.get("state") or result.get("State")):
                raise UpdateFailed("水务接口返回失败状态")
            return result

    async def get_bound_accounts(self, phone_num):
        """配置时将请求错误交给表单处理。"""
        url = f"{API_BASE_URL}{API_ENDPOINT}?PhoneNum={phone_num}"
        result = await self._call_api(url)
        return result.get("data") or []

    async def fetch_account_list(self, phone_num):
        """同步时记录账户查询失败，继续查询各户号的水量和账单。"""
        try:
            return await self.get_bound_accounts(phone_num)
        except Exception as error:
            self.record_failure("account_list", None, error)
            return []

    async def fetch_invoice_list(self, gs):
        """获取单个户号的账单级数据（全部记录，供历史账单传感器使用）。

        失败返回 None，区分查询失败和成功获取空账单。
        """
        url = f"{API_BASE_URL}{API_ENDPOINT_FAPIAO}?GS={gs}"
        try:
            result = await self._call_api(url)
            invoices = result.get("data")
            if not isinstance(invoices, list):
                raise UpdateFailed("账单接口未返回列表")
            return invoices
        except Exception as error:
            self.record_failure("invoice_list", gs, error)
            return None

    async def fetch_yibiao_data(self, gs, start, end):
        """获取指定户号的实时仪表日用水数据。

        流程：
        1. 调用 GetYiBiaoInfo 取得 jsonData（字符串化 JSON 数组，含各数据文件标识）；
        2. 取出 InfoName 为 YibiaoSLInfo 的项；
        3. 以其作为 body 调用 GetDataList，返回 data（字符串化 JSON 数组，即日用水记录）。

        失败时记录诊断信息并返回空列表。
        """
        try:
            yibiao_body = {
                "WhereList": [
                    {
                        "WhereName": "GS",
                        "Comparison": 0,
                        "Value": gs,
                        "GroupName": "Group1",
                    }
                ],
                "Index": 0,
                "PageRecordCount": 3000,
                "isPage": False,
                "OrderBy": [""],
                "KaiShiRQ": start.isoformat(),
                "JieShuRQ": end.isoformat(),
                "SumColunms": ["LiuLiang"],
                "GroupBy": [""],
                "PageToken": "",
            }

            yibiao_url = f"{API_BASE_URL}{API_ENDPOINT_GetYiBiaoInfo}"
            yibiao_body_str = json.dumps(yibiao_body, ensure_ascii=False)
            yibiao_result = await self._call_api(yibiao_url, yibiao_body_str)

            json_data = yibiao_result.get("jsonData")
            if not json_data:
                return []
            if isinstance(json_data, str):
                json_data = json.loads(json_data)
            if not isinstance(json_data, list):
                raise UpdateFailed("仪表文件清单格式错误")

            yibiao_info = next(
                (x for x in json_data if x.get("InfoName") == "YibiaoSLInfo"), None
            )
            if not yibiao_info:
                return []

            data_list_url = f"{API_BASE_URL}{API_ENDPOINT_GetDataList}"
            yibiao_info_str = json.dumps(yibiao_info, ensure_ascii=False)
            data_result = await self._call_api(data_list_url, yibiao_info_str)

            data = data_result.get("data")
            if not data:
                return []
            if isinstance(data, str):
                data = json.loads(data)
            if not isinstance(data, list):
                raise UpdateFailed("日用水记录格式错误")

            return data
        except Exception as error:
            self.record_failure("yibiao_data", gs, error)
            return []

    def transform_invoice_records(self, records):
        """将原始账单记录列表筛选/重命名后返回（供历史账单传感器使用）。"""
        return [_transform_invoice_record(rec) for rec in records]
