/** IWU counts verified jobs that meet declared resource limits.
 * Use Outcomes, merge and pairedBounds. Original S20 exports remain available.
 */
import { createHash } from "node:crypto";

export const OUTCOMES_PROFILE = "iwu.outcomes/1-draft";
const CELLS = ["pass", "fail", "unknown"].flatMap((verdict) =>
  ["met", "exceeded", "unknown"].map((budget) => `${verdict}.${budget}`),
);
const TOTALS = ["jobs", "passed", "qualified", "missed", "unknown"];
const RATES = ["per_1000", "lower_per_1000", "upper_per_1000"];
const FIELDS = ["profile", "contract", "system", "limits", "limits_id", "counts", ...TOTALS, ...RATES];
const ID = /^[a-zA-Z0-9][a-zA-Z0-9._:/-]{0,95}$/;
const RESOURCE = /^[a-z][a-z0-9_]{0,63}$/;

function keysOf(object, label, expected) {
  if (object === null || typeof object !== "object"
    || ![null, Object.prototype].includes(Object.getPrototypeOf(object))) {
    throw new TypeError(`${label} must be a plain object`);
  }
  const keys = Reflect.ownKeys(object);
  for (const key of keys) {
    const descriptor = Object.getOwnPropertyDescriptor(object, key);
    if (typeof key !== "string" || !descriptor.enumerable || !Object.hasOwn(descriptor, "value")) {
      throw new TypeError(`${label} must contain only enumerable string data properties`);
    }
  }
  if (expected && (keys.length !== expected.length || keys.some((key) => !expected.includes(key)))) {
    throw new TypeError(`invalid ${label} fields`);
  }
  return keys;
}

function checkAmounts(object, isLimit) {
  const label = isLimit ? "limits" : "resources";
  const keys = keysOf(object, label);
  for (const key of keys) {
    if (!RESOURCE.test(key)) throw new TypeError(`invalid ${label} name`);
    const value = object[key];
    if (value === null && !isLimit) continue;
    if (!Number.isFinite(value) || value < 0 || value > Number.MAX_SAFE_INTEGER
      || (isLimit && value === Number.MAX_SAFE_INTEGER)) {
      throw new TypeError(`invalid ${label}.${key}`);
    }
  }
  return keys;
}

function metadata(contract, system, limits) {
  for (const value of [contract, system]) {
    if (typeof value !== "string" || !ID.test(value)) throw new TypeError("invalid contract or system");
  }
  const copy = {};
  const hash = createHash("sha256");
  const bytes = Buffer.alloc(8);
  for (const key of checkAmounts(limits, true).sort()) {
    copy[key] = limits[key] === 0 ? 0 : limits[key];
    bytes.writeDoubleBE(copy[key]);
    hash.update(`${key}=${bytes.toString("hex")}\n`, "ascii");
  }
  return { profile: OUTCOMES_PROFILE, contract, system, limits: copy, limits_id: hash.digest("hex") };
}

function emptyCounts() {
  return Object.fromEntries(CELLS.map((key) => [key, 0]));
}

function reportFor(meta, counts) {
  const jobs = CELLS.reduce((total, key) => total + counts[key], 0);
  if (!Number.isSafeInteger(jobs)) throw new RangeError("job count exceeds safe integer range");
  const qualified = counts["pass.met"];
  const passed = qualified + counts["pass.exceeded"] + counts["pass.unknown"];
  const unknown = counts["unknown.met"] + counts["unknown.unknown"] + counts["pass.unknown"];
  const rate = (n) => jobs === 0 ? null : n / jobs * 1000;
  return {
    ...meta, limits: { ...meta.limits }, counts: { ...counts },
    jobs, passed, qualified, missed: jobs - qualified - unknown, unknown,
    per_1000: unknown === 0 ? rate(qualified) : null,
    lower_per_1000: rate(qualified),
    upper_per_1000: rate(qualified + unknown),
  };
}

function checkBudget(limits, resources) {
  checkAmounts(resources, false);
  let status = "met";
  for (const key of Object.keys(limits)) {
    if (!Object.hasOwn(resources, key) || resources[key] === null) status = "unknown";
    else if (resources[key] > limits[key]) return "exceeded";
  }
  return status;
}

export class Outcomes {
  #meta;
  #counts = emptyCounts();
  #jobs = 0;
  #counter;
  #exportErrors = 0;

  constructor(contract, system, options = {}) {
    for (const key of keysOf(options, "options")) {
      if (key !== "limits" && key !== "meter") throw new TypeError("unknown option");
    }
    this.#meta = metadata(contract, system, Object.hasOwn(options, "limits") ? options.limits : {});
    const meter = Object.hasOwn(options, "meter") ? options.meter : null;
    if (meter !== null) {
      if (typeof meter?.createCounter !== "function") throw new TypeError("invalid meter");
      this.#counter = meter.createCounter("iwu.job.count", {
        unit: "{job}",
        description: "Terminal jobs by verifier result and resource limits.",
      });
      if (typeof this.#counter?.add !== "function") throw new TypeError("invalid counter");
    }
  }

  get exportErrors() {
    return this.#exportErrors;
  }

  record(accepted, resources = {}) {
    if (arguments.length > 2) throw new TypeError("record accepts only verdict and resources");
    if (accepted !== null && typeof accepted !== "boolean") throw new TypeError("invalid verdict");
    const verdict = accepted === null ? "unknown" : accepted ? "pass" : "fail";
    const budget = checkBudget(this.#meta.limits, resources);
    if (this.#jobs === Number.MAX_SAFE_INTEGER) throw new RangeError("job count exceeds safe integer range");
    this.#jobs += 1;
    this.#counts[`${verdict}.${budget}`] += 1;
    if (this.#counter) {
      try {
        this.#counter.add(1, {
          "iwu.contract": this.#meta.contract,
          "iwu.system": this.#meta.system,
          "iwu.limits.id": this.#meta.limits_id,
          "iwu.verdict": verdict,
          "iwu.budget": budget,
        });
      } catch {
        // The local count is committed. Retrying this record would double count it.
        this.#exportErrors += 1;
      }
    }
    if (verdict === "fail" || budget === "exceeded") return "missed";
    return verdict === "pass" && budget === "met" ? "qualified" : "unknown";
  }

  report() {
    return reportFor(this.#meta, this.#counts);
  }
}

function validate(report) {
  keysOf(report, "report", FIELDS);
  const meta = metadata(report.contract, report.system, report.limits);
  if (report.profile !== OUTCOMES_PROFILE || report.limits_id !== meta.limits_id) {
    throw new TypeError("invalid profile or limits digest");
  }
  const noLimits = Object.keys(meta.limits).length === 0;
  const counts = report.counts;
  for (const key of keysOf(counts, "counts", CELLS)) {
    if (!Number.isSafeInteger(counts[key]) || counts[key] < 0) throw new TypeError("invalid count");
    if (noLimits && !key.endsWith(".met") && counts[key] !== 0) {
      throw new TypeError("budget must always be met with no limits");
    }
  }
  const expected = reportFor(meta, counts);
  for (const key of TOTALS) {
    if (report[key] !== expected[key]) throw new TypeError(`inconsistent ${key}`);
  }
  for (const key of RATES) {
    const actual = report[key];
    const valid = expected[key] === null ? actual === null
      : Number.isFinite(actual) && actual >= 0 && actual <= 1000
        && Math.abs(actual - expected[key]) <= 1e-9;
    if (!valid) throw new TypeError(`inconsistent ${key}`);
  }
  return meta;
}

/** Combine disjoint job populations. Aggregates cannot detect duplicate jobs. */
export function merge(reports) {
  if (!Array.isArray(reports) || reports.length === 0) throw new TypeError("reports must be a nonempty array");
  const counts = emptyCounts();
  let meta;
  for (const report of reports) {
    const current = validate(report);
    meta ??= current;
    if (current.contract !== meta.contract || current.system !== meta.system
      || current.limits_id !== meta.limits_id) {
      throw new TypeError("incompatible reports");
    }
    for (const key of CELLS) counts[key] += report.counts[key];
  }
  return reportFor(meta, counts);
}

// Optional comparison of matched jobs at two service levels.

function extremes(tight, relaxed) {
  if (tight === 1 && relaxed === 0) {
    throw new RangeError("Tight success must imply relaxed success");
  }
  // The feasible pairs form a chain 00 <= 01 <= 11. Propagate forced flags
  // before filling any remaining nulls with zeros or ones.
  if (tight === 1) relaxed = 1;
  if (relaxed === 0) tight = 0;
  return { min: [tight ?? 0, relaxed ?? 0], max: [tight ?? 1, relaxed ?? 1] };
}

function add(totals, candidate, reference) {
  const tight = candidate[0] - reference[0];
  const relaxed = candidate[1] - reference[1];
  totals.tight += tight;
  totals.relaxed += relaxed;
  // Each system loses at most one success, so the change is -1, 0 or 1.
  if (tight < relaxed) totals.down++;
  if (tight > relaxed) totals.up++;
}

/**
 * Bound candidate minus reference successes when exactly m shared jobs are tight.
 * Stream [candidateTight, candidateRelaxed, referenceTight, referenceRelaxed]
 * rows of 0, 1 or null. Both tiers must rescore the same job outcomes. Unknown
 * flags may vary freely subject to nesting. Unresolved endpoint totals are null.
 */
export function pairedBounds(rows, m) {
  if (!Number.isSafeInteger(m) || m < 0) throw new RangeError("Invalid tight job count");
  const low = { tight: 0, relaxed: 0, down: 0, up: 0 };
  const high = { ...low };
  let n = 0;
  for (const row of rows) {
    if (!Array.isArray(row) || row.length !== 4) {
      throw new TypeError("Expected four outcomes per matched job");
    }
    for (const bit of row) {
      if (bit !== 0 && bit !== 1 && bit !== null) {
        throw new TypeError("Each outcome must be 0, 1 or null");
      }
    }
    const candidate = extremes(row[0], row[1]);
    const reference = extremes(row[2], row[3]);
    // These completions attain the respective extrema for every assignment.
    add(low, candidate.min, reference.max);
    add(high, candidate.max, reference.min);
    if (++n > Number.MAX_SAFE_INTEGER) throw new RangeError("Too many jobs");
  }
  if (n === 0) throw new TypeError("Expected a nonempty stream of matched jobs");
  if (m > n) throw new RangeError("Tight job count exceeds total jobs");
  // Choose helpful changes first, then neutral jobs, then any forced opposites.
  const lo = low.relaxed - Math.min(m, low.down) + Math.max(0, m - (n - low.up));
  const hi = high.relaxed + Math.min(m, high.up) - Math.max(0, m - (n - high.down));
  return {
    n, m, lo, hi,
    tight: low.tight === high.tight ? low.tight : null,
    relaxed: low.relaxed === high.relaxed ? low.relaxed : null,
  };
}

// S20 compatibility. Scores are in bits, separate from job counts.

export const SPEC_VERSION = "IWU-S20/0.2-draft";
export const SCALE_BITS = 20;
export const SCALE = 2 ** SCALE_BITS;
const MAX_SAFE_INTEGER = Number.MAX_SAFE_INTEGER;
const DERIVED_REL_TOL = 4 * Number.EPSILON;
const RECORD_FIELDS = new Set([
  "schema", "episode_id", "system_id", "block_id", "registry_id", "stratum_id",
  "verifier_id", "reference_id", "reference_ticks", "reference_denominator",
  "reference_source", "accepted", "identity_sha256", "reference_probability",
  "difficulty_bits", "iwu", "resources",
]);

export class IWUError extends Error {}

function identifier(value, label) {
  if (typeof value !== "string" || value.trim() === "") {
    throw new IWUError(`${label} must be a non-empty string`);
  }
  const normalized = value.normalize("NFC");
  if (normalized !== normalized.trim()) {
    throw new IWUError(`${label} must not have leading or trailing whitespace`);
  }
  return normalized;
}

function numberValue(value, label) {
  if (typeof value !== "number" || !Number.isFinite(value)) {
    throw new IWUError(`${label} must be finite`);
  }
  return value;
}

function safeInteger(value, label, minimum = 0) {
  if (!Number.isSafeInteger(value) || value < minimum || value > MAX_SAFE_INTEGER) {
    throw new IWUError(`${label} must be a safe integer of at least ${minimum}`);
  }
  return value;
}

export function probabilityToTicks(referenceProbability) {
  const probability = numberValue(referenceProbability, "referenceProbability");
  if (!(probability > 0 && probability < 1)) {
    throw new IWUError("referenceProbability must be strictly between zero and one");
  }
  const ticks = Math.floor(probability * SCALE + 0.5);
  if (ticks < 1 || ticks >= SCALE) {
    throw new IWUError("referenceProbability is outside the representable S20 range");
  }
  return ticks;
}

export function resolveReference({
  referenceTicks = null,
  referenceProbability = null,
  referenceSuccesses = null,
  referenceTrials = null,
} = {}) {
  const ticksMode = referenceTicks !== null;
  const probabilityMode = referenceProbability !== null;
  const countsMode = referenceSuccesses !== null || referenceTrials !== null;
  if (Number(ticksMode) + Number(probabilityMode) + Number(countsMode) !== 1) {
    throw new IWUError(
      "provide exactly one of referenceTicks, referenceProbability, or the referenceSuccesses/referenceTrials pair",
    );
  }

  let ticks;
  let source;
  if (ticksMode) {
    ticks = safeInteger(referenceTicks, "referenceTicks", 1);
    if (ticks >= SCALE) throw new IWUError(`referenceTicks must be below ${SCALE}`);
    source = { method: "s20_ticks" };
  } else if (probabilityMode) {
    ticks = probabilityToTicks(referenceProbability);
    source = { method: "analytical" };
  } else {
    const successes = safeInteger(referenceSuccesses, "referenceSuccesses", 0);
    const trials = safeInteger(referenceTrials, "referenceTrials", 1);
    if (successes > trials) {
      throw new IWUError("referenceSuccesses must not exceed referenceTrials");
    }
    // Round the exact KT fraction to nearest tick, breaking ties upward.
    const denominator = BigInt(trials) + 1n;
    const numerator = (2n * BigInt(successes) + 1n) * BigInt(SCALE);
    ticks = Number((numerator + denominator) / (2n * denominator));
    if (ticks < 1 || ticks >= SCALE) {
      throw new IWUError("referenceProbability is outside the representable S20 range");
    }
    source = { method: "krichevsky_trofimov", successes, trials };
  }
  return {
    resolution_bits: SCALE_BITS,
    reference_ticks: ticks,
    reference_denominator: SCALE,
    reference_probability: ticks / SCALE,
    reference_source: source,
  };
}

function canonicalize(value) {
  if (Array.isArray(value)) return value.map(canonicalize);
  if (value && typeof value === "object") {
    return Object.fromEntries(
      Object.keys(value)
        .sort()
        .map((key) => [key, canonicalize(value[key])]),
    );
  }
  return value;
}

export function canonicalJson(value) {
  return JSON.stringify(canonicalize(value));
}

export function sha256Json(value) {
  return createHash("sha256").update(canonicalJson(value), "utf8").digest("hex");
}

export function scoreFromTicks(accepted, referenceTicks) {
  if (typeof accepted !== "boolean") throw new IWUError("accepted must be boolean");
  const ticks = safeInteger(referenceTicks, "referenceTicks", 1);
  if (ticks >= SCALE) throw new IWUError(`referenceTicks must be below ${SCALE}`);
  const probability = ticks / SCALE;
  const difficultyBits = -Math.log2(probability);
  return accepted
    ? difficultyBits
    : -(probability / (1 - probability)) * difficultyBits;
}

export function scoreFromProbability(accepted, referenceProbability) {
  return scoreFromTicks(accepted, probabilityToTicks(referenceProbability));
}

export function expectedIWU(treatmentProbability, referenceTicks) {
  const treatment = numberValue(treatmentProbability, "treatmentProbability");
  if (treatment < 0 || treatment > 1) {
    throw new IWUError("treatmentProbability must be in [0,1]");
  }
  const ticks = safeInteger(referenceTicks, "referenceTicks", 1);
  if (ticks >= SCALE) throw new IWUError(`referenceTicks must be below ${SCALE}`);
  const reference = ticks / SCALE;
  return ((treatment - reference) / (1 - reference)) * -Math.log2(reference);
}

function validatedResources(resources = {}) {
  if (!resources || typeof resources !== "object" || Array.isArray(resources)) {
    throw new IWUError("resources must be an object");
  }
  const output = {};
  for (const rawName of Object.keys(resources)) {
    const name = identifier(rawName, "resource name");
    if (Object.hasOwn(output, name)) {
      throw new IWUError(`duplicate normalized resource name: ${name}`);
    }
    const value = resources[rawName];
    if (value === null) {
      output[name] = null;
    } else {
      const amount = numberValue(value, `resources.${name}`);
      if (amount < 0) throw new IWUError(`resources.${name} must be non-negative`);
      output[name] = amount;
    }
  }
  return Object.fromEntries(Object.entries(output).sort(([left], [right]) => left.localeCompare(right)));
}

function coreIdentity(record) {
  return {
    schema: record.schema,
    episode_id: record.episode_id,
    system_id: record.system_id,
    block_id: record.block_id,
    registry_id: record.registry_id,
    stratum_id: record.stratum_id,
    verifier_id: record.verifier_id,
    reference_id: record.reference_id,
    reference_ticks: record.reference_ticks,
    reference_source: record.reference_source,
    accepted: record.accepted,
  };
}

export function observe({
  episodeId,
  systemId,
  accepted,
  registryId,
  stratumId,
  verifierId,
  referenceId,
  blockId,
  referenceTicks = null,
  referenceProbability = null,
  referenceSuccesses = null,
  referenceTrials = null,
  resources = {},
}) {
  if (typeof accepted !== "boolean") throw new IWUError("accepted must be boolean");
  const reference = resolveReference({
    referenceTicks,
    referenceProbability,
    referenceSuccesses,
    referenceTrials,
  });
  const record = {
    schema: SPEC_VERSION,
    episode_id: identifier(episodeId, "episodeId"),
    system_id: identifier(systemId, "systemId"),
    block_id: identifier(blockId, "blockId"),
    registry_id: identifier(registryId, "registryId"),
    stratum_id: identifier(stratumId, "stratumId"),
    verifier_id: identifier(verifierId, "verifierId"),
    reference_id: identifier(referenceId, "referenceId"),
    reference_ticks: reference.reference_ticks,
    reference_denominator: SCALE,
    reference_source: reference.reference_source,
    accepted,
  };
  record.identity_sha256 = sha256Json(coreIdentity(record));
  record.reference_probability = reference.reference_probability;
  record.difficulty_bits = -Math.log2(reference.reference_probability);
  record.iwu = scoreFromTicks(accepted, reference.reference_ticks);
  record.resources = validatedResources(resources);
  return record;
}

export function validateRecord(input) {
  if (!input || typeof input !== "object" || Array.isArray(input)) {
    throw new IWUError("record must be an object");
  }
  if (input.schema !== SPEC_VERSION) throw new IWUError(`schema must equal ${SPEC_VERSION}`);
  const record = { ...input };
  const fields = Object.keys(record);
  if (fields.length !== RECORD_FIELDS.size || fields.some((key) => !RECORD_FIELDS.has(key))) {
    throw new IWUError("record must contain exactly the IWU-S20 fields");
  }
  if (record.resources === undefined) throw new IWUError("resources must be an object");
  for (const field of [
    "episode_id",
    "system_id",
    "block_id",
    "registry_id",
    "stratum_id",
    "verifier_id",
    "reference_id",
  ]) {
    const normalized = identifier(record[field], field);
    if (normalized !== record[field]) throw new IWUError(`${field} must use NFC normalization`);
  }
  const ticks = safeInteger(record.reference_ticks, "reference_ticks", 1);
  if (ticks >= SCALE || record.reference_denominator !== SCALE) {
    throw new IWUError("record is not an S20 probability representation");
  }
  if (typeof record.accepted !== "boolean") throw new IWUError("accepted must be boolean");
  const source = record.reference_source;
  if (!source || typeof source !== "object" || Array.isArray(source)) {
    throw new IWUError("reference_source must be an object");
  }
  if (source.method === "krichevsky_trofimov") {
    if (
      Object.keys(source).length !== 3
      || !Object.hasOwn(source, "method")
      || !Object.hasOwn(source, "successes")
      || !Object.hasOwn(source, "trials")
    ) {
      throw new IWUError("unsupported or malformed reference_source");
    }
    const resolved = resolveReference({
      referenceSuccesses: source.successes,
      referenceTrials: source.trials,
    });
    if (resolved.reference_ticks !== ticks) {
      throw new IWUError("reference_source counts do not produce reference_ticks");
    }
  } else if (
    !["analytical", "s20_ticks"].includes(source.method)
    || Object.keys(source).length !== 1
  ) {
    throw new IWUError("unsupported or malformed reference_source");
  }
  const probability = ticks / SCALE;
  if (numberValue(record.reference_probability, "reference_probability") !== probability) {
    throw new IWUError("reference_probability does not match reference_ticks");
  }
  const difficulty = -Math.log2(probability);
  const observedDifficulty = numberValue(record.difficulty_bits, "difficulty_bits");
  if (Math.abs(observedDifficulty - difficulty) > DERIVED_REL_TOL * difficulty) {
    throw new IWUError("difficulty_bits does not match reference_ticks");
  }
  const score = scoreFromTicks(record.accepted, ticks);
  const observedScore = numberValue(record.iwu, "iwu");
  if (Math.abs(observedScore - score) > DERIVED_REL_TOL * Math.abs(score)) {
    throw new IWUError("iwu does not match the IWU-S20 formula");
  }
  if (record.identity_sha256 !== sha256Json(coreIdentity(record))) {
    throw new IWUError("identity_sha256 does not match the core record");
  }
  // Allow small cross-runtime log2 differences but sum only local recomputations.
  record.difficulty_bits = difficulty;
  record.iwu = score;
  record.resources = validatedResources(record.resources);
  return record;
}

export function measure(inputRecords) {
  if (!Array.isArray(inputRecords) || inputRecords.length === 0) {
    throw new IWUError("at least one record is required");
  }
  const records = inputRecords.map(validateRecord);
  const episodeIds = new Set();
  for (const record of records) {
    if (episodeIds.has(record.episode_id)) {
      throw new IWUError(`duplicate episode_id: ${record.episode_id}`);
    }
    episodeIds.add(record.episode_id);
  }
  for (const field of ["schema", "system_id", "registry_id", "verifier_id", "reference_id"]) {
    if (new Set(records.map((record) => record[field])).size !== 1) {
      throw new IWUError(`mixed ${field} values must not be merged`);
    }
  }
  const total = records.reduce((sum, record) => sum + record.iwu, 0);
  const resourceNames = [...new Set(records.flatMap((record) => Object.keys(record.resources)))].sort();
  const resourceTotals = {};
  const iwuPerResource = {};
  for (const name of resourceNames) {
    const values = records.map((record) => record.resources[name]);
    if (values.some((value) => value === null || value === undefined)) {
      resourceTotals[name] = null;
      iwuPerResource[name] = null;
    } else {
      const amount = values.reduce((sum, value) => sum + numberValue(value, `resources.${name}`), 0);
      resourceTotals[name] = amount;
      iwuPerResource[name] = amount > 0 ? total / amount : null;
    }
  }
  const acceptedCount = records.reduce((sum, record) => sum + Number(record.accepted), 0);
  return {
    schema: SPEC_VERSION,
    system_id: records[0].system_id,
    registry_id: records[0].registry_id,
    verifier_id: records[0].verifier_id,
    reference_id: records[0].reference_id,
    episode_count: records.length,
    block_count: new Set(records.map((record) => record.block_id)).size,
    stratum_count: new Set(records.map((record) => record.stratum_id)).size,
    accepted_count: acceptedCount,
    acceptance_rate: acceptedCount / records.length,
    iwu_total: total,
    iwu_per_episode: total / records.length,
    resource_totals: resourceTotals,
    iwu_per_resource: iwuPerResource,
  };
}

export function blockBootstrapInterval(
  inputRecords,
  { iterations = 2000, confidence = 0.95, seed = 0 } = {},
) {
  const records = inputRecords.map(validateRecord);
  measure(records);
  if (!Number.isInteger(iterations) || iterations < 100) {
    throw new IWUError("iterations must be an integer of at least 100");
  }
  const confidenceValue = numberValue(confidence, "confidence");
  if (!(confidenceValue > 0 && confidenceValue < 1)) {
    throw new IWUError("confidence must be strictly between zero and one");
  }
  const grouped = new Map();
  for (const record of records) {
    if (!grouped.has(record.block_id)) grouped.set(record.block_id, []);
    grouped.get(record.block_id).push(record.iwu);
  }
  const blocks = [...grouped.values()];
  if (blocks.length < 2) {
    throw new IWUError("at least two declared independent blocks are required");
  }
  // Seeded counter stream. A low-bit LCG modulo a power of two instead
  // permutes every block once per replicate, destroying bootstrap variance.
  if (!Number.isSafeInteger(seed)) throw new IWUError("seed must be a safe integer");
  const limit = 2 ** 32 - ((2 ** 32) % blocks.length);
  let counter = 0;
  let batch;
  let offset = 32;
  const randomIndex = () => {
    for (;;) {
      if (offset === 32) {
        batch = createHash("sha256")
          .update(`IWU-block-bootstrap-v1:${seed}:${counter++}`, "ascii")
          .digest();
        offset = 0;
      }
      const word = batch.readUInt32BE(offset);
      offset += 4;
      // Restrict the range to a multiple of the block count before reducing.
      if (word < limit) return word % blocks.length;
    }
  };
  const estimates = [];
  for (let iteration = 0; iteration < iterations; iteration += 1) {
    let sum = 0;
    let count = 0;
    for (let index = 0; index < blocks.length; index += 1) {
      const block = blocks[randomIndex()];
      sum += block.reduce((left, right) => left + right, 0);
      count += block.length;
    }
    estimates.push(sum / count);
  }
  estimates.sort((left, right) => left - right);
  const quantile = (probability) => {
    const position = probability * (estimates.length - 1);
    const lower = Math.floor(position);
    const upper = Math.ceil(position);
    if (lower === upper) return estimates[lower];
    const fraction = position - lower;
    return estimates[lower] * (1 - fraction) + estimates[upper] * fraction;
  };
  const alpha = (1 - confidenceValue) / 2;
  return {
    scope: "fixed_reference_candidate_blocks_only",
    confidence: confidenceValue,
    iterations,
    block_count: blocks.length,
    point_iwu_per_episode: records.reduce((sum, record) => sum + record.iwu, 0) / records.length,
    lower_iwu_per_episode: quantile(alpha),
    upper_iwu_per_episode: quantile(1 - alpha),
    reference_estimation_uncertainty_included: false,
  };
}
