"""济南水务 Home Assistant 集成 - API 客户端模块

本模块封装所有济南水务后端接口的认证、HTTP 请求与原始数据清洗（字段重命名/筛选）。
__init__.py 中的协调器只负责编排数据流，不再直接处理 HTTP 细节，可读性、可测试性更好。
"""

import json
import logging
import traceback
import urllib.parse
from datetime import datetime
from zoneinfo import ZoneInfo

from dateutil.relativedelta import relativedelta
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
    CONF_USER_NAME,
    API_ENDPOINT_GetDataList,
    API_ENDPOINT_GetYiBiaoInfo,
)

_LOGGER = logging.getLogger(__name__)

# ============================================================
# 发票（账单）记录字段映射：原字段 -> 新字段（按需求.md 重命名）
# 仅保留下方列出的字段，其余字段（如 b2/bl/zq/bc/fph）会被过滤掉
# ============================================================
INVOICE_FIELD_MAP = {
    "id": "id",                       # 账单记录唯一 ID
    "gs": "gs",                       # 户号
    "bm": "meter_number",             # 原 bm=水表编号（避免与 number 序号混淆）
    "hm": "username",                 # 户名
    "mp": "address",                  # 用水地址
    "jtbz": "is_tiered_price",        # 是否阶梯水价（true/false）
    "sljs": "person_base",            # 人口基数（阶梯水价核算用）
    "dj": "unit_price",               # 水价（元/m³）
    "r1": "read_date",                # 抄表日期（按日统计，保留接口原始值）
    "xzbz": "write_off_num",          # 销账编号
    "xzrq": "write_off_time",         # 销账时间（原 write_off_date；实为时间格式，保留原始值）
    "fpje": "invoice_amount",         # 发票金额（元）
    "wyj": "penalty_fee",             # 违约金（元）
    "xzsl": "write_off_usage",        # 销账水量（m³）（原 xzsl，修正 useage->usage 拼写）
    "xzje": "write_off_amount",       # 销账金额（元）
    "zje": "total_amount",            # 总金额（元）
    "dzfplqrq": "invoice_apply_time", # 发票领取时间（原 invoice_apply_date；保留接口原始值）
    "dzfpzt": "invoice_status",       # 发票状态（如：未开票）
    "ysjlzt": "status",               # 用水记录状态（如：YH=已核）
    "fplx": "invoice_type",           # 发票类型（如：增值税普通电子发票）
    "jffs": "pay_type",               # 缴费方式
    "yyzd": "pay_channel",            # 缴费渠道
    "dzfpdm": "invoice_code",         # 电子发票代码
    "dzfphm": "invoice_num",          # 电子发票号码
    "dzfpjym": "invoice_check_code",  # 电子发票校验码
    "dzfpsqdm": "invoice_apply_code", # 电子发票申请代码
    "fpsqlsh": "invoice_pipeline_num",# 发票申请流水号
    "scye": "balance_last",           # 上期余额（元）
    "bcye": "balance_current",        # 本期余额（元）
    "qd": "read_last",                # 上次表数（m³）
    "zd": "read_current",             # 本次表数（m³）
    "sl": "used_current",             # 本期用水量（m³）
    "smDate": "bill_month",           # 账单月份（如：2026-09）
    "nlsl": "nlsl",                   # TODO: 年累计用水量字段待确认（当前 nlsl 实际并非年累计水量），确认后启用 WaterYearlyUsageSensor 取值
    "yue": "balance",                 # 账户余额（元）
}


# 明细(mx)字段映射：原字段 -> 新字段（费用明细的每一条子项）
INVOICE_MX_FIELD_MAP = {
    "hh": "index",         # 明细序号
    "xmmc": "name",        # 费用项目名称（如：一阶基本水费 / 水资源费 / 污水处理费）
    "dw": "unit",          # 计量单位（如：立方米）
    "xmsl": "total",       # 数量（用量）
    "xmdj": "unit_price",  # 单价（元）
    "xmje": "amount",      # 金额（元）
}


def _transform_invoice_record(raw):
    """将单条原始账单记录筛选并重命名为对外暴露的结构（list[dict] 的元素）。"""
    result = {}
    for src, dst in INVOICE_FIELD_MAP.items():
        if src not in raw:
            continue
        result[dst] = raw[src]

    mx = raw.get("mx")
    if isinstance(mx, list):
        result["detail"] = [
            {dst: item.get(src) for src, dst in INVOICE_MX_FIELD_MAP.items() if src in item}
            for item in mx
        ]
    return result


class JinanWaterApi:
    """济南水务 API 客户端。

    封装认证头构造、HTTP 请求发送、以及各业务接口的调用与原始数据解析。
    协调器持有一个该实例，编排数据流时直接调用对应方法。
    """

    def __init__(self, hass, entry):
        self.hass = hass
        self.entry = entry
        # 接口调用失败记录（供「集成状态」诊断实体读取）。每次协调器更新前会被清空。
        self.failures = []

    def _record_failure(self, interface, gs, error):
        """只保留诊断所需的错误类型，不保存请求内容或服务端原文。"""
        # aiohttp 的异常文本可能包含带手机号的 URL，只记录类型、状态码和堆栈。
        _LOGGER.error(
            "水务接口 %s 请求失败 (%s, HTTP %s)\n%s",
            interface, type(error).__name__, getattr(error, "status", None),
            "".join(traceback.format_tb(error.__traceback__)),
        )
        self.failures.append({
            "interface": interface,
            "gs": gs,
            "error": type(error).__name__,
            "time": dt_util.utcnow(),
        })

    def _get_auth_headers(self):
        """构造通用的 API 认证请求头。"""
        data = self.entry.data
        openid = data[CONF_OPENID]
        unionid = data[CONF_UNIONID]
        user_name = data[CONF_USER_NAME]

        user_info = {"UserName": user_name, "ApplicationId": APPLICATION_ID}
        cookie_value = f"UserInfo={urllib.parse.quote(json.dumps(user_info))}"
        # 经测试这样传参也是可以的，cookie_value="UserInfo={}"
        return {
            "openid": openid,
            "unionid": unionid,
            "cookie": cookie_value,
            "Content-Type": "application/json",
        }

    async def _call_api(self, url, body="{}"):
        """发送请求，不把认证信息附加到异常对象。"""
        session = async_get_clientsession(self.hass)
        async with session.post(url, headers=self._get_auth_headers(), data=body) as response:
            if response.status != 200:
                response.raise_for_status()
                raise UpdateFailed(f"水务接口返回意外状态码 {response.status}")
            result = await response.json()
            if not (result.get("state") or result.get("State")):
                raise UpdateFailed("水务接口返回失败状态")
            return result

    async def fetch_account_list(self, phone_num):
        """获取账户级数据（用户绑定的所有户号信息）。

        失败不再整体抛出 UpdateFailed（否则所有实体会变 unavailable）；改为记录失败、
        返回空列表，由「集成状态」实体汇总展示。
        """
        url = f"{API_BASE_URL}{API_ENDPOINT}?PhoneNum={phone_num}"
        try:
            result = await self._call_api(url)
            return result.get("data") or []
        except Exception as error:
            self._record_failure("account_list", None, error)
            return []

    async def fetch_invoice_list(self, gs):
        """获取单个户号的账单级数据（全部记录，供订单详情传感器使用）。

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
            self._record_failure("invoice_list", gs, error)
            return None

    async def fetch_yibiao_data(self, gs):
        """获取指定户号的实时仪表日用水数据。

        流程：
        1. 调用 GetYiBiaoInfo 取得 jsonData（字符串化 JSON 数组，含各数据文件标识）；
        2. 取出 InfoName 为 YibiaoSLInfo 的项；
        3. 以其作为 body 调用 GetDataList，返回 data（字符串化 JSON 数组，即日用水记录）。

        失败返回空列表并打 warning。
        """
        try:
            today = datetime.now(ZoneInfo("Asia/Shanghai"))
            month_ago = today - relativedelta(months=1)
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
                "KaiShiRQ": month_ago.strftime("%Y-%m-%d"),
                "JieShuRQ": today.strftime("%Y-%m-%d"),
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
                return []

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
                return []

            return data
        except Exception as error:
            self._record_failure("yibiao_data", gs, error)
            return []

    def transform_invoice_records(self, records):
        """将原始账单记录列表筛选/重命名后返回（供订单详情传感器使用）。"""
        return [_transform_invoice_record(rec) for rec in records]
