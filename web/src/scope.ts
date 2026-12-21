// A question's cluster scope: null asks across every cluster the server serves.
export type Scope = string[] | null;

/** The label on the scope chip, such as "All clusters (5)" or "2 of 5 clusters". */
export function scopeLabel(scope: Scope, total: number | null): string {
  if (scope === null) return total === null ? "All clusters" : `All clusters (${total})`;
  if (scope.length === 1) return scope[0]!;
  return total === null ? `${scope.length} clusters` : `${scope.length} of ${total} clusters`;
}

/** Turns a selection into a scope: every cluster selected means no scope at all. */
export function scopeFrom(selected: readonly string[], all: readonly string[]): Scope {
  const chosen = all.filter((name) => selected.includes(name));
  return chosen.length === all.length ? null : chosen;
}
