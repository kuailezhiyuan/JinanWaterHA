const assert = require("node:assert/strict");
const test = require("node:test");

global.window = {};
global.HTMLElement = class { attachShadow() {} };
global.customElements = new Map();
customElements.define = customElements.set;
require("../custom_components/jinan_water/www/jinan-water-card.js");

test("use backend water costs and regional limits even with legacy card options", () => {
  const Card = customElements.get("jinan-water-card");
  const card = new Card();
  card.setConfig({ ...Card.getStubConfig(), gs: "123", price: 99 });
  card._cal = { year: 2026, month: 1 };
  const records = [{ date: "2026-01-01", value: 2, cost: 10 }];
  card._hass = {states: {
    "sensor.jinan_water_usage_detail_123": { attributes: {graph: records} },
    "sensor.jinan_water_tariff_123": {
      state: "长清区居民", attributes: {limits: [180, 360], prices: [3.9, 6.1, 10.5], annual: 180, complete: true},
    },
  }};
  assert.match(card._renderLadder(180, 0), /180-360/);
  assert.doesNotMatch(card._renderLadder(180, 0), /记录不全/);
  card._hass.states["sensor.jinan_water_tariff_123"].attributes.complete = false;
  assert.match(card._renderLadder(180, 0), /记录不全/);
  assert.match(card._renderCalendarPanel(), /10\.00/);
  assert.doesNotMatch(card._renderDayChartPanel(), /NaN|198\.00/);
  assert.doesNotMatch(card._renderCalendarPanel(), /1 · 估算/);
  records[0].estimated = true;
  assert.match(card._renderCalendarPanel(), /1 · 估算/);
  assert.match(card._renderDayChartPanel(), /estimated/);
  records[0].cost = null;
  assert.match(card._renderCalendarPanel(), /¥ --/);
});
