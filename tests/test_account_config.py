"""验证登录表单及水务请求只使用三项账号信息。"""

import asyncio
import json
from types import SimpleNamespace
from unittest.mock import Mock, patch
from urllib.parse import unquote

from custom_components.jinan_water.api import JinanWaterApi
from custom_components.jinan_water.config_flow import (
    JinanWaterConfigFlow,
    JinanWaterOptionsFlow,
)
from custom_components.jinan_water.const import APPLICATION_ID

ACCOUNT = {"openid": "test-open", "unionid": "test-union", "phone_num": "123456"}


def test_account_headers():
    headers = JinanWaterApi(None, ACCOUNT)._get_auth_headers()
    assert headers["openid"] == ACCOUNT["openid"]
    assert headers["unionid"] == ACCOUNT["unionid"]
    assert json.loads(unquote(headers["cookie"].removeprefix("UserInfo="))) == {
        "ApplicationId": APPLICATION_ID
    }


def test_create_and_edit_account():
    async def run():
        entry = SimpleNamespace(data={**ACCOUNT, "selected_gs": ["a"]})
        for flow, step in [
            (JinanWaterConfigFlow(), "user"),
            (JinanWaterOptionsFlow(entry), "account"),
        ]:
            flow.hass = Mock()
            show = getattr(flow, "async_step_" + step)
            form = await show()
            assert set(form["data_schema"].schema) == set(ACCOUNT)
            with patch.object(
                JinanWaterApi, "_call_api", return_value={"data": [{"gs": "a"}]}
            ) as call:
                selection = await show(form["data_schema"](ACCOUNT))
                assert selection["step_id"] == "select_gs"
                assert call.await_args.args[0].endswith("?PhoneNum=123456")
            await flow.async_step_select_gs({"selected_gs": ["a"]})
            result = await flow.async_step_tariff({"plan": "auto"})
            data = (
                result["data"]
                if step == "user"
                else flow.hass.config_entries.async_update_entry.call_args.kwargs[
                    "data"
                ]
            )
            assert data == {**entry.data, "tariffs": {"a": {"plan": "auto"}}}

    asyncio.run(run())
