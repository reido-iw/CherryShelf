// Uses the packed program like a new user would, on a machine that never had it (windows-test.yml).
//   node tools/windows_test.mjs <folder with CherryShelf.exe> <folder for pictures>
// Not for a folder in use: it adds a game and changes settings.
import { spawn, execFileSync } from "node:child_process";
import { existsSync, mkdirSync, writeFileSync } from "node:fs";
import { join } from "node:path";

const [dir, out] = process.argv.slice(2);
if (process.env.GITHUB_ACTIONS !== "true") { console.log("only for the test machine on GitHub"); process.exit(2); }
mkdirSync(out, { recursive: true });
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
let failed = 0;
const check = (name, ok, detail = "") => { if (!ok) failed++; console.log(`${ok ? "OK  " : "FAIL"} ${name}${detail === "" ? "" : `  (${detail})`}`); };
const running = (name) => execFileSync("tasklist", ["/fo", "csv", "/fi", `imagename eq ${name}`]).toString().toLowerCase().includes(name.toLowerCase());

/** The whole screen, also when the program shows nothing or a message of Windows. */
const desktop = (name) => execFileSync("powershell", ["-NoProfile", "-Command", `Add-Type -AssemblyName System.Windows.Forms,System.Drawing; $b=[System.Windows.Forms.Screen]::PrimaryScreen.Bounds; $i=New-Object System.Drawing.Bitmap $b.Width,$b.Height; [System.Drawing.Graphics]::FromImage($i).CopyFromScreen(0,0,0,0,$b.Size); $i.Save('${join(out, name)}.png')`]);

/** Starts the program without Python, Node etc. on the PATH, and returns ways to use its page. */
async function start() {
  const root = process.env.SystemRoot;
  const env = { ...process.env, WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS: "--remote-debugging-port=9333" };
  for (const k of Object.keys(env)) if (/^(path|python.*|java.*|node.*)$/i.test(k)) delete env[k];
  env.Path = `${root}\\System32;${root}`;
  const began = Date.now(), app = spawn(join(dir, "CherryShelf.exe"), [], { cwd: dir, env });
  let page, code = null;
  app.on("exit", (c) => { code = c; });
  for (let i = 0; i < 120 && !page && code === null; i++) {
    await sleep(500);
    try { page = (await (await fetch("http://127.0.0.1:9333/json")).json()).find((t) => t.type === "page" && /index\.html/.test(t.url)); } catch { /* not yet */ }
  }
  if (!page) { desktop("no-window"); console.log(execFileSync("tasklist", ["/v", "/fo", "csv"]).toString().split("\n").filter((l) => /cherry|webview|werfault/i.test(l)).join("\n")); app.kill(); throw new Error(`the window did not open (exit code ${code})`); }
  const ws = new WebSocket(page.webSocketDebuggerUrl);
  await new Promise((r) => { ws.onopen = r; });
  let n = 0;
  const wait = {};
  ws.onmessage = (m) => { const d = JSON.parse(m.data); wait[d.id]?.(d); delete wait[d.id]; };
  const cmd = (method, params = {}) => new Promise((r) => { wait[++n] = r; ws.send(JSON.stringify({ id: n, method, params })); });
  const js = async (expression) => {
    const r = (await cmd("Runtime.evaluate", { expression, awaitPromise: true, returnByValue: true, replMode: true })).result;
    if (r.exceptionDetails) throw new Error(r.exceptionDetails.exception?.description || r.exceptionDetails.text);
    return r.result.value;
  };
  const until = async (expression, seconds) => {
    for (let i = 0; i < seconds * 2; i++) { try { if (await js(expression)) return true; } catch { /* still loading */ } await sleep(500); }
    return false;
  };
  const shot = async (name) => writeFileSync(join(out, `${name}.png`), Buffer.from((await cmd("Page.captureScreenshot")).result.data, "base64"));
  const close = async () => {
    js("api('win_close'); 1").catch(() => {});
    for (let i = 0; i < 30 && code === null; i++) await sleep(500);
    const own = code !== null;
    if (!own) app.kill();
    ws.close();
    return own;
  };
  return { js, until, shot, close, seconds: () => ((Date.now() - began) / 1000).toFixed(1) };
}

try {
  let a = await start();
  check("the page loads", await a.until("!!(S.state && S.state.version)", 60), `${a.seconds()} s, version ${await a.js("S.state?.version")}`);
  check("the game list came with the program", await a.until("S.state.df_count > 10000 || (refreshState(), false)", 60), await a.js("S.state.df_count"));
  await sleep(1500);
  await a.shot("1-first-start");
  await a.js("closeModal(); show('df'); 1");
  check("the Delicious Fruit list is shown", await a.until("document.querySelectorAll('#df-rows .drow').length === 50", 20));
  await a.js("document.querySelector('#df-view').click(); 1");
  await sleep(5000);
  check("pictures side by side", await a.js("document.querySelector('#df-rows').classList.contains('tiles')"));
  check("pictures arrive", (await a.js("document.querySelectorAll('#df-rows img.loaded').length")) > 3);
  await a.shot("2-df-pictures");

  // a stand-in for a game: a window with a title and nothing else
  const game = "C:\\games\\I wanna be the Machinary";
  mkdirSync(game, { recursive: true });
  writeFileSync("game.cs", 'class G { static void Main() { System.Windows.Forms.Application.Run(new System.Windows.Forms.Form { Text = "I wanna be the Machinary" }); } }');
  execFileSync(join(process.env.SystemRoot, "Microsoft.NET", "Framework64", "v4.0.30319", "csc.exe"), ["/nologo", "/target:winexe", `/out:${join(game, "I wanna be the Machinary.exe")}`, "game.cs"]);
  const row = JSON.parse(await a.js(`JSON.stringify((await api("analyze_paths", [${JSON.stringify(game)}])).rows.map((r) => ({ source: r.source, df_id: r.df_id, status: r.status })))`))[0];
  check("a dropped folder is recognised", row?.df_id > 0, JSON.stringify(row));
  await a.js(`await api("register", [{ source: ${JSON.stringify(game)}, df_id: ${row?.df_id ?? null} }], "copy"); 1`);
  check("it is in the catalog", await a.until("S.owned.length === 1", 30));
  check("its files were copied", existsSync(join(dir, "Catalog")));
  await a.js("await api('save_settings', { patch_before_launch: false, startup_with_game: false, obs: { on: true } }); show('catalog'); document.querySelector('#catalog-view').click(); showOwnedDetail(S.owned[0].id); 1");
  await sleep(2500);
  await a.shot("3-catalog");
  console.log("     launch says", await a.js("JSON.stringify(await api('launch', S.owned[0].id))"));
  await sleep(4000);
  check("the game starts", running("I wanna be the Machinary.exe"));
  const overlay = await (await fetch("http://127.0.0.1:28642/data")).json();
  check("the OBS page knows the game", /machinary/i.test(overlay.game?.title || ""), overlay.game?.title);
  execFileSync("taskkill", ["/im", "I wanna be the Machinary.exe"]);
  check("play time is recorded", await a.until("(refreshCatalog(), S.owned[0].launches === 1 && S.owned[0].play_seconds > 0)", 20));
  await a.js("show('settings'); 1");
  await sleep(2000);
  await a.shot("4-settings");
  check("it closes by its own button", await a.close());

  await sleep(2000);
  a = await start();
  check("second start: the game is still there", await a.until("S.state && S.owned.length === 1", 60), `${a.seconds()} s`);
  check("second start: settings are kept", await a.js("prefs.catalogView === 'tiles' && (await api('get_state')).settings.obs.on"));
  await a.js("localStorage.setItem('cs-lang', 'en'); location.reload(); 1");
  await sleep(4000);
  check("English", await a.js("LANG === 'en' && document.body.innerText.includes('Settings')"));
  await a.shot("5-english");
  check("it closes again", await a.close());
} catch (error) {
  failed++;
  console.log("FAIL", error.message);
}
console.log(failed ? `${failed} problem(s)` : "everything worked");
process.exit(failed ? 1 : 0);
