// Which path `just smoke` opens for a screen whose route has a parameter, such as
// `/items/:id`. Screen id (from the UI spec) -> a function of what the script seeded that
// returns the path. A screen without an entry is reported as not opened.
//
//   "item-detail": (item) => `/items/${String(item.id)}`,

/** @typedef {{ id: number, name: string }} Seeded what `seedAndRead` in smoke.js returns */

/** @type {Record<string, (seeded: Seeded) => string>} */
export const PATHS = {};
