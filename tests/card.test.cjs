const assert = require("node:assert/strict");
const test = require("node:test");

global.window = {};
global.HTMLElement = class { attachShadow() {} };
global.customElements = new Map();
customElements.define = customElements.set;
require("../custom_components/jinan_water/www/jinan-water-card.js");

function makeCard(attributes) {
  const card = new (customElements.get("jinan-water-card"))();
  card.setConfig({gs: "123"});
  card._hass = {states: {
    "sensor.jinan_water_tariff_123": {state: "济南城区居民", attributes: {
      limits:[144, 288], prices:[4.2, 7, 12.6], billing_year:2026, ...attributes,
    }},
  }};
  return card;
}

test("separate pending and issued bills across years", () => {
  const card = makeCard({
    annual:176, billed_cost:828.8, tier:2, remaining:112,
    next_month:"2027-02", unbilled_start:"2026-12-07", unbilled_usage:8,
    unbilled:33.6, unbilled_parts:[{tier:1, usage:8, price:4.2}],
  });
  card._hass.states["sensor.jinan_water_latest_meter_date_123"] = {state:"2026-12-21"};
  card._hass.states["sensor.jinan_water_order_detail_123"] = {attributes:{graph:[
    {id:"1",read_date:"2026-12-06",used_current:31,total_amount:168,unpaid:true},
  ]}};
  const main = card._renderMain();
  assert.match(main,/2026-12-07 – 12-21/);
  assert.match(main,/预计 2027-02 出账/);
  assert.match(main,/预计按明年第一档/);
  assert.match(main,/8 m³ × 4\.20 元/);
  assert.match(main,/33\.60/);
  assert.match(main,/第二档 · 已用 22%/);
  assert.match(main,/还剩 112 m³/);
  assert.match(main,/828\.80/);
  assert.match(main,/上期账单 · 2026-12/);
  assert.match(card._renderOrdersPanel(),/5\.42 元\/m³/);
});

test("projected split leaves the billed tier intact", () => {
  const card = makeCard({annual:139,tier:1,remaining:5,
    unbilled_parts:[{tier:1,usage:5,price:4.2},{tier:2,usage:7,price:7}]});
  const main = card._renderMain();
  assert.match(main,/预计进入第二档/);
  assert.match(main,/第一档 5 m³ ＋ 第二档 7 m³/);
  assert.match(main,/还剩 5 m³/);
});

test("last tier shows actual amounts without a progress limit", () => {
  const html = makeCard({tier:3,annual:302})._renderMain();
  assert.match(html,/第三档 · 无上限/);
  assert.match(html,/本档已用 14 m³/);
  assert.doesNotMatch(html,/class="bar"|NaN|Infinity/);
});

test("regional, flat and incomplete data", () => {
  const html = makeCard({limits:[180,360], prices:[3.9,6.1,10.5],
    tier:2,annual:180,remaining:180,complete:false})._renderMain();
  assert.match(html,/180–360/);
  assert.match(html,/日记录不全/);
  const flat = makeCard({limits:[],price:3,annual:20})._renderMain();
  assert.match(flat,/固定单价 ¥3.00/);
  assert.doesNotMatch(flat,/class="rates"/);
});

test("hide zero amounts without hiding unavailable or outstanding amounts", () => {
  const card = new (customElements.get("jinan-water-card"))();
  card.setConfig({gs: "123"});
  const states = {};
  card._hass = {states};
  for (const key of ["balance", "pending_fee", "penalty_fee"]) {
    states["sensor.jinan_water_"+key+"_123"] = {state: "0.00"};
  }
  assert.doesNotMatch(card._renderMain(), /class="metrics"/);
  states["sensor.jinan_water_pending_fee_123"].state = "8.4";
  assert.match(card._renderMain(), /待交水费[\s\S]*8\.40/);
  assert.doesNotMatch(card._renderMain(), /预存金额|违约金/);
  states["sensor.jinan_water_balance_123"].state = "unavailable";
  assert.match(card._renderMain(), /预存金额[\s\S]*--/);
});

test("daily calendar combines usage, cost and readings and supports paging", () => {
  const card = makeCard({});
  const graph = [{date:"2026-12-01", value:2, cost:10, ZhiDu:209, estimated:true}];
  card._hass.states["sensor.jinan_water_usage_detail_123"] = {attributes:{graph}};
  card._cal = {year:2026, month:12};
  card._panel = "calendar";
  const html = card._renderMain();
  assert.match(html,/估算/);
  assert.match(html,/用量 2 m³ · 表读数 209 m³/);
  assert.match(html,/¥10\.00/);
  graph[0].cost = null;
  assert.match(card._renderMain(),/¥ --/);
  card._shiftMonth(1);
  assert.match(card._renderMain(),/2027年/);
  assert.doesNotMatch(card._renderMain(),/data-action="show-day"/);
});
