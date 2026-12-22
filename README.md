![济南水务集团](https://raw.githubusercontent.com/kuailezhiyuan/JinanWaterHA/main/custom_components/jinan_water/brand/logo.png)

# 济南水务（JinanWater）

在 Home Assistant 中查看济南水务的每日用水量、阶梯水费和历史账单，按户号接入能源面板。支持多户号，内置仪表盘卡片，无需单独安装前端资源。

原项目由 [mingyue5826](https://github.com/mingyue5826/JinanWaterHA) 开发，本分支由 [kuailezhiyuan](https://github.com/kuailezhiyuan/JinanWaterHA) 维护。

## 安装

### 通过 HACS 一键安装（推荐）

[![在 HACS 中打开济南水务](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=kuailezhiyuan&repository=JinanWaterHA&category=integration)

点击上方按钮在 HACS 中添加仓库并下载，完成后**重启 Home Assistant**。

如按钮无法跳转，请在 HACS「自定义存储库」中添加 `https://github.com/kuailezhiyuan/JinanWaterHA`，类别选择「集成」。

### 手动安装

下载 `main` 分支源码，将 `custom_components/jinan_water` 目录完整复制到 Home Assistant 的 `config/custom_components/`（保留其中的 `www` 目录），然后重启 Home Assistant。

## 获取登录参数

准备好小程序绑定的手机号、`openid` 和 `unionid`。无需姓名或 Cookie。

> 请勿公开这三项信息或原始抓包文件。分享截图前请遮挡个人信息。

### 抓包步骤

建议使用电脑端微信配合抓包工具获取：

1. 在电脑上打开 [Reqable](https://reqable.com/zh-CN/download/)，按提示配置 HTTPS 抓包并开始录制。
2. 在电脑端微信打开「济南水务」小程序并登录。
3. 在抓包结果中搜索 `https://yx.jinanwater.cn/shoufeizjj3/api/WxProgramApi/GetBangDingList`。
4. 打开该请求，从右侧**请求头**复制 `openid` 和 `unionid`，从网址参数 `PhoneNum` 确认绑定手机号。

![抓包截图](Reqable.png)

## 添加与配置

1. 打开 **设置 → 设备与服务 → 添加集成**，搜索 **济南水务**（或 **JinanWater**）。
2. 输入 `openid`、`unionid` 和绑定手机号。
3. 勾选要添加的一个或多个户号，依次确认每户的水价方案并保存。

后续可在 **设置 → 设备与服务 → 济南水务 → 配置** 中选择「按户号设置水价」或「修改账户或选择户号」，调整水价无需重新填写登录信息。

### 水价方案

默认选择「自动识别」，集成会根据阶梯标志、人口基数和首档单价匹配唯一预设。无法唯一匹配时，「水价方案」实体会提示确认。多人口或特殊合同可选「自定义阶梯水价」，非阶梯用户选「非阶梯水价」填写固定单价。

| 方案 | 年度分界（m³） | 各档到户单价（元/m³） |
| --- | --- | --- |
| [济南城区居民](https://yx.jinanwater.cn/shoufeizjj3/data/Files/Images/HB_Notice/water_price/waterprice.jpg) | 144、288 | 4.20、7.00、12.60 |
| [长清区居民](https://yx.jinanwater.cn/shoufeizjj3/data/Files/Images/HB_Notice/water_price/jnwater_cq.jpg) | 180、360 | 3.90、6.10、10.50 |
| [起步区农村（未集中处理污水）](https://yx.jinanwater.cn/shoufeizjj3/data/Files/Images/HB_Notice/water_price/jnwater_qbq.jpg) | 144、288 | 2.09、3.12、4.14 |
| [起步区农村（集中处理污水）](https://yx.jinanwater.cn/shoufeizjj3/data/Files/Images/HB_Notice/water_price/jnwater_qbq.jpg) | 144、288 | 2.94、3.97、4.99 |

> 济南城区按 [2026 年调价通知](https://jndpc.jinan.gov.cn/col30263/art/2026/art_30263_4789858.html) 切换，2026 年前的历史记录沿用 [原到户单价](https://jndpc.jinan.gov.cn/col87407/art/2015/art_87407_4781202.html)（4.20、5.60、9.80 元/m³）。

### 数据同步

- 每天北京时间 **08:00** 和 **20:00** 自动同步。重启后自动回查水务端可提供的历史日记录（最多 730 天）。
- 可在对应户号的设备页点击 **刷新数据** 单独更新该户，自动化中调用 `button.press` 指向该按钮即可。

## 仪表盘卡片

卡片随集成自动注册（兼容 GUI 与 YAML 模式），**重启 HA 后即可直接使用**，无需手工添加资源。

在仪表盘添加自定义卡片并填写 YAML：

```yaml
type: custom:jinan-water-card
gs: "100001" # 户号，省略时自动匹配第一个济南水务设备
```

可选配置：`title`（标题）、`default_panel`（默认展开面板：`calendar` / `orders`）、`entities`（自定义实体映射）。

- 点击「本期用水」展开每日明细。按月查看用量和费用，点击日期查看表读数。
- 本期预计跨档时，卡片会分列各档用量。年度进度条只看已出账用量，进入第三档后显示各档用量。
- 点击「上期账单」查看历史账单和收费明细。预存金额、待交水费、违约金为零时自动隐藏。

## 接入能源面板

1. 确认已启用 Recorder，Home Assistant 时区设为 `Asia/Shanghai`，货币设为人民币（`CNY`）。
2. 完成首次同步后，打开 **设置 → 仪表盘 → 能源**，添加用水来源（多个户号分别添加）：
   - **用水量**：选择 `济南水务 户号 每日用水量`（`jinan_water:water_户号`）。
   - **费用**：**务必选择「使用已有的总费用统计」**，再选择同一户号的 `济南水务 户号 每日水费`（`jinan_water:cost_户号`）。**不要选择固定单价**，否则无法按阶梯水价和账单结果统计费用。

> 说明：当天未结束的记录不导入，每天汇总记在北京时间当天 23:00，仅用于按日入账，不代表实际用水时段。

## 为什么卡片和能源面板的年用量不同？

**卡片按账单月份统计，能源面板按用水日期统计。两边用同一套阶梯规则计费。**

- **卡片**只把本年已出账的水量和水费计入年度合计，并据此显示档位和剩余额度。账单没有标明月份时，按抄表月份归年。
- **未出账用量**从上次抄表次日算到昨天，和预计水费一起单独显示。跨过 1 月 1 日，这部分用量会保留。
- **能源面板**把用量和费用记在用水当天。正式出账后，集成会按账单重新分摊水费，自动修正此前的每日估算。

### 跨年时按哪一年的阶梯算？

假设 12 月 6 日抄表，预计下一张账单在次年 2 月出。即使今年已经用到第二档，**12 月 7 日起的用水也从次年第一档开始估算**。能源面板仍把 12 月的用水和费用记在 12 月。次年 2 月出账后，整期用量计入次年的账单合计。

集成只在最近三个账单月的间隔一致时预测下次出账月份。无法预测时，暂按当前年度的阶梯估算。实际费用以水务账单为准。

如果日记录有缺失，已出账期间能根据账单和表读数补算的日期会标注「估算」。未出账期间缺日时，卡片提示「日记录不全」，暂不显示该期合计。

## 故障排查

| 现象 | 排查与处理 |
| --- | --- |
| 能源面板找不到 `jinan_water:cost_户号` | 确认 Recorder 已启用且完成首次同步。检查「水价方案」是否提示「请确认水价方案」。可先保存水量来源，待确认水价并同步完整日记录后再补选总费用统计。 |
| 卡片提示 `Custom element doesn't exist` 或升级后无变化 | 浏览器访问 `http://<HA地址>/jinan_water/jinan-water-card.js` 确认能加载，然后按 `Ctrl+F5` 硬刷新。若仍异常，查看 HA 日志中 `jinan_water` 相关报错。 |
| 数据未更新或同步报错 | 查看设备页诊断实体「集成状态」与「上次同步时间」，或手动点击「刷新数据」。账单接口短暂失败时水量仍会更新，费用在接口恢复后自动补算。 |
| 卸载后资源表有残留 | 建议**先在 HA 中删除集成条目**（删除最后一个条目时会自动清理卡片资源），再通过 HACS 卸载。若已直接删除文件，请到 **设置 → 仪表盘 → 右上角 ⋮ → 资源** 手动删除 `/jinan_water/jinan-water-card.js`。 |
