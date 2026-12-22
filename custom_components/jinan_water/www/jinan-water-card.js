/**
 * 济南水务卡片（jinan-water-card）
 * ============================================================================
 * 与集成 jinan_water 配套的前端卡片：展示水费余额/欠费/违约金、本期用水与费用、
 * 每日用水、年用水阶梯、水费日历、历史账单及费用明细。
 *
 * 只读取集成实体，费用和阶梯由后端计算。
 *
 * 配置示例（YAML）
 * ```yaml
 * type: custom:jinan-water-card
 * gs: "100001"          # 户号；不填则自动探测第一个 jinan_water 设备
 * title: 济南水务
 * default_panel: ""      # 默认展开："" | "calendar" | "orders"
 * ```
 */

const CARD_VERSION = "1.6.0";
const DOMAIN = "jinan_water";

const ENTITY_KEYS = [
  "balance", "pending_fee", "penalty_fee", "tariff", "usage_detail",
  "order_detail", "refresh_time", "latest_meter_date",
];
const TIERS = ["第一档", "第二档", "第三档"];

function num(value, fallback = null) {
  if (value === null || value === undefined || value === "" || value === "unknown" || value === "unavailable") {
    return fallback;
  }
  const parsed = Number(value);
  return Number.isFinite(parsed) ? parsed : fallback;
}

/** 金额格式化：固定两位小数。 */
function money(value, digits = 2) {
  const parsed = num(value, null);
  if (parsed === null) return "--";
  return parsed.toFixed(digits);
}

/** 水量格式化：去掉多余的小数尾巴（4.20 -> 4.2，49 -> 49）。 */
function volume(value, digits = 2) {
  const parsed = num(value, null);
  if (parsed === null) return "--";
  const fixed = parsed.toFixed(digits);
  return fixed.replace(/\.?0+$/, "") || "0";
}

/** 日期规范化：'2026-09-02 00' / '2026-09-02T00:00:00' -> '2026-09-02'。 */
function normalizeDate(value) {
  if (typeof value !== "string" || !value.trim()) return null;
  let text = value.trim();
  if (text.endsWith(" 00")) text = text.slice(0, -3).trim();
  const datePart = text.slice(0, 10);
  const parts = datePart.split("-");
  if (parts.length !== 3 || parts.some((part) => !/^\d+$/.test(part))) return null;
  return datePart;
}

/** 把 ISO 时间转成 "YYYY-MM-DD HH:mm"；空值返回 null。 */
function formatDateTime(value) {
  if (!value || typeof value !== "string") return null;
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value.slice(0, 16).replace("T", " ");
  const pad = (n) => String(n).padStart(2, "0");
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())} ${pad(date.getHours())}:${pad(date.getMinutes())}`;
}

function escapeHtml(value) {
  return String(value === null || value === undefined ? "" : value)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function jinanMonth() {
  const [year, month] = new Date().toLocaleDateString("sv-SE", { timeZone: "Asia/Shanghai" }).split("-").map(Number);
  return { year, month };
}

/* ============================================================================
 * 卡片主体
 * ========================================================================== */
class JinanWaterCard extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._hass = null;
    this._config = null;
    this._gs = null;
    this._panel = "";
    this._expanded = new Set();
    this._signature = null;
    this._cal = jinanMonth();
    this._onClick = this._onClick.bind(this);
  }

  /* ---------------------------- HA 卡片接口 ---------------------------- */

  static getStubConfig() {
    return {
      gs: "",
      title: "济南水务",
      default_panel: "",
    };
  }

  static getConfigElement() {
    return document.createElement("jinan-water-card-editor");
  }

  setConfig(config) {
    if (!config) throw new Error("配置不能为空");
    this._config = { ...config };
    this._panel = config.default_panel || "";
    this._expanded = new Set();
    this._signature = null;
    this._cal = jinanMonth();
    this._gs = config.gs ? String(config.gs) : null;
    if (this._hass) this._render();
  }

  set hass(hass) {
    this._hass = hass;
    if (!this._config) return;
    if (!this._gs) {
      this._gs = this._detectGs();
      if (!this._gs) {
        this._render();
        return;
      }
    }
    const signature = this._dataSignature();
    if (signature !== this._signature) {
      this._signature = signature;
      this._render();
    }
  }

  getCardSize() {
    let size = 11;
    if (this._panel === "calendar") size += 7;
    if (this._panel === "orders") size += 3 + this._expanded.size * 4;
    return size;
  }

  connectedCallback() {
    this.shadowRoot.addEventListener("click", this._onClick);
    if (this._config && this._hass) this._render();
  }

  disconnectedCallback() {
    this.shadowRoot.removeEventListener("click", this._onClick);
  }

  /* ------------------------------ 数据读取 ------------------------------ */

  /** 自动探测户号：取第一个 jinan_water 设备的「每日用水记录」实体后缀。 */
  _detectGs() {
    if (!this._hass) return null;
    const pattern = new RegExp(`^sensor\\.${DOMAIN}_usage_detail_(.+)$`);
    for (const entityId of Object.keys(this._hass.states)) {
      const matched = entityId.match(pattern);
      if (matched) return matched[1];
    }
    return null;
  }

  _entityId(key) {
    const override = this._config?.entities?.[key];
    if (override) return override;
    return `sensor.${DOMAIN}_${key}_${this._gs}`;
  }

  _entity(key) {
    if (!this._hass || !this._gs) return null;
    return this._hass.states[this._entityId(key)] || null;
  }

  _num(key) {
    const entity = this._entity(key);
    return entity ? num(entity.state, null) : null;
  }

  /** 日用水记录（已排序、已规范化），来源为「每日用水记录」实体的 graph。 */
  _daily() {
    const entity = this._entity("usage_detail");
    const graph = entity?.attributes?.graph;
    if (!Array.isArray(graph)) return [];
    const rows = [];
    for (const record of graph) {
      const date = normalizeDate(record?.date);
      if (!date) continue;
      rows.push({
        date,
        usage: num(record.value, 0),
        cost: num(record.cost, null),
        estimated: record.estimated === true,
        reading: num(record.ZhiDu, null),
      });
    }
    rows.sort((a, b) => a.date.localeCompare(b.date));
    return rows;
  }

  /** 历史账单（按抄表日期倒序）。 */
  _orders() {
    const entity = this._entity("order_detail");
    const graph = entity?.attributes?.graph;
    if (!Array.isArray(graph)) return [];
    const rows = graph.map((record) => {
      const readDate = normalizeDate(record.read_date) || "";
      return {
        id: String(record.id ?? `${record.bill_month || ""}-${readDate}`),
        billMonth: record.bill_month || (readDate ? readDate.slice(0, 7) : ""),
        readDate,
        amount: num(record.total_amount, 0),
        used: num(record.used_current, 0),
        unitPrice: record.used_current > 0 && record.total_amount != null ? record.total_amount / record.used_current : null,
        readLast: num(record.read_last, null),
        readCurrent: num(record.read_current, null),
        personBase: num(record.person_base, null),
        payChannel: record.pay_channel || record.pay_type || "",
        writeOffTime: record.write_off_time || "",
        unpaid: record.unpaid,
        detail: Array.isArray(record.detail) ? record.detail : [],
      };
    });
    rows.sort((a, b) => (b.readDate || "").localeCompare(a.readDate || ""));
    return rows;
  }

  /** 数据签名：只有与展示相关的状态变化时才重新渲染。 */
  _dataSignature() {
    if (!this._hass) return null;
    const parts = ENTITY_KEYS.map((key) => {
      const entity = this._entity(key);
      if (!entity) return `${key}:-`;
      return `${key}:${entity.state}:${entity.last_updated || ""}`;
    });
    return `${this._gs}|${parts.join("|")}`;
  }

  /* ------------------------------ 交互事件 ------------------------------ */

  _onClick(event) {
    const target = event
      .composedPath()
      .find((node) => node instanceof HTMLElement && node.dataset && node.dataset.action);
    if (!target) return;
    event.stopPropagation();
    const action = target.dataset.action;

    switch (action) {
      case "toggle-panel": {
        const panel = target.dataset.panel;
        this._panel = this._panel === panel ? "" : panel;
        break;
      }
      case "toggle-order": {
        const id = target.dataset.id;
        if (this._expanded.has(id)) this._expanded.delete(id);
        else this._expanded.add(id);
        break;
      }
      case "cal-prev-month":
        this._shiftMonth(-1);
        break;
      case "cal-next-month":
        this._shiftMonth(1);
        break;
      case "cal-prev-year":
        this._shiftMonth(-12);
        break;
      case "cal-next-year":
        this._shiftMonth(12);
        break;
      case "cal-today": {
        this._cal = jinanMonth();
        break;
      }
      case "show-day":
        this.shadowRoot.querySelector(".reading").textContent = target.dataset.reading;
        return;
      default:
        return;
    }
    this._signature = this._dataSignature();
    this._render();
  }

  _shiftMonth(delta) {
    const total = this._cal.year * 12 + (this._cal.month - 1) + delta;
    this._cal = { year: Math.floor(total / 12), month: (total % 12) + 1 };
  }

  _render() {
    const root = this.shadowRoot;
    if (!this._hass) return;

    if (!this._config) {
      root.innerHTML = `<style>${STYLES}</style><ha-card><div class="empty">请先配置卡片</div></ha-card>`;
      return;
    }

    if (!this._gs) {
      root.innerHTML = `<style>${STYLES}</style><ha-card><div class="empty">
        未找到济南水务设备：请确认集成已添加，或在卡片配置中填写 gs（户号）。</div></ha-card>`;
      return;
    }

    root.innerHTML = `<style>${STYLES}</style>${this._renderMain()}`;
  }

  _renderMain() {
    const tariff = this._entity("tariff");
    const t = tariff?.attributes || {};
    const sync = formatDateTime(this._entity("refresh_time")?.state);
    const start = normalizeDate(t.unbilled_start);
    const end = normalizeDate(this._entity("latest_meter_date")?.state);
    const dates = start && end && end >= start
      ? start + " – " + (end.slice(0, 4) === start.slice(0, 4) ? end.slice(5) : end)
      : start ? start + " 起" : "";
    const next = t.next_month ? "预计 " + escapeHtml(t.next_month) + " 出账" : "";
    const order = this._orders()[0];
    const metrics = [["balance", "预存金额"], ["pending_fee", "待交水费"], ["penalty_fee", "违约金"]]
      .filter(([key]) => this._entity(key) && this._num(key) !== 0)
      .map(([key, label]) => `<span>${label} ¥${money(this._num(key))}</span>`).join("");

    return `<ha-card>
      <header class="row">
        <img part="logo" src="/jinan_water/icon.png" alt="">
        <b>${escapeHtml(this._config.title || "济南水务")}</b>
        <small>${sync ? escapeHtml(sync.slice(5)) + " 同步" : ""}</small>
      </header>
      <button class="hero" data-action="toggle-panel" data-panel="calendar" aria-expanded="${this._panel === "calendar"}">
        <svg class="art" viewBox="0 0 160 100" fill="none" stroke="currentColor" aria-hidden="true">
          <g transform="translate(112 5)" stroke-width="1.25" opacity=".47" stroke-linejoin="round"><path d="M0 0v8m-16 9q8 1 16-10 8 11 16 10l-5 4h-22zM-10 21v8l-10 4 5 3h30l5-3-10-4v-8M-13 36v9l-12 5 5 3h40l5-3-12-5v-9M-18 53v12m36-12v12m-29-12v12m22-12v12m-15-12v12m8-12v12M-22 65h44l5 5h-54zM-10 29h20m-23 16h26m-18-24v8m10-8v8m-12 7v9m14-9v9M-34 70h70M-47 74h67m6 0h20M-16 78h42"/><circle cx="0" cy="3" r="1.5"/></g>
          <path id="wave" d="M0 92 Q35 71 81 87 T170 72"/>
          <use href="#wave" y="4"/><use href="#wave" y="8"/><use href="#wave" y="12"/>
        </svg>
        <span class="row"><b>本期用水</b><span class="badge">未出账</span><small>${dates}</small></span>
        <span class="totals">
          <span>累计用量<strong>${volume(t.unbilled_usage, 3)} <em>m³</em></strong></span>
          <span>预估水费<strong><em>¥</em> ${money(t.unbilled)}</strong></span>
        </span>
        <span class="row"><span>${next}</span><span class="link">每日明细</span></span>
      </button>
      ${this._estimate(t)}
      ${this._panel === "calendar" ? this._renderCalendarPanel() : ""}
      ${this._renderLadder(t, tariff?.state)}
      ${metrics ? `<div class="metrics">${metrics}</div>` : ""}
      <button class="row last" data-action="toggle-panel" data-panel="orders" aria-expanded="${this._panel === "orders"}">
        <span>${order ? `<b>上期账单 · ${escapeHtml(order.billMonth)}</b>
          <span class="tag ${order.unpaid ? "unpaid" : "paid"}">${order.unpaid ? "未缴费" : "已缴费"}</span>
          <small>${volume(order.used, 3)} m³ · ¥${money(order.amount)}</small>` : "暂无账单"}</span>
        <span class="link">历史账单</span>
      </button>
      ${this._panel === "orders" ? this._renderOrdersPanel() : ""}
    </ha-card>`;
  }

  _estimate(t) {
    if (t.complete === false) return '<div class="note">日记录不全，暂无法汇总本期用量和水费</div>';
    const parts = t.unbilled_parts;
    if (!parts?.length) return "";
    const last = parts.at(-1);
    const split = parts.length > 1;
    const nextYear = Number(t.next_month?.slice(0, 4)) > t.billing_year;
    const tier = TIERS[last.tier - 1];
    let label = tier + "计费";
    if (!t.limits.length) label = "固定单价";
    else if (split) label = "预计进入" + tier;
    else if (nextYear) label = "预计按明年" + tier;
    else if (Number(t.unbilled_start?.slice(0, 4)) < t.billing_year) label = "本期用量跨年保留";
    const detail = split
      ? parts.map(p => TIERS[p.tier - 1] + " " + volume(p.usage, 3) + " m³").join(" ＋ ")
      : volume(last.usage, 3) + " m³ × " + money(last.price) + " 元";
    return `<div class="note tier-${last.tier}"><b>${label}</b><span>${detail}</span></div>`;
  }

  _renderLadder(t, plan) {
    const title = t.tier ? "阶梯水价" : "账单";
    if (!t.billing_year) return '<div class="empty">暂无年度账单数据</div>';
    return `<section class="annual tier-${num(t.tier)}">
      <div class="row"><b>${escapeHtml(t.billing_year)} 年${title}</b><small>${escapeHtml(plan || "")}</small></div>
      <div class="totals">
        <span>已出账用量<strong>${volume(t.annual, 3)} <em>m³</em></strong></span>
        <span>已出账水费<strong><em>¥</em> ${money(t.billed_cost)}</strong></span>
      </div>
      ${t.tier ? this._tiers(t) : t.price != null ? "固定单价 ¥" + money(t.price) + "/m³" : ""}
    </section>`;
  }

  _tiers({tier, annual, prices, limits, remaining}) {
    const bounds = [0, ...limits];
    const start = bounds[tier - 1];
    const end = bounds[tier];
    const used = annual - start;
    const pct = end ? 100 * used / (end - start) : null;
    const rates = prices.map((price, i) => {
      const range = bounds[i + 1] ? bounds[i] + "–" + bounds[i + 1] + " m³" : bounds[i] + " m³ 以上";
      return `<div class="${i + 1 === tier ? "active" : ""}">${TIERS[i]}
        <b>¥${money(price)}<small> /m³</small></b><small>${escapeHtml(range)}</small></div>`;
    });
    return `
      <div class="row progress">
        <b>${TIERS[tier - 1]} · ${end ? "已用 " + Math.floor(pct) + "%" : "无上限"}</b>
        <b>${end ? "还剩 " + volume(remaining, 3) : "本档已用 " + volume(used, 3)} m³</b>
      </div>
      ${end ? `<div class="bar"><div style="width:${pct}%"></div></div>
        <div class="row bounds"><span>${num(start)} m³</span><span>${num(end)} m³</span></div>`
        : `<div class="split">${bounds.map((v, i) =>
          `<span>${TIERS[i]} ${volume((bounds[i + 1] ?? annual) - v, 3)} m³</span>`).join("")}</div>`}
      <div class="rates">${rates.join("")}</div>`;
  }

  _monthNav() {
    const { year, month } = this._cal;
    return `<div class="cal-nav">
          <button class="nav-btn" data-action="cal-prev-year">‹</button>
          <span class="cal-title">${year}年</span>
          <button class="nav-btn" data-action="cal-next-year">›</button>
          <button class="nav-btn today-btn" data-action="cal-today">当月</button>
          <button class="nav-btn" data-action="cal-prev-month">‹</button>
          <span class="cal-title">${month}月</span>
          <button class="nav-btn" data-action="cal-next-month">›</button>
        </div>`;
  }

  /* ---- 水费日历 ---- */
  _renderCalendarPanel() {
    const dailyMap = new Map(this._daily().map((row) => [row.date, row]));
    const { year, month } = this._cal;
    const daysInMonth = new Date(year, month, 0).getDate();
    const firstWeekday = new Date(year, month - 1, 1).getDay(); // 0=周日
    const leading = firstWeekday === 0 ? 6 : firstWeekday - 1; // 周一为第一列
    const todayIso = new Date().toLocaleDateString("sv-SE", { timeZone: "Asia/Shanghai" });

    let cells = "";
    for (let i = 0; i < leading; i += 1) cells += `<div class="cal-cell empty"></div>`;
    for (let day = 1; day <= daysInMonth; day += 1) {
      const iso = `${year}-${String(month).padStart(2, "0")}-${String(day).padStart(2, "0")}`;
      const row = dailyMap.get(iso);
      const cost = row?.cost ?? null;
      const classes = ["cal-cell"];
      if (row) classes.push("has-data");
      if (iso === todayIso) classes.push("today");
      cells += `
        <button class="${classes.join(" ")}" ${row ? `data-action="show-day" data-reading="${iso} · 用量 ${volume(row.usage, 3)} m³ · 表读数 ${volume(row.reading, 3)} m³"` : "disabled"}>
          <span class="cal-day">${day}${row?.estimated ? "<small>估算</small>" : ""}</span>
          ${
            row
              ? `<span class="cal-usage">${volume(row.usage, 2)}</span>
                 <span class="cal-cost">¥${money(cost)}</span>`
              : `<span class="cal-usage placeholder">-</span><span class="cal-cost placeholder">-</span>`
          }
        </button>`;
    }

    const monthRows = [...dailyMap.values()].filter(row =>
      row.date.startsWith(`${year}-${String(month).padStart(2, "0")}`));
    const totalUsage = monthRows.reduce((sum, row) => sum + row.usage, 0);
    const totalCost = monthRows.length && monthRows.every(row => row.cost !== null)
      ? monthRows.reduce((sum, row) => sum + row.cost, 0) : null;

    return `
      <div class="panel-card">
        ${this._monthNav()}
        <div class="cal-week">${["一", "二", "三", "四", "五", "六", "日"]
          .map((day) => `<span>${day}</span>`)
          .join("")}</div>
        <div class="cal-grid">${cells}</div>
        <div class="reading">点击日期查看用量和表读数</div>
        <div class="cal-footer">
          已记录 ${volume(totalUsage)} m³ / ¥ ${money(totalCost)}
          <span class="cal-note">费用含账单分摊和未出账估算，缺少计价依据时显示 --</span>
        </div>
      </div>`;
  }

  _renderOrdersPanel() {
    const orders = this._orders();
    if (!orders.length) {
      return `<div class="panel-card"><div class="empty">暂无账单记录</div></div>`;
    }

    const rows = orders
      .map((order) => {
        const expanded = this._expanded.has(order.id);
        const monthLabel = order.billMonth
          ? `${order.billMonth.slice(0, 4)}年${order.billMonth.slice(5, 7)}月`
          : order.readDate || "--";
        const detailRows = order.detail
          .map(
            (item) => `
            <tr>
              <td class="cell-name">${escapeHtml(item.name || "")}</td>
              <td>${volume(item.total)}</td>
              <td>${money(item.unit_price)}</td>
              <td>${money(item.amount)}</td>
            </tr>`,
          )
          .join("");
        const detailTotal = order.detail.reduce((sum, item) => sum + (num(item.amount, 0) || 0), 0);

        return `
          <div class="order${expanded ? " open" : ""}">
            <button class="order-row" aria-expanded="${expanded}" data-action="toggle-order" data-id="${escapeHtml(order.id)}">
              <span class="order-main">
                <span class="order-title">${escapeHtml(monthLabel)}</span>
                <span class="order-sub">抄表 ${escapeHtml(order.readDate || "--")}</span>
              </span>
              <span class="order-amount">${money(order.amount)} 元</span>
              <span class="tag ${order.unpaid ? "unpaid" : "paid"}">${order.unpaid ? "未缴费" : "已缴费"}</span>
              <span class="order-chev">${expanded ? "⌃" : "⌄"}</span>
            </button>
            <div class="order-detail">
              <div class="detail-grid">
                ${this._detailItem("上次表数", `${volume(order.readLast)} m³`)}
                ${this._detailItem("本次表数", `${volume(order.readCurrent)} m³`)}
                ${this._detailItem("抄表日期", order.readDate || "--")}
                ${this._detailItem("综合单价", `${money(order.unitPrice)} 元/m³`)}
                ${this._detailItem("本期用量", `${volume(order.used)} m³`)}
                ${this._detailItem("人口基数", order.personBase === null ? "--" : `${order.personBase} 人`)}
                ${this._detailItem("交费日期", order.unpaid ? "未缴费" : formatDateTime(order.writeOffTime) || "--")}
                ${this._detailItem("交费渠道", order.payChannel || "--")}
              </div>
              <table class="detail-table">
                <thead>
                  <tr><th>项目</th><th>用量</th><th>单价</th><th>金额</th></tr>
                </thead>
                <tbody>${detailRows || `<tr><td colspan="4" class="empty-cell">无费用明细</td></tr>`}</tbody>
                <tfoot>
                  <tr>
                    <td colspan="3" class="total-label">合计</td>
                    <td class="total-value">¥ ${money(detailTotal || order.amount)}</td>
                  </tr>
                </tfoot>
              </table>
            </div>
          </div>`;
      })
      .join("");

    return `
      <div class="panel-card">
        <div class="panel-head">历史账单
          <span class="panel-sub">共 ${orders.length} 笔</span>
        </div>
        <div class="order-list">${rows}</div>
      </div>`;
  }

  _detailItem(label, value) {
    return `<div class="detail-item"><span class="detail-k">${escapeHtml(label)}：</span>
      <span class="detail-v">${escapeHtml(value)}</span></div>`;
  }
}

/* ============================================================================
 * 可视化配置编辑器
 * ========================================================================== */
const EDITOR_SCHEMA = [
  { name: "gs", label: "户号（留空自动探测）", selector: { text: {} } },
  { name: "title", label: "卡片标题", selector: { text: {} } },
  {
    name: "default_panel",
    label: "默认展开面板",
    selector: {
      select: {
        mode: "dropdown",
        options: [
          { value: "", label: "都不展开" },
          { value: "calendar", label: "每日明细" },
          { value: "orders", label: "历史账单" },
        ],
      },
    },
  },
];

/** 配置 <-> 扁平表单字段互转。 */
function configToFormData(config) {
  const data = {
    gs: config.gs || "",
    title: config.title || "济南水务",
    default_panel: config.default_panel || "",
  };
  return data;
}

function formDataToConfig(data, base) {
  const config = { ...base };
  config.gs = data.gs || "";
  config.title = data.title || "";
  config.default_panel = data.default_panel || "";
  return config;
}

class JinanWaterCardEditor extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._hass = null;
    this._config = {};
  }

  setConfig(config) {
    this._config = config || {};
    this._render();
  }

  set hass(hass) {
    this._hass = hass;
    if (this._form) {
      this._form.hass = hass;
    } else {
      this._render();
    }
  }

  _valueChanged(value) {
    const config = formDataToConfig(value, this._config);
    this._config = config;
    this.dispatchEvent(
      new CustomEvent("config-changed", { detail: { config }, bubbles: true, composed: true }),
    );
  }

  _render() {
    const data = configToFormData(this._config);
    if (customElements.get("ha-form")) {
      const form = document.createElement("ha-form");
      form.hass = this._hass;
      form.data = data;
      form.schema = EDITOR_SCHEMA;
      form.computeLabel = (schema) => schema.label || schema.name;
      form.addEventListener("value-changed", (event) => this._valueChanged(event.detail.value));
      this._form = form;
      this.shadowRoot.innerHTML = `<div class="editor"></div>`;
      this.shadowRoot.querySelector(".editor").appendChild(form);
      return;
    }

    // 无 HA 前端（如本地预览页）时的降级编辑器：原生输入框
    this._form = null;
    const fields = [
      ["gs", "户号", "text"],
      ["title", "卡片标题", "text"],
    ];
    const html = fields
      .map(
        ([name, label, type]) => `
        <label class="row">
          <span>${label}</span>
          <input type="${type}" data-field="${name}" value="${
            data[name] === undefined || data[name] === null ? "" : escapeHtml(data[name])
          }"/>
        </label>`,
      )
      .join("");
    this.shadowRoot.innerHTML = `
      <style>
        .editor { padding: 8px 0; font-family: var(--paper-font-body1_-_font-family, sans-serif); }
        .row { display: flex; align-items: center; justify-content: space-between; gap: 12px; padding: 4px 0; }
        .row span { font-size: 13px; color: var(--primary-text-color, #333); }
        input { flex: 0 0 130px; padding: 4px 6px; font-size: 13px; }
      </style>
      <div class="editor">${html}</div>`;
    this.shadowRoot.querySelectorAll("input").forEach((input) => {
      input.addEventListener("change", () => {
        const values = {};
        this.shadowRoot.querySelectorAll("input").forEach((item) => {
          values[item.dataset.field] = item.value;
        });
        this._valueChanged(values);
      });
    });
  }
}

/* ============================================================================
 * 样式
 * ========================================================================== */
const STYLES = `
  :host {
    --muted: var(--secondary-text-color, #647985);
    --jw-border: var(--divider-color, #dce5e9);
    --soft: color-mix(in srgb, currentColor 5%, transparent);
    --accent: #00888a;
    container-type: inline-size;
    display: block;
  }
  * { box-sizing: border-box; }
  ha-card { display: block; background: var(--ha-card-background, var(--card-background-color, #fff)); border-radius: var(--ha-card-border-radius, 16px); padding: 0 4%; color: var(--primary-text-color, #152f3b); font-size: 14px; font-variant-numeric: tabular-nums; }
  button { cursor: pointer; text-align: left; font: inherit; color: inherit; border: 0; background: none; padding: 0; width: 100%; }
  .row, .metrics, .note { display: flex; justify-content: space-between; align-items: center; gap: 6px; }
  small, .bounds, .empty { font-size: 12px; color: var(--muted); }
  .empty { padding: 16px; }
  header { padding: 12px 0; font-size: 16px; }
  header img { width: 30px; border-radius: 50%; }
  .row small { margin-left: auto; text-align: right; }
  .hero { display: block; background: linear-gradient(118deg,#064559,#006477 62%,#00858d); color: white; padding: 16px 5%; border-radius: 14px; position: relative; overflow: hidden; }
  .art { position: absolute; width: 42%; right: 0; bottom: 0; opacity: .22; pointer-events: none; }
  .hero .row { position: relative; color: #dcf9f7; font-size: 12px; flex-wrap: wrap; }
  .hero b { font-size: 15px; color: white; }
  .hero small { color: inherit; }
  .badge { background: #ffffff25; border-radius: 20px; padding: 2px 7px; font-size: 11px; }
  .totals { display: flex; justify-content: space-between; color: var(--muted); font-size: 13px; margin: 12px 0 16px; }
  .totals strong { display: block; font-size: 21px; color: var(--primary-text-color, #152f3b); line-height: 1.2; margin-top: 4px; }
  .totals em { font-style: normal; font-size: 15px; font-weight: 500; }
  .hero .totals { color: #c2eaed; margin: 17px 0 13px; }
  .hero strong { color: white; font-size: clamp(26px, 8.6cqw, 42px); letter-spacing: -.6px; }
  .hero .totals span + span { width: 56%; border-left: 1px solid #ffffff38; padding-left: 7%; }
  .link::after { content: " ›"; font-size: 16px; }
  [aria-expanded=true] .link::after { display: inline-block; transform: rotate(90deg); margin-left: 4px; }
  .tier-2 { --accent: #c4770f; }
  .tier-3 { --accent: #bf475d; }
  .note, .active, .progress, .last .link { color: color-mix(in srgb, var(--accent) 82%, var(--primary-text-color, #152f3b)); }
  .note, .metrics { flex-wrap: wrap; font-size: 12px; padding: 9px 4%; margin-top: 8px; border-radius: 9px; background: color-mix(in srgb, var(--accent) 10%, transparent); }
  .annual { padding: 18px 1% 16px; }
  .annual .totals span:last-child { text-align: right; }
  .progress { font-size: 13px; }
  .bar { border-radius: 8px; background: var(--soft); margin: 10px 0 7px; }
  .bar div { position: relative; height: 8px; border-radius: inherit; background: var(--accent); }
  .bar div::after { content: ""; position: absolute; right: -6px; top: -3px; width: 8px; height: 8px; border-radius: 50%; background: white; border: 3px solid var(--accent); }
  .rates, .split { display: grid; grid-template-columns: repeat(3, 1fr); gap: 5px; margin-top: 10px; text-align: center; font-size: 12px; color: var(--muted); }
  .rates div, .split span { border-radius: 9px; background: var(--soft); padding: 8px 0; }
  .rates b { display: block; font-size: 15px; margin: 3px 0; }
  .rates small { color: inherit; font-size: 11px; }
  .rates .active, .split span:last-child { background: color-mix(in srgb, var(--accent) 10%, transparent); box-shadow: inset 0 0 0 1px color-mix(in srgb, var(--accent) 45%, transparent); }
  .metrics { margin: 0 0 12px; }
  .last { border-top: 1px solid var(--jw-border); padding: 13px 0; font-size: 13px; }
  .last small { display: block; margin-top: 4px; text-align: left; }
  .panel-card { padding: 12px 0; }
  @container (max-width: 380px) {
    .hero small, header small, .note, .split { font-size: 11px; }
    .rates b { font-size: 14px; }
    .hero .totals span + span { padding-left: 4%; }
  }
  /* ---------- 面板通用 ---------- */
  .panel-head { display: flex; align-items: center; gap: 6px; font-size: 13px; font-weight: 600; margin-bottom: 8px; }
  .panel-sub { margin-left: auto; font-size: 11px; font-weight: 500; color: var(--secondary-text-color, #8a8a8e); }

  /* ---------- 日历 ---------- */
  .cal-nav { display: grid; grid-template-columns: 26px 1fr 26px 54px 26px 1fr 26px; align-items: center; gap: 2px; }
  .cal-title { text-align: center; font-size: 13px; font-weight: 600; }
  .nav-btn {
    display: flex; align-items: center; justify-content: center; height: 26px;
    border-radius: 6px; cursor: pointer; color: var(--secondary-text-color, #6b7280);
    user-select: none;
  }
  .nav-btn:hover { background: var(--secondary-background-color, rgba(0,0,0,0.06)); }
  .today-btn { font-size: 11.5px; }
  .cal-week, .cal-grid { display: grid; grid-template-columns: repeat(7, minmax(0, 1fr)); gap: 3px; }
  .cal-week { margin: 8px 0 4px; }
  .cal-week span { text-align: center; font-size: 11px; color: var(--secondary-text-color, #8a8a8e); }
  .cal-cell {
    overflow-wrap: anywhere; min-height: 52px; border-radius: 7px; padding: 4px 2px;
    display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 1px;
    background: transparent;
  }
  .cal-cell.empty { padding: 0; }
  .cal-cell.has-data { background: var(--soft); }
  .cal-day small { font-size: 9px; margin-left: 2px; }
  .cal-day { font-size: 12px; font-weight: 600; }
  .cal-usage { font-size: 10px; color: var(--accent); }
  .cal-cost { font-size: 10px; color: var(--muted); }
  .cal-usage.placeholder, .cal-cost.placeholder { visibility: hidden; }
  .cal-cell.today { outline: 2px solid var(--accent); outline-offset: -2px; }
  .reading { font-size: 12px; margin-top: 8px; }
  .cal-footer { margin-top: 8px; font-size: 11.5px; color: var(--secondary-text-color, #6b7280); display: flex; flex-wrap: wrap; gap: 6px; }
  .cal-note { opacity: .8; }

  /* ---------- 历史账单 ---------- */
  .order-list { display: flex; flex-direction: column; gap: 7px; }
  .order { border-radius: 10px; overflow: hidden; background: var(--soft); }
  .order-row {
    display: flex; align-items: center; gap: 8px; padding: 9px 10px; cursor: pointer;
    user-select: none;
  }
  .order-main { display: flex; flex-direction: column; min-width: 0; }
  .order-title { font-size: 13.5px; font-weight: 600; white-space: nowrap; }
  .order-sub { font-size: 10.5px; color: var(--secondary-text-color, #8a8a8e); }
  .order-amount { margin-left: auto; font-size: 14px; font-weight: 700; white-space: nowrap; }
  .tag {
    font-size: 11px; padding: 3px 9px; border-radius: 6px; color: #fff; white-space: nowrap;
    font-weight: 600;
  }
  .tag.unpaid { background: #b35c00; }
  .tag.paid { background: #087959; }
  .order-chev { color: var(--secondary-text-color, #8a8a8e); display: flex; align-items: center; }
  .order-detail { display: none; padding: 0 10px 10px; background: var(--ha-card-background, var(--card-background-color, #fff)); }
  .order.open .order-detail { display: block; }
  .order.open { background: var(--soft); }
  .detail-grid { display: grid; grid-template-columns: 1fr 1fr; gap: 4px 10px; padding: 8px 0 10px; }
  .detail-item { font-size: 12px; display: flex; flex-wrap: wrap; gap: 2px; }
  .detail-k { color: var(--secondary-text-color, #8a8a8e); white-space: nowrap; }
  .detail-v { font-weight: 500; }
  .detail-table { width: 100%; border-collapse: collapse; font-size: 12px; }
  .detail-table th, .detail-table td { padding: 5px 4px; text-align: right; }
  .detail-table th { color: var(--secondary-text-color, #8a8a8e); font-weight: 500; border-bottom: 1px solid var(--jw-border); }
  .detail-table th:first-child, .detail-table td:first-child { text-align: left; }
  .detail-table tbody tr + tr td { border-top: 1px solid rgba(0,0,0,0.04); }
  .empty-cell { text-align: center !important; color: var(--secondary-text-color, #8a8a8e); }
  .detail-table tfoot td { border-top: 1px solid var(--jw-border); padding-top: 7px; }
  .total-label { text-align: right !important; font-weight: 600; }
  .total-value { font-weight: 700; font-size: 13.5px; white-space: nowrap; }

`;

/* ============================================================================
 * 注册
 * ========================================================================== */
if (!customElements.get("jinan-water-card")) {
  customElements.define("jinan-water-card", JinanWaterCard);
}
if (!customElements.get("jinan-water-card-editor")) {
  customElements.define("jinan-water-card-editor", JinanWaterCardEditor);
}

window.customCards = window.customCards || [];
if (!window.customCards.some((card) => card.type === "jinan-water-card")) {
  window.customCards.push({
    type: "jinan-water-card",
    name: "济南水务水费卡片",
    description: "本期用水与预估水费、年度阶梯、每日明细和历史账单",
    preview: true,
    documentationURL: "https://github.com/kuailezhiyuan/JinanWaterHA",
  });
}

console.info(
  `%c济南水务%c jinan-water-card %cv${CARD_VERSION} %c已就绪`,
  "background:#2f9be0;color:#fff;padding:4px 10px;border-radius:6px;font-weight:600;",
  "background:rgba(47,155,224,.15);color:#1b6fa8;padding:4px 8px;border-radius:6px;margin-left:6px;",
  "background:rgba(47,155,224,.15);color:#1b6fa8;padding:4px 8px;border-radius:6px;margin-left:6px;",
  "color:#4caf50;margin-left:6px;",
);
