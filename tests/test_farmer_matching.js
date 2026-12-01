/* Run with node tests/test_farmer_matching.js from the Equinox Agronomics directory. */
"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const match = require("../fieldshift/farmer-matching.js");
const data = match.prepare(JSON.parse(fs.readFileSync(path.join(__dirname, "fixtures/v0-reference-results.json"), "utf8")));
const starter = {latitude: "41.7", longitude: "-95.8", rotation: ["maize","soybean"],
  tillage: "no_till", cover: "none", water: 0, unit: "mm", access: "yes", priority: "margin"};
const compare = (changes = {}) => match.compare(data, {...starter, ...changes});

assert.equal(compare().status, "ok");
assert.equal(compare().baseline.id, data.referenceId);
assert.equal(compare().approximate, false);
assert.equal(compare({rotation: ["soybean","maize"]}).baseline.id, "maize-soybean.p1.none.no_till.a1.temperature");
assert.equal(compare({rotation: ["sunflower","sunflower"]}).status, "unsupported_rotation");
assert.equal(compare({tillage: "reduced"}).status, "unsupported_tillage");
assert.equal(compare({longitude: "-95.81"}).status, "unsupported_location");
assert.equal(compare({longitude: ""}).status, "invalid");
assert.equal(compare({water: ""}).status, "invalid");
assert.equal(compare({water: "-1"}).status, "invalid");
assert.equal(compare({water: "Infinity"}).status, "invalid");
const irrigated = compare({rotation: ["soybean","maize"], cover: "postharvest_rye", water: 100});
assert.equal(irrigated.status, "ok");
assert.equal(irrigated.approximate, true);
assert.equal(irrigated.baseline.irrigated, true);
assert.equal(irrigated.enteredWater, 1000);
assert.equal(irrigated.baseline.worstFutureErosion.years, 3);
assert.equal(irrigated.baseline.worstFutureErosion.total, 31);
assert.equal(irrigated.baseline.worstFutureErosion.model, "mri_esm2_0");
assert.equal(irrigated.waterGap, irrigated.baseline.water - 1000);
assert.equal(compare({rotation: ["soybean","maize"],cover: "postharvest_rye", water: 1000, unit:"m3ha"}).baseline.id, irrigated.baseline.id);
assert.equal(compare({water: .001}).baseline.irrigated, true);
assert.equal(compare({water: 100,tillage: "conventional"}).status, "unsupported_irrigation");
assert.ok(compare({access: "no", water: 100}).alternatives.every(x => !x.plan.irrigated));
const zero = compare({priority: "water"});
assert.equal(zero.alternatives.length, 3);
assert.ok(zero.alternatives.every(x => x.plan.water === 0 && x.delta.margin > 0 && x.priorityEffect === "tied"));
assert.ok(zero.rankingNote.includes("already uses zero"));
assert.ok(zero.alternatives.every(x => x.delta.roi === null));
assert.ok(compare({priority: "water_return"}).alternatives.every(x => x.plan.irrigated && x.priorityEffect === "unknown"));
const favoured = {...data.plans.find(p => p.id !== data.referenceId), pass: true, failures: []};
const withPassing = match.compare({...data, plans: data.plans.map(p => p.id === favoured.id ? favoured : p)},starter);
assert.equal(withPassing.alternatives.length, 1);
assert.equal(withPassing.alternatives[0].plan.id, favoured.id);
console.log("Farmer matching checks passed for exact order, site support, management coverage, units, ranking and erosion.");

// Strategy filter: alternatives come from eligible rotation-library candidates.
{
  const fs = require('node:fs');
  const path = require('node:path');
  const root = path.join(__dirname, '..');
  const read = p => JSON.parse(fs.readFileSync(path.join(root, p), 'utf8'));
  const fixture = read('tests/fixtures/rotation-library.json')[0];
  const plan = (cycle, phase, cover, margin) => ({
    id: [cycle.join('-'), 'p' + phase, cover, 'no_till', 'a1', 'temperature'].join('.'),
    plan: {cycle, phase, cover, tillage: 'no_till', alpha: 1, sowing: 'temperature'},
    margin_usd_ha_year: margin, water_m3_ha_year: 0, water_roi_usd_m3: null, delta_soc_30_mg_c_ha: 0,
    j_clim: .5, historical_erosion_violations: 0, constraint_pass: true, failed_constraints: [],
    required_unconfirmed_operations: [], evidence_limits: [], by_initialization: {}
  });
  const packet = {
    settings: {site: {latitude: 41.7, longitude: -95.8}}, reference_id: 'maize-maize-soybean.p0.none.no_till.a1.temperature',
    plans: [plan(['maize', 'maize', 'soybean'], 0, 'none', 500), plan(['soybean', 'winter_wheat'], 0, 'none', 700),
            plan(['maize', 'maize', 'soybean'], 0, 'postharvest_rye', 450), plan(['maize'], 0, 'none', 900)],
    library: {crops: read('data/rotations/crops.json'), strategies: read('data/rotations/strategies.json'),
              normals: fixture.normals, segments: {A: 6.2}}
  };
  const data = match.prepare(packet);
  const input = {latitude: 41.7, longitude: -95.8, rotation: ['maize', 'maize', 'soybean'], tillage: 'no_till',
    cover: 'none', water: 0, unit: 'mm', access: 'no', priority: 'margin',
    answers: {irrigation_access: 'no', priorities: ['profit'], change_appetite: 'large', markets: {}, equipment: {}, forage_outlet: 'unknown'}};
  let res = match.compare(data, input);
  const ids = r => r.alternatives.map(a => a.plan.id.split('.').slice(0, 3).join('.'));
  assert.deepEqual(ids(res), ['soybean-winter_wheat.p0.none', 'maize-maize-soybean.p0.postharvest_rye']);
  assert.equal(res.alternatives[0].plan.candidate.strategy, 'legume_small_grain');   // continuous maize is a comparator only
  input.answers.markets = {winter_wheat: false};
  res = match.compare(data, input);
  assert.deepEqual(ids(res), ['maize-maize-soybean.p0.postharvest_rye']);
  assert.deepEqual(res.hidden.map(h => h.reasons), [['no local buyer for winter wheat']]);
  console.log('strategy filter: ok');
}
