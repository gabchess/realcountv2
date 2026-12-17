// The 1.6 s count-down from the total to "not flagged". Skipped under prefers-reduced-motion.
// The animated digits are aria-hidden; the final value goes to a polite live region once.
const ease = (t) => 1 - Math.pow(1 - t, 3);

export function reveal({ digits, status, from, to, durationMs = 1600, onFrame = () => {} }) {
  const fmt = (n) => Math.round(n).toLocaleString("en-US");
  const finish = () => { digits.textContent = fmt(to); onFrame(1); status.textContent = fmt(to) + " followers not flagged"; };
  if (matchMedia("(prefers-reduced-motion: reduce)").matches) return finish();
  const t0 = performance.now();
  (function frame(now) {
    const t = Math.min(1, (now - t0) / durationMs);
    digits.textContent = fmt(from - (from - to) * ease(t));
    onFrame(ease(t));
    if (t < 1) requestAnimationFrame(frame); else finish();
  })(t0);
}
