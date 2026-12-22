# 济南水务（JinanWater）
![济南水务](custom_components/jinan_water/brand/logo.png)

## 安装此分支

本仓库基于 [mingyue5826/JinanWaterHA](https://github.com/mingyue5826/JinanWaterHA)。
从本仓库下载 main 分支源码，把 `custom_components/jinan_water` 整个目录复制到
Home Assistant 的 `config/custom_components/`，保留其中的 `www` 目录，重启 Home Assistant。
如已通过 HACS 安装上游版本，请先备份配置，避免后续更新覆盖本分支。

## 接入能源面板

1. 按下方步骤绑定户号，启用 Home Assistant 的 Recorder，等待首次同步完成。
2. 在「设置 → 仪表盘 → 能源」添加用水来源，搜索「济南水务 户号 每日用水量」
   或 `jinan_water:water_户号`，选择对应户号的统计项，费用选「不跟踪费用」。
3. 同一水表只选一个来源。已选「本期截止表数」的用户请替换旧来源，避免重复计量。

这是外部长期统计，在能源面板里选择，不会新增同名的 sensor 实体。每户单独统计。
使用济南当地时间，建议将 HA 时区设为 `Asia/Shanghai`。每天的总用量记在当天 23 时，
这是统计时间，不能据此判断实际用水时段。当天尚未结束的记录不计入。

集成每小时同步一次，首次回填接口近一个月和已有本地历史中的有效日记录。
缺失日期不会均摊用量，后续补录会更新对应日期。已有非零记录沿用原来的零值保护规则。
年累计只汇总本年已有日记录，可查看 `recorded_days` 和 `missing_days`。
卡片的费用来自账单，缺少完整记录时请以水务账单为准。

## 添加设备

1. 打开 **设置** → **设备与服务** → **添加集成**。
2. 搜索 **济南水务**（或 **JinanWater**）并选择。
3. 输入以下信息（见下方「信息获取方式」）。
   - openid
   - unionid
   - 微信实名姓名
   - 微信实名手机号
4. 勾选要添加的一个或多个 **户号**，完成向导。

### 信息获取方式

配置信息需要小程序抓包，建议用电脑端微信小程序进行抓包，手机抓包需要root或其他复杂方式

1. 选择适合自己设备的架构和版本下载并安装。[下载链接](https://reqable.com/zh-CN/download/)
2. 启动抓包工具
3. 打开微信小程序，进入济南水务，用微信账号进行登录
4. 在抓包工具中搜索`https://yx.jinanwater.cn/shoufeizjj3/api/WxProgramApi/GetBangDingList`
5. 双击抓包结果，在右侧找到`请求头`
6. 请求头中就存在`openid`和`unionid`

![抓包截图](Reqable.png)

## 使用仪表盘卡片

卡片随集成分发，**重启 HA 后即自动可用**，无需任何手工配置。

1. 验证资源已注册：**设置 → 仪表盘 → 右上角 ⋮ → 资源**，应能看到一条：
   - URL：`/jinan_water/jinan-water-card.js?v=1.0.0`（`?v=` 是集成版本号，升级后会变）
   - 类型：**JavaScript 模块**
2. 在仪表盘里添加卡片，手动填：

   ```yaml
   type: custom:jinan-water-card
   gs: "6422376"   # 户号；不填会自动探测
   ```

   可选配置：`title`、`price`（单价）、`ladder`（年阶梯三档）、`default_panel`、`entities`。

### 它是怎么自动注册的

集成启动时会做两件事（见 `custom_components/jinan_water/frontend.py`）：

| 步骤 | 做法 |
|---|---|
| 暴露 js | 用 HA 的 HTTP 静态路径把 `www/jinan-water-card.js` 挂到 `/jinan_water/jinan-water-card.js` |
| 登记资源 | 把带版本号的 URL 写进 Lovelace 资源表（等价于在「资源」页面手工添加） |

- URL 带 `?v=<版本号>`：升级集成后版本号变化，浏览器会丢弃旧缓存重新拉取。
- **旧的手工资源会被自动迁移**：如果你之前手工添加过
  `/local/community/jinan-water-card/jinan-water-card.js` 之类的地址，重启后会被改写成新地址，
  重复的多条也会清理成一条，避免同一张卡片被加载两遍。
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

