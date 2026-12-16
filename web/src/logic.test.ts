import { describe, it } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

import {
  ago,
  date,
  disambiguateFileLabel,
  duration,
  fmt,
  formatQuantity,
  humaniseId,
  isNonFiniteLiteral,
  isNum,
  parseInputValue,
  parseIsoUtcMs,
  parseStrictNumber,
  plural,
  shortHash,
  signed,
  toleranceBand,
} from "./format.ts";
import { apiReducer, createFetchCoordinator, initialApiState, isAbortError } from "./fetchState.ts";
import {
  blockerKey,
  buildGraphIndex,
  changeCount,
  computePillarSegments,
  decodeSegment,
  findLineage,
  findNearestPointIndex,
  isSafeInternalHref,
  issueMode,
  nextIssueName,
  normalizeRoute,
  partitionFreezeBlockers,
  plansMatch,
  simulateRipple,
  sumReqCounts,
  toDemoHref,
  validateProjectRelPath,
} from "./graphLogic.ts";
import type { Graph, Precheck, ReadinessData, Summary } from "./types.ts";

describe("numeric formatting & parsing edge cases", () => {
  it("guards NaN, Infinity, null, undefined, and invalid precision digits in fmt/signed", () => {
    assert.equal(isNum(NaN), false);
    assert.equal(isNum(Infinity), false);
    assert.equal(isNum(-Infinity), false);
    assert.equal(isNum(42), true);

    assert.equal(fmt(null), "–");
    assert.equal(fmt(undefined), "–");
    assert.equal(fmt(NaN), "–");
    assert.equal(fmt(Infinity), "–");
    assert.equal(fmt(-Infinity), "–");
    assert.equal(fmt(12.3456, 0), "12.35");
    assert.equal(fmt(12.3456, -5), "12.35");
    assert.equal(fmt(12.3456, 500), "12.3456");
    assert.equal(fmt(12.3456, NaN), "12.35");

    assert.equal(signed(null), "–");
    assert.equal(signed(undefined), "–");
    assert.equal(signed(NaN), "–");
    assert.equal(signed(Infinity), "–");
    assert.equal(signed(-Infinity), "–");
    assert.equal(signed(0), "0");
    assert.equal(signed(-0), "0");
    assert.equal(signed(2.5), "+2.5");
    assert.equal(signed(-2.5), "−2.5");
  });

  it("handles malformed dates, future timestamps, and duration rounding edges", () => {
    assert.equal(date(null), "–");
    assert.equal(date("not-a-date"), "–");
    assert.equal(date("2026-12-04T09:05:00Z"), "4 Dec 2026 09:05");

    const baseNow = Date.parse("2026-12-04T10:00:00Z");
    assert.equal(ago("not-a-date", baseNow), "–");
    assert.equal(ago("2026-12-04T09:59:45Z", baseNow), "just now");
    assert.equal(ago("2026-12-04T10:15:00Z", baseNow), "in 15 min");

    assert.equal(duration(null), "–");
    assert.equal(duration(-3), "–");
    assert.equal(duration(NaN), "–");
    assert.equal(duration(Infinity), "–");
    assert.equal(duration(0.25), "250 ms");
    assert.equal(duration(0.9999), "1.0 s");
    assert.equal(duration(59.96), "1 min 0 s");
    assert.equal(duration(119.96), "2 min 0 s");

    assert.equal(shortHash(null), "–");
    assert.equal(shortHash("sha256:abcdef123456", 6), "abcdef");
    assert.equal(plural(NaN, "run"), "0 runs");
    assert.equal(plural(1, "analysis", "analyses"), "1 analysis");
  });

  it("rejects non-finite and hex strings in strict numeric input parsing", () => {
    assert.equal(parseStrictNumber("42"), 42);
    assert.equal(parseStrictNumber(" -3.14e-2 "), -0.0314);
    assert.equal(parseStrictNumber("Infinity"), null);
    assert.equal(parseStrictNumber("1e400"), null);
    assert.equal(parseStrictNumber("0x10"), null);
    assert.equal(parseStrictNumber(""), null);

    assert.equal(isNonFiniteLiteral("Infinity"), true);
    assert.equal(isNonFiniteLiteral("-Infinity"), true);
    assert.equal(isNonFiniteLiteral("NaN"), true);
    assert.equal(isNonFiniteLiteral("1e400"), true);
    assert.equal(isNonFiniteLiteral("12.5"), false);

    assert.equal(parseInputValue("0x10"), "0x10");
    assert.equal(parseInputValue("12.5"), 12.5);
  });
});

describe("apiReducer & AbortController race protection", () => {
  it("transitions state cleanly without losing cached data on refresh failure", () => {
    const init = initialApiState<string>(true);
    assert.deepEqual(init, { data: null, error: null, loading: true });

    const s1 = apiReducer(init, { type: "success", data: "v1" });
    assert.deepEqual(s1, { data: "v1", error: null, loading: false });

    const s2 = apiReducer(s1, { type: "start" });
    assert.deepEqual(s2, { data: "v1", error: null, loading: true });

    const s3 = apiReducer(s2, { type: "failure", error: "503 unavailable" });
    assert.deepEqual(s3, { data: "v1", error: "503 unavailable", loading: false });

    const s4 = apiReducer(s3, { type: "reset" });
    assert.deepEqual(s4, { data: null, error: null, loading: true });

    const s5 = apiReducer(s4, { type: "idle" });
    assert.deepEqual(s5, { data: null, error: null, loading: false });
  });

  it("aborts superseded requests and ignores stale out-of-order resolutions", () => {
    const coord = createFetchCoordinator();
    const first = coord.begin();
    assert.equal(first.isCurrent(), true);
    assert.equal(first.signal.aborted, false);

    // Starting a second fetch cancels the first AbortController and invalidates its token.
    const second = coord.begin();
    assert.equal(first.signal.aborted, true);
    assert.equal(first.isCurrent(), false);
    assert.equal(second.signal.aborted, false);
    assert.equal(second.isCurrent(), true);

    // Unmount / path-reset aborts active request.
    coord.abortAll();
    assert.equal(second.signal.aborted, true);
    assert.equal(second.isCurrent(), false);

    const abortErr = new Error("Aborted");
    abortErr.name = "AbortError";
    assert.equal(isAbortError(abortErr), true);
    assert.equal(isAbortError(new Error("Network error")), false);
  });
});

describe("DAG graph indexing, ripple, pillar geometry & security helpers", () => {
  const sampleGraph: Graph = {
    nodes: [
      { id: "p:mass", kind: "input", label: "Battery mass", status: "input", sub: "3.0 kg", ref: "mass" },
      { id: "a:sizing", kind: "analysis", label: "Sizing", status: "stale", sub: "sizing", ref: "sizing" },
      { id: "p:mtow", kind: "output", label: "MTOW", status: "stale", sub: "14 kg", ref: "mtow" },
      { id: "r:R1", kind: "requirement", label: "Max take-off mass", status: "stale", sub: "<= 15 kg", ref: "R1" },
    ],
    edges: [
      { id: "e1", source: "p:mass", target: "a:sizing", stale: true },
      { id: "e2", source: "a:sizing", target: "p:mtow", stale: true },
      { id: "e3", source: "p:mtow", target: "r:R1", stale: false },
      { id: "e-dangling", source: "p:missing", target: "r:R1", stale: true },
    ],
  };

  it("prunes dangling edges and walks upstream/downstream lineage in O(V+E)", () => {
    const idx = buildGraphIndex(sampleGraph);
    assert.equal(idx.validEdges.length, 3);
    assert.equal(findLineage(idx, "p:nonexistent"), null);

    const lineage = findLineage(idx, "a:sizing");
    assert.deepEqual(Array.from(lineage ?? []).sort(), ["a:sizing", "p:mass", "p:mtow", "r:R1"]);

    const ripple = simulateRipple(sampleGraph, "p:mass", idx);
    assert.ok(ripple);
    assert.deepEqual(ripple.analyses, ["sizing"]);
    assert.deepEqual(ripple.outputs, ["mtow"]);
    assert.deepEqual(ripple.requirements, ["R1"]);
    assert.equal(ripple.depth["r:R1"], 3);
  });

  it("computes bounded non-negative PillarBar SVG segments without overflow", () => {
    const empty = computePillarSegments({ pass: 0, marginal: 0, fail: 0, stale: 0, unverified: 0, total: 0 });
    assert.equal(empty.total, 0);
    assert.equal(empty.segments.length, 0);

    const skewed = computePillarSegments({ pass: 1000, marginal: 1, fail: 1, stale: 1, unverified: 1, total: 1004 }, 200, 1.5);
    assert.equal(skewed.total, 1004);
    assert.equal(skewed.segments.length, 5);
    for (const seg of skewed.segments) {
      assert.ok(seg.width > 0, `expected positive width for ${seg.key}, got ${seg.width}`);
      assert.ok(seg.x + seg.width <= 200.001, `segment ${seg.key} overflowed width 200`);
    }
  });

  it("handles issue modes, padded issue increment, route/path safety, and change counts", () => {
    assert.equal(issueMode({ imported: { record: "EXT", sha256: null, record_time: null, note: "" }, signed_off: false, waiver: "w", waiver_id: "W-1" }), "imported");
    assert.equal(issueMode({ imported: null, signed_off: true, waiver: null, waiver_id: "W-1" }), "waived");
    assert.equal(issueMode({ imported: null, signed_off: true, waiver: null, waiver_id: null }), "issued");

    assert.equal(blockerKey({ kind: "requirement", id: "R1" }), "requirement:R1");
    assert.equal(nextIssueName(["A.01", "A.02"]), "A.03");
    assert.equal(nextIssueName(["A.1", "A.2", "A.3"]), "A.4");
    assert.equal(nextIssueName([]), "A.1");

    assert.equal(decodeSegment("R1%20test"), "R1 test");
    assert.equal(decodeSegment("%E0%A4%A"), "%E0%A4%A");

    assert.equal(isSafeInternalHref("/requirements/R1"), true);
    assert.equal(isSafeInternalHref("//evil.example"), false);
    assert.equal(isSafeInternalHref("/\\evil.example"), false);
    assert.equal(isSafeInternalHref("javascript:alert(1)"), false);
    assert.equal(normalizeRoute("//evil.example"), "/");
    assert.equal(normalizeRoute("requirements/R1"), "/requirements/R1");

    assert.equal(validateProjectRelPath("data/test.txt"), null);
    assert.ok(validateProjectRelPath("/etc/passwd"));
    assert.ok(validateProjectRelPath("../secret.txt"));
    assert.ok(validateProjectRelPath("C:\\Windows\\win.ini"));

    assert.equal(changeCount([{ source: "initial" }, { source: "manual" }]), 1);
    assert.equal(changeCount([{ source: "manual" }]), 1);
  });

  it("normalizes naive ISO timestamps to UTC, preserves threshold precision, and resolves unit/file labels", () => {
    const naiveMs = parseIsoUtcMs("2026-12-04T09:05:00");
    const utcMs = parseIsoUtcMs("2026-12-04T09:05:00Z");
    assert.equal(naiveMs, utcMs);
    assert.equal(parseIsoUtcMs("2026-12-04 09:05:00"), utcMs);
    assert.equal(date("2026-12-04T09:05:00"), "4 Dec 2026 09:05");

    assert.equal(toleranceBand({ abs: 0.2, rel: 0.05 }, 10), 0.5);
    assert.equal(toleranceBand({ abs: 0.2, rel: 0.05 }, "not-a-number"), null);
    assert.equal(toleranceBand({ abs: 0.2, rel: 0.05 }, null), null);
    assert.equal(toleranceBand({ abs: 0, rel: 0 }, 10), null);

    assert.equal(humaniseId("cruise_ms"), "Cruise MS");
    assert.equal(humaniseId("latency_ms", "ms"), "Latency");
    assert.equal(humaniseId("battery_mass_kg"), "Battery mass");
    assert.equal(humaniseId("sys_m"), "Sys m");

    assert.equal(
      disambiguateFileLabel("out/cost.csv", undefined, ["out/cost.csv", "data/cost.csv"]),
      "out/cost.csv",
    );
    assert.equal(
      disambiguateFileLabel("data/cost.csv", undefined, ["out/cost.csv", "data/cost.csv"]),
      "data/cost.csv",
    );
    assert.equal(
      disambiguateFileLabel("data/mass_layout.json", undefined, ["data/mass_layout.json", "data/aero.json"]),
      "mass_layout.json",
    );
    assert.equal(disambiguateFileLabel("out/cost.csv"), "out/cost.csv");

    assert.equal(formatQuantity(1000.4, "kg"), "1,000.4 kg");
    assert.equal(formatQuantity(99.96, "%"), "99.96 %");
    assert.equal(formatQuantity(4.1, "%"), "4.1 %");
    assert.equal(formatQuantity(100.45, "USD"), "US$100.45");
    assert.equal(formatQuantity(12.345, "kg", { threshold: 12.34, band: 0.05 }), "12.345 kg");
  });

  it("supports preview ripple state, # encoding in DEMO_MODE links, O(log N) lookup, plan matching, and fail-closed freeze partitioning", () => {
    const idx = buildGraphIndex(sampleGraph);
    const preview = simulateRipple(sampleGraph, "p:mass", idx, "preview");
    assert.equal(preview?.state, "preview");

    assert.equal(toDemoHref("/requirements/R1?tab=chain"), "#/requirements/R1?tab=chain");
    assert.equal(toDemoHref("/parameters/foo#bar?tab=1"), "#/parameters/foo%23bar?tab=1");

    assert.equal(findNearestPointIndex([], 5), -1);
    assert.equal(findNearestPointIndex([42], 99), 0);
    assert.equal(findNearestPointIndex([10, 20, 50, 100], 5), 0);
    assert.equal(findNearestPointIndex([10, 20, 50, 100], 34), 1);
    assert.equal(findNearestPointIndex([10, 20, 50, 100], 36), 2);
    assert.equal(findNearestPointIndex([10, 20, 50, 100], 150), 3);

    assert.equal(plansMatch(["a", "b"], ["a", "b"]), true);
    assert.equal(plansMatch(["a", "b"], ["b", "a"]), false);
    assert.equal(plansMatch(["a"], ["a", "b"]), false);

    assert.equal(sumReqCounts({ pass: 11, marginal: 1 }), 12);

    const nullPart = partitionFreezeBlockers(null);
    assert.equal(nullPart.contractValid, false);
    assert.equal(nullPart.hardLocked, true);

    const malformed = { variant: "base", ok: false } as unknown as Precheck;
    const malPart = partitionFreezeBlockers(malformed);
    assert.equal(malPart.contractValid, false);
    assert.equal(malPart.hardLocked, true);
    assert.equal(malPart.waivableBlockers.length, 0);

    const mixedPre: Precheck = {
      variant: "base",
      stale: [],
      stale_requirements: [],
      failing: ["B1", "M2"],
      marginal: [],
      unverified: [],
      ok: false,
      non_waivable: [],
      waivable_blockers: [
        { id: "B1", kind: "requirement", domain: "build", status: "fail", value: 0, threshold: 1, detail: "hard" },
        { id: "M2", kind: "requirement", domain: "aircraft", status: "fail", value: 13, threshold: 12, detail: "soft" },
      ],
    };
    const part = partitionFreezeBlockers(mixedPre, [
      { id: "B1", waivable: false },
      { id: "M2", waivable: true },
    ]);
    assert.equal(part.contractValid, true);
    assert.equal(part.hardLocked, true);
    assert.deepEqual(part.nonWaivable, ["B1"]);
    assert.deepEqual(part.waivableBlockers.map((b) => b.id), ["M2"]);
  });

  it("verifies demoData.json schema contract and zero host path leakage", () => {
    const raw = readFileSync(new URL("./demoData.json", import.meta.url), "utf8");
    const store = JSON.parse(raw) as Record<string, unknown>;
    assert.ok("/summary" in store);
    assert.ok("/readiness" in store);
    assert.ok("/rerun/plan" in store);
    assert.ok("/stale" in store);

    const summary = store["/summary"] as Summary;
    assert.equal(summary.project.schema_version, 2);
    const readiness = store["/readiness"] as ReadinessData;
    assert.equal(readiness.pillars.length, 4);
    for (const p of readiness.pillars) {
      assert.equal(typeof p.blocking_fail, "number");
      assert.equal(typeof p.blockers, "number");
    }
    assert.ok(Array.isArray(readiness.precheck.non_waivable));
    assert.ok(Array.isArray(readiness.precheck.waivable_blockers));

    const rerunPlan = store["/rerun/plan"] as { plan?: unknown[] };
    assert.ok(Array.isArray(rerunPlan.plan));

    assert.equal(/(?:C:\\Users|C:\/Users|\/home\/|\/Users\/|file:\/\/)/i.test(raw), false);
  });
});
