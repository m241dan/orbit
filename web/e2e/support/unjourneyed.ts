/** The keys of the web app's keys table that no journey presses yet. */

/**
 * The keys in the first column of `docs/web/keys.md` that no journey is tagged `@key:` with.
 * `src/keys-journeys.test.ts` fails on a key both here and tagged, so this list only shrinks: a
 * journey written for one of these keys takes it off. Every key has a journey now, so a key
 * added to the table without one fails.
 */
export const UNJOURNEYED_KEYS: readonly string[] = [];
