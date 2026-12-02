/** Chart colours read from the active theme's CSS variables (charts are re-created when the theme changes). */
export function chartColors() {
  const cs = typeof document !== "undefined" ? getComputedStyle(document.documentElement) : null;
  const v = (name: string, fallback: string) => (cs?.getPropertyValue(name).trim() || fallback);
  return {
    bg: v("--bg", "#000000"),
    text: v("--muted", "#8a949e"),
    grid: v("--chart-grid", "#11161b"),
    border: v("--line", "#222a33"),
    accent: v("--amber", "#ffa62b"),
    up: v("--up", "#22d36b"),
    down: v("--down", "#ff4545"),
  };
}
