/** The HPCOps mark: a rack of three nodes drawn as utilisation bars, with a live signal. */
export function Logo({ size = 28 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 32 32" aria-hidden="true">
      <rect width="32" height="32" rx="8" fill="var(--brand)" />
      <rect x="8" y="9" width="16" height="4" rx="2" fill="var(--on-brand)" />
      <rect x="8" y="14.5" width="11" height="4" rx="2" fill="var(--on-brand)" opacity=".72" />
      <circle cx="23" cy="16.5" r="1.9" fill="var(--signal)" />
      <rect x="8" y="20" width="14" height="4" rx="2" fill="var(--on-brand)" opacity=".5" />
    </svg>
  );
}
