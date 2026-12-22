![济南水务集团](https://raw.githubusercontent.com/kuailezhiyuan/JinanWaterHA/main/custom_components/jinan_water/brand/logo.png)

# 济南水务（JinanWater）

在 Home Assistant 里查看济南水务的每日用水量和水费，按户号接入能源面板。支持一户或多户，无需另装前端卡片。

- **能源面板**　按天查看用水和费用，已出账部分按账单核算，未出账部分按阶梯水价估算。
- **阶梯水价**　支持济南城区、长清区和起步区农村等预设，也可自定义。可用当前阶梯和剩余水量设置提醒。
- **用水日历**　按月查看每天的用量和费用，在曲线图上查看表读数。补算的日期会标注「估算」。
- **历史补录**　每天北京时间 08:00 和 20:00 同步，重启后自动回查水务端可提供的历史记录，最多 730 天。

原项目由 [mingyue5826](https://github.com/mingyue5826/JinanWaterHA) 开发，本分支由 [kuailezhiyuan](https://github.com/kuailezhiyuan/JinanWaterHA) 维护。

## 通过 HACS 快速安装

[![在 HACS 中打开济南水务](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=kuailezhiyuan&repository=JinanWaterHA&category=integration)

已安装 HACS 的用户可点击上方按钮，在 Home Assistant 中确认添加仓库，点击「下载」，完成后重启 Home Assistant。
然后在「设置 → 设备与服务 → 添加集成」中搜索「济南水务」。

如果按钮无法跳转，在 HACS 的「自定义存储库」中添加 `https://github.com/kuailezhiyuan/JinanWaterHA`，类型选择「集成」。

## 手动安装

从本仓库下载 main 分支源码，把 `custom_components/jinan_water` 整个目录复制到
Home Assistant 的 `config/custom_components/`，保留其中的 `www` 目录，重启 Home Assistant。
如已通过 HACS 安装上游版本，请先备份配置，避免后续更新覆盖本分支。

## 实体与刷新

- 「每日用水记录」显示已结束的自然日数量，含标注为估算的日期。「历史账单」显示期数。明细供卡片使用，不在 Recorder 里重复存储。
- 「昨日用水量」和「昨日表读数」取北京时间昨天的数据，缺失时显示未知。「最新数据日期」指最近有记录的完整日。
- 「最近账单用水量」和「最近账单水费」对应账单抄表日期。账单综合单价按金额除以用量计算。「当前水价」是按当前档位继续用水的起始单价。
- 「当前水价档位」和「本档剩余水量」可用于提醒。卡片分开列出本年已出账费用和预计未出账费用。
- 户名、用水地址、客户代表和联系电话默认禁用，可在设备页按需启用。
- 在对应户号的设备页按「刷新数据」只更新该户。自动化使用 `button.press`，目标选择对应户号的刷新按钮。

**升级到 1.4**　已移除 `jinan_water.refresh_data` 和「本期水价」。旧版按生效日期配置的水价不再迁移。
如曾手工添加旧版卡片资源，请删除旧地址。已在能源面板使用下列两项统计的用户无需重新配置。

## 接入能源面板

1. 启用 Recorder，将 HA 时区设为 `Asia/Shanghai`，跟踪费用时将货币设为人民币（`CNY`）。
2. 按下方步骤绑定户号。首次同步后在「设置 → 仪表盘 → 能源」添加用水来源。
3. 用水量选择「济南水务 户号 每日用水量」，对应 `jinan_water:water_户号`。
4. 费用选择使用已有的总费用统计，再选择同一户号的「济南水务 户号 每日水费」，对应 `jinan_water:cost_户号`。
5. 保存后按天查看。多个户号分别添加。旧版曾使用「本期截止表数」的用户请替换该来源，避免重复计量。

这两项是外部长期统计，在能源面板的统计选择器中查找。每天北京时间 08:00 和 20:00 自动同步，也可手动刷新。
集成启动时立即回查近 730 天，与本地历史按日期合并。平时查询近 30 天，长时间断网后自动延长查询范围，最多 730 天。
能补回多少取决于水务端实际保留的日记录。
每天的总量和费用记在济南时间当天 23 时，这个时间不代表实际用水时段。
当天未结束的记录不导入。同步时只对新增或更正的日期查询并更新统计，重启后重新核对历史。
账单查询失败时继续同步水量，保留已有费用统计，待查询恢复后再更新水费。

如果暂时找不到费用统计，可以先保存水量来源。检查「水价方案」和「最新抄表日期」，
确认已有能计价的完整日记录并等待同步。没有连续用量且无法确定当前档位时，集成只导入有依据的费用。

## 缺失日记录怎么补

已出账且有部分日记录的账期，缺一天时用账单总量减去已知用量。缺多天时，优先用缺口前后的表读数确定各段用量，
段内按天均分。读数不足时，将账单剩余用量均分给其余缺失日。整期没有记录、账期边界不明或总量冲突时不强行补齐。

卡片日历和曲线提示会标注「估算」。能源面板包含这些估算，无法单独标注。估算不写入原始读数，水务端补发后自动重算。
已补齐的账期按账单金额分配到分，跨月时各月的分布可能与实际使用情况有差异。

## 按户号设置水价

首次添加时逐户设置，升级后默认自动识别。已有用户可在「设置 → 设备与服务 → 济南水务 → 配置 →
按户号设置水价」中调整，无需重新填写登录信息。

| 方案 | 年度分界（m³） | 各档到户单价（元/m³） |
| --- | --- | --- |
| [济南城区居民](https://yx.jinanwater.cn/shoufeizjj3/data/Files/Images/HB_Notice/water_price/waterprice.jpg) | 144、288 | 4.20、7.00、12.60 |
| [长清区居民](https://yx.jinanwater.cn/shoufeizjj3/data/Files/Images/HB_Notice/water_price/jnwater_cq.jpg) | 180、360 | 3.90、6.10、10.50 |
| [起步区农村，未集中处理污水](https://yx.jinanwater.cn/shoufeizjj3/data/Files/Images/HB_Notice/water_price/jnwater_qbq.jpg) | 144、288 | 2.09、3.12、4.14 |
| [起步区农村，集中处理污水](https://yx.jinanwater.cn/shoufeizjj3/data/Files/Images/HB_Notice/water_price/jnwater_qbq.jpg) | 144、288 | 2.94、3.97、4.99 |

价表随集成发布。城区按[2026 年调价通知](https://jndpc.jinan.gov.cn/col30263/art/2026/art_30263_4789858.html)切换，
此前采用[原到户单价](https://jndpc.jinan.gov.cn/col87407/art/2015/art_87407_4781202.html) 4.20、5.60、9.80 元/m³。

- 自动识别根据阶梯标志、人口基数和首档单价匹配唯一的预设方案。请核对匹配结果。
  无法识别时「水价方案」会提示确认。多人口或特殊合同可选「自定义阶梯水价」，填写两档上限和三个到户单价。
- 非阶梯用户只需填固定单价。每户保存一个方案。
- 年累计以本年抄表账单用量加末次抄表后本年已知的日用量计算。缺日时保留已出账用量，卡片标注「记录不全」。
  未出账费用按日分档估算，跨档日拆分计价。遇到缺日时暂停后续阶梯估算，补齐后恢复。
- 已出账部分从抄表日向前按各档金额和用量分配，缺少分档明细时按该期账单均价分配。后续账单可修正先前估算。
  日费用是分摊或估算结果，实际缴费以水务账单为准。

## 添加设备

1. 打开 **设置** → **设备与服务** → **添加集成**。
2. 搜索 **济南水务**（或 **JinanWater**）并选择。
3. 输入以下信息（见下方「信息获取方式」）。
   - OpenID
   - UnionID
   - 济南水务微信小程序绑定的手机号（无需填写姓名）
4. 勾选要添加的一个或多个 **户号**，依次选择水价方案并保存。

### 信息获取方式

配置信息需要小程序抓包，建议用电脑端微信小程序进行抓包，手机抓包需要root或其他复杂方式

1. 选择适合自己设备的架构和版本下载并安装。[下载链接](https://reqable.com/zh-CN/download/)
2. 启动抓包工具
3. 打开微信小程序，进入济南水务，用微信账号进行登录
4. 在抓包工具中搜索`https://yx.jinanwater.cn/shoufeizjj3/api/WxProgramApi/GetBangDingList`
5. 双击抓包结果，在右侧找到`请求头`
6. 从请求头读取 `openid` 和 `unionid`，从同一请求的网址参数 `PhoneNum` 确认绑定手机号。无需复制 Cookie。

![抓包截图](Reqable.png)

## 使用仪表盘卡片

卡片随集成分发，**重启 HA 后即自动可用**，无需任何手工配置。

1. 验证资源已注册：**设置 → 仪表盘 → 右上角 ⋮ → 资源**，应能看到一条：
   - URL：`/jinan_water/jinan-water-card.js?v=1.4.0`（`?v=` 是集成版本号，升级后会变）
   - 类型：**JavaScript 模块**
2. 在仪表盘里添加卡片，手动填：

   ```yaml
   type: custom:jinan-water-card
   gs: "100001"   # 户号；不填会自动探测
   ```

   可选配置：`title`、`default_panel`、`entities`。

### 它是怎么自动注册的

集成启动时会做两件事（见 `custom_components/jinan_water/frontend.py`）：

| 步骤 | 做法 |
|---|---|
| 暴露 js | 用 HA 的 HTTP 静态路径把 `www/jinan-water-card.js` 挂到 `/jinan_water/jinan-water-card.js` |
| 登记资源 | 把带版本号的 URL 写进 Lovelace 资源表（等价于在「资源」页面手工添加） |

- URL 带 `?v=<版本号>`：升级集成后版本号变化，浏览器会丢弃旧缓存重新拉取。
- **Lovelace 处于 YAML 模式**（`lovelace: mode: yaml`）时资源表不可写，会自动改用 HA 官方的
  `frontend.extra_module_url` 加载卡片，同样不需要手工操作。

### 升级与卸载

**升级**：版本号变化 → 资源 URL 的 `?v=` 跟着变 → 浏览器重新拉取 js。
资源表里**始终只有一条**：旧的那条会被**改写**成新 URL，不会新增第二条。升级后建议 Ctrl+F5。

**卸载**：在 HA 里删除本集成的**最后一个**配置条目时，会自动把卡片资源一并删掉，不留指向 404 的残留。

- 还留着其它配置条目时资源会保留（卡片还要继续用）。
- ⚠️ 若你是用 HACS **直接删文件**、没先在 HA 里删条目：HA 重启后找不到集成代码，这个清理钩子没法执行
  （HA 自身在集成缺失时会跳过 `async_remove_entry`），此时需到「设置 → 仪表盘 → 资源」手动删掉那条
  `/jinan_water/jinan-water-card.js`。**建议先在 HA 里删集成条目，再删文件。**

### 排障

| 现象 | 处理 |
|---|---|
| `Custom element doesn't exist: jinan-water-card` | 浏览器直接访问 `http://<HA地址>/jinan_water/jinan-water-card.js`，能下载到 js 说明静态路径正常；然后 **Ctrl+F5 硬刷新**。仍不行就查日志里 `jinan_water` 是否有「已自动添加卡片资源 / 注册卡片静态路径失败」 |
| 改了 js 但界面没变 | URL 的 `?v=` 只在版本号变化时更新；HACS 升级后记得 **Ctrl+F5** |
| 资源表里出现两条 | 不会，重复的会被自动清理；若手工删过资源，重启 HA 会重新自动添加 |

