"use strict";
/* Themes: a few base colours per preset; everything else is mixed from them.
   Loaded in <head> so the saved theme is applied before the first paint. */

const THEMES = {
  cherry:   { name: "ブラックチェリー", chrome: "#1d1013", chromeText: "#f3e6e8", panel: "#f7f2ec", card: "#fffdfa", text: "#261b1d", accent: "#d7263d", gold: "#e3a21a", owned: "#ef8f22", cleared: "#2f9e55", dark: false },
  midnight: { name: "ミッドナイト",     chrome: "#0d0f14", chromeText: "#e6e9f0", panel: "#151821", card: "#1d212c", text: "#e8ebf2", accent: "#ff4d6d", gold: "#f2b33d", owned: "#f59e3b", cleared: "#3ccf74", dark: true },
  neon:     { name: "ネオン",           chrome: "#06050c", chromeText: "#efeaff", panel: "#0c0a17", card: "#14112a", text: "#ece8ff", accent: "#ff2bd6", gold: "#ffe14d", owned: "#22e8ff", cleared: "#39ff88", dark: true, glow: true },
  sakura:   { name: "さくら",           chrome: "#f3dfe4", chromeText: "#4a2630", panel: "#fff7f8", card: "#ffffff", text: "#3a2228", accent: "#e0577a", gold: "#e0a02a", owned: "#f08a3c", cleared: "#3a9e62", dark: false },
  matcha:   { name: "抹茶",             chrome: "#1e2a1d", chromeText: "#e9efe2", panel: "#f2f1e6", card: "#fdfdf7", text: "#232a1f", accent: "#5f8f2f", gold: "#c99a1c", owned: "#d9822b", cleared: "#2f8f5a", dark: false },
  ocean:    { name: "オーシャン",       chrome: "#0d2233", chromeText: "#e3eef7", panel: "#eef3f7", card: "#ffffff", text: "#13222e", accent: "#1f7ae0", gold: "#e3a21a", owned: "#ef8f22", cleared: "#2a9d6a", dark: false },
  graphite: { name: "グラファイト",     chrome: "#000000", chromeText: "#f2f2f2", panel: "#111111", card: "#1a1a1a", text: "#f0f0f0", accent: "#f5c400", gold: "#f5c400", owned: "#ff8a3d", cleared: "#4cd07d", dark: true },
  paper:    { name: "レトロペーパー",   chrome: "#e3d3b4", chromeText: "#3f3020", panel: "#f1e6cd", card: "#fbf5e6", text: "#372b1e", accent: "#0f766e", gold: "#b9811a", owned: "#c8641b", cleared: "#4c8a34", dark: false },
  grape:    { name: "グレープ",         chrome: "#16111f", chromeText: "#ebe4f6", panel: "#1e1828", card: "#292136", text: "#efe9f7", accent: "#c3a1ff", gold: "#f0bf57", owned: "#ff9f5a", cleared: "#5fd39a", dark: true },
};
const THEME_KEYS = ["chrome", "panel", "card", "text", "accent"];
const THEME_LABELS = { chrome: "枠", panel: "背景", card: "カード", text: "文字", accent: "アクセント" };

function hexRgb(hex) {
  let h = String(hex || "").replace("#", "");
  if (h.length === 3) h = h.split("").map((c) => c + c).join("");
  const n = parseInt(h, 16);
  return Number.isNaN(n) ? [0, 0, 0] : [(n >> 16) & 255, (n >> 8) & 255, n & 255];
}
const rgbHex = (rgb) => "#" + rgb.map((v) => Math.round(Math.max(0, Math.min(255, v))).toString(16).padStart(2, "0")).join("");
/** a + (b - a) * t */
const mix = (a, b, t) => { const x = hexRgb(a), y = hexRgb(b); return rgbHex(x.map((v, i) => v + (y[i] - v) * t)); };
const rgba = (hex, alpha) => `rgba(${hexRgb(hex).join(",")},${alpha})`;
const luminance = (hex) => { const [r, g, b] = hexRgb(hex).map((v) => v / 255); return 0.2126 * r + 0.7152 * g + 0.0722 * b; };

/** WCAG contrast ratio of two colours. */
const contrast = (a, b) => {
  const l = (hex) => { const [r, g, c] = hexRgb(hex).map((v) => (v /= 255) <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4); return 0.2126 * r + 0.7152 * g + 0.0722 * c; };
  const x = l(a), y = l(b);
  return (Math.max(x, y) + 0.05) / (Math.min(x, y) + 0.05);
};
/** The colour, moved towards white or black (whichever the backgrounds allow) until it can be read on all of them. */
function readable(color, grounds, ratio) {
  const worst = (c) => Math.min(...grounds.map((g) => contrast(c, g)));
  const end = worst("#ffffff") > worst("#000000") ? "#ffffff" : "#000000";
  let c = color;
  for (let k = 0.1; worst(c) < ratio && k <= 1; k += 0.1) c = mix(color, end, k);
  return c;
}

const onFill = (c) => (contrast(c, "#ffffff") >= 3 ? "#ffffff" : "#1a1a1a");

function themeVars(t) {
  const dark = luminance(t.card) < 0.4;
  const chromeDark = luminance(t.chrome) < 0.5;
  const soft = (c, light, darkAmt) => mix(t.card, c, dark ? darkAmt : light);
  const strong = (c) => (dark ? mix(c, "#ffffff", 0.25) : mix(c, "#000000", 0.28));
  return {
    "--chrome": t.chrome,
    "--chrome-2": mix(t.chrome, t.chromeText, 0.07),
    "--chrome-line": mix(t.chrome, t.chromeText, 0.15),
    "--chrome-text": t.chromeText,
    "--chrome-muted": mix(t.chromeText, t.chrome, 0.4),
    // the logo's light-red parts and the wordmark: the accent, lightened on a dark frame (the
    // default black cherry gives the logo's own #ff7a8c) and deepened on a light one
    "--logo": t.accent.toLowerCase() === "#d7263d" && chromeDark ? "#ff7a8c" : chromeDark ? mix(t.accent, "#ffffff", 0.38) : mix(t.accent, "#000000", 0.08),
    "--chrome-hover": rgba(t.chromeText, chromeDark ? 0.07 : 0.08),
    "--chrome-active": rgba(t.chromeText, chromeDark ? 0.12 : 0.1),
    "--panel": t.panel,
    "--card": t.card,
    "--card-2": mix(t.card, t.text, dark ? 0.05 : 0.03),
    "--hover": mix(t.card, t.text, dark ? 0.07 : 0.045),
    "--line": mix(t.card, t.text, dark ? 0.12 : 0.09),
    "--line-strong": mix(t.card, t.text, dark ? 0.22 : 0.17),
    "--text": t.text,
    "--muted": mix(t.text, t.card, 0.45),
    "--faint": mix(t.text, t.card, 0.68),
    "--accent": t.accent,
    "--accent-2": dark ? mix(t.accent, "#ffffff", 0.15) : mix(t.accent, "#000000", 0.16),
    "--accent-soft": soft(t.accent, 0.1, 0.2),
    "--accent-text": strong(t.accent),
    "--on-accent": luminance(t.accent) > 0.62 ? "#1a1a1a" : "#ffffff",
    "--gold": t.gold,
    "--gold-soft": soft(t.gold, 0.14, 0.18),
    "--gold-text": strong(t.gold),
    "--owned": t.owned,
    "--on-owned": onFill(t.owned),
    "--owned-soft": soft(t.owned, 0.13, 0.16),
    "--owned-text": strong(t.owned),
    "--cleared": t.cleared,
    "--cleared-soft": soft(t.cleared, 0.2, 0.22),
    "--cleared-text": strong(t.cleared),
    // the text on a button filled with the colour of its link: white, or black on a bright colour
    "--on-cleared": onFill(t.cleared),
    "--on-info": onFill(dark ? "#7aa7ff" : "#3c5ec4"),
    "--info": dark ? "#7aa7ff" : "#3c5ec4",
    "--link": readable(dark ? "#7aa7ff" : "#2f5bd0", [t.card, t.panel, mix(t.card, t.text, dark ? 0.05 : 0.03)], 5.5),
    "--info-soft": soft(dark ? "#7aa7ff" : "#3c5ec4", 0.09, 0.16),
    "--shadow-c": dark ? "rgba(0,0,0,.45)" : rgba(mix(t.text, t.accent, 0.2), 0.08),
    "--scroll": mix(t.card, t.text, dark ? 0.28 : 0.2),
    "--focus": rgba(t.accent, 0.22),
    "--glow": t.glow ? `0 0 12px ${rgba(t.accent, 0.55)}` : "none",
    "--glow-2": t.glow ? `0 0 14px ${rgba(t.owned, 0.45)}` : "none",
  };
}

const THEME_DEFAULT = { preset: "cherry", custom: {}, wallpaper: "", wallDim: 0.6, wallX: 50, wallY: 50, wallZoom: 1, frame: 1, glass: true, blur: 16 };
function loadTheme() {
  try { return Object.assign({ ...THEME_DEFAULT }, JSON.parse(localStorage.getItem("cs-theme") || "{}")); }
  catch (_) { return { ...THEME_DEFAULT }; }
}
/** The one theme the user saved (the whole look: colours, wallpaper, frames). Older versions kept
    a list under the same key; its first entry is the saved theme. */
function loadMyTheme() {
  try {
    const v = JSON.parse(localStorage.getItem("cs-themes") || "null");
    const t = Array.isArray(v) ? v[0] : v;
    if (!t || typeof t !== "object") return null;
    const { id, name, ...look } = t;
    return look;
  } catch (_) { return null; }
}
const storeMyTheme = (t) => t ? localStorage.setItem("cs-themes", JSON.stringify(t)) : localStorage.removeItem("cs-themes");
const sameTheme = (a, b) => JSON.stringify({ ...THEME_DEFAULT, ...a }) === JSON.stringify({ ...THEME_DEFAULT, ...b });
/** Wallpapers are kept as data URIs in localStorage so they show from the first paint. */
const wallKey = (name) => `cs-wall:${name}`;
function cacheWallpaper(name, uri) {
  try { localStorage.setItem(wallKey(name), uri); }
  catch (_) {  // full: drop the other cached wallpapers and try again
    Object.keys(localStorage).filter((k) => k.startsWith("cs-wall:") && k !== wallKey(name)).forEach((k) => localStorage.removeItem(k));
    try { localStorage.setItem(wallKey(name), uri); } catch (_) { /* too big to cache: shown once loaded */ }
  }
  WALL_MEMO[name] = uri;
}
const WALL_MEMO = {};
function resolveTheme(saved) {
  const base = THEMES[saved.preset] || THEMES.cherry;
  const t = { ...base };
  for (const k of THEME_KEYS) if (saved.custom && saved.custom[k]) t[k] = saved.custom[k];
  if (saved.custom && saved.custom.chrome) t.chromeText = luminance(t.chrome) < 0.5 ? "#f1ecee" : "#2a2226";
  return t;
}
function applyTheme(saved = loadTheme()) {
  const t = resolveTheme(saved);
  const root = document.documentElement;
  const vars = themeVars(t);
  for (const [k, v] of Object.entries(vars)) root.style.setProperty(k, v);
  // solid versions for what sits on top (dialogs, menus): never see-through
  for (const k of ["card-2", "hover", "muted", "faint"]) root.style.setProperty(`--${k}-solid`, vars[`--${k}`]);
  root.dataset.theme = saved.preset;
  root.dataset.dark = luminance(t.card) < 0.4 ? "1" : "0";
  root.dataset.glow = t.glow ? "1" : "0";
  const uri = saved.wallpaper ? (WALL_MEMO[saved.wallpaper] || localStorage.getItem(wallKey(saved.wallpaper))) : "";
  root.dataset.wall = uri ? "1" : "0";
  root.style.setProperty("--wall-img", uri ? `url("${uri}")` : "none");
  root.style.setProperty("--wall-veil", rgba(t.panel, saved.wallDim ?? 0.6));
  root.style.setProperty("--wall-x", `${saved.wallX ?? 50}%`);
  root.style.setProperty("--wall-y", `${saved.wallY ?? 50}%`);
  root.style.setProperty("--wall-zoom", String(saved.wallZoom ?? 1));
  // frames over a wallpaper can be see-through; the paler text gets darker the more they are,
  // so grey text stays readable over a busy picture
  const a = uri ? Math.max(0.3, Math.min(1, saved.frame ?? 1)) : 1;
  if (a < 1) {
    const v = themeVars(t), k = (1 - a) / 0.7;  // 0 when opaque, 1 at the most see-through
    root.style.setProperty("--card", rgba(t.card, a));
    root.style.setProperty("--card-2", rgba(v["--card-2"], Math.min(1, a + 0.08)));
    root.style.setProperty("--hover", rgba(v["--hover"], Math.min(1, a + 0.15)));
    root.style.setProperty("--muted", mix(t.text, t.card, 0.45 - 0.3 * k));
    root.style.setProperty("--faint", mix(t.text, t.card, 0.68 - 0.4 * k));
  }
  root.dataset.see = a < 1 ? "1" : "0";
  root.dataset.glass = saved.glass === false ? "0" : "1";
  // glass only blurs: the frame is exactly as light or dark with and without it
  root.style.setProperty("--card-solid", t.card);
  root.style.setProperty("--glass-blur", `${Math.max(0, Math.min(40, Number(saved.blur ?? 16)))}px`);
  // the colour shown before the page is ready (see main.py) follows the theme
  try { localStorage.setItem("cs-bg", t.panel); localStorage.setItem("cs-chrome", t.chrome); } catch (_) { /* ignore */ }
}
let bgTimer = 0;
function saveTheme(saved) {
  localStorage.setItem("cs-theme", JSON.stringify(saved));
  applyTheme(saved);
  // the window shows this colour while the page loads at the next start
  clearTimeout(bgTimer);
  bgTimer = setTimeout(() => { if (typeof api === "function") { api("set_ui_bg", resolveTheme(saved).chrome).catch(() => {}); sendObsTheme(); } }, 400);
}
applyTheme();
