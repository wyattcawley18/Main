/** Original mark: a globe of meridians carried on a wedge — "Atlas holding the world". */
export function Logo({ size = 16, src }: { size?: number; src?: string | null }) {
  if (src) return <img src={src} width={size} height={size} alt="" style={{ objectFit: "contain" }} />;
  return (
    <svg viewBox="0 0 32 32" width={size} height={size} aria-hidden>
      <circle cx="16" cy="12" r="9" fill="none" stroke="currentColor" strokeWidth="2" />
      <ellipse cx="16" cy="12" rx="4" ry="9" fill="none" stroke="currentColor" strokeWidth="1.4" />
      <line x1="7" y1="12" x2="25" y2="12" stroke="currentColor" strokeWidth="1.4" />
      <path d="M8 30 L16 22 L24 30 Z" fill="currentColor" />
    </svg>
  );
}
