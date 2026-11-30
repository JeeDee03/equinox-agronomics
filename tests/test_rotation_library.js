const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const RotationLibrary = require('../fieldshift/rotation-library.js');

const root = path.join(__dirname, '..');
const read = p => JSON.parse(fs.readFileSync(path.join(root, p), 'utf8'));
const library = RotationLibrary.create(read('data/rotations/crops.json'), read('data/rotations/strategies.json'));
const fixture = read('tests/fixtures/rotation-library.json');

const tuple = c => c.cycle.join('-') + '|' + c.cover + '|' + c.tillage + '|' + c.irrigation_alpha + '|' + c.strategy;

for (const item of fixture) {
  test(`browser library matches Python candidates: ${item.name}`, () => {
    const result = library.build(item.answers, item.normals, item.segments);
    assert.deepEqual(result.usable_crops, item.result.usable_crops);
    assert.deepEqual(result.candidates.map(tuple), item.result.candidates.map(tuple));
    result.candidates.forEach((c, i) => {
      const py = item.result.candidates[i];
      assert.equal(c.eligible, py.eligible, tuple(c));
      assert.deepEqual(c.filters, py.filters, tuple(c));
    });
    for (const seg of Object.keys(item.segments)) {
      for (const [crop, py] of Object.entries(item.result.crop_pool[seg])) {
        const js = result.crop_pool[seg][crop];
        assert.equal(js.status, py.status, crop);
        assert.ok(Math.abs(js.score - py.score) < 1e-9, crop);
        assert.deepEqual(js.reasons, py.reasons, crop);
      }
    }
  });
}

test('monthly normals from daily weather', () => {
  const days = [];
  for (let t = Date.UTC(2020, 0, 1); t < Date.UTC(2022, 0, 1); t += 86400000) days.push({t, low: 0, high: 10, rain: 2});
  const n = RotationLibrary.climateNormals(days);
  assert.deepEqual(n.years, [2020, 2021]);
  assert.ok(Math.abs(n.tavg_c[6] - 5) < 1e-12);
  assert.ok(Math.abs(n.annual_precip_mm - (366 + 365)) < 1e-9);
});
