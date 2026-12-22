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
  assert.match(card._renderLadder(180), /记录不全/);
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
    usage: "31", current_fee: "168", yearly_usage: "115",
  })) states["sensor.jinan_water_"+key+"_123"] = {state};
  states["sensor.jinan_water_tariff_123"] = {state:"济南城区居民",
    attributes:{ complete:true, billed_cost:449.4, unbilled:33.6 }};
  states["sensor.jinan_water_order_detail_123"] = {attributes:{graph:[
    {id:"1",read_date:"2026-12-06",used_current:31,total_amount:168,unpaid:true},
  ]}};
  card._hass = {states};
  const main = card._renderMain();
  assert.match(main,/抄表日期 2026-12-06/);
  assert.match(main,/数据日期 2026-12-21/);
  assert.match(main,/本年已出账 ¥ 449\.40/);
  assert.match(main,/预计未出账 ¥ 33\.60/);
  assert.match(card._renderOrdersPanel(),/5\.42 元\/m³/);
});
