const assert = require("node:assert/strict");
const test = require("node:test");

global.window = {};
global.HTMLElement = class { attachShadow() {} };
global.customElements = new Map();
customElements.define = customElements.set;
require("../custom_components/jinan_water/www/jinan-water-card.js");

test("use backend water costs and regional limits", () => {
  const Card = customElements.get("jinan-water-card");
  const card = new Card();
  card.setConfig({ ...Card.getStubConfig(), gs: "123" });
  card._cal = { year: 2026, month: 1 };
  const records = [{ date: "2026-01-01", value: 2, cost: 10 }];
  card._hass = {states: {
    "sensor.jinan_water_usage_detail_123": { attributes: {graph: records} },
    "sensor.jinan_water_tariff_123": {
      state: "长清区居民", attributes: {limits: [180, 360], prices: [3.9, 6.1, 10.5], annual: 180, complete: true},
    },
  }};
  assert.match(card._renderLadder(180), /180-360/);
  assert.doesNotMatch(card._renderLadder(180), /记录不全/);
  card._hass.states["sensor.jinan_water_tariff_123"].attributes.complete = false;
  assert.match(card._renderMain(), /日记录不全/);
  assert.match(card._renderCalendarPanel(), /10\.00/);
  assert.doesNotMatch(card._renderDayChartPanel(), /NaN|198\.00/);
  assert.doesNotMatch(card._renderCalendarPanel(), /1 · 估算/);
  records[0].estimated = true;
  assert.match(card._renderCalendarPanel(), /1 · 估算/);
  assert.match(card._renderDayChartPanel(), /estimated/);
  records[0].cost = null;
  assert.match(card._renderCalendarPanel(), /¥ --/);
});

test("separate reading dates, settled and pending amounts and blended price", () => {
  const Card = customElements.get("jinan-water-card");
  const card = new Card();
  card.setConfig({gs: "123"});
  const states = {};
  for (const [key, state] of Object.entries({
    latest_meter_date: "2026-12-21", order_meter_date: "2026-12-06",
    usage: "31", current_fee: "168", yearly_usage: "107",
  })) states["sensor.jinan_water_"+key+"_123"] = {state};
  states["sensor.jinan_water_tariff_123"] = {state:"济南城区居民",
    attributes:{ complete:true, billing_year:2026, remaining:37, next_month:"2027-02", unbilled_start:"2026-12-07", unbilled_usage:8, billed_cost:449.4, unbilled:33.6 }};
  states["sensor.jinan_water_order_detail_123"] = {attributes:{graph:[
    {id:"1",read_date:"2026-12-06",used_current:31,total_amount:168,unpaid:true},
  ]}};
  card._hass = {states};
  const main = card._renderMain();
  assert.match(main,/抄表日期 2026-12-06/);
  assert.match(main,/数据日期 2026-12-21/);
  assert.match(main,/2026 年账单[\s\S]*已出账 107 m³[\s\S]*¥ 449\.40/);
  assert.match(main,/本期未出账[\s\S]*8 m³[\s\S]*预计水费 ¥ 33\.60/);
  assert.match(main,/预计 2027-02 出账/);
  assert.match(main,/本档剩余 37 m³/);
  assert.match(card._renderOrdersPanel(),/5\.42 元\/m³/);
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

test("month plot limits 380 daily readings, preserves gaps and supports paging", () => {
  const card = new (customElements.get("jinan-water-card"))();
  card.setConfig({gs: "123"});
  const graph = Array.from({length: 380}, (_, i) => ({
    date: new Date(Date.UTC(2025, 11, 7+i)).toISOString().slice(0, 10),
    value: i % 2, cost: (i % 2)*4.2, ZhiDu: 209,
  }));
  card._hass = {states: {"sensor.jinan_water_usage_detail_123": {attributes:{graph}}}};
  card._cal = {year: 2026, month: 12};
  const html = card._renderDayChartPanel();
  assert.equal(html.match(/data-action="show-day"/g).length, 21);
  assert.match(html, /已记录 21 天/);
  assert.match(html, /day-bar zero/);
  assert.match(html, /表读数 209 m³/);
  assert.doesNotMatch(html, /<circle|NaN|Infinity/);
  card._shiftMonth(-10);
  assert.match(card._renderDayChartPanel(), /已记录 28 天/);
  card._shiftMonth(11);
  assert.match(card._renderDayChartPanel(), /本月暂无用水记录/);
});
