"""济南水务 Home Assistant 集成 - 公共辅助函数

集中放置被多个平台（sensor / button）复用的纯函数，避免跨文件复制粘贴。
"""

from .const import DOMAIN


def build_device_info(entry, gs):
    return {
        "identifiers": {(DOMAIN, entry.entry_id, gs)},
        "name": f"济南水务 {gs}",
        "manufacturer": "济南水务集团",
        "model": "智能水表",
    }
