"""
济南水务 Home Assistant 集成 - 传感器平台模块
"""

from datetime import datetime, timedelta

from homeassistant.components.sensor import SensorEntity, SensorDeviceClass
from homeassistant.const import UnitOfVolume
from homeassistant.helpers.entity import EntityCategory
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN, CONF_SELECTED_GS, YIBIAO_DATA_KEY, ORDER_DETAIL_KEY
from .helpers import build_device_info
from .water_statistics import JINAN


async def async_setup_entry(hass, entry, async_add_entities):
    """传感器平台设置入口。"""
    coordinator = hass.data[DOMAIN][entry.entry_id]
    sensors = (
        BalanceSensor,
        AddressSensor,
        UserNameSensor,
        CustomerRepSensor,
        CustomerRepPhoneSensor,
        PendingFeeSensor,
        PenaltyFeeSensor,
        UsageSensor,
        YearlyUsageSensor,
        TariffSensor,
        TierSensor,
        MarginalPriceSensor,
        RemainingSensor,
        UnbilledSensor,
        CurrentFeeSensor,
        MeterReadingStartSensor,
        MeterReadingEndSensor,
        MeterDateSensor,
        PaymentDateSensor,
        UsageDetailSensor,
        YesterdayUsageSensor,
        YesterdayMeterSensor,
        LatestReadingDate,
        OrderDetailSensor,
        RefreshTimeSensor,
        IntegrationStatusSensor,
    )
    async_add_entities(
        [
            cls(coordinator, entry, gs)
            for gs in entry.data[CONF_SELECTED_GS]
            for cls in sensors
        ]
    )


class JinanWaterBaseSensor(CoordinatorEntity, SensorEntity):
    """济南水务传感器基类。"""

    _sensor_key = None

    def __init__(self, coordinator, entry, gs):
        self._gs = gs

        # 在 super().__init__() 之前设置 entity_id 和 unique_id
        object.__setattr__(
            self, "entity_id", f"sensor.{DOMAIN}_{self._sensor_key}_{gs}"
        )
        object.__setattr__(self, "_attr_unique_id", f"{DOMAIN}_{self._sensor_key}_{gs}")

        self._attr_device_info = build_device_info(entry, gs)
        super().__init__(coordinator)

    @property
    def gs_data(self):
        """获取当前户号的合并数据。"""
        data = self.coordinator.data or {}
        return data.get(self._gs, {})


class BalanceSensor(JinanWaterBaseSensor):
    _sensor_key = "balance"
    _attr_name = "水费余额"
    _attr_icon = "mdi:wallet-outline"
    _attr_native_unit_of_measurement = "元"

    @property
    def native_value(self):
        return self.gs_data.get("yue")


class AddressSensor(JinanWaterBaseSensor):
    _attr_entity_registry_enabled_default = False
    _sensor_key = "address"
    _attr_name = "用水地址"
    _attr_icon = "mdi:map-marker-outline"

    @property
    def native_value(self):
        return self.gs_data.get("mp")


class UserNameSensor(JinanWaterBaseSensor):
    _attr_entity_registry_enabled_default = False
    _sensor_key = "username"
    _attr_name = "户名"
    _attr_icon = "mdi:account-outline"

    @property
    def native_value(self):
        return self.gs_data.get("hm")


class CustomerRepSensor(JinanWaterBaseSensor):
    _attr_entity_registry_enabled_default = False
    _sensor_key = "customer_rep"
    _attr_name = "客户代表"
    _attr_icon = "mdi:account-tie"

    @property
    def native_value(self):
        return self.gs_data.get("keHuDaiBiao")


class CustomerRepPhoneSensor(JinanWaterBaseSensor):
    _attr_entity_registry_enabled_default = False
    _sensor_key = "customer_rep_phone"
    _attr_name = "客户代表电话"
    _attr_icon = "mdi:phone-outline"

    @property
    def native_value(self):
        """返回客户代表电话（keHuDaiBiaoDH）。"""
        return self.gs_data.get("keHuDaiBiaoDH")


class PendingFeeSensor(JinanWaterBaseSensor):
    _sensor_key = "pending_fee"
    _attr_name = "欠费金额"
    _attr_icon = "mdi:alert-circle-outline"
    _attr_native_unit_of_measurement = "元"

    @property
    def native_value(self):
        return self.gs_data.get("qfje")


class PenaltyFeeSensor(JinanWaterBaseSensor):
    _sensor_key = "penalty_fee"
    _attr_name = "违约金"
    _attr_icon = "mdi:gavel"
    _attr_native_unit_of_measurement = "元"

    @property
    def native_value(self):
        return self.gs_data.get("wyj")


# ============================================================
# 账单级传感器
# ============================================================


class UsageSensor(JinanWaterBaseSensor):
    _sensor_key = "usage"
    _attr_name = "最近账单用水量"
    _attr_icon = "mdi:water"
    _attr_native_unit_of_measurement = UnitOfVolume.CUBIC_METERS

    @property
    def native_value(self):
        data = self.gs_data
        return data.get("sl")


class TariffSensor(JinanWaterBaseSensor):
    _sensor_key = "tariff"
    _attr_name = "水价方案"

    @property
    def native_value(self):
        return self.gs_data.get("tariff", {}).get("plan")

    @property
    def extra_state_attributes(self):
        return self.gs_data.get("tariff", {})


class TariffValueSensor(JinanWaterBaseSensor):
    @property
    def native_value(self):
        return self.gs_data.get("tariff", {}).get(self._sensor_key)


class TierSensor(TariffValueSensor):
    _sensor_key = "tier"
    _attr_name = "当前水价档位"


class MarginalPriceSensor(TariffValueSensor):
    _sensor_key = "price"
    _attr_name = "当前水价"
    _attr_native_unit_of_measurement = "元/m³"


class RemainingSensor(TariffValueSensor):
    _sensor_key = "remaining"
    _attr_name = "本档剩余水量"
    _attr_native_unit_of_measurement = UnitOfVolume.CUBIC_METERS


class UnbilledSensor(TariffValueSensor):
    _sensor_key = "unbilled"
    _attr_name = "预计未出账水费"
    _attr_native_unit_of_measurement = "CNY"
    _attr_device_class = SensorDeviceClass.MONETARY


class YearlyUsageSensor(JinanWaterBaseSensor):
    """汇总本年已有的完整日，并注明缺失天数。"""

    _sensor_key = "yearly_usage"
    _attr_name = "年累计用水量"
    _attr_icon = "mdi:chart-areaspline"
    _attr_native_unit_of_measurement = UnitOfVolume.CUBIC_METERS

    @property
    def native_value(self):
        return self.gs_data.get("tariff", {}).get("annual")

    def _year_days(self):
        year = datetime.now(JINAN).year
        return {
            day: amount
            for day, amount in self.gs_data.get("daily_usage", {}).items()
            if day.year == year
        }

    @property
    def extra_state_attributes(self):
        today = datetime.now(JINAN).date()
        count = len(self._year_days())
        return {
            "complete": self.gs_data.get("tariff", {}).get("complete", False),
            "recorded_days": count,
            "missing_days": (today - today.replace(month=1, day=1)).days - count,
        }


class CurrentFeeSensor(JinanWaterBaseSensor):
    _sensor_key = "current_fee"
    _attr_name = "最近账单水费"
    _attr_icon = "mdi:receipt-text-outline"
    _attr_native_unit_of_measurement = "元"

    @property
    def native_value(self):
        data = self.gs_data
        return data.get("zje")

    @property
    def extra_state_attributes(self):
        bills = self.gs_data.get(ORDER_DETAIL_KEY)
        return {"明细": bills[0]["detail"]} if bills else {}


class MeterReadingStartSensor(JinanWaterBaseSensor):
    _sensor_key = "order_meter_reading_start"
    _attr_name = "账单起始表读数"
    _attr_icon = "mdi:gauge-low"
    _attr_native_unit_of_measurement = UnitOfVolume.CUBIC_METERS

    @property
    def native_value(self):
        return self.gs_data.get("qd")


class MeterReadingEndSensor(JinanWaterBaseSensor):
    _sensor_key = "order_meter_reading_end"
    _attr_name = "账单截止表读数"
    _attr_icon = "mdi:gauge"
    _attr_native_unit_of_measurement = UnitOfVolume.CUBIC_METERS

    @property
    def native_value(self):
        return self.gs_data.get("zd")


class MeterDateSensor(JinanWaterBaseSensor):
    _sensor_key = "order_meter_date"
    _attr_name = "账单抄表日期"
    _attr_icon = "mdi:calendar-clock"

    @property
    def native_value(self):
        value = self.gs_data.get("r1")
        return value[:10] if value else None


class PaymentDateSensor(JinanWaterBaseSensor):
    _sensor_key = "order_payment_date"
    _attr_name = "账单缴费时间"
    _attr_icon = "mdi:cash-check"

    @property
    def native_value(self):
        bills = self.gs_data.get(ORDER_DETAIL_KEY)
        if not bills:
            return None
        bill = bills[0]
        if bill["unpaid"]:
            return "未缴费"
        value = bill.get("write_off_time")
        return value[:19].replace("T", " ") if value else None


class UsageDetailSensor(JinanWaterBaseSensor):
    """仅把已结束自然日送到卡片，不把整条曲线写入 Recorder。"""

    _unrecorded_attributes = frozenset({"graph"})
    _sensor_key = "usage_detail"
    _attr_name = "每日用水记录"
    _attr_icon = "mdi:chart-line"
    _attr_native_unit_of_measurement = "天"

    @property
    def native_value(self):
        return (
            len(self.gs_data["daily_usage"]) if "daily_usage" in self.gs_data else None
        )

    @property
    def extra_state_attributes(self):
        data = self.gs_data
        records = {r["date"]: r for r in data.get(YIBIAO_DATA_KEY, [])}
        costs = data.get("daily_cost", {})
        estimated = data.get("estimated_usage", {})
        graph = []
        for day, amount in sorted(data.get("daily_usage", {}).items()):
            key = day.isoformat()
            row = {"date": key, "value": float(amount), "cost": costs.get(key)}
            if day in estimated:
                row["estimated"] = True
            else:
                record = records[key]
                row.update(ZhiDu=record.get("ZhiDu"), value3=record.get("value3"))
            graph.append(row)
        return {"graph": graph}


class YesterdayUsageSensor(JinanWaterBaseSensor):
    _sensor_key = "usage_yesterday"
    _attr_name = "昨日用水量"
    _attr_icon = "mdi:water-outline"
    _attr_native_unit_of_measurement = UnitOfVolume.CUBIC_METERS

    @property
    def native_value(self):
        yesterday = datetime.now(JINAN).date() - timedelta(days=1)
        return self.gs_data.get("daily_usage", {}).get(yesterday)


class YesterdayMeterSensor(JinanWaterBaseSensor):
    _sensor_key = "meter_yesterday"
    _attr_name = "昨日表读数"
    _attr_icon = "mdi:gauge"
    _attr_native_unit_of_measurement = UnitOfVolume.CUBIC_METERS

    @property
    def native_value(self):
        yesterday = (datetime.now(JINAN).date() - timedelta(days=1)).isoformat()
        return next(
            (
                r.get("ZhiDu")
                for r in reversed(self.gs_data.get(YIBIAO_DATA_KEY, []))
                if r["date"] == yesterday
            ),
            None,
        )


class LatestReadingDate(JinanWaterBaseSensor):
    _sensor_key = "latest_meter_date"
    _attr_name = "最新数据日期"
    _attr_device_class = SensorDeviceClass.DATE

    @property
    def native_value(self):
        return max(self.gs_data.get("daily_usage", {}), default=None)


class OrderDetailSensor(JinanWaterBaseSensor):
    _unrecorded_attributes = frozenset({"graph"})
    _sensor_key = "order_detail"
    _attr_name = "历史账单"
    _attr_icon = "mdi:file-document-outline"
    _attr_native_unit_of_measurement = "期"

    @property
    def native_value(self):
        bills = self.gs_data.get(ORDER_DETAIL_KEY)
        return len(bills) if bills is not None else None

    @property
    def extra_state_attributes(self):
        return {"graph": self.gs_data.get(ORDER_DETAIL_KEY, [])}


class RefreshTimeSensor(JinanWaterBaseSensor):
    """上次同步时间传感器：展示该户号最近一次同步的时间（自动同步或手动刷新均会更新）。"""

    _sensor_key = "refresh_time"
    _attr_name = "上次同步时间"
    _attr_icon = "mdi:clock-check"
    _attr_device_class = SensorDeviceClass.TIMESTAMP
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    @property
    def native_value(self):
        return self.gs_data.get("last_sync_time")


class IntegrationStatusSensor(JinanWaterBaseSensor):
    _sensor_key = "integration_status"
    _attr_name = "集成状态"
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    @property
    def native_value(self):
        return "异常" if self.gs_data.get("failures") else "正常"

    @property
    def icon(self):
        return "mdi:check-circle" if self.native_value == "正常" else "mdi:alert-circle"

    @property
    def extra_state_attributes(self):
        data = self.gs_data
        return {
            "last_success_time": data.get("last_success_time"),
            "last_failure_time": data.get("last_failure_time"),
            "failed_steps": [f["interface"] for f in data.get("failures", [])],
            "failed_details": data.get("failures", []),
        }
