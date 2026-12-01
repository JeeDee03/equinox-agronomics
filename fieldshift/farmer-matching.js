/* Farm comparison against a published, site-specific Equinox Agronomics experiment. */
(function (root) {
  "use strict";

  const metrics = ["margin", "water", "roi", "soil", "climate", "erosion"];
  const priorities = ["margin", "water", "soil", "climate", "water_return"];
  const covers = ["none", "postharvest_rye", "early_rye", "early_rye_green"];
  const pretty = value => value.replaceAll("_", " ");
  const isNumber = value => typeof value === "number" && Number.isFinite(value);

  function numberInput(value) {
    if (typeof value === "number") return value;
    if (typeof value !== "string" || !value.trim()) return NaN;
    return Number(value.trim());
  }

  function rotationKey(crops) {
    return JSON.stringify(crops);
  }

  function prepare(results) {
    const site = results.settings.site;
    const plans = results.plans.map(row => {
      const policy = row.plan;
      const rotation = policy.cycle.map((_, index) => policy.cycle[(index + policy.phase) % policy.cycle.length]);
      let worstFutureErosion = null;
      for (const state of Object.values(row.by_initialization || {})) {
        for (const [model, s] of Object.entries(state.soil || {})) {
          if (model === "historical" || !isNumber(s.violation_count)) continue;
          if (!worstFutureErosion || s.violation_count > worstFutureErosion.years ||
              (s.violation_count === worstFutureErosion.years && s.max_erosion_ratio > worstFutureErosion.maxRatio)) {
            worstFutureErosion = {model, years: s.violation_count, total: s.years, maxRatio: s.max_erosion_ratio};
          }
        }
      }
      return {
        id: row.id, rotation, tillage: policy.tillage, cover: policy.cover,
        irrigated: policy.alpha < 1, alpha: policy.alpha, sowing: policy.sowing,
        margin: row.margin_usd_ha_year, water: row.water_m3_ha_year,
        roi: row.water_roi_usd_m3, soil: row.delta_soc_30_mg_c_ha, climate: row.j_clim,
        erosion: row.historical_erosion_violations, worstFutureErosion, pass: row.constraint_pass,
        failures: row.failed_constraints, operations: row.required_unconfirmed_operations || [],
        evidence: row.evidence_limits || [], strategy: row.strategy || null, flags: row.flags || {},
        support: row.support_needed || null, segmentErosion: row.segment_erosion || null,
        nitrate: isNumber(row.nitrate_index) ? row.nitrate_index : null
      };
    });
    const unique = new Map(plans.map(plan => [rotationKey(plan.rotation), plan.rotation]));
    return { site, plans, rotations: Array.from(unique.values()), referenceId: results.reference_id,
      library: results.library || null, segments: results.segments || null };
  }

  const rejected = (status, message) => ({
    status, message, baseline: null, alternatives: [], enteredWater: null, waterGap: null
  });

  function deltas(candidate, baseline) {
    const result = {};
    for (const key of metrics) {
      result[key] = isNumber(candidate[key]) && isNumber(baseline[key]) ? candidate[key] - baseline[key] : null;
    }
    return result;
  }

  function changes(candidate, baseline) {
    const out = [];
    if (rotationKey(candidate.rotation) !== rotationKey(baseline.rotation)) {
      out.push("Crop order: " + candidate.rotation.map(pretty).join(" → "));
    }
    if (candidate.tillage !== baseline.tillage) out.push("Tillage: " + pretty(candidate.tillage));
    if (candidate.cover !== baseline.cover) {
      out.push(candidate.cover === "none" ? "Remove the cover crop" : "Cover crop: " + pretty(candidate.cover));
    }
    if (candidate.irrigated !== baseline.irrigated) out.push(candidate.irrigated ? "Add irrigation" : "Use rainfall only");
    else if (candidate.alpha !== baseline.alpha) out.push("Change the irrigation trigger");
    if (candidate.sowing !== baseline.sowing) out.push("Change the sowing rule");
    return out;
  }

  function compare(data, input) {
    const latitude = numberInput(input.latitude), longitude = numberInput(input.longitude);
    if (!Number.isFinite(latitude) || !Number.isFinite(longitude) || Math.abs(latitude) > 90 || Math.abs(longitude) > 180) {
      return rejected("invalid", "Enter a latitude from −90 to 90 and a longitude from −180 to 180.");
    }
    if (Math.abs(latitude - data.site.latitude) > 1e-8 || Math.abs(longitude - data.site.longitude) > 1e-8) {
      return rejected("unsupported_location", "Choose Enter field coordinates to load NASA weather and compare rotations at this field.");
    }
    if (!Array.isArray(input.rotation) || !input.rotation.length || !input.rotation.every(crop => typeof crop === "string" && crop)) {
      return rejected("invalid", "Choose the crops in order, starting with your first crop.");
    }
    if (!["no_till", "conventional", "reduced"].includes(input.tillage) || !covers.includes(input.cover)) {
      return rejected("invalid", "Choose a tillage method and a cover-crop practice.");
    }
    if (!["yes", "no", "unknown"].includes(input.access) || !priorities.includes(input.priority)) {
      return rejected("invalid", "Choose your irrigation access and comparison priority.");
    }
    const amount = numberInput(input.water);
    const enteredWater = input.unit === "mm" ? amount * 10 : amount;
    if (!["mm", "m3ha"].includes(input.unit) || !Number.isFinite(enteredWater) || enteredWater < 0) {
      return rejected("invalid", "Enter a nonnegative annual net irrigation amount and select its unit. Enter zero for a rainfed field.");
    }
    const ordered = rotationKey(input.rotation);
    const sameRotation = data.plans.filter(plan => rotationKey(plan.rotation) === ordered);
    if (!sameRotation.length) return rejected("unsupported_rotation", "This crop order has no published run. Choose a tested crop sequence or load the Iowa example.");
    if (!sameRotation.some(plan => plan.tillage === input.tillage)) {
      return rejected("unsupported_tillage", "This tillage method was not simulated for the selected crop order. Load the Iowa example to explore a tested combination.");
    }
    const sameManagement = sameRotation.filter(plan => plan.tillage === input.tillage && plan.cover === input.cover);
    if (!sameManagement.length) return rejected("unsupported_cover", "This cover-crop and tillage combination has no published run. Load the Iowa example to explore a tested combination.");
    // Water use and equipment access refer to different things. A farm may have
    // irrigated previously even when irrigation is unavailable next season.
    const matching = sameManagement.filter(plan => plan.irrigated === (enteredWater > 0) && isNumber(plan.water));
    if (!matching.length) {
      const supply = enteredWater === 0 ? "rainfed" : "irrigated";
      return rejected("unsupported_irrigation", "No " + supply + " run matches this rotation, tillage and cover.");
    }
    matching.sort((a, b) => Math.abs(a.water - enteredWater) - Math.abs(b.water - enteredWater) || a.id.localeCompare(b.id));
    const baseline = matching[0];
    const waterGap = baseline.water - enteredWater;
    const approximate = enteredWater > 0 && Math.abs(waterGap) > 1e-8;
    const metric = input.priority === "water_return" ? "roi" : input.priority;
    const sign = metric === "water" ? -1 : 1;
    let other = data.plans.filter(plan => plan.id !== baseline.id &&
      (input.access !== "no" || !plan.irrigated) && isNumber(plan[metric]));
    // Strategy filter: keep plans that an eligible candidate from the rotation
    // library proposes for this farm, and say why the rest are hidden.
    let candidates = null, hidden = [];
    const Library = typeof RotationLibrary !== "undefined" ? RotationLibrary
      : root.RotationLibrary || (typeof require === "function" ? require("./rotation-library.js") : null);
    if (data.library && data.library.normals && Library && input.answers) {
      const lib = Library.create(data.library.crops, data.library.strategies);
      const answers = Object.assign({}, input.answers, {
        current: {cycle: input.rotation, cover: input.cover, tillage: input.tillage, irrigation_alpha: baseline.alpha}});
      candidates = lib.build(answers, data.library.normals, data.library.segments || {main: null});
      const byKey = new Map();
      for (const c of candidates.candidates) {
        const k = [c.cycle.join("|"), c.cover, c.tillage, c.irrigation_alpha].join("/");
        if (!byKey.has(k)) byKey.set(k, c);
      }
      const keyOf = plan => [lib.canonical(plan.rotation).join("|"), plan.cover, plan.tillage, plan.alpha].join("/");
      const kept = [];
      for (const plan of other) {
        const c = byKey.get(keyOf(plan));
        if (!c || c.role !== "candidate" || c.strategy === "current") continue;
        if (!c.eligible) {
          const why = Object.values(c.filters).filter(f => f.outcome === "fail").flatMap(f => f.reasons);
          hidden.push({plan, reasons: why});
          continue;
        }
        kept.push(Object.assign({}, plan, {candidate: c}));
      }
      other = kept;
    }
    const eligible = other.filter(plan => plan.pass);
    let pool = eligible.length ? eligible : other;
    let rankingNote = eligible.length ? "Plans passing all active limits are ranked first." :
      "No alternative passes all active limits. These are comparisons of tested scenarios.";
    if (metric === "water" && baseline.water === 0) {
      const rainfed = pool.filter(plan => !plan.irrigated && plan.water === 0);
      if (rainfed.length) {
        pool = rainfed;
        rankingNote += " Your baseline already uses zero irrigation. These alternatives remain rainfed and are ordered by operating margin.";
      }
    }
    const ranked = pool.map(plan => ({
      plan, delta: deltas(plan, baseline), changes: changes(plan, baseline)
    }));
    ranked.sort((a, b) => sign * (b.plan[metric] - a.plan[metric]) ||
      b.plan.margin - a.plan.margin || a.changes.length - b.changes.length || a.plan.id.localeCompare(b.plan.id));
    // One card per distinct plan (crop order, cover, tillage, water): rotation
    // phases of the same plan would otherwise fill the list.
    const seen = new Set(), distinct = [];
    for (const item of ranked) {
      const k = [JSON.stringify(item.plan.rotation.slice().sort()), item.plan.cycleKey || item.plan.id.split(".")[0],
        item.plan.cover, item.plan.tillage, item.plan.alpha].join("/");
      if (seen.has(k)) continue;
      seen.add(k); distinct.push(item);
    }
    const alternatives = distinct.slice(0, candidates ? 4 : 3);
    for (const item of alternatives) {
      const delta = item.delta[metric];
      item.priorityEffect = !isNumber(delta) ? "unknown" : Math.abs(delta) < 1e-8 ? "tied" : sign * delta > 0 ? "better" : "worse";
    }
    return {
      status: "ok", baseline, alternatives, enteredWater, waterGap, approximate, candidates, hidden,
      rankingNote, priorityMetric: metric, eligibleCount: eligible.length, comparedCount: other.length,
      message: approximate ? "Closest simulated irrigation level for your exact crop order, tillage and cover. Your entered water use is shown separately." :
        "Published scenario with your crop order, tillage, cover and irrigation setting."
    };
  }

  const api = { prepare, compare };
  root.FarmerMatch = api;
  if (typeof module !== "undefined" && module.exports) module.exports = api;
})(globalThis);
