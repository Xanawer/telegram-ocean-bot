// Only the published catalog crosses the network. Keep scoring compatible with
// domain/scoring.py so that even the longest test can run entirely in this tab.
export function score(test, answers) {
  if (answers.length !== test.items.length || !answers.every(isRating)) {
    throw new Error("A rating from 1 to 5 is required for every question.");
  }

  const traits = {};
  const facets = {};
  test.items.forEach(({ trait, facet, reverse }, index) => {
    const value = reverse ? 6 - answers[index] : answers[index];
    (traits[trait] ??= []).push(value);
    if (facet) {
      (facets[facet] ??= []).push(value);
    }
  });

  function means(groups) {
    return Object.fromEntries(Object.entries(groups).map(([name, values]) => [
      name, values.reduce((sum, value) => sum + value, 0) / values.length,
    ]));
  }

  return { scores: means(traits), facets: means(facets) };
}

function isRating(value) {
  return Number.isInteger(value) && value >= 1 && value <= 5;
}

export const storageKey = "ocean.assessments.v1";
const maxIdle = 30 * 24 * 60 * 60 * 1000;

export function testFor(tests, record) {
  return tests.find(test => test.id === record.id && test.version === record.version);
}

export function exampleFor(guide, value, midpointRange) {
  const [low, high] = midpointRange;
  if (value < low) return guide.lower;
  if (value > high) return guide.upper;
  return guide.middle;
}

export function readState(tests) {
  let data;
  try {
    data = JSON.parse(localStorage.getItem(storageKey));
  } catch {
    // Never overwrite a store we couldn't read.
    return { active: null, results: [], temporary: true, memoryOnly: true };
  }

  function valid(record, completed) {
    if (!Number.isSafeInteger(record?.updated) || !Number.isFinite(new Date(record.updated).getTime())) {
      return false;
    }
    if (typeof record.id !== "string" || typeof record.version !== "string" ||
        !Array.isArray(record.answers)) return false;
    const test = testFor(tests, record);
    // Keep records from other catalog versions available for download and deletion.
    // Only the original ID + version can interpret their answer order and scale.
    if (!test) return true;
    if (!record.answers.every(isRating)) return false;
    if (completed) return record.answers.length === test.items.length;
    return record.answers.length < test.items.length &&
      Number.isInteger(record.index) && record.index >= 0 && record.index <= record.answers.length;
  }

  const state = {
    active: valid(data?.active, false) ? data.active : null,
    results: Array.isArray(data?.results) ? data.results.filter(record => valid(record, true)) : [],
  };
  if (state.active && Date.now() - state.active.updated >= maxIdle) {
    state.active = null;
    state.expired = true;
    saveState(state);
  }
  return state;
}

export function saveState(state) {
  if (state.memoryOnly) return true;
  try {
    const { active, results } = state;
    if (active || results.length) {
      localStorage.setItem(storageKey, JSON.stringify({ active, results }));
    } else {
      localStorage.removeItem(storageKey);
    }
    state.temporary = false;
    return true;
  } catch {
    state.temporary = true;
    return false;
  }
}
