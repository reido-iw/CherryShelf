"use strict";
/* The OBS overlay. Used twice: by the page OBS shows (obs.py) and by the preview in the settings.
   Its size depends on the settings only, never on the title or the numbers: the source in OBS is
   given exactly this size, so that nothing invisible around it can be clicked there.
   OBS may bring an older browser than the app's: no color-mix() or paint-order here. */
const OVERLAY_STYLES = {
  // pad: above and below, row: height of a line, gap: between lines, side: left and right, foot: more room below
  // for the shape (all in letter sizes); back: the usual background, accent: has a second colour,
  // solid: nothing shows through until the person wants it
  simple: { pad: .5, row: 1.3, gap: 0, back: "#111111" },
  text: { pad: .2, row: 1.3, gap: 0 },
  pill: { pad: .05, row: 1.6, gap: .3, side: 0, back: "#111111", accent: true },
  score: { pad: .45, row: 1.3, gap: .1, back: "#111111", accent: true },
  slant: { pad: 0, row: 1.5, gap: 0, side: 0, back: "#111111", accent: true },
  retro: { pad: .6, row: 1.3, gap: 0, back: "#000000", accent: true },
  mincho: { pad: .6, row: 1.45, gap: 0, side: 1, back: "#111111", accent: true },
  frame: { pad: .7, row: 1.3, gap: 0, side: 1.1, back: "#111111", accent: true },
  stitch: { pad: .65, row: 1.35, gap: 0, side: 1.1, back: "#ffffff", accent: true, solid: true },
  bubble: { pad: .4, row: 1.35, gap: 0, side: 1, foot: .5, back: "#ffffff", accent: true, solid: true },
  hand: { pad: .4, row: 1.5, gap: 0, side: .9, back: "#ffffff", accent: true, solid: true },
  ribbon: { pad: .35, row: 1.45, gap: .05, side: 1.4, back: "#ffffff", accent: true, solid: true },
};
/** [background, accent] of a look: the person's own, else black or white and the accent of the app's theme. null: it has none. */
function overlayColors(c, style = c.style) {
  const st = OVERLAY_STYLES[style] || OVERLAY_STYLES.simple, own = (c.palette || {})[style] || [];
  return [st.back && (own[0] || st.back), st.accent && (own[1] || c.theme || "#d7263d")].map((v) => v || null);
}
/** How much of the background shows (0 to 100): kept for each look; until then "back", or all of it for the solid ones. */
function overlayBack(c, style = c.style) {
  const own = (c.density || {})[style];
  return own != null ? own : (OVERLAY_STYLES[style] || {}).solid ? 100 : c.back;
}
/** The lines from top to bottom, as the settings alone decide them. em: the size of their letters. */
function overlayRows(c) {
  const st = OVERLAY_STYLES[c.style] || OVERLAY_STYLES.simple, score = c.style === "score";
  const stats = ["deaths", "time"].filter((k) => c[k]), inline = c.date && c.place === "inline" && c.layout === "row" && stats.length;
  const groups = c.layout === "column" ? stats.map((k) => [k]) : stats.length ? [inline ? [...stats, "date"] : stats] : [];
  // "score": big numbers, with their words above them, or beside them when each has its own line
  const rows = groups.map((keys) => ({ keys, em: 1, h: !score ? st.row : c.layout === "row" && c.labels ? 2.2 : 1.6 }));
  if (c.title) rows.unshift({ keys: ["title"], ...(score && rows.length ? { em: .8, h: 1.05 } : { em: 1, h: st.row }) });
  // a date on its own line is smaller than the rest, unless it is all there is
  if (c.date && !inline) {
    const row = { keys: ["date"], ...(rows.length ? { em: .78, h: st.row * .78 } : { em: 1, h: st.row }) };
    rows[c.place === "top" ? "unshift" : "push"](row);
  }
  // whole pixels, or a thin line would show between two pieces
  if (c.style === "slant") rows.forEach((r) => r.h = Math.round(r.h * c.size) / c.size);
  return { st, rows };
}
function overlaySize(c) {
  const { st, rows } = overlayRows(c), last = rows.length - 1;
  const sum = rows.reduce((n, r) => n + r.h, 0) + st.gap * last + 2 * st.pad + (st.foot || 0);
  return { width: c.width, height: rows.length ? Math.ceil(Math.round(c.size * sum * 100) / 100) : 0 };
}
const OVERLAY_DATES = ["ymd", "ymdw", "ymde", "md", "mdw", "jp", "en"];
function overlayDate(format, now = new Date()) {
  const y = now.getFullYear(), m = now.getMonth(), d = now.getDate(), w = now.getDay(), two = (n) => String(n).padStart(2, "0");
  const ymd = `${y}/${two(m + 1)}/${two(d)}`, md = `${m + 1}/${d}`, ja = "日月火水木金土"[w], en = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"][w];
  return { ymdw: `${ymd} (${ja})`, ymde: `${ymd} (${en})`, md, mdw: `${md} (${ja})`, jp: `${y}年${m + 1}月${d}日`,
    en: `${["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"][m]} ${d}, ${y}` }[format] || ymd;
}
function drawOverlay(root, config, game, labels) {
  root.replaceChildren();
  const el = (style, text) => { const e = document.createElement("div"); e.style.cssText = style; if (text != null) e.textContent = text; return e; };
  if (!config || !game) return;
  const c = config, { st, rows } = overlayRows(c), name = OVERLAY_STYLES[c.style] ? c.style : "simple";
  const data = { title: c.title && game.title ? ["", game.title] : null, date: c.date ? ["", overlayDate(c.format)] : null,
    deaths: c.deaths && game.deaths != null ? [labels[0], String(game.deaths)] : null, time: c.time && game.time ? [labels[1], game.time] : null };
  const shown = rows.map((r) => ({ ...r, items: r.keys.map((k) => data[k]).filter(Boolean) })).filter((r) => r.items.length);
  if (!shown.length) return;
  const side = { left: "flex-start", center: "center", right: "flex-end" }[c.align];
  const [back, accent] = overlayColors(c, name).map((hex) => [1, 3, 5].map((i) => parseInt((hex || "#000000").slice(i, i + 2), 16)));
  const bright = (v) => v[0] * .299 + v[1] * .587 + v[2] * .114 > 150, ink = (v) => bright(v) ? "#1a1a1a" : "#fff";
  const light = bright(back), fill = `rgba(${back},${overlayBack(c, name) / 100})`, solid = `rgb(${accent})`, onAccent = ink(accent);
  // the accent for letters: brought away from the background until it can be read
  const lum = (v) => v.reduce((n, x, i) => n + ((x / 255 + .055) / 1.055) ** 2.4 * [.2126, .7152, .0722][i], 0);
  const contrast = (a, b) => (Math.max(lum(a), lum(b)) + .05) / (Math.min(lum(a), lum(b)) + .05);
  let read = accent;
  for (let k = .05; k <= 1 && contrast(read, back) < 4.5; k += .05) read = accent.map((v) => Math.round(v + ((light ? 0 : 255) - v) * k));
  const word = `rgb(${read})`;
  const shade = light ? (overlayBack(c, name) < 60 ? "text-shadow:0 0 .2em #fff,0 0 .2em #fff;" : "") : "text-shadow:0 1px 3px rgba(0,0,0,.8);", ring = [];
  for (let i = 0; i < 16; i++) ring.push(`${(Math.cos(i * Math.PI / 8) * .085).toFixed(3)}em ${(Math.sin(i * Math.PI / 8) * .085).toFixed(3)}em 0 #000`);
  const look = {
    simple: `border-radius:.5em;background:${fill};${shade}`,
    text: `color:#fff;text-shadow:${ring.join(",")},0 .1em .2em rgba(0,0,0,.6);`,
    pill: "",
    score: `border-radius:.3em;background:${fill};${shade}`,
    retro: `background:${fill};box-shadow:inset 0 0 0 .07em ${light ? "#fff" : "#000"},inset 0 0 0 .2em ${ink(back)};font-family:Consolas,"BIZ UDGothic","MS Gothic",monospace;`,
    stitch: `border-radius:1em;background:${fill};outline:.09em dashed ${solid};outline-offset:-.36em;font-family:"Comic Sans MS","UD Digi Kyokasho NK-B",Meiryo,sans-serif;font-weight:700;`,
    bubble: `font-family:"UD Digi Kyokasho NK-B",Meiryo,sans-serif;font-weight:700;`,
    hand: `border-radius:.12em;background:${fill};font-family:"Segoe Print","UD Digi Kyokasho NK-R",Meiryo,sans-serif;font-weight:700;`,
    mincho: `background:linear-gradient(${solid},${solid}) 50% .26em/calc(100% - 1em) .045em no-repeat,linear-gradient(${solid},${solid}) 50% calc(100% - .26em)/calc(100% - 1em) .045em no-repeat,${fill};font-family:"Yu Mincho Demibold","Yu Mincho","MS PMincho",serif;`,
    slant: "font-style:italic;",
    frame: `background:${["left .3em top .3em", "right .3em top .3em", "left .3em bottom .3em", "right .3em bottom .3em"].map((at) => ["1em .1em", ".1em 1em"].map((of) => `linear-gradient(${solid},${solid}) ${at}/${of} no-repeat`)).join(",")},${fill};`,
    ribbon: `font-family:"Trebuchet MS","Yu Gothic UI",Meiryo,sans-serif;font-weight:700;`,
  }[name];
  // very large letters in a narrow box: the sides give way
  const tight = Math.min(1, .35 * c.width / c.size / (2 * (st.side ?? .8) || 1)), pad = (st.side ?? .8) * tight;
  const box = el(`position:relative;isolation:isolate;box-sizing:border-box;max-width:100%;width:${c.width}px;padding:${st.pad}em ${pad}em ${st.pad + (st.foot || 0)}em ${pad}em;overflow:hidden;color:${ink(back)};`
    + `font:600 ${c.size}px/1.3 "Segoe UI","Yu Gothic UI",Meiryo,sans-serif;font-variant-numeric:tabular-nums;text-align:${c.align};${look}`);
  root.append(box);
  const under = (style) => box.append(el(`position:absolute;z-index:-1;${style}`));  // shapes that are more than a box
  if (name === "ribbon") under(`inset:0 .55em;border-radius:.3em;background:${fill}`);
  // text too long for its line gets smaller; a title only down to half, then it takes two lines
  const fit = (row, text, wrap) => {
    const over = text.scrollWidth / Math.max(1, row.clientWidth - (wrap && name === "ribbon" ? 2 * pad * c.size : 0));
    if (over <= 1) return;
    text.style.fontSize = `${Math.max(wrap ? .5 : .1, .99 / over)}em`;
    if (wrap && over > 1.98) text.style.cssText += ";flex:0 1 auto;white-space:normal;text-wrap:balance;line-height:1.3;max-height:2.6em;overflow:hidden;overflow-wrap:anywhere";
  };
  const chip = `padding:0 .65em;border-radius:.8em;line-height:1.6;background:${fill};`;
  const quiet = "font-weight:400;opacity:.8;";
  const label = `font-size:.75em;${{ text: "", simple: quiet, hand: "opacity:.75;" }[name] ?? `color:${word};`}`;
  const spacing = { mincho: "letter-spacing:.07em;", frame: "letter-spacing:.05em;" }[name] || "";  // on the text itself, so that it shrinks along
  const heading = { bubble: `color:${word}`, hand: `line-height:1.3;padding:0 .25em;background:linear-gradient(transparent 58%,rgba(${accent},.4) 58%,rgba(${accent},.4) 92%,transparent 92%) 0 0/100% 1.3em`, pill: chip }[name] || "";
  shown.forEach((r, i) => {
    const { em } = r, title = r.keys[0] === "title", last = i === shown.length - 1, stacked = name === "score" && !title && r.h > 2, big = name === "score" && !title && r.h > 1.5;
    let style = `display:flex;align-items:center;justify-content:${side};height:${r.h / em}em;white-space:nowrap;font-size:${em}em;`;
    if (i && st.gap) style += `margin-top:${st.gap / em}em;`;
    if (name === "slant") style += `height:${Math.round(r.h * c.size)}px;`;
    if (name === "ribbon" && title) style += `margin-left:-${pad}em;margin-right:-${pad}em;padding:0 ${pad}em;background:${solid};color:${onAccent};clip-path:polygon(0 0,100% 0,calc(100% - .45em) 50%,100% 100%,0 100%,.45em 50%);`;
    const row = el(style), text = el(title ? `flex:none;${spacing}${heading}` : `flex:none;${spacing}display:flex;gap:${name === "pill" ? .35 : stacked ? 1.5 : 1.1}em`, title ? r.items[0][1] : null);
    if (!title) for (const [what, value] of r.items) {
      const item = el(`display:flex;align-items:${stacked ? "center" : "baseline"};gap:.4em;${name === "pill" ? chip + "overflow:hidden;" : ""}`);
      if (what && c.labels) item.append(el(name === "pill" ? `margin-left:-.65em;padding:0 .55em 0 .7em;background:${solid};color:${onAccent}` : label, what));
      if (stacked) { item.style.cssText += ";flex-direction:column;gap:.05em;justify-content:flex-end;height:2.2em"; if (what) item.firstChild.style.cssText = `font-size:.6em;line-height:1.1;letter-spacing:.06em;color:${word}`; }
      item.append(el(big ? `font-size:1.45em;font-weight:700;line-height:1${stacked ? "" : ".1"}` : "", value));
      text.append(item);
    }
    if (name === "slant") text.style.cssText += `;align-items:center;padding:0 1em;${title ? `color:${onAccent}` : ""}`;
    row.append(text);
    box.append(row);
    fit(row, text, title);
  });
  if (!["slant", "bubble"].includes(name)) return;
  // shapes that are more than a box, drawn as one piece each, so that no seam shows
  const e = c.size, W = box.clientWidth, H = box.clientHeight, n = (v) => v.toFixed(1);
  const round = (y, h, r) => `M${n(r)} ${n(y)}H${n(W - r)}a${n(r)} ${n(r)} 0 0 1 ${n(r)} ${n(r)}v${n(h - 2 * r)}a${n(r)} ${n(r)} 0 0 1 ${n(-r)} ${n(r)}H${n(r)}a${n(r)} ${n(r)} 0 0 1 ${n(-r)} ${n(-r)}v${n(2 * r - h)}a${n(r)} ${n(r)} 0 0 1 ${n(r)} ${n(-r)}z`;
  let draw = "";
  if (name === "slant") {
    const all = box.getBoundingClientRect(), k = W / all.width;
    const pieces = shown.map((r, i) => { const row = box.children[i], t = row.firstChild.getBoundingClientRect();
      return { title: r.keys[0] === "title", x: (t.left - all.left) * k, w: t.width * k, y: row.offsetTop, h: row.offsetHeight }; });
    const path = (list) => list.map(({ x, y, w, h }) => { const s = .28 * h; return `M${n(x + s)} ${y}H${n(x + w)}L${n(x + w - s)} ${y + h}H${n(x)}z`; }).join("");
    draw = `<path fill="${fill}" d="${path(pieces.filter((p) => !p.title))}"/><path fill="${solid}" d="${path(pieces.filter((p) => p.title))}"/>`;
  } else {
    const h = H - .5 * e, right = c.align === "right", x = right ? W - 1.5 * e : 1.5 * e, w = (right ? -.9 : .9) * e;
    draw = `<path fill="${fill}" d="${round(0, h, Math.min(.8 * e, h / 2))}M${n(x)} ${n(h - 1)}${right ? `V${n(H)}L${n(x + w)} ${n(h - 1)}z` : `H${n(x + w)}L${n(x)} ${n(H)}z`}"/>`;
  }
  const shape = el("position:absolute;inset:0;z-index:-1");
  shape.innerHTML = `<svg viewBox="0 0 ${W} ${H}" style="display:block;width:${W}px;height:${H}px">${draw}</svg>`;
  box.append(shape);
}
