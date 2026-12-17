// Number and time formatting shared by every view.
export const fmt = (n) => (n === null || n === undefined ? "\u2013" : Math.round(n).toLocaleString("en-US"));
export const pct = (n, total) => (total ? ((100 * n) / total).toFixed(1) + "%" : "\u2013");
export const shortDate = (iso) =>
  new Date(iso).toLocaleString("en-GB", { day: "numeric", month: "short", year: "numeric", timeZone: "America/Sao_Paulo" });
