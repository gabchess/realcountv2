// One tick per follower on a single canvas. layout() is pure; draw() reads colors from CSS vars.
export const ORDER = ["notFlagged", "inactiveOnly", "bot"];
const TONE = { notFlagged: "--data-real", inactiveOnly: "--data-inactive", bot: "--data-bot" };

/** Row-major cells: [{col, row, key}], class by class in ORDER. */
export function layout(classes, columns) {
  const cells = [];
  let i = 0;
  for (const key of ORDER) {
    for (let n = 0; n < (classes[key] || 0); n++, i++) cells.push({ col: i % columns, row: Math.floor(i / columns), key });
  }
  return cells;
}

export function columnsFor(width, total) {
  const cols = Math.max(20, Math.floor(width / 9));
  return Math.min(cols, Math.max(20, total));
}

export function draw(canvas, classes, { lit = 1, cleanPreview = false } = {}) {
  const css = getComputedStyle(canvas);
  const color = Object.fromEntries(Object.entries(TONE).map(([k, v]) => [k, css.getPropertyValue(v).trim()]));
  const unlit = css.getPropertyValue("--data-unlit").trim();
  const total = ORDER.reduce((n, k) => n + (classes[k] || 0), 0);
  const width = canvas.parentElement.clientWidth || 600;
  const cols = columnsFor(width, total);
  const cell = width / cols;
  const rows = Math.ceil(total / cols);
  const dpr = window.devicePixelRatio || 1;
  const tickH = Math.max(6, cell * 1.6);
  canvas.width = Math.round(width * dpr);
  canvas.height = Math.round(rows * (tickH + 3) * dpr);
  canvas.style.height = rows * (tickH + 3) + "px";
  const ctx = canvas.getContext("2d");
  ctx.scale(dpr, dpr);
  const limit = Math.round(total * lit);
  layout(classes, cols).forEach((c, i) => {
    const faded = cleanPreview && c.key !== "notFlagged";
    ctx.fillStyle = i < limit && !faded ? color[c.key] : unlit;
    ctx.fillRect(c.col * cell + cell * 0.3, c.row * (tickH + 3), Math.max(1.5, cell * 0.4), tickH);
  });
}
