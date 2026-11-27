const {test} = require('node:test');
const assert = require('node:assert/strict');
const site = require('../fieldshift/live-site.js');

function weather(rain, first = 2022, last = 2025) {
  const days = [];
  for (let t = Date.UTC(first-2,0,1); t < Date.UTC(last+1,0,1); t += 86400000) {
    days.push({t, low: 8, high: 25, rain, et: 4});
  }
  return {days, first, last};
}

const options = {
  month: 5, capacity: 120, budget: 100, cover: 'none', waterCost: 0.2,
  market: {maize: {yield: 8, price: 200, cost: 450}, soybean: {yield: 3, price: 400, cost: 250}}
};
const rotation = ['maize','soybean'];

test('dry-site water use respects the net seasonal budget and improves the water-limited yield index', () => {
  const dry = weather(0);
  const irrigated = site.simulate(rotation, dry, options);
  const rainfed = site.simulate(rotation, dry, {...options, budget: 0});
  assert.equal(irrigated.water, 1000);
  assert.equal(rainfed.water, 0);
  assert.ok(irrigated.deficit < rainfed.deficit);
  assert.ok(irrigated.relative > rainfed.relative);
  assert.ok(irrigated.worst >= 0 && irrigated.relative <= 1);
});

test('abundant local rain removes irrigation need in either hemisphere', () => {
  for (const month of [5, 11]) {
    const result = site.simulate(rotation, weather(8), {...options, month});
    assert.equal(result.water, 0);
    assert.equal(result.relative, 1);
    assert.ok(result.rain > 2900 && result.uncovered < result.rain);
    assert.equal(result.margin, ((8*200-450)+(3*400-250))/2);
  }
});

test('soil cover reduces rainfall exposure and unknown market inputs stay missing', () => {
  const rain = weather(3);
  const bare = site.simulate(rotation, rain, options);
  const rye = site.simulate(rotation, rain, {...options, cover:'postharvest_rye', market:{}});
  assert.ok(rye.uncovered < bare.uncovered);
  assert.equal(rye.rain, bare.rain);
  assert.equal(rye.margin, null);
});

test('NASA point parsing keeps leap days and rejects a wrong site, missing rain or ocean coverage', () => {
  const p = {T2M_MIN:{},T2M_MAX:{},PRECTOTCORR:{},GWETROOT:{}};
  for (const {t} of weather(3,2020,2020).days) {
    const date = new Date(t).toISOString().slice(0,10).replaceAll('-','');
    p.T2M_MIN[date]=3; p.T2M_MAX[date]=20; p.PRECTOTCORR[date]=3; p.GWETROOT[date]=0.5;
  }
  const raw = {geometry:{coordinates:[32,38]}, properties:{parameter:p},
    parameters:{T2M_MIN:{units:'C'},T2M_MAX:{units:'C'},PRECTOTCORR:{units:'mm/day'}}};
  const parsed = site.powerDays(raw,38,32,2020,2020);
  assert.equal(parsed.days.length,366);
  assert.equal(parsed.wet,0.5);
  assert.throws(()=>site.powerDays(raw,41.7,-95.8,2020,2020),/point/);
  p.PRECTOTCORR['20200229']=-999;
  assert.throws(()=>site.powerDays(raw,38,32,2020,2020),/20200229/);
  p.PRECTOTCORR['20200229']=0; p.GWETROOT={};
  assert.throws(()=>site.powerDays(raw,38,32,2020,2020),/land/);
});
