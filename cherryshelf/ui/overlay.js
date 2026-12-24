"use strict";
/* The OBS overlay. Used twice: by the page OBS shows (obs.py) and by the preview in the settings.
   Its size depends on the settings only, never on the title or the numbers: the source in OBS is
   given exactly this size, so that nothing invisible around it can be clicked there. */
function overlaySize(c) {
  const stats = (c.deaths ? 1 : 0) + (c.time ? 1 : 0);
  const lines = (c.title ? 1 : 0) + (c.layout === "column" ? stats : Math.min(1, stats));
  return { width: c.width, height: lines ? Math.ceil(c.size * (1 + 1.3 * lines)) : 0 };
}
function drawOverlay(root, config, game, labels) {
  root.replaceChildren();
  const el = (style, text) => { const e = document.createElement("div"); e.style.cssText = style; if (text != null) e.textContent = text; return e; };
  if (!config || !game) return;
  const c = config, stats = [];
  if (c.deaths && game.deaths != null) stats.push([labels[0], String(game.deaths)]);
  if (c.time && game.time) stats.push([labels[1], game.time]);
  if (!(c.title && game.title) && !stats.length) return;
  const side = { left: "flex-start", center: "center", right: "flex-end" }[c.align];
  const line = c.size * 1.3;
  const box = el(`box-sizing:border-box;max-width:100%;width:${c.width}px;padding:.5em .8em;border-radius:.5em;overflow:hidden;`
    + `background:rgba(20,15,20,${c.back / 100});color:#fff;font:600 ${c.size}px/1.3 "Segoe UI","Yu Gothic UI",Meiryo,sans-serif;`
    + `font-variant-numeric:tabular-nums;text-align:${c.align};text-shadow:0 1px 3px rgba(0,0,0,.8)`);
  root.append(box);
  // text too long for its line gets smaller; a title only down to half, then it takes two lines
  const fit = (row, text, wrap) => {
    box.append(row);
    const over = text.scrollWidth / Math.max(1, row.clientWidth);
    if (over <= 1) return;
    text.style.fontSize = `${Math.max(wrap ? .5 : .1, .99 / over)}em`;
    if (wrap && over > 1.98) text.style.cssText += ";white-space:normal;line-height:1.3;max-height:2.6em;overflow:hidden;overflow-wrap:anywhere";
  };
  const rowStyle = `display:flex;align-items:center;justify-content:${side};height:${line}px;white-space:nowrap`;
  if (c.title && game.title) {
    const row = el(rowStyle), text = el("flex:none", game.title);
    row.append(text);
    fit(row, text, true);
    if (text.style.whiteSpace === "normal") text.style.flex = "0 1 auto";
  }
  for (const group of c.layout === "column" ? stats.map((s) => [s]) : stats.length ? [stats] : []) {
    const row = el(rowStyle), text = el("flex:none;display:flex;gap:1.1em");
    for (const [label, value] of group) {
      const item = el("display:flex;align-items:baseline;gap:.4em");
      if (c.labels) item.append(el("font-size:.75em;font-weight:400;opacity:.8", label));
      item.append(el("", value));
      text.append(item);
    }
    row.append(text);
    fit(row, text, false);
  }
}
