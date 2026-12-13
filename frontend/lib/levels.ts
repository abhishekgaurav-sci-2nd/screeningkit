/** Question and role difficulty. Three levels, by years of experience. */
export const LEVELS = [1, 2, 3];
export const LEVEL_LABELS: Record<number, string> = { 1: "Level 1 (freshers)", 2: "Level 2 (3 to 5 years)", 3: "Level 3 (6+ years)" };
export const levelLabel = (l: number): string => LEVEL_LABELS[l] ?? `Level ${l}`;

/** The levels whose questions count for a role at level `l`: its own and the ones next to it (there is nothing below 1 or above 3). */
export const nearbyLevels = (l: number): number[] => LEVELS.filter((x) => Math.abs(x - l) <= 1);

/** The same, in words: "Level 1 (freshers) or Level 2", "Level 2 (3 to 5 years), Level 1 or Level 3". */
export const levelRangeText = (l: number): string => {
  const others = nearbyLevels(l).filter((x) => x !== l).map((x) => `Level ${x}`);
  return [levelLabel(l), ...others].join(", ").replace(/, ([^,]*)$/, others.length ? " or $1" : ", $1");
};
