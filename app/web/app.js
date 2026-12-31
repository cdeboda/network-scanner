"use strict";
const $ = (s, root = document) => root.querySelector(s);
const $$ = (s, root = document) => [...root.querySelectorAll(s)];
let S = null;            // everything from /api/state
let scan = null;         // the scan on screen: {id, state, hosts: Map, ...}
let sort = { key: "ip", dir: 1 };
let compareFilter = "", compareId = "";

/* ---------- helpers ---------- */
// Device-supplied text only ever goes through textContent, never as HTML.
function el(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(props)) {
    if (v === undefined || v === null || v === false) continue;
    if (k.startsWith("on")) node.addEventListener(k.slice(2), v);
    else if (k === "class") node.className = v;
    else if (k === "value" || k === "checked") node[k] = v;
    else node.setAttribute(k, v === true ? "" : v);
  }
  node.append(...children.flat().filter(c => c !== null && c !== undefined && c !== false));
  return node;
}
// Replace a node's contents, skipping anything that is not there.
const fill = (node, ...children) => node.replaceChildren(...children.flat().filter(c => c !== null && c !== undefined && c !== false && c !== ""));
async function api(path, body, extra) {
  const options = body === undefined ? {} : {
    method: "POST", headers: { "X-Network-Scanner": "1", ...(extra || { "Content-Type": "application/json" }) },
    body: extra ? body : JSON.stringify(body)
  };
  let reply;
  try { reply = await fetch(path, options); }
  catch { throw new Error("The app is not answering. If its window was closed, start it again with the .bat file."); }
  const data = await reply.json();
  if (!reply.ok) throw new Error(data.error || "Something went wrong.");
  return data;
}
// A mention such as "Settings, Global rules" becomes a link to that section. find() returns the part of it to outline.
function linked(text, find) {
  const names = Object.values(SECTION_NAMES).join("|");
  return text.split(new RegExp(`(Settings, (?:${names}))(?![a-z])`)).map((part, i) => i % 2 === 0 ? part
    : el("button", { type: "button", class: "link", onclick: () => goSettings(Object.keys(SECTION_NAMES).find(k => part === "Settings, " + SECTION_NAMES[k]), find) }, part));
}
function say(text, kind = "ok", find) {
  const box = $($("#settings").open ? "#settings-message" : "#message");
  box.className = kind; box.hidden = false;
  box.replaceChildren(el("span", {}, linked(text, find)), el("button", { class: "plain", "aria-label": "Dismiss", onclick: () => box.hidden = true }, "\u2715"));
  clearTimeout(say.timer);
  if (kind === "ok") say.timer = setTimeout(() => box.hidden = true, $(".link", box) ? 12000 : 6000);
}
const tryDo = work => async (...args) => { try { await work(...args); } catch (e) { say(e.message, "error"); } };
// Gives true for yes, false for no, null for Escape, and "other" for the extra button between them.
function ask(title, text, yes, no = "Cancel", other = "") {
  const box = $("#ask");
  return new Promise(done => {
    const end = value => { box.close(); done(value); };
    box.oncancel = () => done(null);  // closed with Escape, so neither button
    box.replaceChildren(el("h2", {}, title), el("p", {}, text), el("div", { class: "buttons" },
      el("button", { onclick: () => end(false) }, no), other && el("button", { onclick: () => end("other") }, other), el("button", { class: "primary", onclick: () => end(true) }, yes)));
    box.showModal();
  });
}
// Asks for a name, or for text that may be left empty. Gives null when cancelled.
function askName(title, label, value, yes, blank = false) {
  const box = $("#ask");
  return new Promise(done => {
    const name = el("input", { type: "text", value, maxlength: blank ? 200 : undefined }), end = value => { box.close(); done(value); };
    box.oncancel = () => done(null);
    box.replaceChildren(el("h2", {}, title), el("form", { onsubmit: e => { e.preventDefault(); if (blank || name.value.trim()) end(name.value.trim()); else name.focus(); } },
      el("label", { class: "field" }, label, name), el("div", { class: "buttons" }, el("button", { type: "button", onclick: () => end(null) }, "Cancel"), el("button", { class: "primary" }, yes))));
    box.showModal(); name.focus(); name.select();
  });
}
const ipNumber = ip => ip.split(".").reduce((n, part) => n * 256 + Number(part), 0);
const when = iso => iso ? new Date(iso).toLocaleString([], { dateStyle: "medium", timeStyle: "short" }) : "";
// "Today, 2:42 PM", "Yesterday" or a count of days, with the exact time on hover.
function ago(iso) {
  if (!iso) return "";
  const day = d => new Date(d.getFullYear(), d.getMonth(), d.getDate());
  const days = Math.round((day(new Date()) - day(new Date(iso))) / 864e5);
  return days <= 0 ? "Today, " + new Date(iso).toLocaleTimeString([], { timeStyle: "short" }) : days === 1 ? "Yesterday" : days < 60 ? `${days} days ago` : when(iso).split(",").slice(0, 2).join(",");
}
const whenShort = iso => ago(iso).startsWith("Today") ? ago(iso) : when(iso);
const took = s => { const n = Math.max(1, Math.round((new Date(s.finished) - new Date(s.started)) / 1000)); return n < 90 ? `took ${n} second${n === 1 ? "" : "s"}` : `took ${Math.floor(n / 60)} min ${n % 60} s`; };
const plural = (n, one, many = one + "s") => `${n.toLocaleString()} ${n === 1 ? one : many}`;
const profile = () => S.profiles[S.settings.activeProfile] || Object.values(S.profiles)[0];
const macText = prefix => (prefix.match(/.{1,2}/g) || []).join("-");
async function copy(text, what) {
  try { await navigator.clipboard.writeText(text); say(`Copied ${what}.`); return true; }
  catch { say("The browser did not allow copying.", "error"); return false; }
}

// An address in a table, with a copy icon that shows when it is pointed at. node is what to show, if not plain text.
const icon = shape => {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg"), path = document.createElementNS("http://www.w3.org/2000/svg", "path");
  svg.setAttribute("viewBox", "0 0 12 12"); svg.setAttribute("aria-hidden", "true"); path.setAttribute("d", shape);
  svg.append(path);
  return svg;
};
const SHEETS = () => icon("M4 4h7v7H4zM8 4V1H1v7h3"), CHECK = () => icon("M1.5 6.5l3 3 6-7");
const copyable = (text, node = text, title = "Copy") => text && el("span", { class: "copyable" }, node,
  el("button", { class: "copy", title, "aria-label": `Copy ${text}`, onclick: async e => {
    e.stopPropagation();
    const button = e.currentTarget;
    if (!await copy(text, text)) return;
    button.replaceChildren(CHECK()); button.classList.add("done");  // the message can be behind a window
    clearTimeout(button.timer);
    button.timer = setTimeout(() => { button.replaceChildren(SHEETS()); button.classList.remove("done"); }, 1500);
  } }, SHEETS()));

/* ---------- getting started ---------- */
// Shown until there is a saved scan, and then until the app is next opened, so the last steps can still be read.
let setupSeen = false;
function drawSetup() {
  const box = $("#setup"), choice = S.settings.gettingStarted, scanned = S.scans.length > 0;
  setupSeen = choice === "show" || choice !== "hide" && (setupSeen || !scanned);
  box.hidden = !setupSeen;
  if (!setupSeen) return;
  const steps = [
    ["Add your locations", "Give each building or site a name and its address ranges. Skip this to scan only the network you are connected to.",
      Object.values(S.profiles).some(p => p.buildings.some(b => b.name)), "Add locations", () => goSettings("profile", () => $("#set-profile .edit"))],
    ["Run a first scan", "Choose what to scan below, then Start scan. The devices found appear underneath.",
      scanned, "Go to Start scan", () => { $("#start").scrollIntoView({ block: "center" }); $("#start").focus(); }],
    ["Choose your Excel list (optional)", "Compares a scan with your own list of devices. The app only reads the file and never changes it.",
      S.workbook.loaded, "Choose list", () => openTab("compare")]];
  fill(box, el("div", { class: "row" }, el("h2", { id: "setup-title" }, "Getting started"), el("span", { class: "spacer" }),
    el("button", { type: "button", class: "plain", onclick: tryDo(async () => {
      S.settings = await api("/api/settings", { gettingStarted: "hide" });
      setupSeen = false; drawSetup();
      if (!scanned) say("Hid the steps. You can bring them back under Settings, About.", "ok", () => $("#show-setup"));
    }) }, scanned ? "Done" : "Hide")),
    el("ol", {}, steps.map(([title, text, done, label, go], i) => el("li", { class: done ? "done" : "" },
      el("span", { class: "step", role: "img", "aria-label": done ? "Done" : "Step " + (i + 1) }, done ? "\u2713" : i + 1),
      el("div", {}, el("strong", {}, title), done ? null : el("p", { class: "muted" }, text)),
      done ? null : el("button", { type: "button", onclick: go }, label)))));
}

/* ---------- tabs ---------- */
function openTab(name) {
  closeFilter(false);
  $$("nav button").forEach(b => b.setAttribute("aria-selected", b.dataset.tab === name));
  $$("main > section").forEach(s => s.hidden = s.id !== "tab-" + name);
  if (name === "scan") drawSetup();
  if (name === "devices") tryDo(showDevices)();
  if (name === "compare") tryDo(showCompare)();
  if (name === "free") tryDo(showFree)();
  if (name === "history") tryDo(showHistory)();
}
$$("nav button").forEach(b => b.onclick = () => openTab(b.dataset.tab));

/* ---------- scan form ---------- */
const buildingOf = () => profile().buildings.find(b => "b:" + b.name === $("#building").value);
const kind = () => $("input[name=kind]:checked")?.value || "custom";

const profileOptions = () => Object.entries(S.profiles).map(([k, p]) => el("option", { value: k }, p.name));
function listProfiles() {
  $("#profile").replaceChildren(...profileOptions());
  $("#profile").value = S.settings.activeProfile;
}
function fillProfile(keepLocation = false) {
  const was = kind();
  keepTyped(() => pickBuilding(fillLocations(keepLocation) ? was : "block"), keepLocation);
  lastHere = hereNow() || (keepLocation ? lastHere : "");
}
// Fills the location list. Returns whether the chosen location was kept.
function fillLocations(keepLocation) {
  const chosen = $("#building").value;
  listProfiles();
  const nets = S.adapters.map(a => el("option", { value: "n:" + a.network }, `This computer's network (${a.network})`));
  $("#building").replaceChildren(...profile().buildings.map(b => el("option", { value: "b:" + b.name }, b.name)),
    ...nets, el("option", { value: "custom" }, "Other addresses"));
  // Start on the building this computer is plugged into, when the profile knows it.
  const kept = keepLocation && $$("#building option").some(o => o.value === chosen);
  if (kept) $("#building").value = chosen;
  else if (hereNow()) $("#building").value = "b:" + hereNow();
  else if (!profile().buildings.length && nets.length) $("#building").value = nets[0].value;
  if (!kept) matched = hereNow();
  return kept;
}
/* ---------- the location this computer is at ---------- */
let matched = "";     // the location that was selected to match the network, until another is picked
let lastHere = "";    // where this computer was last, in this profile
let switched = null;  // the last automatic change: { from, at }
let starting = false; // Start scan was pressed, so the location must not change by itself
const hereNow = () => S.here[S.settings.activeProfile] || "";
function drawHere() {
  const other = !hereNow() && Object.keys(S.profiles).find(k => k !== S.settings.activeProfile && S.here[k]);
  fill($("#here"), other ? [el("span", {}, `You're on ${S.profiles[other].name}, ${S.here[other]}.`), el("button", { type: "button", onclick: tryDo(() => useProfile(other)) }, "Switch to it")]
    : matched && $("#building").value === "b:" + matched && matched === hereNow() ? el("span", { class: "muted" }, "Selected to match your network.") : null);
}
// Asks which networks this computer is on now. Returns the new location if it moved, or "".
async function moved() {
  const before = JSON.stringify(S.adapters.map(a => a.network));
  Object.assign(S, await api("/api/here"));
  if (JSON.stringify(S.adapters.map(a => a.network)) !== before)
    keepTyped(() => { if (!fillLocations(true)) pickBuilding(); });  // the network that was chosen is gone
  drawHere(); checkRange();
  const now = hereNow();
  return now && now !== lastHere && "b:" + now !== $("#building").value ? now : "";
}
function goTo(name) {
  const from = $("#building").selectedOptions[0]?.textContent;
  $("#building").value = "b:" + name;
  matched = lastHere = name;
  pickBuilding();
  switched = { from, at: Date.now() };
}
// A range typed by hand is never replaced.
const typed = () => kind() === "custom" && $("#range").value.trim() && !Object.values(rangesHere()).includes($("#range").value);
function keepTyped(change, keep = true) {
  const own = keep && typed() && $("#range").value;
  change();
  if (own) { $("input[name=kind][value=custom]").checked = true; $("#range").value = own; }
}
let looking = false;
async function look() {
  if (looking || starting || !S || document.hidden || scan?.state === "running") return;
  looking = true;
  try {
    const name = await moved();
    if (name && !starting && !typed() && scan?.state !== "running") goTo(name);
  } catch { /* the app is closed, or busy: the next look will do */ } finally { looking = false; }
}
addEventListener("focus", look);
document.addEventListener("visibilitychange", look);
// The ranges the chosen location offers. One without a whole block uses its two other ranges together.
function rangesHere() {
  const b = buildingOf(), v = $("#building").value;
  if (!b) return { block: v.startsWith("n:") ? v.slice(2) : "" };
  return { static: b.static, dhcp: b.dhcp, block: b.block || (b.static && b.dhcp ? `${b.static}, ${b.dhcp}` : "") };
}
// Every location starts on its whole block, if it has one.
function pickBuilding(first = "block") {
  const b = buildingOf(), ranges = rangesHere();
  $$("input[name=kind]").forEach(i => i.disabled = i.value !== "custom" && !ranges[i.value]);
  $("#add-range").hidden = !b || !!(b.static && b.dhcp);
  if (b) $("#add-range").textContent = !b.static && !b.dhcp ? "Add ranges" : b.static ? "Add DHCP range" : "Add static range";
  const use = [first, "block", "static", "dhcp"].find(k => ranges[k]) || "custom";
  $(`input[name=kind][value=${use}]`).checked = true;
  if (use === "custom") $("#range").value = "";
  pickKind();
  drawHere();
}
function pickKind() {
  if (kind() !== "custom") $("#range").value = rangesHere()[kind()];  // Custom starts from the range on screen
  checkRange();
}
// Once results are showing, the form is one line until it is opened. It stays open while there is no range to scan.
let unfolded = false;
const RANGE_NAMES = { block: "All addresses", static: "Static addresses", dhcp: "DHCP addresses", custom: "Custom range" };
function drawFold() {
  const can = !!scan, folded = can && !unfolded && !!$("#range").value.trim();
  $("#scan-form").classList.toggle("folded", folded);
  $("#fold").hidden = !folded; $("#refold").hidden = !can || folded;
  $("#fold-place").textContent = $("#building").selectedOptions[0]?.textContent || "";
  $("#fold-range").textContent = `${RANGE_NAMES[kind()]}, ${$("#range").value.trim()}`;
}
$("#unfold").onclick = () => { unfolded = true; drawFold(); $("#building").focus(); };
$("#refold").onclick = () => { unfolded = false; drawFold(); $(($("#fold").hidden ? "#range" : "#unfold")).focus(); };
let checkTimer;
function checkRange() {
  drawFold();
  clearTimeout(checkTimer);
  checkTimer = setTimeout(async () => {
    const text = $("#range").value.trim();
    const show = (info, warning = "") => { $("#hint").textContent = info; $("#hint-warn").textContent = warning; };
    if (!text) return show("Type a network such as 192.168.1.0/24, or a range such as 192.168.1.10-192.168.1.254.");
    try {
      const r = await api("/api/check?range=" + encodeURIComponent(text) + "&profile=" + encodeURIComponent(S.settings.activeProfile));
      if (text !== $("#range").value.trim()) return;
      const info = [plural(r.total, "address", "addresses") + " to scan."], warnings = [];
      if (r.skipped) info.push(`${r.skipped.toLocaleString()} more on your skip list will not be contacted.`);
      if (r.connected === "yes") info.push(`This computer is on this network (${r.adapterIp}), so MAC addresses are available.`);
      else warnings.push(r.connected === "part" ? "This computer is on only part of this range. MAC addresses will be missing for the rest."
        : "This computer is not on this network, so MAC addresses and manufacturers will be missing. Connect to that network to get them.");
      show(info.join(" "), warnings.join(" "));
    } catch (e) { show("", e.message); }
  }, 250);
}
$("#building").onchange = () => { matched = ""; pickBuilding(); };
$$("input[name=kind]").forEach(i => i.onchange = pickKind);
$("#range").oninput = () => { unfolded = true; $("input[name=kind][value=custom]").checked = true; checkRange(); };
async function useProfile(key) {
  S.settings = await api("/api/settings", { activeProfile: key });
  switched = null;
  fillProfile();
  if (!$("#tab-devices").hidden) await showDevices();
  if (!$("#tab-free").hidden) await showFree();
}
$("#profile").onchange = tryDo(e => useProfile(e.target.value));

$("#scan-form").onsubmit = tryDo(async e => {
  e.preventDefault();
  if (starting) return;
  starting = true;
  try { if (await checkPlace()) await startScan(); } finally { starting = false; }
});
// Asks which location to scan if the network changed and the screen did not show it yet, or only just did.
async function checkPlace() {
  const recent = switched && Date.now() - switched.at < 1500 ? switched.from : "";
  switched = null;
  let now = "";
  try { now = await moved(); } catch { }  // starting the scan will report what is wrong
  if (typed() || !(now || recent)) return true;
  const shown = $("#building").selectedOptions[0].textContent, old = now ? shown : recent, next = now || shown;
  const answer = await ask("Your network changed", `You had ${old} selected, and this computer is now on ${next}'s network.`, "Scan " + next, "Scan " + old);
  if (answer === null) return false;
  if (answer && now) goTo(now);
  if (!answer && !now) { const o = $$("#building option").find(o => o.textContent === old); if (o) { $("#building").value = o.value; matched = ""; pickBuilding(); } }
  lastHere = next;
  switched = null;
  return true;
}
async function startScan() {
  const b = buildingOf();
  const body = { range: $("#range").value, kind: kind(), building: b?.name || "", static: b?.static || "", dhcp: b?.dhcp || "",
    profileKey: S.settings.activeProfile };
  let reply = await api("/api/scan/start", body);
  if (reply.confirm) {
    const text = (reply.confirm.private ? "" : "Some of these are public internet addresses, not a private network. Only scan networks you are allowed to. ")
      + (reply.confirm.total > 4096 ? `This covers ${reply.confirm.total.toLocaleString()} addresses and may take several minutes.` : "");
    if (!await ask("Start this scan?", text, "Start scan")) return;
    reply = await api("/api/scan/start", { ...body, confirmed: true });
  }
  follow(reply.id);
}
$("#stop").onclick = tryDo(async () => { $("#stop").disabled = true; await api("/api/scan/stop", {}); });

/* ---------- live scan ---------- */
async function follow(id) {
  scan = { id, state: "running", hosts: new Map(), notes: [], meta: {}, previous: null };
  $("#start").disabled = true; $("#stop").disabled = false;
  $("#progress").hidden = $("#results").hidden = false; $("#start-here").hidden = true;
  $("#search").value = ""; picked.hosts.clear(); showGone = unfolded = false; drawFold();
  let since = 0, misses = 0, first = true;
  while (scan.id === id) {
    let r;
    try { r = await api("/api/live?since=" + since); misses = 0; }
    catch (e) { if (++misses < 5) { await new Promise(d => setTimeout(d, 1000)); continue; } say(e.message, "error"); break; }
    since = r.version;
    r.hosts.forEach(h => scan.hosts.set(h.ip, h));
    r.removed.forEach(ip => scan.hosts.delete(ip));
    Object.assign(scan, { state: r.state, notes: r.notes, meta: r.meta, started: r.started });
    const looking = r.checked < r.total;
    $("#phase").textContent = r.state === "running" ? r.phase : "Finishing";
    $("#progress-text").textContent = looking
      ? `${r.checked.toLocaleString()} of ${plural(r.total, "address", "addresses")} checked, ${plural(r.found, "device")} found`
      : `${plural(r.found, "device")} found, details read for ${r.described}`;
    $("#bar").value = r.progress;
    document.title = `${Math.round(100 * r.progress)}% ${tabName}`;
    if (first || r.hosts.length || r.removed.length || r.state !== "running") drawResults();  // the first time, to clear the last scan
    first = false;
    if (r.state !== "running") {
      if (r.state === "error") say("The scan ended early: " + r.error, "error");
      await new Promise(d => setTimeout(d, 300));  // let the app save it
      try { await openScan(id, true); S.scans = (await api("/api/state")).scans; }
      catch (e) { say(e.message, "error"); }  // Start scan must work again
      drawSetup();
      if (!$("#tab-free").hidden) await showFree().catch(() => {});
      break;
    }
    await new Promise(d => setTimeout(d, 600));
  }
  $("#start").disabled = false; $("#progress").hidden = true;
  document.title = document.hidden ? "Scan finished \u00b7 " + tabName : tabName;
}
const APP = "Network Scanner";
let tabName = APP;  // with the version, once it is known
document.addEventListener("visibilitychange", () => { if (!document.hidden && scan?.state !== "running") document.title = tabName; });
async function openScan(id, quiet) {
  const r = await api("/api/scan/" + id);
  scan = { id, state: r.state, hosts: new Map(r.hosts.map(h => [h.ip, h])), notes: r.notes, meta: r, started: r.started, previous: r.previous };
  $("#results").hidden = false; $("#start-here").hidden = true;
  if (!quiet) { $("#search").value = ""; picked.hosts.clear(); showGone = unfolded = false; }
  drawFold();
  drawResults();
}

/* ---------- pinned to the top ---------- */
/* The top bar with its message, the progress of a running scan, the title, change buttons and search row of a scan, and
   the column headings of the Scan and Devices tables stay in view. The style sheet does the pinning, below what is already pinned. A table wider than the page scrolls
   sideways in its own box, where headings can't be pinned that way, so those are moved along here. */
function pin() {
  const top = $("#top"), progress = $("#progress");
  if (!top) return;  // the app was stopped
  const height = node => node.getBoundingClientRect().height;
  const small = height($("header")) > innerHeight / 5;  // leaves the room to the list, and pins only the headings
  const bar = small ? 0 : height(top), above = bar + (small || progress.hidden ? 0 : height(progress) - 1);
  // The title, change buttons and search row of a scan, each below the one before. On a low window they scroll away.
  const rows = [".title", "#changes", ".toolbar"].map(s => $("#results " + s)), tall = rows.map(r => Math.max(0, height(r) - 1));
  const held = !small && above + tall[0] + tall[1] + tall[2] < innerHeight * .4, all = above + (held ? tall[0] + tall[1] + tall[2] : 0);
  root.classList.toggle("small", small); $("#results").classList.toggle("held", held);
  rows.forEach((r, i) => { r.style.top = held ? (above - 1 + tall.slice(0, i).reduce((a, b) => a + b, 0)) / scale() + "px" : ""; });
  root.style.setProperty("--bar", bar / scale() + "px"); root.style.setProperty("--pinned", all / scale() + "px");
  progress.classList.toggle("stuck", !small && progress.getBoundingClientRect().top < bar);
  for (const table of $$(".pins > table")) {
    const box = table.parentElement.getBoundingClientRect(), size = table.getBoundingClientRect(), head = table.tHead;
    if (!size.height) continue;  // on a tab that is not open
    const wide = size.width > box.width;
    table.parentElement.classList.toggle("wide", wide);
    const down = wide ? Math.min(all - 1 - size.top, size.height - height(head)) : 0;
    head.style.transform = down > 0 ? `translateY(${down / scale()}px)` : "";
  }
  placeFilter();  // an open filter list stays under its heading
}
const pinned = new ResizeObserver(pin);
["#top", "#progress", "main", "#results .title", "#changes", "#results .toolbar"].forEach(s => pinned.observe($(s)));
document.addEventListener("scroll", pin, { passive: true });
window.addEventListener("resize", pin);

/* ---------- column order ---------- */
// Returns the columns in the user's order. One the saved order doesn't know follows its usual neighbor.
function ordered(name, columns) {
  const saved = S.settings.columnOrder?.[name];
  if (!saved) return columns;
  const list = saved.map(k => columns.find(c => c[0] === k)).filter(Boolean);
  columns.forEach((c, i) => { if (!list.includes(c)) list.splice(i ? list.indexOf(columns[i - 1]) + 1 : 0, 0, c); });
  return list;
}
const redraw = name => name === "hosts" ? scan && drawResults() : drawDevices();
const saveOrder = tryDo(async () => { await api("/api/settings", { columnOrder: S.settings.columnOrder }); });
function moveColumn(name, key, target, after) {
  const list = ordered(name, name === "hosts" ? COLUMNS : KNOWN).map(c => c[0]), before = list.join();
  if (key === target) return;
  list.splice(list.indexOf(key), 1);
  list.splice(list.indexOf(target) + (after ? 1 : 0), 0, key);
  if (list.join() === before) return;
  (S.settings.columnOrder ||= {})[name] = list;
  redraw(name); saveOrder();
}
function dragColumn(table, key, startX) {
  // Listens on the page and looks headings up by name, because a running scan redraws the table.
  let moved = false, target = null, after = false;
  const heads = () => $$("thead th", table);
  const clear = () => heads().forEach(th => th.classList.remove("moving", "drop-before", "drop-after"));
  const move = e => {
    if (!moved && Math.abs(e.clientX - startX) < 6) return;
    moved = true; document.body.classList.add("reordering");
    const wrap = table.parentElement, edge = wrap.getBoundingClientRect();
    if (e.clientX > edge.right - 40) wrap.scrollLeft += 15; else if (e.clientX < edge.left + 40) wrap.scrollLeft -= 15;
    const all = heads(), boxes = all.map(th => th.getBoundingClientRect());
    let i = boxes.findIndex(b => e.clientX < b.right);
    if (i < 0) i = boxes.length - 1;
    target = table.keys[i]; after = e.clientX > boxes[i].left + boxes[i].width / 2;
    clear();
    all[table.keys.indexOf(key)]?.classList.add("moving");
    if (target !== key) all[i].classList.add(after ? "drop-after" : "drop-before");
  };
  const stop = e => {
    document.removeEventListener("pointermove", move);
    for (const kind of ["pointerup", "pointercancel"]) document.removeEventListener(kind, stop);
    document.removeEventListener("keydown", escape);
    document.body.classList.remove("reordering"); clear();
    if (!moved) return;
    // Letting go over a heading would otherwise also sort by it.
    const noClick = c => { c.stopPropagation(); c.preventDefault(); };
    document.addEventListener("click", noClick, true);
    setTimeout(() => document.removeEventListener("click", noClick, true));
    if (e.type === "pointerup" && target) moveColumn(table.dataset.name, key, target, after);
  };
  const escape = e => { if (e.key === "Escape") stop(e); };
  document.addEventListener("pointermove", move);
  document.addEventListener("keydown", escape);
  for (const kind of ["pointerup", "pointercancel"]) document.addEventListener(kind, stop);
}
function nudgeColumn(table, key, step) {
  const { name } = table.dataset, target = table.keys[table.keys.indexOf(key) + step];
  if (!target) return;
  moveColumn(name, key, target, step > 0);
  const now = $$("table").find(t => t.dataset.name === name);  // the Devices table is replaced when it is redrawn
  $$("thead .sort", now)[now.keys.indexOf(key)]?.focus();
}

/* ---------- column widths ---------- */
// Tables size themselves until a column edge is dragged. After that every column has a set width.
const MIN_WIDTH = 48;
const widthOf = node => node.getBoundingClientRect().width / scale();
const widthsOf = name => S.settings.columnWidths?.[name];
function sizable(table, name, keys) {
  table.dataset.name = name; table.keys = keys;
  $$("thead th", table).forEach((th, i) => th.append(el("span", { class: "grip", title: "Drag to resize. Double-click to fit.",
    onpointerdown: e => { if (e.button === 0) { e.preventDefault(); dragWidth(table, keys[i], e.clientX); } },
    ondblclick: () => fitWidth(table, i) })));
  $$("thead .sort", table).forEach((b, i) => {
    b.title = "Click to sort. Drag to move this column, or press Shift with the left or right arrow key.";
    b.onpointerdown = e => { if (e.button === 0) dragColumn(table, keys[i], e.clientX); };
    b.onkeydown = e => {
      const step = { ArrowLeft: -1, ArrowRight: 1 }[e.key];
      if (step && e.shiftKey) { e.preventDefault(); nudgeColumn(table, keys[i], step); }
    };
  });
  applyWidths(table);
  pinned.observe(table);
}
function applyWidths(table) {
  const widths = widthsOf(table.dataset.name);
  $("colgroup", table)?.remove();
  table.classList.toggle("sized", !!widths);
  $$(`[data-reset=${table.dataset.name}]`).forEach(b => b.hidden = !widths && !S.settings.columnOrder?.[table.dataset.name]);
  if (!widths) { table.style.width = ""; return; }
  const sizes = table.keys.map(k => widths[k] || 150);
  table.prepend(el("colgroup", {}, sizes.map(w => el("col", { style: `width:${w}px` }))));
  table.style.width = sizes.reduce((a, b) => a + b, 0) + "px";
}
function setWidth(table, key, width) {
  const name = table.dataset.name, all = S.settings.columnWidths ||= {};
  if (!all[name]) all[name] = Object.fromEntries($$("thead th", table).map((th, i) => [table.keys[i], Math.round(widthOf(th))]));
  all[name][key] = Math.max(MIN_WIDTH, Math.round(width));
  applyWidths(table);
}
const saveWidths = tryDo(async () => { await api("/api/settings", { columnWidths: S.settings.columnWidths }); });
function dragWidth(table, key, startX) {
  // Listens on the page, because a running scan redraws the table underneath the pointer.
  const start = widthOf($$("thead th", table)[table.keys.indexOf(key)]);
  let moved = false;
  const move = e => { if (moved || Math.abs(e.clientX - startX) > 2) { moved = true; document.body.classList.add("resizing"); setWidth(table, key, start + (e.clientX - startX) / scale()); } };
  const stop = () => {
    document.removeEventListener("pointermove", move);
    for (const kind of ["pointerup", "pointercancel"]) document.removeEventListener(kind, stop);
    document.body.classList.remove("resizing");
    if (moved) saveWidths();
  };
  document.addEventListener("pointermove", move);
  for (const kind of ["pointerup", "pointercancel"]) document.addEventListener(kind, stop);
}
function fitWidth(table, i) {
  setWidth(table, table.keys[i], widthOf($$("thead th", table)[i]));  // keeps the other columns as they are
  $("colgroup", table).remove(); table.classList.remove("sized"); table.style.width = "max-content";
  setWidth(table, table.keys[i], Math.ceil(widthOf($$("thead th", table)[i])) + 2);
  saveWidths();
}
$$("[data-reset]").forEach(b => b.onclick = () => {
  const name = b.dataset.reset;
  delete S.settings.columnWidths?.[name]; delete S.settings.columnOrder?.[name];
  b.hidden = true; redraw(name); saveWidths(); saveOrder();
});

/* ---------- results table ---------- */
const COLUMNS = [
  ["ip", "IP address", true], ["myName", "Custom name", true], ["mac", "MAC address", true], ["vendor", "Manufacturer", true], ["model", "Model", true], ["hostname", "Hostname", true],
  ["announced", "Announced name", true],
  ["type", "Device type", true], ["range", "Static or DHCP", true], ["change", "Since last scan", true], ["web", "Web page", true],
  ["portNames", "Open ports", false], ["title", "Page title", false], ["server", "Web server", false], ["cert", "Certificate", false],
  ["banner", "Service greeting", false], ["serial", "Serial number", false], ["firmware", "Firmware version", false], ["foundBy", "Found by", false], ["note", "My notes", false], ["ttl", "TTL", false], ["rtt", "Response (ms)", false]
];
// These are only there when they were ticked, also for someone who chose columns before they existed. Serial numbers are private.
const TICKED = ["serial", "firmware"];
const hidden = () => new Set([...S.settings.hiddenColumns || COLUMNS.filter(c => !c[2]).map(c => c[0]), ...TICKED.filter(key => !forced().has(key))]);
// A phone that changes its made-up MAC address looks like a new device. This is the one it probably was, or is now.
const likelyText = h => h.likely && `${h.likely.name} (${h.likely.ip}), ${h.likely.newer ? "first" : "last"} seen ${when(h.likely.when)}`;
const changeOf = h => scan.previous?.changes[h.ip] || "";
// A column with nothing in it stays out of the way, unless the user asked for it.
const forced = () => new Set(S.settings.shownColumns || []);
const hasData = key => key === "ip" || !!scan && [...scan.hosts.values()].some(h => valueOf(h, key) !== "" && valueOf(h, key) !== null);
const isShown = key => !hidden().has(key) && (forced().has(key) || !scan || scan.state === "running" || hasData(key));
const sinceLast = h => changeOf(h) || scan.previous?.same[h.ip] || "";
const valueOf = (h, key) => key === "change" ? sinceLast(h) : h[key] ?? "";

// One maker often has several registered names, such as TP-LINK TECHNOLOGIES CO.,LTD. and TP-Link Systems Inc.
const maker = h => {
  const name = h.vendor || "Unknown";
  return name.replace(/[\s,.]+(inc|incorporated|llc|ltd|limited|co|corp|corporation|company|gmbh|ag|technology|technologies|systems)\b\.?(?=$|[\s,.])/gi, "").replace(/[\s,.]+$/, "") || name;
};

/* ---------- column filters ---------- */
// "of" gives what a device can be picked by. A device can have more than one, such as its open ports.
const MADE_BY = { key: "vendor", label: "Manufacturer", of: h => [maker(h)] };
const MODEL = { key: "model", label: "Model", of: h => [h.model || "No model"] };
const TYPE = { key: "type", label: "Device type", of: h => [h.type || "Unknown"] };
const FILTERS = {
  hosts: [MADE_BY, MODEL, TYPE,
    { key: "range", label: "Static or DHCP", of: h => [h.range || "Neither"] },
    { key: "change", label: "Since last scan", of: h => [sinceLast(h).replace(/^Previously at .*/, "Moved") || "Not compared"] },
    { key: "web", label: "Web page", of: h => [h.web ? "Has a web page" : "No web page"] },
    { key: "portNames", label: "Open ports", of: h => h.portNames ? h.portNames.split(", ") : ["None"] }],
  devices: [MADE_BY, MODEL, TYPE].map(f => ({ ...f, column: "device" }))  // these share one column there
};
const filtersFor = (name, column) => FILTERS[name].filter(f => (f.column || f.key) === column);
const picked = { hosts: new Map(), devices: new Map() };  // filter key: the choices ticked, in lower case
const pickKey = text => text.toLowerCase();
const passes = (name, h) => FILTERS[name].every(f => !picked[name].has(f.key) || f.of(h).some(t => picked[name].get(f.key).has(pickKey(t))));
// Every choice with its number of devices. Names that differ only in case count as one.
function choicesFor(filter, all) {
  const counts = new Map();
  all.forEach(h => filter.of(h).forEach(t => { const row = counts.get(pickKey(t)) || [t, 0]; row[1]++; counts.set(pickKey(t), row); }));
  return [...counts].sort((a, b) => a[1][0].localeCompare(b[1][0], undefined, { numeric: true }));
}
// Forgets choices that no device has any more, so a filter can't hide everything unseen.
function tidyPicks(name, all) {
  for (const [key, set] of picked[name]) {
    const has = new Set(choicesFor(FILTERS[name].find(f => f.key === key), all).map(c => c[0]));
    set.forEach(k => { if (!has.has(k)) set.delete(k); });
    if (!set.size) picked[name].delete(key);
  }
}
const FUNNEL = () => {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg"), path = document.createElementNS("http://www.w3.org/2000/svg", "path");
  svg.setAttribute("viewBox", "0 0 16 16"); svg.setAttribute("aria-hidden", "true"); path.setAttribute("d", "M1 2h14L9.6 8.6V14l-3.2-1.8V8.6z");
  svg.append(path);
  return svg;
};
let filterMenu = null;  // the open list: { name, column, node }
const filterButton = () => filterMenu && $(`table[data-name=${filterMenu.name}] [data-filter=${filterMenu.column}]`);
// The parts of a heading: the button that sorts, and the filter where the column has one.
function heading(name, column, label, onclick) {
  const filters = filtersFor(name, column), on = filters.some(f => picked[name].has(f.key));
  return [el("button", { class: "sort" + (filters.length ? " filtered" : ""), onclick }, label),
    filters.length ? el("button", { type: "button", class: "filter" + (on ? " on" : ""), "data-filter": column, title: "Filter", "aria-haspopup": "dialog",
      "aria-expanded": String(filterMenu?.name === name && filterMenu.column === column),
      "aria-label": `Filter by ${filters.map(f => f.label.toLowerCase()).join(", ")}${on ? " (on)" : ""}`,
      onclick: () => filterMenu?.name === name && filterMenu.column === column ? closeFilter() : openFilter(name, column) }, FUNNEL()) : null];
}
function closeFilter(focus = true) {
  if (!filterMenu) return;
  const button = filterButton();
  filterMenu.node.remove(); filterMenu = null;
  button?.setAttribute("aria-expanded", "false");
  if (focus) button?.focus();
}
function openFilter(name, column) {
  closeFilter(false);
  const all = name === "hosts" ? [...scan.hosts.values()] : listedDevices(), filters = filtersFor(name, column);
  const list = el("div", { class: "list" }, filters.map(f => el("div", { role: "group", "aria-label": f.label }, filters.length > 1 ? el("strong", {}, f.label) : null,
    choicesFor(f, all).map(([key, [text, count]]) => el("label", {}, el("input", { type: "checkbox", checked: !!picked[name].get(f.key)?.has(key), onchange: e => {
      const set = picked[name].get(f.key) || new Set();
      if (e.target.checked) set.add(key); else set.delete(key);
      if (set.size) picked[name].set(f.key, set); else picked[name].delete(f.key);
      redraw(name);
    } }), el("span", {}, text), el("span", { class: "count" }, count.toLocaleString()))))));
  const node = el("div", { class: "filter-menu", role: "dialog", "aria-label": `Filter by ${filters.map(f => f.label.toLowerCase()).join(", ")}`,
    onkeydown: e => { if (e.key === "Escape") { e.preventDefault(); closeFilter(); } },
    onfocusout: e => { if (e.relatedTarget && !node.contains(e.relatedTarget) && !e.relatedTarget.closest("[data-filter]")) closeFilter(false); } },
    list, el("div", { class: "ends" },
      el("button", { type: "button", class: "plain", onclick: () => { filters.forEach(f => picked[name].delete(f.key)); $$("input", list).forEach(i => i.checked = false); redraw(name); } }, "Clear"),
      el("button", { type: "button", class: "primary", onclick: () => closeFilter() }, "Done")));
  document.body.append(node);
  filterMenu = { name, column, node };
  filterButton()?.setAttribute("aria-expanded", "true");
  placeFilter();
  $("input", list)?.focus({ preventScroll: true });
}
// Under its heading. Called again after each redraw, because the table may have moved or lost the column.
function placeFilter() {
  if (!filterMenu) return;
  const button = filterButton();
  if (!button) return closeFilter(false);
  const at = button.closest("th").getBoundingClientRect(), { node } = filterMenu, width = node.getBoundingClientRect().width;
  node.style.left = (Math.max(8, Math.min(at.left, document.documentElement.clientWidth - width - 8)) + scrollX) / scale() + "px";
  node.style.top = (at.bottom + 4 + scrollY) / scale() + "px";
}
document.addEventListener("pointerdown", e => { if (filterMenu && e.target !== document && !filterMenu.node.contains(e.target) && !e.target.closest("[data-filter]")) closeFilter(false); });
document.addEventListener("scroll", e => { if (filterMenu && e.target !== document && !filterMenu.node.contains(e.target)) placeFilter(); }, true);
window.addEventListener("resize", placeFilter);
// Says above the table what is filtered, which is also how to clear the filter of a hidden column.
function drawPicks(name, all, shown) {
  const box = $(`#${name}-picks`), on = FILTERS[name].filter(f => picked[name].has(f.key));
  box.hidden = !on.length;
  fill(box, on.map(f => {
    const names = choicesFor(f, all).filter(c => picked[name].get(f.key).has(c[0])).map(c => c[1][0]);
    return el("span", { class: "pick", title: names.join("\n") }, `${f.label}: ${names.slice(0, 3).join(", ")}${names.length > 3 ? ` and ${names.length - 3} more` : ""}`,
      el("button", { type: "button", "aria-label": `Clear the ${f.label.toLowerCase()} filter`, onclick: () => { closeFilter(false); picked[name].delete(f.key); redraw(name); } }, "\u00d7"));
  }), on.length ? el("span", { class: "muted", role: "status" }, `Showing ${shown.toLocaleString()} of ${plural(all.length, "device")}`) : null);
  placeFilter();
}
// The kinds of change since the last scan, with how many devices each has. One click shows only those devices.
const CHANGES = ["New device", "New device at this IP", "Different device at this IP", "Moved", "Returned", "Not in last scan"];
let showGone = false;  // the devices that did not answer are not in this scan, so they have a list of their own
function drawChanges(hosts, gone) {
  const counts = new Map(choicesFor(FILTERS.hosts.find(f => f.key === "change"), hosts)), on = picked.hosts.get("change");
  const kinds = scan.previous && scan.state !== "running" ? CHANGES.filter(k => counts.has(pickKey(k))) : [];
  const box = $("#changes"), at = box.contains(document.activeElement) ? document.activeElement.dataset.change : null;
  const chip = (text, count, pressed, pick) => el("button", { type: "button", "data-change": text, "aria-pressed": String(pressed), onclick: () => { closeFilter(false); showGone = false; picked.hosts.delete("change"); pick(); drawResults(); } }, text, el("b", {}, count.toLocaleString()));
  box.hidden = !kinds.length && !gone.length;
  box.replaceChildren(...box.hidden ? [] : [chip("All", hosts.length, !showGone && !on, () => {}),
    ...kinds.map(k => chip(k, counts.get(pickKey(k))[1], !showGone && !!on?.has(pickKey(k)), () => picked.hosts.set("change", new Set([pickKey(k)])))),
    ...gone.length ? [chip("Didn't answer", gone.length, showGone, () => { showGone = true; })] : []]);
  if (at) $$("button", box).find(b => b.dataset.change === at)?.focus({ preventScroll: true });
}
function drawGone(gone, words) {
  const box = $("#gone"), rows = gone.filter(h => { const text = [h.ip, h.myName, h.mac, h.hostname, h.model, h.vendor, h.type].join(" ").toLowerCase(); return words.every(w => text.includes(w)); });
  const named = gone.some(h => h.myName);  // no empty column for someone who names nothing
  box.hidden = !showGone; $("#hosts").parentElement.hidden = showGone;
  $("#columns").hidden = showGone;
  if (!showGone) return box.replaceChildren();
  $("#empty").hidden = true; $("#hosts-picks").hidden = true;
  box.replaceChildren(el("p", { class: "muted" }, "In the last scan, but no answer this time. They may be off or unplugged."),
    rows.length ? el("div", { class: "table-wrap" }, el("table", {},
      el("thead", {}, el("tr", {}, ["IP address", named && "Custom name", "MAC address", "Manufacturer", "Model", "Hostname", "Device type"].filter(Boolean).map(t => el("th", {}, t)))),
      el("tbody", {}, rows.map(h => el("tr", {}, el("td", { class: "num" }, copyable(h.ip)), named ? el("td", { class: "long" }, h.myName || "") : null, el("td", { class: "num" }, h.mac ? copyable(h.mac) : ""), ...[h.vendor, h.model, h.hostname, h.type].map(t => el("td", { class: "long" }, t || ""))))))) : el("p", { class: "empty" }, "No devices match this search."));
}
function drawColumns() {
  $("#columns > div").replaceChildren(...ordered("hosts", COLUMNS).map(([key, label]) => el("label", { class: "check" },
    el("input", { type: "checkbox", checked: isShown(key), onchange: tryDo(async e => {
      const off = hidden(), on = forced();
      if (e.target.checked) { off.delete(key); if (!hasData(key) || TICKED.includes(key)) on.add(key); }
      else { off.add(key); on.delete(key); }
      S.settings = await api("/api/settings", { hiddenColumns: [...off], shownColumns: [...on] });
      drawResults();
    }) }), label, hasData(key) ? null : el("span", { class: "muted" }, "(empty)"))));
}
$("#columns").ontoggle = () => { if ($("#columns").open) drawColumns(); };
function drawResults() {
  const place = scan.meta.building || "Scan", hosts = [...scan.hosts.values()];
  $("#result-title").textContent = `${place}: ${plural(hosts.length, "device")}`;
  const state = { done: "", running: "Scanning now", cancelled: "Stopped early", error: "Ended with an error" }[scan.state];
  $("#result-state").textContent = state;
  $("#result-state").hidden = !state;
  $("#result-state").className = scan.state === "running" ? "tag info" : "tag warn-tag";
  $("#result-sub").replaceChildren(...[["Note", scan.meta.remark], ["Range", scan.meta.range],
    ["Scanned", [whenShort(scan.started), scan.meta.finished && took(scan.meta)].filter(Boolean).join(", ")],
    ["Compared with", scan.previous && whenShort(scan.previous.started)]]
    .filter(([, text]) => text).flatMap(([label, text]) => [el("dt", {}, label), el("dd", {}, text)]));
  $("#notes").replaceChildren(...scan.notes.map(n => el("div", { class: "note" }, n)));
  $("#to-compare").disabled = $("#export").inert = scan.state === "running";
  $$("#export a").forEach(a => a.href = `/api/export/${scan.id}/${a.dataset.export}`);

  if (scan.state !== "running") tidyPicks("hosts", hosts);
  const cols = ordered("hosts", COLUMNS).filter(c => isShown(c[0]) && (c[0] !== "change" || scan.previous));
  $("#hosts thead").replaceChildren(el("tr", {}, cols.map(([key, label]) => el("th", {
    "aria-sort": sort.key === key ? (sort.dir > 0 ? "ascending" : "descending") : undefined },
    heading("hosts", key, label + (sort.key === key ? (sort.dir > 0 ? " \u25B4" : " \u25BE") : ""),
      () => { sort = { key, dir: sort.key === key ? -sort.dir : 1 }; drawResults(); })))));

  const words = $("#search").value.toLowerCase().split(/\s+/).filter(Boolean);
  const rows = hosts.filter(h => {
    if (!passes("hosts", h)) return false;
    const text = COLUMNS.map(([k]) => valueOf(h, k)).join(" ").toLowerCase();
    return words.every(w => text.includes(w));
  });
  const { key, dir } = sort;
  rows.sort((a, b) => {
    const x = valueOf(a, key), y = valueOf(b, key);
    if (key !== "ip" && (x === "" || y === "") && x !== y) return x === "" ? 1 : -1;  // blanks last
    const order = key === "ip" ? 0 : typeof x === "number" ? x - y : String(x).localeCompare(String(y), undefined, { numeric: true, sensitivity: "base" });
    return order * dir || (ipNumber(a.ip) - ipNumber(b.ip)) * (key === "ip" ? dir : 1);
  });
  $("#hosts tbody").replaceChildren(...rows.map(h => el("tr", { onclick: e => { if (!e.target.closest("a")) showDevice(h); } }, cols.map(([k]) => cell(h, k)))));
  $("#empty").hidden = rows.length > 0;
  $("#empty").textContent = hosts.length ? "No devices match this search or filter."
    : scan.state === "running" ? "No devices found yet." : "Nothing answered in this range. Check that this computer is connected to the right network.";
  const gone = scan.previous?.gone || [];
  sizable($("#hosts"), "hosts", cols.map(c => c[0]));
  drawPicks("hosts", hosts, rows.length);
  if (!gone.length) showGone = false;
  drawChanges(hosts, gone); drawGone(gone, words);
}
function cell(h, key) {
  const v = valueOf(h, key);
  if (key === "ip") return el("td", { class: "num" }, copyable(h.ip, el("button", { class: "plain", style: "padding:0", onclick: e => { e.stopPropagation(); showDevice(h); } }, h.ip)), h.self ? el("div", { class: "muted" }, "This computer") : null,
    h.silent ? el("div", { class: "muted" }, "No answer when checked again") : null);
  if (key === "mac") return el("td", { class: "num" }, copyable(v));
  if (key === "range" && v) return el("td", {}, el("span", { class: "tag " + (v === "Static" ? "info" : "") }, v));
  if (key === "change" && v) return el("td", {}, el("span", { class: changeOf(h) ? "tag warn-tag" : "muted" }, v));
  if (key === "web" && v) return el("td", { class: "num" }, el("a", { href: v, target: "_blank", rel: "noreferrer noopener" }, "Open"));
  if (key === "type" && !h.complete && scan.state === "running") return el("td", { class: "muted" }, "Checking\u2026");
  return el("td", { class: ["ttl", "rtt"].includes(key) ? "num" : "long" }, String(v));
}
$("#search").oninput = drawResults;
$("#to-compare").onclick = () => { compareId = scan.id; openTab("compare"); };
// A list that opens past the right edge of a narrow window moves back inside. "toggle" does not bubble, so it is caught on the way down.
document.addEventListener("toggle", e => {
  if (!e.target.open || !e.target.matches?.("details.menu")) return;
  const list = $(":scope > div", e.target);
  list.style.translate = "";
  requestAnimationFrame(() => {
    const at = list.getBoundingClientRect(), over = at.right - document.documentElement.getBoundingClientRect().right + 8;
    const move = at.left < 8 ? 8 - at.left : over > 0 ? -Math.min(over, at.left - 8) : 0;
    if (move) list.style.translate = `${move * list.offsetWidth / at.width}px`;
  });
}, true);
document.addEventListener("click", e => $$("details.menu[open]").forEach(d => { if (!d.contains(e.target) || e.target.closest("a")) d.open = false; }));

/* ---------- one device ---------- */
function showDevice(h, naming = false) {
  const box = $("#device");
  const name = el("input", { type: "text", value: h.myName || "", maxlength: 100, autofocus: true }), note = el("textarea", { maxlength: 2000 });
  note.value = h.note || "";
  const typed = () => JSON.stringify([name.value.trim(), note.value.trim()]);
  let before = typed(), saving = false;
  const check = () => { save.disabled = saving || typed() === before; };  // gray until something changes
  const store = async () => {
    saving = true; check();  // holding Enter must not save twice
    const sent = typed();
    try { await api("/api/device", { id: h.id, name: name.value, note: note.value }); before = sent; } finally { saving = false; check(); }
  };
  // Whether the window may close. Asks first about a name or notes that are not saved.
  const leave = async () => {
    if (saving) return false;
    if (typed() === before) return true;
    const answer = await ask("Save your changes?", "The name or notes you typed are not saved.", "Save", "Keep editing", "Discard changes");
    if (answer === true) { await store(); await reload(); say("Saved."); }
    return !!answer;
  };
  const close = tryIn(box, async () => { if (await leave()) box.close(); });
  box.oncancel = e => { if (e.target === box) { e.preventDefault(); close(); } };  // Escape
  // A click outside the window closes it, but only when the button also went down there: selecting text can end outside.
  const outside = e => {
    const at = box.getBoundingClientRect();
    return e.target === box && (e.clientX < at.left || e.clientX > at.right || e.clientY < at.top || e.clientY > at.bottom);
  };
  let pressedOutside = false;
  box.onmousedown = e => { pressedOutside = outside(e); };
  box.onclick = e => { if (pressedOutside && outside(e)) close(); pressedOutside = false; };
  const save = el("button", { class: "ready", disabled: true, onclick: tryIn(box, async () => {
    if (save.disabled) return;
    await store(); box.close(); await reload(); say("Saved.");
  }) }, "Save name and notes");
  // Enter saves from the name box. In the notes it starts a new line, so there it takes Ctrl+Enter.
  const saveOnEnter = e => { if (e.key === "Enter" && !e.isComposing && (e.target === name || e.ctrlKey || e.metaKey)) { e.preventDefault(); save.click(); } };
  name.onkeydown = note.onkeydown = saveOnEnter;
  // Fills in the box without saving, so the name can still be changed. Enter or the save button keeps it.
  // A device that announces no name offers its hostname, without the network's part: example-tablet.local is example-tablet.
  const announced = (h.announced || "").trim().slice(0, 100), offer = announced || (h.hostname || "").trim().split(".")[0];
  const use = offer && el("button", { title: `Fills in the name box with "${offer}". Nothing is saved yet.`, onclick: () => { name.value = offer; use.hidden = true; check(); name.focus(); } }, `Use ${announced ? "announced name" : "hostname"}: ${offer}`);
  note.oninput = check;
  name.oninput = () => { check(); if (use) use.hidden = name.value.trim() === offer; };
  name.oninput();
  const facts = [["MAC address", copyable(h.mac) || "Not available"], ["Manufacturer", copyable(h.vendor)], ["Hostname", h.hostname && copyable(h.hostname, h.hostname + (h.nameSource ? ` (${h.nameSource})` : ""))],
    ["Device type", h.type + (h.typeWhy ? ` (${h.typeWhy})` : "")], ["Model", copyable(h.model)], ["Firmware version", copyable(h.firmware)], ["Serial number", copyable(h.serial)], ["Static or DHCP", h.range], ["Since last scan", sinceLast(h)],
    ["Probably the same as", h.likely && el("span", {}, likelyText(h), el("div", { class: "muted" }, "Same name, a made-up MAC address on both, and never seen at the same time. This is a guess."))],
    ["Open ports", h.portNames || "None of the checked ports"], ["Page title", h.title], ["Web login name", h.realm], ["Web server", h.server],
    ["Certificate", h.cert], ["Service greeting", h.banner], ["PJLink", h.pjlink], ["Reported maker", h.maker], ["Announced name", h.announced], ["Announced services", h.services], ["Windows name", h.netbios],
    ["Asked for its model", h.asked], ["Found by", h.foundBy], ["Response", h.rtt == null ? "" : `${h.rtt} ms, TTL ${h.ttl}`], ["Problem", h.problem],
    ["First seen", when(h.firstSeen)], ["Last seen", when(h.lastSeen)], ["Checked again", h.silent && `No answer, ${when(h.silent)}`]];
  const inScan = scan && scan.hosts.get(h.ip)?.id === h.id;
  const reload = async () => {
    if (scan && scan.state !== "running") await openScan(scan.id, true);
    if (!$("#tab-devices").hidden) await showDevices();
    if (!$("#tab-free").hidden) await showFree();
  };
  fill(box, el("div", { class: "device-top" }, el("h2", {}, copyable(h.ip, h.myName ? `${h.myName} (${h.ip})` : h.ip, "Copy the IP address")),
      el("button", { type: "button", class: "plain", "aria-label": "Close", title: "Close", onclick: close }, "\u2715")),
    h.id && el("div", { class: "naming" }, el("label", { class: "field" }, "Custom name", name), use),
    h.id && el("label", { class: "field", style: "margin-top:8px" }, "My notes", note),
    h.id && el("div", { class: "row" }, save, !h.mac && el("span", { class: "muted" }, "No MAC address, so these stay with this IP address in this profile.")),
    el("dl", {}, facts.filter(f => f[1]).flatMap(([k, v]) => [el("dt", {}, k), el("dd", {}, v)])),
    el("div", { class: "buttons" },
      inScan && scan.meta.newest && el("button", { onclick: tryIn(box, async e => {
        const button = e.target;
        if (!await leave()) return;
        button.disabled = name.disabled = note.disabled = true; button.textContent = "Checking\u2026";  // the window closes when it is done
        try {
          const r = await api("/api/scan/refresh", { id: scan.id, ip: h.ip });
          await reload(); box.close();
          if (r.answered) showDevice(scan.hosts.get(h.ip));
          say(r.answered ? `${h.ip} answered. Its details are up to date.` : `${h.ip} did not answer. Its earlier details were kept.`, r.answered ? "ok" : "error");
        } finally { button.disabled = name.disabled = note.disabled = false; button.textContent = "Check again"; }
      }) }, "Check again"),
      !$("#tab-devices").hidden && el("button", { onclick: tryIn(box, async () => {
        if (!await ask("Forget this device?", `${h.myName || h.ip}: its name, notes and dates will be removed. It comes back if a scan finds it again.`, "Forget", "Keep it")) return;
        await api("/api/device/forget", { id: h.id }); box.close(); await reload();
      }) }, "Forget"),
      scan?.state !== "running" && el("button", { onclick: tryIn(box, async () => { if (await leave()) { box.close(); makeRule(h, inScan && $("#tab-devices").hidden); } }) }, "Make a rule"),
      h.mac && el("button", { onclick: tryIn(box, async () => { if (await leave()) { box.close(); correct(h); } }) }, "Set maker by MAC"),
      h.web && el("button", { onclick: () => window.open(h.web, "_blank", "noopener,noreferrer") }, "Open web page"),
      el("button", { class: "primary", onclick: close }, "Close")));
  box.showModal();
  if (naming) name.focus();
}
// Turn something the scan found on one device into a rule for every device like it.
function makeRule(h, inScan) {
  const box = $("#ask"), found = ["model", "hostname", "announced", "title", "realm", "banner", "cert", "server", "maker", "vendor", "netbios", "services"]
    .filter(f => String(h[f] || "").trim() && !(f === "vendor" && h.vendor === "Unknown"));
  const key = inScan && S.profiles[scan.meta.profileKey] ? scan.meta.profileKey : S.settings.activeProfile;
  box.oncancel = null;
  if (!found.length) return void fill(box, el("h2", {}, "Nothing to make a rule from"),
    el("p", {}, "The scan found no name, model or web page for this device." + (h.mac ? " Use \u201cSet maker by MAC\u201d to set its type by MAC address." : "")),
    el("div", { class: "buttons" }, el("button", { class: "primary", onclick: () => box.close() }, "Close"))) || box.showModal();

  const labels = Object.fromEntries(FIELDS), clip = f => String(h[f]).trim().slice(0, 100).trim();
  const text = el("input", { type: "text", maxlength: 100, value: clip(found[0]) });
  const type = el("input", { type: "text", maxlength: 100, placeholder: h.type });
  const all = el("input", { type: "checkbox" }), preview = el("div", { class: "preview", role: "status" });
  let field = found[0];
  const everyone = inScan ? [...scan.hosts.values()] : known;
  const matching = () => { const t = text.value.trim().toLowerCase(); return t ? everyone.filter(d => String(d[field] || "").toLowerCase().includes(t)) : []; };
  const draw = () => {
    const hits = matching(), here = hits.some(d => d.id === h.id && d.ip === h.ip);
    fill(preview, !text.value.trim() ? el("p", { class: "muted" }, "Enter the text to look for.") : [
      here ? null : el("div", { class: "note" }, "This text does not match the device you started from."),
      el("p", {}, `${inScan ? "In this scan" : "On the Devices page"}, this rule covers ${plural(hits.length, "device")}${hits.length ? ":" : "."}`),
      hits.length ? el("ul", {}, hits.slice(0, 50).map(d => el("li", {}, `${d.ip}${d.myName ? ` (${d.myName})` : ""}, now ${d.type}`))) : null,
      hits.length > 50 ? el("p", { class: "muted" }, `And ${hits.length - 50} more.`) : null]);
  };
  text.oninput = draw;
  fill(box, el("h2", {}, "Make a rule"),
    el("p", { class: "muted" }, "Pick what identifies this kind of device. Shorten the text to cover similar devices."),
    el("div", { class: "found", role: "radiogroup", "aria-label": "Look in" }, found.map(f => el("label", {},
      el("input", { type: "radio", name: "rule-field", checked: f === field, onchange: () => { field = f; text.value = clip(f); draw(); } }),
      el("span", { class: "muted" }, labels[f]), el("span", {}, h[f])))),
    el("div", { class: "numbers" }, el("label", { class: "field" }, "Contains this text", text), el("label", { class: "field" }, "Then call it", type)),
    preview,
    el("label", { class: "check" }, all, "Make it a global rule, for every profile"),
    el("div", { class: "buttons" }, el("button", { onclick: () => box.close() }, "Cancel"), el("button", { class: "primary", onclick: tryIn(box, async () => {
      const rule = { field, contains: text.value.trim(), type: type.value.trim() };
      if (!rule.contains || !rule.type) throw new Error("Enter the text to look for and what to call the device.");
      const p = S.profiles[key], same = r => r.field === rule.field && r.contains.toLowerCase() === rule.contains.toLowerCase();
      if (p.problem && !all.checked) throw new Error(`The profile ${p.name} has a problem. Fix it under Settings, Profiles first.`);
      const others = p.rules.filter(r => !same(r));
      // First in the list, so an older rule of yours does not hide the new one.
      if (all.checked) S.globalRules = await api("/api/global-rules", { items: [rule, ...S.globalRules.filter(r => !same(r))] });
      if (!all.checked || others.length < p.rules.length)
        S.profiles = (await api("/api/profile/save", { key, profile: { ...p, rules: all.checked ? others : [rule, ...others] } })).profiles;
      box.close();
      if (scan && scan.state !== "running") await openScan(scan.id, true);
      if (!$("#tab-devices").hidden) await showDevices();
      say(`Saved the rule. You can change it under Settings, ${all.checked ? "Global rules" : "Profile rules"}.`, "ok",
        () => $$(`#set-${all.checked ? "global" : "own"} tr`).find(tr => $("[data-k=contains]", tr)?.value === rule.contains && $("[data-k=field]", tr).value === rule.field));
    }) }, "Save rule")));
  draw(); box.showModal(); type.focus();
}
const tryIn = (box, work) => async (...args) => { try { await work(...args); } catch (e) { box.open ? alertIn(box, e.message) : say(e.message, "error"); } };
function correct(h) {
  const box = $("#ask"), hex = h.mac.replaceAll("-", "");
  const existing = S.corrections.find(c => hex.startsWith(c.prefix));
  const prefix = el("input", { type: "text", value: macText(existing?.prefix || hex.slice(0, 6)) });
  const vendor = el("input", { type: "text", value: existing?.vendor || "" }), type = el("input", { type: "text", value: existing?.type || "" });
  box.oncancel = null;
  box.replaceChildren(el("h2", {}, "Set maker by MAC"),
    el("p", {}, "Every device whose MAC address starts with this prefix will use your name, in this scan and all others."),
    el("div", { class: "numbers" }, el("label", { class: "field" }, "MAC starts with", prefix), el("label", { class: "field" }, "Manufacturer", vendor),
      el("label", { class: "field" }, "Device type (optional)", type)),
    el("div", { class: "buttons" }, el("button", { onclick: () => box.close() }, "Cancel"), el("button", { class: "primary", onclick: async () => {
      try {
        const rest = S.corrections.filter(c => c !== existing);
        S.corrections = await api("/api/corrections", { items: [...rest, { prefix: prefix.value, vendor: vendor.value, type: type.value }] });
        box.close();
        if (scan && scan.state !== "running") await openScan(scan.id, true);
        if (!$("#tab-devices").hidden) await showDevices();
        say("Saved your correction.");
      } catch (e) { alertIn(box, e.message); }
    } }, "Save")));
  box.showModal(); vendor.focus();
}
function alertIn(box, text) {
  $(".note", box)?.remove();
  $(".buttons", box).before(el("div", { class: "note", role: "alert", style: "margin-top:12px" }, linked(text)));
}

/* ---------- all devices ---------- */
// A name can be the same as the model. It is shown once.
const different = (...texts) => texts.filter((t, i) => t && texts.findIndex(x => x && x.toLowerCase() === t.toLowerCase()) === i);
let known = [], knownSort = { key: "lastSeen", dir: -1 };
const KNOWN = [["myName", "Custom name"], ["ip", "IP address"], ["mac", "MAC address"], ["device", "Device"], ["lastSeen", "Last seen"], ["firstSeen", "First seen"], ["note", "My notes"]];
const hiddenKnown = () => new Set(S.settings.hiddenDeviceColumns || []);
// My notes stays out of the way until a device has one, unless it is the only column left.
const noNotes = () => !listedDevices().some(d => d.note);
function shownKnown() {
  const cols = ordered("devices", KNOWN).filter(c => !hiddenKnown().has(c[0])), rest = cols.filter(c => c[0] !== "note");
  return rest.length && noNotes() ? rest : cols;
}
function drawKnownColumns() {
  const list = $("#devices-columns > div");
  const lastStays = () => { const on = $$(":checked", list); $$("input", list).forEach(i => i.disabled = on.length === 1 && i.checked); };
  list.replaceChildren(...ordered("devices", KNOWN).map(([key, label]) => el("label", { class: "check" },
    el("input", { type: "checkbox", checked: !hiddenKnown().has(key), onchange: tryDo(async e => {
      const off = hiddenKnown();
      if (e.target.checked) off.delete(key); else off.add(key);
      S.settings.hiddenDeviceColumns = [...off];
      lastStays(); drawDevices();
      await api("/api/settings", { hiddenDeviceColumns: [...off] });
    }) }), key === "note" && noNotes() ? label + " (shown when a device has one)" : label)));
  lastStays();
}
$("#devices-columns").ontoggle = () => { if ($("#devices-columns").open) drawKnownColumns(); };
function sortKnown(key, dir) {
  knownSort = { key, dir };
  const order = $("#devices-order");
  order.value = `${key}:${dir}`;
  if (order.selectedIndex < 0) order.value = "";
  drawDevices();
}
async function showDevices() {
  known = await api("/api/devices?profile=" + encodeURIComponent(S.settings.activeProfile));
  drawDevices();
}
const listedDevices = () => S.settings.hideRandom ? known.filter(d => d.myName || d.note || d.vendor !== "Private or randomized MAC") : known;
function drawDevices() {
  const words = $("#devices-search").value.toLowerCase().split(/\s+/).filter(Boolean), { key, dir } = knownSort;
  $("#devices-hide").checked = S.settings.hideRandom;
  $("#devices-export").inert = !known.length;
  $$("#devices-export a").forEach(a => a.href = `/api/export/${a.dataset.export}?profile=${encodeURIComponent(S.settings.activeProfile)}`);
  $("#devices-export summary").title = `Every device in this profile, with your names, notes and dates${S.settings.hideRandom ? ", except the hidden ones" : ""}. A search or filter does not change it.`;
  const listed = listedDevices();
  tidyPicks("devices", listed);
  const rows = listed.filter(d => {
    if (!passes("devices", d)) return false;
    const text = [d.myName, d.note, ...d.ips, d.mac, d.vendor, d.hostname, d.announced, d.model, d.serial, d.type].join(" ").toLowerCase();
    return words.every(w => text.includes(w));
  });
  const byIp = (a, b) => ipNumber(a.ip) - ipNumber(b.ip);
  const value = d => (key === "device" ? d.announced || d.hostname || d.model || d.type || d.vendor : d[key]) || "";
  rows.sort((a, b) => {
    if (key === "ip") return byIp(a, b) * dir;
    const x = value(a), y = value(b);
    if (!x !== !y) return x ? -1 : 1;  // blanks last, either way
    return x.localeCompare(y, undefined, { numeric: true, sensitivity: "base" }) * dir || byIp(a, b);
  });
  $("#devices-title").textContent = `${profile().name}: ${plural(listed.length, "device")}${listed.length < known.length ? `, ${known.length - listed.length} hidden` : ""}`;
  const box = $("#devices-body");
  if (!rows.length) drawPicks("devices", listed, 0);
  if (!rows.length) return box.replaceChildren(el("p", { class: "empty" }, listed.length ? "No devices match this search or filter." : known.length ? "Every device here has a randomized MAC address and is hidden." : "Run a scan with this profile and its devices will be listed here."));
  const cols = shownKnown();
  const compact = S.settings.compactDevices;
  $$("input[name=rows]").forEach(i => i.checked = (i.value === "compact") === !!compact);
  const oneLine = d => {
    const all = different(d.announced || d.hostname, d.model, d.type, d.vendor), name = all[0] || "", more = d.type || d.vendor;
    return el("td", { class: "long cut", title: [...all, d.likely && `Probably the same as ${likelyText(d)}`].filter(Boolean).join("\n") }, name, more && more.toLowerCase() !== name.toLowerCase() ? el("span", { class: "muted kind" }, more) : null);
  };
  const cells = d => ({
    myName: el("td", { class: "long" }, el("button", { class: d.myName ? "plain named" : "plain", style: "padding:0;white-space:normal;text-align:left", onclick: () => showDevice(d, !d.myName) }, d.myName || "Add a name")),
    ip: compact && d.ips.length > 1 ? el("td", { class: "num", title: d.ips.join("\n") }, copyable(d.ips[0]), el("span", { class: "muted" }, ` and ${d.ips.length - 1} more`)) : el("td", { class: "num" }, lines(...d.ips.map(ip => copyable(ip)))), mac: el("td", { class: "num" }, copyable(d.mac) || "Not available"),
    device: compact ? oneLine(d) : el("td", { class: "long" }, lines(...different(d.announced || d.hostname, d.model, d.type, d.vendor), d.likely && `Probably the same as ${likelyText(d)}`)),
    lastSeen: el("td", { class: "num", title: when(d.lastSeen) }, ago(d.lastSeen)), firstSeen: el("td", { class: "num", title: when(d.firstSeen) }, ago(d.firstSeen)),
    note: el("td", { class: compact ? "long cut" : "long typed", title: compact && d.note }, d.note)
  });
  box.replaceChildren(el("div", { class: "table-wrap pins" + (compact ? " compact" : "") }, el("table", {},
    el("thead", {}, el("tr", {}, cols.map(([k, label]) => el("th", { "aria-sort": key === k ? (dir > 0 ? "ascending" : "descending") : undefined },
      heading("devices", k, label + (key === k ? (dir > 0 ? " \u25B4" : " \u25BE") : ""), () => {
        sortKnown(k, key === k ? -dir : k.endsWith("Seen") ? -1 : 1);  // dates start with the newest
        $$("thead .sort", box)[cols.findIndex(c => c[0] === k)]?.focus();
      }))))),
    el("tbody", {}, rows.map(d => el("tr", { class: "click", onclick: e => { if (!e.target.closest("button")) showDevice(d); } },
      (row => cols.map(c => row[c[0]]))(cells(d))))))));
  sizable($("table", box), "devices", cols.map(c => c[0]));
  drawPicks("devices", listed, rows.length);
}
$("#devices-search").oninput = drawDevices;
$$("input[name=rows]").forEach(i => i.onchange = tryDo(async () => {
  S.settings.compactDevices = i.value === "compact";
  drawDevices();
  await api("/api/settings", { compactDevices: S.settings.compactDevices });
}));
$("#devices-hide").onchange = tryDo(async e => {
  S.settings.hideRandom = e.target.checked; drawDevices();
  await api("/api/settings", { hideRandom: S.settings.hideRandom });
});
$("#devices-order").onchange = e => { const [key, dir] = e.target.value.split(":"); sortKnown(key, +dir); };

/* ---------- compare ---------- */
const TONE = { new: "warn-tag", open: "warn-tag", different: "bad", moved: "bad", online: "info", fill: "info", ok: "good", notseen: "bad", unconfirmed: "", reserved: "" };
function drawBook() {
  const w = S.workbook, box = $("#book");
  const file = el("input", { type: "file", accept: ".xlsx,.xlsm", hidden: true, onchange: tryDo(async e => {
    const f = e.target.files[0];
    if (!f) return;
    S.workbook = await api("/api/workbook/upload", f, { "Content-Type": "application/octet-stream", "X-File-Name": encodeURIComponent(f.name) });
    await showCompare();
  }) });
  const path = el("input", { type: "text", class: "path", value: w.path, "aria-label": "Location of the Excel file", placeholder: "C:\\Users\\you\\OneDrive\\Device list.xlsx" });
  const usePath = tryDo(async () => { S.workbook = await api("/api/workbook/path", { path: path.value }); await showCompare(); });
  path.onkeydown = e => { if (e.key === "Enter") usePath(); };
  fill(box, el("h2", {}, "Master list"),
    w.error ? el("div", { class: "note" }, w.error) : null,
    el("p", { class: "muted" }, w.loaded ? `Using ${w.name}: ${plural(w.rows, "address", "addresses")} on ${plural(w.sheets.length, "sheet")}, read ${when(w.when)}.`
      : "Choose your Excel list. The app only reads it and never changes it."),
    el("div", { class: "row" }, el("button", { class: w.loaded ? "" : "primary", onclick: () => file.click() }, w.loaded ? "Choose another file" : "Choose Excel file"), file,
      el("span", { class: "muted" }, "Read once, until you close the app.")),
    el("div", { class: "row" }, path, el("button", { onclick: usePath }, "Use this location"), w.path && el("button", { class: "plain", onclick: () => { path.value = ""; usePath(); } }, "Forget"),
      el("span", { class: "muted" }, "Remembered, and read again whenever the file changes.")),
    w.problems?.length ? el("details", {}, el("summary", {}, `${plural(w.problems.length, "thing")} to check in your list`), el("ul", {}, w.problems.map(p => el("li", {}, p)))) : null);
}
async function showCompare() {
  drawBook();
  const body = $("#compare-body");
  S.scans = (await api("/api/state")).scans;
  const scans = S.scans;
  if (!scans.some(s => s.id === compareId)) compareId = scans.some(s => s.id === scan?.id) ? scan.id : scans[0]?.id || "";
  if (!compareId) return body.replaceChildren(el("p", { class: "empty" }, "Run a scan first, then compare it with your list here."));
  const picker = el("select", { onchange: tryDo(async e => { compareId = e.target.value; await showCompare(); }) }, scans.map(s => el("option", { value: s.id }, [s.building || s.range, when(s.started), s.remark].filter(Boolean).join(", "))));
  picker.value = compareId;
  const top = el("div", { class: "toolbar" }, el("label", {}, "Scan ", picker));
  if (!S.workbook.loaded) return body.replaceChildren(top, el("p", { class: "empty" }, "Choose your master list above to compare it with this scan."));
  let r;
  try { r = await api("/api/compare/" + compareId); } catch (e) { return body.replaceChildren(top, el("div", { class: "note" }, e.message)); }
  if (compareFilter && !r.counts[compareFilter]) compareFilter = "";
  const items = r.items.filter(i => !compareFilter || i.status === compareFilter);
  const fresh = r.items.filter(i => i.copy);
  top.append(el("span", { class: "spacer" }),
    el("button", { disabled: !fresh.length, title: "Pastes into Excel in your list's column order", onclick: () => copy(fresh.map(i => i.copy.join("\t")).join("\r\n"), plural(fresh.length, "undocumented device")) }, "Copy undocumented devices"),
    el("button", { onclick: () => location.href = `/api/export/${compareId}/compare.xlsx` }, "Export to Excel"));
  const chip = (key, label, n) => el("button", { "aria-pressed": String(compareFilter === key), onclick: tryDo(async () => { compareFilter = key; await showCompare(); }) }, label, el("b", {}, n));
  fill(body, top,
    r.partial ? el("div", { class: "note" }, "This scan did not finish, so listed devices that were not found are left out.") : null,
    r.listed ? null : el("div", { class: "note" }, "Your list has no addresses in the range this scan covered."),
    el("div", { class: "chips" }, chip("", "All", r.items.length), Object.keys(r.labels).filter(k => r.counts[k]).map(k => chip(k, r.labels[k], r.counts[k]))),
    el("div", { class: "table-wrap" }, el("table", {},
      el("thead", {}, el("tr", {}, ["Result", "IP", "Found on the network", "In your list", "What to check or add"].map(t => el("th", {}, t)))),
      el("tbody", {}, items.map(i => el("tr", {},
        el("td", {}, el("span", { class: "tag " + TONE[i.status] }, r.labels[i.status])),
        el("td", { class: "num" }, i.ip),
        el("td", { class: "long" }, i.host ? lines(i.host.mac, i.host.hostname, i.host.model || i.host.vendor, i.host.type) : ""),
        el("td", { class: "long" }, i.row ? lines(i.row.macListed, i.row.hostname, [i.row.maker, i.row.model].filter(Boolean).join(" "), i.row.type, i.row.room && "Room " + i.row.room, `${i.row.sheet}, row ${i.row.row}`) : ""),
        el("td", {}, i.detail ? el("div", {}, i.detail) : null, i.lastSeen ? el("div", { title: when(i.lastSeen) }, `${i.row.mac ? "This device" : "Something at this address"} last answered: ${ago(i.lastSeen)}.`) : null, i.fills.map(f => el("div", {}, `${f.field}: `, el("strong", {}, f.found), " ", el("button", { class: "plain", style: "padding:0 4px", "aria-label": `Copy ${f.found}`, onclick: () => copy(f.found, f.found) }, "Copy"))))))))));
}
const lines = (...parts) => parts.filter(Boolean).map((p, i) => el("div", { class: i ? "muted" : "" }, p));

/* ---------- free addresses ---------- */
const FREE_HELP = {
  free: "A device that is turned off looks the same as an empty address, so check one before you assign it.",
  before: "Quiet now, but something answered here earlier. It may only be turned off, so find out before you reuse one.",
  unlisted: ["Something answered at these addresses and they are not in your list, so don\u2019t assign them.", "Something answered at these addresses, so don\u2019t assign them."],
  listed: "Your list has a device here that no scan has seen. It may be turned off or not installed yet.",
  reserved: "Your list marks these as reserved.",
  unscanned: "No finished scan has covered these, so the app can\u2019t tell if they are free. Scan them, or use Check now."
};
const FREE_TONE = { free: "good", before: "warn-tag", unlisted: "warn-tag", taken: "warn-tag", unscanned: "info" };
let freeIps = null, freePlace = "", freeGroup = "", freeOpen = new Set(), freeLook = 0, freeTimer, freeChecking = false;
// The locations of the profile, then the networks this computer is on.
const freePlaces = () => [...profile().buildings.map(b => ({ value: "b:" + b.name, name: b.name, range: b.static, dhcp: b.dhcp })),
  ...S.adapters.map(a => ({ value: "n:" + a.network, name: `This computer's network (${a.network})`, range: a.network, dhcp: "", net: true }))];
const freeAt = () => freePlaces().find(p => p.value === freePlace);
const freeQuery = (range, place = freeAt()) => "?" + new URLSearchParams({ range, dhcp: place.dhcp || "", profile: S.settings.activeProfile });
async function showFree() {
  const places = freePlaces(), key = S.settings.activeProfile, last = showFree.profile;
  if (last !== key || !places.some(p => p.value === freePlace)) {
    const same = places.find(p => p.value === $("#building").value && p.range);
    freePlace = (same || places.find(p => p.range) || places[0])?.value || "";
    freeOpen.clear(); freeGroup = ""; $("#free-text").value = "";
  }
  showFree.profile = key;
  $("#free-place").replaceChildren(...places.map(p => el("option", { value: p.value }, p.name)));
  $("#free-place").value = freePlace;
  const place = freeAt(), ready = !!place?.range;
  $("#free-export").inert = !ready; $("#free-main").hidden = !ready;
  if (!ready) {
    $("#free-title").textContent = "Free IPs"; $("#free-facts").replaceChildren();
    return $("#free-notes").replaceChildren(el("div", { class: "note" }, linked(place ? `${place.name} has no static range. Add it under Settings, Profiles to see its free addresses.`
      : "This computer has no active network connection, and this profile has no locations. Add one under Settings, Profiles.")));
  }
  const reply = await api("/api/free" + freeQuery(place.range));
  if (place.value !== freePlace || key !== S.settings.activeProfile) return;  // another was picked meanwhile
  freeIps = reply;
  if (!$("#free-text").value.trim()) $("#free-text").value = freeIps.groups.free[0]?.first || "";
  drawFree();
  if (!freeChecking) await lookFree();
}
function drawFree() {
  const place = freeAt(), { counts, groups } = freeIps, days = freeIps.last && Math.floor((Date.now() - new Date(freeIps.last)) / 864e5);
  $("#free-title").textContent = `${place.name}: ${plural(counts.free, "likely free address", "likely free addresses")}`;
  const left = [[counts.taken, "in your list that have answered"], [counts.skip, "on your skip list"], [counts.dhcp, "in the DHCP range"], [counts.edge, "ending in .0 or .255"]]
    .filter(([n]) => n).map(([n, text]) => `${n.toLocaleString()} ${text}`);
  $("#free-facts").replaceChildren(...[[place.net ? "Network" : "Static range", place.range],
    ["Based on", (freeIps.scans ? `${plural(freeIps.scans, "finished scan")}, the last one ${whenShort(freeIps.last)}` : "No finished scans yet") + (freeIps.list ? `, and your list (${freeIps.list})` : ". No Excel list is chosen")],
    ["Left out", left.join(", ")]].filter(f => f[1]).flatMap(([k, v]) => [el("dt", {}, k), el("dd", {}, v)]));
  fill($("#free-notes"), [
    freeIps.listError && `Your list could not be read, so only the scans are used. ${freeIps.listError}`,
    !freeIps.scans ? "No finished scan covers these addresses yet. Scan this location first." : days >= 30 ? `The last scan here was ${days} days ago. Scan again for an up-to-date answer.` : "",
    !place.dhcp && (place.net ? "Your router may hand out some of these addresses itself (DHCP), so check its settings before you assign one." : "This location has no DHCP range entered. If part of its static range is handed out automatically, those addresses are not free.")
  ].filter(Boolean).map(t => el("div", { class: "note" }, t)));
  if (!counts[freeGroup] && freeGroup !== "free") freeGroup = !counts.free && counts.unscanned ? "unscanned" : "free";
  const names = { ...freeIps.labels, reserved: "Reserved", unlisted: freeIps.list ? freeIps.labels.unlisted : "In use" };
  $("#free-chips").replaceChildren(...Object.keys(groups).filter(k => k === "free" || counts[k]).map(k =>
    el("button", { "aria-pressed": String(freeGroup === k), onclick: () => { freeGroup = k; freeOpen.clear(); drawFree(); } }, names[k], el("b", {}, counts[k].toLocaleString()))));
  const help = FREE_HELP[freeGroup]; $("#free-help").textContent = Array.isArray(help) ? help[freeIps.list ? 0 : 1] : help;
  $$("#free-export a").forEach(a => a.href = `/api/export/${a.dataset.export}${freeQuery(place.range)}&place=${encodeURIComponent(place.name)}`);
  const rows = groups[freeGroup], table = (heads, body) => el("div", { class: "table-wrap" }, el("table", {}, el("thead", {}, el("tr", {}, heads.map(h => el("th", {}, h)))), el("tbody", {}, body)));
  $("#free-body").replaceChildren(!rows.length ? el("p", { class: "empty" }, freeIps.scans ? "No address here looks free." : "Nothing to show until this location is scanned.")
    : ["free", "unscanned"].includes(freeGroup) ? table(["Addresses", freeGroup === "free" ? "Free" : "Count", "Why", ""], rows.map(freeRow)) : freeTable(table, rows));
}
// Puts an address or a range in the box. Ctrl adds it to what is there.
const pickFree = (text, label = text) => el("button", { type: "button", class: "plain put", title: "Put in Check addresses. Hold Ctrl to add it.", onclick: e => {
  const box = $("#free-text"), had = box.value.trim();
  box.value = (e.ctrlKey || e.metaKey) && had ? `${had}, ${text}` : text;
  lookFree().catch(x => say(x.message, "error"));
} }, label);
const freeIp = (ip, pick = true) => copyable(ip, pick ? pickFree(ip) : ip);
const SHOWN_IPS = 256;
function freeRow(r) {
  const one = r.count === 1, open = freeOpen.has(r.first), start = ipNumber(r.first), ip = n => [n >>> 24, n >>> 16 & 255, n >>> 8 & 255, n & 255].join(".");
  const scans = r.most ? `No answer in ${r.least === r.most ? "" : r.least + " to "}${plural(r.most, "scan")}` : "No answer to Check now";
  return el("tr", {}, el("td", { class: "num" }, one ? copyable(r.first, pickFree(r.first)) : pickFree(`${r.first}-${r.last}`, `${r.first} to ${r.last}`),
      open ? el("div", { class: "ips" }, Array.from({ length: Math.min(r.count, SHOWN_IPS) }, (_, i) => freeIp(ip(start + i))), r.count > SHOWN_IPS ? el("span", { class: "muted" }, `and ${(r.count - SHOWN_IPS).toLocaleString()} more`) : null) : null),
    el("td", { class: "num" }, r.count.toLocaleString()), el("td", { class: "long" }, freeGroup === "free" ? scans : "Not covered by a finished scan", r.hint ? el("div", { class: "muted" }, `Your list: ${r.hint}`) : null),
    el("td", { class: "num" }, one ? null : el("button", { type: "button", class: "plain", style: "padding:0", "aria-expanded": String(open), onclick: () => { open ? freeOpen.delete(r.first) : freeOpen.add(r.first); drawFree(); } }, open ? "Hide addresses" : "Show addresses")));
}
const deviceName = h => h.myName || h.announced || h.hostname || h.model || h.vendor || "Unknown device";
const listedAs = r => [r.hostname || [r.maker, r.model].filter(Boolean).join(" ") || r.type || "Listed device", `${r.sheet}, row ${r.row}${r.room ? `, Room ${r.room}` : ""}`];
function freeTable(table, rows) {
  if (freeGroup === "listed") return table(["IP address", "In your list", "MAC in your list", "Last checked"], rows.map(i => el("tr", {}, el("td", { class: "num" }, freeIp(i.ip)),
    el("td", { class: "long" }, lines(...listedAs(i.row))), el("td", { class: "num" }, copyable(i.row.macListed) || "None"), el("td", { class: "num" }, i.checked ? whenShort(i.checked) : "Not scanned"))));
  if (freeGroup === "reserved") return table(["IP address", "Your note", "Where", "Last answered"], rows.map(i => el("tr", {}, el("td", { class: "num" }, freeIp(i.ip)),
    el("td", { class: "long" }, i.row.note), el("td", { class: "long" }, listedAs(i.row)[1]), el("td", { class: "num" }, i.answered ? whenShort(i.answered) : "Never"))));
  return table(["IP address", "Device", "MAC address", "Last answered"], rows.map(i => el("tr", {}, el("td", { class: "num" }, freeIp(i.ip)),
    el("td", { class: "long" }, el("button", { type: "button", class: "plain named put", onclick: () => showDevice(i.host) }, deviceName(i.host)), el("div", { class: "muted" }, i.now ? `Now at ${i.now}` : i.host.type)),
    el("td", { class: "num" }, copyable(i.host.mac) || "Not available"), el("td", { class: "num" }, whenShort(i.answered)))));
}
// Shows how the addresses in the box stand, from what is already known. Only Check now contacts them.
async function lookFree() {
  const text = $("#free-text").value.trim(), turn = ++freeLook, show = (r, hint) => { if (turn === freeLook) { fill($("#free-found"), r ? foundFree(r) : []); $("#free-hint").textContent = hint; } };
  if (!text) return show(null, "Type an address or range, or click one in the list below.");
  try {
    const r = await api("/api/free/look" + freeQuery(text));
    show(r.items.length ? r : null, r.total > r.limit ? `${r.total.toLocaleString()} addresses. Check up to ${r.limit} at a time.` : "From your saved scans and list. Nothing is contacted until you choose Check now.");
  } catch (e) { show(null, e.message); }
}
function foundFree(r) {
  const now = new Set(r.checked || []), out = [];
  for (const [status, label] of Object.entries(r.labels)) {
    const items = r.items.filter(i => i.status === status); if (!items.length) continue;
    const words = status === "unlisted" ? freeIps.list ? "in use, not in your list" : "in use" : label[0].toLowerCase() + label.slice(1), plain = ["free", "unscanned", "skip", "dhcp", "edge"].includes(status);
    out.push(el("span", { class: "tag " + (FREE_TONE[status] || "") }, r.items.length === 1 ? words[0].toUpperCase() + words.slice(1) : `${items.length} ${words}`));
    const story = i => [i.live && now.has(i.ip) ? `Answered just now: ${deviceName(i.host)}` : i.answered ? `${deviceName(i.host)}, last answered ${whenShort(i.answered)}${now.has(i.ip) ? ", but not just now" : ""}` : now.has(i.ip) ? "No answer just now" : i.checked ? "Has not answered" : "Not scanned",
      i.now && `now at ${i.now}`, i.row && i.row.state !== "open" && `your list: ${status === "reserved" ? i.row.note : listedAs(i.row).join(", ")}`].filter(Boolean).join("; ");
    out.push(el("div", {}, plain && items.length > 1 ? el("div", { class: "ips" }, items.map(i => freeIp(i.ip, false)))
      : items.map(i => el("div", {}, freeIp(i.ip, false), el("span", { class: "muted" }, status === "free" ? now.has(i.ip) ? "No answer just now" : i.scans ? `No answer in ${plural(i.scans, "scan")}, last checked ${whenShort(i.checked)}` : `No answer, ${whenShort(i.checked)}`
        : status === "skip" ? "Never contacted" : status === "dhcp" ? "May be given to another device automatically" : status === "edge" ? "Often can\u2019t be used by a device" : story(i))))));
  }
  return out;
}
$("#free-text").oninput = () => { clearTimeout(freeTimer); freeLook++; freeTimer = setTimeout(lookFree, 300); };
$("#free-place").onchange = tryDo(async e => { freePlace = e.target.value; freeOpen.clear(); freeGroup = ""; $("#free-text").value = ""; await showFree(); });
$("#free-check").onsubmit = tryDo(async e => {
  e.preventDefault();
  const text = $("#free-text").value.trim(), place = freeAt(), button = $("#free-check .primary");
  if (freeChecking || !text) return;
  if (scan?.state === "running") return say("Wait for the current scan to finish first.", "error");
  clearTimeout(freeTimer); freeChecking = true; button.disabled = true; button.textContent = "Checking\u2026";
  const turn = ++freeLook;
  $("#free-found").replaceChildren(); $("#free-hint").textContent = "Contacting these addresses\u2026";
  try {
    const r = await api("/api/free/check", { range: text, dhcp: place.dhcp || "", static: place.net ? "" : place.range, profileKey: S.settings.activeProfile });
    if (turn === freeLook) {  // nothing else was typed or picked meanwhile
      fill($("#free-found"), foundFree(r)); $("#free-hint").textContent = `Checked just now, ${new Date(r.when).toLocaleTimeString([], { timeStyle: "short" })}`;
    }
    if (!$("#tab-free").hidden) await showFree();
  } catch (e) {
    if (turn === freeLook) await lookFree();
    throw e;
  } finally { freeChecking = false; button.disabled = false; button.textContent = "Check now"; }
});

/* ---------- history ---------- */
const profileOf = s => S.profiles[s.profileKey]?.name || (s.profile ? `${s.profile} (deleted)` : "\u2014");
async function showHistory() {
  S.scans = (await api("/api/state")).scans;
  drawHistory();
}
async function editRemark(s) {
  const text = await askName("Note on this scan", `${s.building || s.range}, ${when(s.started)}`, s.remark || "", "Save", true);
  if (text === null || text === (s.remark || "")) return;
  S.scans = (await api("/api/scan/remark", { id: s.id, text })).scans;
  if (scan?.id === s.id) { scan.meta.remark = S.scans.find(x => x.id === s.id)?.remark; drawResults(); }
  drawHistory();
}
function drawHistory() {
  const box = $("#history"), pick = $("#history-profile"), chosen = pick.value;
  const names = new Map(S.scans.map(s => [s.profileKey || "", profileOf(s)]));
  pick.replaceChildren(el("option", { value: "" }, "All profiles"), ...[...names].map(([k, n]) => el("option", { value: "p:" + k }, n)));
  pick.value = names.has(chosen.slice(2)) && chosen ? chosen : "";
  pick.hidden = names.size < 2;
  const shown = S.scans.filter(s => !pick.value || "p:" + (s.profileKey || "") === pick.value);
  if (!S.scans.length) return box.replaceChildren(el("p", { class: "empty" }, "Finished scans are saved here."));
  box.replaceChildren(el("div", { class: "table-wrap" }, el("table", {},
    el("thead", {}, el("tr", {}, ["When", "Profile", "Location", "Range", "Devices", "Result", "Note", ""].map(t => el("th", {}, t)))),
    el("tbody", {}, shown.map(s => el("tr", {},
      el("td", { class: "num" }, when(s.started), s.finished ? el("div", { class: "muted" }, took(s)) : null),
      el("td", { class: "long" }, profileOf(s)), el("td", {}, s.building || "\u2014"), el("td", { class: "long" }, s.range), el("td", { class: "num" }, s.found),
      el("td", {}, { done: "Complete", cancelled: "Stopped early", error: "Ended with an error" }[s.state] || s.state),
      el("td", { class: "long" }, el("button", { class: s.remark ? "plain named" : "plain", style: "padding:0;white-space:normal;text-align:left", title: s.remark ? "Edit this note" : undefined, onclick: tryDo(() => editRemark(s)) }, s.remark || "Add a note")),
      el("td", { class: "num" }, el("button", { onclick: tryDo(async () => {
        if (scan?.state === "running") return say("Wait for the current scan to finish first.", "error");
        await openScan(s.id); openTab("scan");
      }) }, "Open"), " ", el("button", { class: "plain", onclick: tryDo(async () => {
        if (!await ask("Delete this scan?", `${s.building || s.range}, ${when(s.started)}. This cannot be undone.`, "Delete", "Keep it")) return;
        await api("/api/scan/delete", { id: s.id }); showHistory();
      }) }, "Delete"))))))));
}

$("#history-profile").onchange = drawHistory;

/* ---------- settings ---------- */
function editor(columns, rows, addLabel) {
  // A small editable table. read() returns its rows as plain objects.
  const body = el("tbody");
  const add = (row = {}) => {
    const tr = el("tr", {}, columns.map(c => el("td", {}, c.options
      ? el("select", { "data-k": c.key, "aria-label": c.label }, c.options.map(([v, t]) => el("option", { value: v }, t)))
      : el("input", { type: "text", "data-k": c.key, "aria-label": c.label, placeholder: c.hint || "" }))),
      el("td", {}, el("button", { class: "plain", type: "button", onclick: () => tr.remove() }, "Remove")));
    $$("[data-k]", tr).forEach(i => i.value = row[i.dataset.k] ?? (i.tagName === "SELECT" ? i.options[0].value : ""));
    body.append(tr);
    return tr;
  };
  rows.forEach(add);
  const node = el("div", {}, el("div", { class: "table-wrap edit" }, el("table", {}, el("thead", {}, el("tr", {}, columns.map(c => el("th", {}, c.label)), el("th", {}))), body)),
    el("div", { class: "row" }, el("button", { type: "button", onclick: () => $("input,select", add()).focus() }, addLabel)));
  return { node, read: () => $$("tr", body).map(tr => Object.fromEntries($$("[data-k]", tr).map(i => [i.dataset.k, i.value]))) };
}
const FIELDS = [["any", "Anything"], ["vendor", "Manufacturer"], ["hostname", "Hostname"], ["title", "Page title"], ["server", "Web server"], ["cert", "Certificate"], ["banner", "Service greeting"], ["announced", "Announced name"], ["model", "Model"],
  ["maker", "Reported maker"], ["realm", "Web login name"], ["netbios", "Windows name"], ["services", "Announced services"]];

function previewVendors(plan) {
  const box = $("#ask"), total = plan.added.length + plan.renamed.length + plan.removed.length;
  const finish = text => { box.close(); box.classList.remove("big"); if (text) say(text); };
  const cancel = () => { finish(); api("/api/vendors/cancel", {}).catch(() => { }); };
  box.oncancel = () => { box.classList.remove("big"); api("/api/vendors/cancel", {}).catch(() => { }); };
  const LIMIT = 200;
  const list = (title, rows, heads, row) => rows.length ? el("details", {}, el("summary", {}, `${title}: ${rows.length.toLocaleString()}`),
    el("div", { class: "table-wrap tall" }, el("table", {}, el("thead", {}, el("tr", {}, heads.map(h => el("th", {}, h)))),
      el("tbody", {}, rows.slice(0, LIMIT).map(r => el("tr", {}, row(r).map(c => el("td", { class: "long" }, c))))))),
    rows.length > LIMIT ? el("p", { class: "muted" }, `Showing the first ${LIMIT}. Download the full list to see the rest.`) : null) : el("p", {}, `${title}: none`);
  const names = r => [macText(r[0]), r[1], r[2]].filter(Boolean);
  const devices = list("Your devices that would change", plan.devices, ["MAC address", "Now", "Would become"], r => r.slice(0, 3));
  if (plan.devices.length) devices.open = true;
  box.classList.add("big");
  fill(box, el("h2", {}, total ? "Manufacturer list update" : "Your list is up to date"),
    el("p", { class: "muted" }, total ? `Your list is dated ${plan.oldDate}. The new one has ${plan.count.toLocaleString()} prefixes. Nothing has changed yet.` : `Nothing was added, renamed or removed since ${plan.oldDate}.`),
    total ? [devices,
      plan.overridden.length ? list("Changes your own corrections override", plan.overridden, ["MAC address", "New list says", "You will still see"], r => [r[0], r[2], r[3]]) : null,
      list("Manufacturers added", plan.added, ["MAC starts with", "Name"], names),
      list("Manufacturers renamed", plan.renamed, ["MAC starts with", "Now", "Would become"], names),
      list("Manufacturers removed", plan.removed, ["MAC starts with", "Name"], names),
      el("p", {}, el("a", { href: "/api/vendors/changes.csv?token=" + plan.token }, "Download the full list of changes"))] : null,
    el("div", { class: "buttons" }, el("button", { onclick: cancel }, total ? "Cancel" : "Close"),
      total ? el("button", { class: "primary", onclick: tryIn(box, async () => {
        S.vendors = await api("/api/vendors/apply", { token: plan.token });
        if (scan && scan.state !== "running") await openScan(scan.id, true);
        finish("Applied the new manufacturer list."); drawVendors();
      }) }, "Apply") : null));
  box.showModal();
}
/* The popup. Each section is redrawn on its own, so saving one never drops edits made in another. */
const SECTIONS = { profile: () => drawProfile(), scan: () => drawScanSettings(), own: () => drawOwnRules(), global: () => drawGlobal(), rules: () => drawRules(), vendors: () => drawVendors(), look: () => drawLook(), data: () => tryDo(drawData)(), about: () => drawAbout() };
const SECTION_NAMES = Object.fromEntries($$("#settings-nav button").map(b => [b.dataset.set, b.textContent]));
const saved = {};
let section = "profile";
// What needs attention in a section, or nothing.
const oldList = () => S.vendors.date && Date.now() - new Date(S.vendors.date) > 183 * 864e5;
const REMINDERS = {
  profile: () => { const bad = Object.values(S.profiles).filter(p => p.problem).map(p => p.name); return bad.length && `A profile file has a problem: ${bad.join(", ")}`; },
  vendors: () => oldList() && "The manufacturer list is more than six months old",
};
function drawReminders() {
  for (const [name, check] of Object.entries(REMINDERS)) {
    const text = check(), button = $(`#settings-nav [data-set=${name}]`);
    $(".mark", button)?.remove();
    if (text) button.append(el("span", { class: "mark", role: "img", "aria-label": text, title: text }, "!"));
  }
}
let outlined = null;
function outline(node) {
  outlined?.classList.remove("outlined"); outlined = node || null;
  if (node) { node.classList.add("outlined"); node.scrollIntoView({ block: "center" }); }
}
function goSettings(name, find) {
  $$("dialog[open]").forEach(d => d.id !== "settings" && d.close());
  if (!$("#settings").open) openSettings();
  openSection(name); outline(find?.());
}
const contents = name => JSON.stringify($$("input:not([type=search], [data-pick]), select:not([data-pick])", $("#set-" + name)).map(i => i.type === "checkbox" ? i.checked : i.value));
const unsaved = () => Object.keys(SECTIONS).filter(n => n in saved && contents(n) !== saved[n]);
function markUnsaved() {
  const names = unsaved();
  $$("#settings-nav button").forEach(b => b.classList.toggle("unsaved", names.includes(b.dataset.set)));
  $$("#settings [data-save]").forEach(b => b.disabled = !names.includes(b.dataset.save));  // gray while there is nothing to save
}
function drawn(name) { saved[name] = contents(name); markUnsaved(); drawReminders(); }
function openSection(name) {
  section = name; outline();
  $("#settings-message").hidden = true;
  $$("#settings-nav button").forEach(b => b.setAttribute("aria-current", b.dataset.set === name));
  Object.keys(SECTIONS).forEach(n => $("#set-" + n).hidden = n !== name);
  $("#settings-body").scrollTop = 0;
}
function openSettings() {
  $("#settings-message").hidden = true;
  editing = S.settings.activeProfile;
  Object.values(SECTIONS).forEach(draw => draw());
  openSection(section);
  $("#settings").showModal(); showSettingsHeight();
}
const closeSettings = tryDo(async () => {
  const names = unsaved();
  if (names.length) {
    const labels = names.map(n => SECTION_NAMES[n]).join(" and ");
    if (!await ask("Discard unsaved changes?", `You have changes in ${labels} that are not saved.`, "Discard changes", "Keep editing")) return openSection(names.includes(section) ? section : names[0]);
  }
  $("#settings").close(); outline(); drawSetup();
  if (installing) $("#updating").replaceChildren(installing);  // About takes it back when it is opened again
  const tab = $("nav [aria-selected=true]").dataset.tab;
  if (tab !== "scan") openTab(tab);  // show what the new settings changed
});
$("#open-settings").onclick = openSettings;

// The Settings window's bottom edge changes its height. The window is centered, so it grows by twice the distance dragged.
const LOWEST = 480;  // the whole menu shows
const settingsHeight = () => $("#settings").getBoundingClientRect().height / scale();
function setSettingsHeight(height) {  // 0 is the normal height
  S.settings.settingsHeight = height && Math.round(Math.max(LOWEST, Math.min(height, innerHeight * .94 / scale())));
  showSettingsHeight();
}
function showSettingsHeight() {
  const height = S.settings.settingsHeight && Math.max(LOWEST, S.settings.settingsHeight);
  if (height) $("#settings").style.setProperty("--tall", height + "px"); else $("#settings").style.removeProperty("--tall");
  $("#settings-grip").setAttribute("aria-valuenow", Math.round(settingsHeight()));
}
const saveSettingsHeight = tryDo(async () => { await api("/api/settings", { settingsHeight: S.settings.settingsHeight }); });
$("#settings-grip").onpointerdown = e => {
  if (e.button !== 0) return;
  const grip = e.currentTarget, from = e.clientY, start = settingsHeight();
  let moved = false;
  grip.setPointerCapture(e.pointerId); grip.classList.add("on");
  grip.onpointermove = e => { if (moved || Math.abs(e.clientY - from) > 2) { moved = true; setSettingsHeight(start + 2 * (e.clientY - from) / scale()); } };
  grip.onlostpointercapture = () => { grip.onpointermove = grip.onlostpointercapture = null; grip.classList.remove("on"); if (moved) saveSettingsHeight(); };
};
$("#settings-grip").ondblclick = () => { setSettingsHeight(0); saveSettingsHeight(); };
$("#settings-grip").onkeydown = e => {
  const step = { ArrowUp: -20, ArrowDown: 20 }[e.key];
  if (step) { e.preventDefault(); setSettingsHeight(settingsHeight() + step); }
};
$("#settings-grip").onkeyup = e => { if (["ArrowUp", "ArrowDown"].includes(e.key)) saveSettingsHeight(); };
$("#version").onclick = () => goSettings("about");
$("#add-range").onclick = () => {  // straight to this location's first empty range box
  const { name, static: known } = buildingOf();
  goSettings("profile");
  const row = $$("#set-profile tr").find(tr => $("[data-k=name]", tr)?.value === name);
  if (row) $(known ? "[data-k=dhcp]" : "[data-k=static]", row).focus();
};
$("#close-settings").onclick = closeSettings;
$$("#settings-nav button").forEach(b => b.onclick = () => openSection(b.dataset.set));
$("#settings").addEventListener("input", e => { markUnsaved(); if (outlined?.contains(e.target)) outline(); });
$("#settings").addEventListener("click", () => setTimeout(markUnsaved));
$("#settings").addEventListener("keydown", e => { if (e.key === "Escape") { e.preventDefault(); closeSettings(); } });
$("#settings").addEventListener("cancel", e => { if (e.target === e.currentTarget) { e.preventDefault(); closeSettings(); } });

// A titled box around one group of settings, and the row of buttons at the end of a section.
const panel = (title, ...children) => { const box = el("section", { class: "panel" }); fill(box, el("h3", {}, title), ...children); return box; };
const footer = (...children) => el("div", { class: "row footer" }, ...children);
function drawLook() {
  const pick = (key, look, choices) => choices.map(([value, label, dot]) => el("label", { class: "check" },
    el("input", { type: "radio", name: key, value, checked: value === (S.settings[key] || choices[0][0]), onchange: tryDo(async () => {
      applyLook({ [look]: value });
      S.settings = await api("/api/settings", { [key]: value });
    }) }), dot && el("span", { class: "dot", "data-color": value }), label));
  const group = (label, choices, across) => panel(label, el("div", { class: "choices" + (across ? " across" : ""), role: "radiogroup", "aria-label": label }, choices));
  const sizes = [["small", "Small"], ["default", "Default"], ["large", "Large"], ["xlarge", "Extra large"]];
  const names = el("div", { "aria-hidden": "true" }, sizes.map(([, label]) => el("span", {}, label)));
  const show = () => { [...names.children].forEach((n, i) => n.classList.toggle("now", i === +slider.value)); slider.setAttribute("aria-valuetext", sizes[slider.value][1]); };
  const slider = el("input", { type: "range", min: 0, max: sizes.length - 1, step: 1, "aria-label": "Text size", oninput: () => show(),
    onchange: tryDo(async () => {  // only when let go, because the slider itself changes size too
      const textSize = sizes[slider.value][0];
      applyLook({ size: textSize });
      S.settings = await api("/api/settings", { textSize });
    }) });
  slider.value = Math.max(0, sizes.findIndex(([value]) => value === (S.settings.textSize || "default")));
  show();
  fill($("#set-look"), el("h2", {}, "Appearance"), el("p", { class: "muted" }, "Changes apply right away and are kept when the app is updated."),
    group("Theme", pick("theme", "choice", [["system", "Use system setting"], ["light", "Light"], ["dark", "Dark"]])),
    group("Theme color", pick("themeColor", "color", [["default", "Teal", true], ["blue", "Blue", true], ["green", "Green", true], ["purple", "Purple", true], ["rose", "Rose", true], ["slate", "Slate", true]]), true),
    panel("Text size", el("div", { class: "sizes" }, slider, names)));
}
const fileSize = n => n < 1e6 ? `${Math.max(1, Math.round(n / 1000))} KB` : `${(n / 1e6).toFixed(1)} MB`;
async function drawData() {
  const box = $("#set-data"), list = el("div");
  const refresh = async rows => {
    rows = rows || await api("/api/backups");
    fill(list, !rows.length ? el("p", { class: "empty" }, "No backups yet.") : el("div", { class: "table-wrap" }, el("table", {},
      el("thead", {}, el("tr", {}, ["Made", "Scans", "Size", "File", ""].map(t => el("th", {}, t)))),
      el("tbody", {}, rows.map(b => el("tr", {},
        el("td", {}, when(b.when), b.before ? el("div", { class: "muted" }, `Before ${b.before}`) : null), el("td", { class: "num" }, b.problem ? "" : b.scans), el("td", { class: "num" }, fileSize(b.size)),
        el("td", { class: "long" }, b.name, b.problem ? el("div", { class: "hint warn" }, b.problem) : null),
        el("td", { class: "actions" }, el("button", { type: "button", disabled: !!b.problem, onclick: tryDo(() => restore(b)) }, "Restore"),
          el("a", { class: "button", href: "/api/backups/file?name=" + encodeURIComponent(b.name) }, "Download"),
          el("button", { type: "button", class: "plain", onclick: tryDo(async () => {
            if (!await ask("Delete this backup?", `${b.name} will be removed from the backups folder. This cannot be undone.`, "Delete", "Keep it")) return;
            await refresh(await api("/api/backups/delete", { name: b.name })); say("Deleted the backup.");
          }) }, "Delete"))))))));
  };
  const restore = async b => {
    const lost = unsaved().length ? " Changes in Settings that you have not saved are lost too." : "";
    if (!await ask("Restore this backup?", `Your profiles, rules, names, notes, settings and scans go back to how they were on ${when(b.when)}. Anything newer is removed. Your current data is backed up first, so you can undo this.${lost}`, "Restore")) return;
    say("Restoring the backup.");
    await api("/api/backups/restore", { name: b.name });
    try { sessionStorage.setItem("restored", when(b.when)); } catch { }
    location.reload();
  };
  const make = el("button", { type: "button", class: "primary", onclick: tryDo(async () => {
    make.disabled = true;
    try { await api("/api/backups/make", {}); await refresh(); say("Backed up your data."); } finally { make.disabled = false; }
  }) }, "Back up now");
  const file = el("input", { type: "file", accept: ".zip", hidden: true, onchange: tryDo(async e => {
    const picked = e.target.files[0];
    e.target.value = "";
    if (!picked) return;
    if (picked.size > 95e6) throw new Error("This file is too large to pick here. Copy it into the backups folder, then open this page again.");
    const { name } = await api("/api/backups/add", await picked.arrayBuffer(), { "Content-Type": "application/octet-stream", "X-File-Name": encodeURIComponent(picked.name) });
    const rows = await api("/api/backups");
    await refresh(rows); say(`${name} is in the list below.`);
    await restore(rows.find(b => b.name === name));
  }) });
  fill(box, el("h2", {}, "Backup"), panel("Back up or restore",
    el("p", { class: "muted" }, "Saves your profiles, rules, corrections, device names and notes, settings and scans in one zip file. Your Excel list is not included."),
    el("div", { class: "row" }, make, el("button", { type: "button", onclick: () => file.click() }, "Restore from a file"), file)),
    panel("Your backups", list,
    el("p", { class: "muted" }, "These are in the backups folder, beside the data folder. They are on the same drive as the app, so download a copy to keep somewhere else. A backup lists the devices on your networks, so keep it private.")));
  await refresh();
}
// The readme and changelog are plain text with underlined headings, lists, and names followed by a wide gap and a text.
function formatted(text) {
  // **bold** and `code` inside a line. Everything else stays as text.
  const inline = line => line.split(/(\*\*.+?\*\*|`[^`]+`)/).filter(Boolean).map(part =>
    /^\*\*.+\*\*$/.test(part) ? el("strong", {}, part.slice(2, -2)) : /^`.+`$/.test(part) ? el("code", {}, part.slice(1, -1)) : part);
  const out = [], add = (tag, item) => { if (out.at(-1)?.localName !== tag) out.push(el(tag)); out.at(-1).append(item); };
  for (const line of text.split(/\r?\n/)) {
    let m;
    if (!line.trim() || /^# /.test(line)) continue;  // the page already shows the title
    if (m = line.match(/^#+ (.+)/)) out.push(el("h4", {}, ...inline(m[1])));
    else if (m = line.match(/^- (.+)/)) add("ul", el("li", {}, ...inline(m[1])));
    else if (m = line.match(/^\d+\. (.+)/)) add("ol", el("li", {}, ...inline(m[1])));
    else out.push(el("p", {}, ...inline(line)));
  }
  return out;
}
let installing = null, release = null;  // the progress of an update being installed, and what GitHub said about updates since the page was opened
// Only when "Check when the app starts" is on. Without internet nothing is said, as nobody asked.
async function checkAtStart() {
  if (!S.settings.checkUpdates) return;
  try { release = await api("/api/newest", {}); } catch { return; }
  $("#update-note").hidden = !release.newer;
}
$("#update-note").onclick = () => goSettings("about");
// Another tab may have updated the app. This page then belongs to the old version, so it is loaded again.
async function sameVersion() {
  if (installing || tabName === APP || document.hidden) return;
  let now;
  try { now = await api("/api/hello"); } catch { return; }
  if (installing || now.version === S.version) return;
  if (unsaved().length || $("#device")?.open) return say(`The app is now version ${now.version}. Save your changes, then reload this page.`, "error");
  location.reload();
}
window.addEventListener("focus", sameVersion);
document.addEventListener("visibilitychange", sameVersion);
async function installUpdate(n, redraw) {
  if (installing) return;
  if (scan?.state === "running") return say("Wait until the scan is finished, then install the update.", "error");
  const lost = unsaved().length ? " Changes in Settings that you have not saved are lost." : "";
  if (!await ask(`Install version ${n.newest}?`, `The app downloads it from GitHub, backs up your data and starts again. Your data stays as it is. If the new version does not start, ${S.version} is put back.${lost}`, "Install")) return;
  const step = el("strong", {}, "Asking GitHub"), amount = el("span", { class: "muted", "aria-live": "off" }), bar = el("progress", { max: 1, "aria-label": "Progress of the update" });
  const show = (name, done, size) => {  // without a size the bar only shows that something is happening
    if (step.textContent !== name) step.textContent = name;
    const mb = bytes => (bytes / 1e6).toFixed(1);
    amount.textContent = size ? `${mb(done)} of ${mb(size)} MB (${Math.min(Math.floor(100 * done / size), 100)}%)` : done ? `${mb(done)} MB` : "";
    if (size) bar.value = Math.min(done / size, 1); else bar.removeAttribute("value");
  };
  const names = { "app-only": `Downloading version ${n.newest}`, full: "Downloading the newer Python", backup: "Backing up your data" };
  installing = el("div", { class: "installing" }, el("p", { class: "line" }, step, amount), bar);
  redraw();
  let before, waiting = true;
  (async () => {
    while (waiting) {
      try {
        const now = await api("/api/update");
        if (waiting && names[now.step]) show(names[now.step], now.done, now.size);
      } catch { }  // the next answer shows it
      await new Promise(done => setTimeout(done, 200));
    }
  })();
  try { before = (await api("/api/update", { version: n.newest })).started; }
  catch (e) { installing.remove(); installing = null; tryDo(drawAbout)(); throw e; }
  finally { waiting = false; }
  show("Replacing the program files and restarting");
  const text = el("p", {}, "This takes a moment. Keep the black window open. If this version has a newer Python, a new black window takes over.");
  document.body.replaceChildren(el("main", {}, el("h1", {}, `Installing version ${n.newest}`), el("div", { role: "status" }, installing, text)));
  scan = null;
  for (const end = Date.now() + 600000; Date.now() < end;) {
    await new Promise(done => setTimeout(done, 700));
    let now;
    try { now = await api("/api/hello"); } catch { continue; }  // between the old and the new version
    if (now.started === before) continue;
    try { sessionStorage.setItem("updated", JSON.stringify([n.newest, now.version])); } catch { }
    return location.reload();
  }
  installing.remove();
  text.textContent = "The app has not started again here. It may have opened in another tab. If not, the black window says what happened.";
}
async function drawAbout() {
  const box = $("#set-about"), v = S.vendors, small = (...text) => el("p", { class: "muted" }, ...text);
  let about;
  try { about = await api("/api/about"); }
  catch (e) { return fill(box, el("h2", {}, "About"), el("p", {}, el("strong", {}, `Network Scanner ${S.version}`)), small(e.message)); }
  // The newest entry in the changelog: "## 1.8.0 - 2026-12-23", then what changed.
  const [, version, changes] = about.changelog.replace(/\r/g, "").match(/^## (\S+).*\n([^]*?)(?=\n## |$(?![^]))/m) || [];
  const current = version === S.version || version === "Unreleased", day = text => /^\d{4}-\d\d-\d\d$/.test(text) ? new Date(text + "T12:00").toLocaleDateString([], { dateStyle: "medium" }) : text;
  const versions = [`Python ${about.python}`, `openpyxl ${about.openpyxl}`, about.system];
  const details = [`Network Scanner ${S.version}`, `Data: ${S.dataFolder}`, `App: ${about.app}`, `Manufacturer list: ${v.date || "unknown date"}, ${plural(v.count, "entry", "entries")}, ${v.source}`,
    `Saved: ${plural(S.scans.length, "scan")}, ${plural(Object.keys(S.profiles).length, "profile")}`, ...versions];
  const file = (title, text) => text && el("details", {}, el("summary", {}, title), el("div", { class: "file", tabindex: 0 }, ...formatted(text)));
  const newest = el("div", { role: "status" });
  const showNewest = n => {
    if (!n.newer) return newest.replaceChildren(small(n.newest === S.version ? "You have the newest version." : `You have ${S.version}. The newest release is ${n.newest}.`));
    fill(newest, el("p", {}, el("strong", {}, `Network Scanner ${n.newest} is available`), n.date && ` \u00b7 released ${day(n.date)}`),
      n.notes.trim() && el("details", {}, el("summary", {}, `What's new ${n.versions > 1 ? "since" : "in"} ${n.versions > 1 ? S.version : n.newest}`), ...formatted(n.notes)),
      installing || el("div", { class: "row" }, n.canInstall && el("button", { type: "button", class: "primary", onclick: tryDo(() => installUpdate(n, () => showNewest(n))) }, "Install update"),
        el("a", { href: n.page, target: "_blank", rel: "noreferrer noopener" }, "Open the download page")),
      !n.canInstall && small(n.gitCopy ? "This copy was made with Git, so it can't update itself. To change that, quit the app, rename the hidden \".git\" folder beside \"Network Scanner.bat\" to \"git-old\", start the app and check again. Your data stays as it is. If you change the code here, update with Git instead."
        : "This one can't be installed from here. The steps are under \"Updating\" in the readme below."));
  };
  const check = el("button", { type: "button", onclick: tryDo(async () => {
    check.disabled = true; check.textContent = "Checking"; newest.replaceChildren();
    try {
      release = await api("/api/newest", { again: true });
      $("#update-note").hidden = !release.newer;
      showNewest(release);
    } catch (e) { newest.replaceChildren(small(e.message)); }
    finally { check.disabled = false; check.textContent = "Check for updates"; }
  }) }, "Check for updates");
  const built = about.built && (/^\d/.test(about.built) ? `Built ${day(about.built)}` : about.built);
  fill(box, el("h2", {}, "About"),
    small("Finds the devices on a network and shows what they are. It runs only on this computer, and nothing about your devices is ever sent anywhere."),
    el("div", { class: "version" },
      el("div", { class: "row" }, el("div", {}, el("strong", {}, `Network Scanner ${S.version}`), small(built && `${built} \u00b7 `, el("a", { href: "https://github.com/cdeboda/network-scanner", target: "_blank", rel: "noreferrer noopener" }, "View on GitHub"))), check),
      el("label", { class: "check" }, el("input", { type: "checkbox", checked: S.settings.checkUpdates, onchange: tryDo(async e => {
        S.settings = await api("/api/settings", { checkUpdates: e.target.checked });
      }) }), "Check when the app starts"), newest),
    current && el("details", {}, el("summary", {}, `What's new in ${S.version}`), ...formatted(changes)),
    file("Changelog", about.changelog),
    el("div", { class: "columns" },
      el("div", {}, el("strong", {}, "Your files"), small(`Data: ${S.dataFolder}`, el("br"), `App: ${about.app}`),
        about.canOpen && el("button", { type: "button", title: "Opens the folder in File Explorer", onclick: tryDo(() => api("/api/open-data", {})) }, "Open data folder")),
      el("div", {}, el("strong", {}, "Manufacturer list"), small(v.date ? `Updated ${day(v.date)}` : "Unknown date", el("br"), plural(v.count, "entry", "entries"), el("br"), `Source: IEEE, ${v.source}`))),
    el("div", { class: "row" }, small(versions.join(" · ")), el("button", { type: "button", class: "small", onclick: () => copy(details.join("\n"), "these details") }, "Copy details")),
    (!setupSeen || about.readme) && el("h3", {}, "Help"),
    !setupSeen && el("button", { type: "button", id: "show-setup", onclick: tryDo(async () => {
      S.settings = await api("/api/settings", { gettingStarted: "show" });
      openTab("scan"); await closeSettings();
    }) }, "Show the Getting started steps"),
    file("Readme", about.readme));
  if (release?.newer) showNewest(release);
}
let editing = "";  // the profile being edited in Profiles and in Profile rules, which need not be the one in use
let ownRules = () => [];  // the rules on screen in Profile rules
const drawEdited = () => { drawProfile(); drawOwnRules(); };
const inUseText = key => el("p", { class: "muted" }, key === S.settings.activeProfile ? "This is the profile you are scanning with." : `You are still scanning with ${profile().name}. To switch, use Profile at the top of the app.`);
function profilePicker() {
  const pick = el("select", { "data-pick": true, onchange: tryDo(async () => {
    const next = pick.value;
    pick.value = editing;
    if (unsaved().some(n => n === "profile" || n === "own") && !await ask("Discard unsaved changes?", `Your changes to ${S.profiles[editing].name} are not saved.`, "Discard changes", "Keep editing")) return;
    editing = next; drawEdited();
  }) }, profileOptions());
  pick.value = editing;
  return pick;
}
function drawProfile() {
  if (!S.profiles[editing]) editing = S.settings.activeProfile;
  const key = editing, inUse = key === S.settings.activeProfile;
  let p = S.profiles[key];
  // The list of profiles, which turns into a box for the name while renaming.
  const picker = el("div", { class: "row picker" });
  const showPicker = () => {
    // Renaming saves the whole profile, so one that could not be read is left alone.
    fill(picker, el("label", { class: "field" }, "Profile", profilePicker()), !p.problem && el("button", { type: "button", id: "rename-profile", onclick: rename }, "Rename"));
  };
  const rename = () => {
    const name = el("input", { type: "text", value: p.name, "data-pick": true });
    const back = () => { showPicker(); $("#rename-profile")?.focus(); };
    const save = el("button", { type: "button", class: "primary", onclick: tryDo(async () => {
      if (name.value.trim() === p.name) return back();
      // Sent with what was last saved, so other changes on screen stay unsaved.
      const r = await api("/api/profile/save", { key, profile: { ...S.profiles[key], name: name.value } });
      S.profiles = r.profiles; p = S.profiles[key];
      $("#set-own [data-pick]").replaceWith(profilePicker());
      if (inUse) fillProfile(true); else listProfiles();
      back(); say("Renamed the profile.");
    }) }, "Save name");
    name.onkeydown = e => {
      if (e.key === "Enter" && !e.isComposing) { e.preventDefault(); save.click(); }
      if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); back(); }
    };
    fill(picker, el("label", { class: "field" }, "Profile name", name), save, el("button", { type: "button", onclick: back }, "Cancel"));
    name.focus(); name.select();
  };
  showPicker();
  const buildings = editor([{ key: "name", label: "Location" }, { key: "static", label: "Static range", hint: "192.168.1.0/24" }, { key: "dhcp", label: "DHCP range", hint: "Not entered" },
    { key: "block", label: "Whole block" }, { key: "note", label: "Note" }], p.buildings, "Add location");
  // The rest of the whole block after the static range. Only fills in boxes, so it can be checked before saving.
  const fillDhcp = tryDo(async () => {
    const rows = $$("tbody tr", buildings.node).map(tr => Object.fromEntries($$("[data-k]", tr).map(i => [i.dataset.k, i])))
      .filter(r => r.name.value.trim() && !r.dhcp.value.trim());
    if (!rows.length) return say("Every location already has a DHCP range.");
    const found = await api("/api/profile/rest", { rows: rows.map(r => ({ static: r.static.value, block: r.block.value })) });
    rows.forEach((r, i) => { if (found[i]) r.dhcp.value = found[i]; });
    markUnsaved();
    const left = rows.filter((r, i) => !found[i]).map(r => r.name.value.trim()), done = rows.length - left.length;
    say((done ? `Filled in ${plural(done, "DHCP range")}. Check them, then save the profile.` : "No DHCP range could be filled in.")
      + (left.length ? ` These need a static range and a whole block that includes it: ${left.join(", ")}.` : ""), done ? "ok" : "error");
  });
  const skip = el("input", { type: "text", value: p.skip || "", placeholder: "192.168.1.5, 192.168.1.20-192.168.1.30" });
  const store = async (saveKey, profileName, rules) => {
    const r = await api("/api/profile/save", { key: saveKey, profile: { name: profileName, buildings: buildings.read(), rules, skip: skip.value } });
    S.profiles = r.profiles;
    editing = r.key;
    Object.assign(S, await api("/api/here"));  // the ranges may have changed
    if (r.key === S.settings.activeProfile) fillProfile(true); else { listProfiles(); drawHere(); }
    drawProfile();
    if (r.key !== key) drawOwnRules();
  };
  fill($("#set-profile"), el("h2", {}, "Profiles"), p.problem ? el("div", { class: "note" }, "This profile file has a problem: " + p.problem) : null,
    Object.entries(S.profiles).filter(([k, other]) => k !== key && other.problem).map(([, other]) => el("div", { class: "note" }, `The file for ${other.name} has a problem. Pick it in the Profile list to see what is wrong.`)),
    el("p", { class: "muted" }, "A profile holds one site's locations and their address ranges. Ranges can be a network (192.168.1.0/24), a span (192.168.2.0-192.168.7.254), or several separated by commas."),
    picker,
    inUseText(key),
    panel("Locations", buildings.node,
    el("div", { class: "row" }, el("button", { type: "button", onclick: fillDhcp }, "Fill in empty DHCP ranges"),
      el("span", { class: "muted" }, "Uses the rest of each whole block after the static range. Check with IT that DHCP really uses it."))),
    panel("Addresses to skip", el("label", { class: "field" }, "Scans with this profile never contact these addresses or ranges. Separate them with commas.", skip)),
    footer(el("button", { class: "primary", "data-save": "profile", onclick: tryDo(async () => { await store(key, p.name, S.profiles[key].rules); say("Saved the profile."); }) }, "Save profile"),
      el("button", { onclick: tryDo(async () => {
        const name = await askName("Save as a new profile", "Name for the new profile", p.name + " copy", "Save");
        if (name === null) return;
        await store("", name, filledRules(ownRules())); say("Made a new profile. You are now editing it.");
      }) }, "Save as a new profile"),
      el("button", { class: "plain", onclick: tryDo(async () => {
        if (!await ask("Delete this profile?", `${p.name} and its ${plural(p.buildings.length, "location")} will be removed. Saved scans are kept.`, "Delete", "Keep it")) return;
        const r = await api("/api/profile/delete", { key });
        S.profiles = r.profiles; S.settings = r.settings; Object.assign(S, await api("/api/here")); if (inUse) fillProfile(); else { listProfiles(); drawHere(); } editing = S.settings.activeProfile; drawEdited(); say("Deleted the profile.");
      }) }, "Delete profile")));
  drawn("profile");
}

// The rules that come with the app. Only the name each one gives can be changed, so matching and order stay reliable.
const RULE_COLUMNS = [{ key: "field", label: "Look in", options: FIELDS }, { key: "contains", label: "For this text" }, { key: "type", label: "Then call it" }];
const filledRules = rules => rules.filter(r => r.contains || r.type);
function drawOwnRules() {
  if (!S.profiles[editing]) editing = S.settings.activeProfile;
  const key = editing, p = S.profiles[key];
  const rules = editor(RULE_COLUMNS, p.rules, "Add profile rule");
  ownRules = rules.read;
  fill($("#set-own"), el("h2", {}, "Profile rules"),
    el("p", { class: "muted" }, "Your own rules for one profile. They are checked first, before your global rules and the built-in rules."),
    el("div", { class: "row picker" }, el("label", { class: "field" }, "Profile", profilePicker())),
    inUseText(key),
    ...(p.problem ? [el("div", { class: "note" }, `The profile ${p.name} has a problem. Fix it under Profiles first.`)] : [rules.node,
      footer(el("button", { class: "primary", "data-save": "own", onclick: tryDo(async () => {
        // Sent with what was last saved, so changes on screen in Profiles stay unsaved.
        S.profiles = (await api("/api/profile/save", { key, profile: { ...S.profiles[key], rules: filledRules(rules.read()) } })).profiles;
        if (scan && scan.state !== "running") await openScan(scan.id, true);
        drawOwnRules(); say("Saved the profile rules.");
      }) }, "Save profile rules"))]));
  drawn("own");
}
function drawGlobal() {
  const rules = editor(RULE_COLUMNS, S.globalRules, "Add global rule");
  fill($("#set-global"), el("h2", {}, "Global rules"),
    el("p", { class: "muted" }, "Your own rules for every profile, including ones you add later. They are kept when the app is updated."),
    el("p", { class: "muted" }, "A profile's own device rules are checked first, then these, then the built-in rules."),
    rules.node,
    footer(el("button", { class: "primary", "data-save": "global", onclick: tryDo(async () => {
      S.globalRules = await api("/api/global-rules", { items: filledRules(rules.read()) });
      if (scan && scan.state !== "running") await openScan(scan.id, true);
      drawGlobal(); say("Saved the global rules.");
    }) }, "Save global rules")));
  drawn("global");
}
function drawRules() {
  const names = S.settings.typeNames || {};
  const only = r => r.profiles.length ? `. Only in ${r.profiles.map(k => S.profiles[k]?.name || k).join(", ")}` : "";
  // One name for each device type, with a line for every rule that leads to it.
  const types = new Map();
  S.builtInRules.forEach((r, i) => types.has(r.type) ? types.get(r.type).push({ ...r, place: i + 1 }) : types.set(r.type, [{ ...r, place: i + 1 }]));
  const rows = [...types].map(([original, group]) => {
    const r = { type: original, ids: group.map(x => x.id), text: group.map(x => [...x.words, x.where + only(x)].join(" ")).join(" ") };
    const input = el("input", { type: "text", maxlength: 100, "data-rule": r.ids[0], value: r.ids.map(id => names[id]).find(Boolean) || original, "aria-label": `Name for ${original}` });
    const back = el("button", { type: "button", class: "plain", onclick: () => { input.value = original; mark(); } }, "Use original");
    const was = el("div", { class: "muted" }, "Original: " + original);
    const mark = () => { back.hidden = was.hidden = !input.value.trim() || input.value.trim() === original; };
    input.addEventListener("input", mark); mark();
    const row = el("tbody", {}, group.map((x, i) => el("tr", {}, el("td", { class: "num" }, x.place), el("td", { class: "long" }, x.words.join(", ")), el("td", { class: "long" }, x.where + only(x)),
      i ? null : [el("td", { rowspan: group.length }, input, was), el("td", { rowspan: group.length }, back)])));
    return { row, input, r };
  });
  const none = el("p", { class: "empty", hidden: true }, "No built-in rules match this search.");
  const search = el("input", { type: "search", placeholder: "Search the built-in rules", "aria-label": "Search the built-in rules", oninput: () => {
    const words = search.value.toLowerCase().split(/\s+/).filter(Boolean);
    rows.forEach(({ row, input, r }) => { const text = [r.text, r.type, input.value].join(" ").toLowerCase(); row.hidden = !words.every(w => text.includes(w)); });
    none.hidden = rows.some(x => !x.row.hidden);
  } });
  fill($("#set-rules"), el("h2", {}, "Built-in rules"),
    el("p", { class: "muted" }, "Checked in the order of the numbers, and the first match decides the device type. Change what a device type is called here. Your changes apply to every profile and are kept when the app is updated."),
    el("p", { class: "muted" }, "To look for different text, add your own rule under Profile rules or Global rules. Your own rules are checked first."),
    el("div", { class: "toolbar" }, search),
    el("div", { class: "table-wrap edit rules" }, el("table", {}, el("thead", {}, el("tr", {}, ["Order", "Looks for", "Looks in", "Calls it", ""].map(t => el("th", {}, t)))), rows.map(x => x.row))), none,
    footer(el("button", { class: "primary", "data-save": "rules", onclick: tryDo(async () => {
      const kept = Object.fromEntries(Object.entries(names).filter(([id]) => !S.builtInRules.some(r => r.id === id)));
      for (const { input, r } of rows) { const name = input.value.trim(); if (name && name !== r.type) r.ids.forEach(id => kept[id] = name); }
      S.settings = await api("/api/settings", { typeNames: kept });
      if (scan && scan.state !== "running") await openScan(scan.id, true);
      const find = search.value; drawRules();
      if (find) { const box = $("#set-rules [type=search]"); box.value = find; box.dispatchEvent(new Event("input")); }
      say("Saved the device types.");
    }) }, "Save device types")));
  drawn("rules");
}

function drawVendors() {
  const v = S.vendors;
  const fixes = editor([{ key: "prefix", label: "MAC starts with", hint: "00-12-5F" }, { key: "vendor", label: "Manufacturer" }, { key: "type", label: "Device type (optional)" }],
    S.corrections.map(c => ({ ...c, prefix: macText(c.prefix) })), "Add correction");
  const update = el("button", { onclick: tryDo(async () => {
    update.disabled = true;
    const timer = setInterval(async () => { try { update.textContent = (await api("/api/vendor-status")).status || "Checking"; } catch { } }, 700);
    let plan;
    try { plan = await api("/api/vendors/preview", {}); }
    finally { clearInterval(timer); update.disabled = false; update.textContent = "Check for updates"; }
    previewVendors(plan);
  }) }, "Check for updates");
  const undo = v.canUndo && el("button", { class: "plain", onclick: tryDo(async () => {
    if (!await ask("Go back to the earlier list?", "This undoes your last manufacturer list update. Your corrections are not affected.", "Undo update")) return;
    S.vendors = await api("/api/vendors/undo", {});
    if (scan && scan.state !== "running") await openScan(scan.id, true);
    drawVendors(); say("Went back to the earlier list.");
  }) }, "Undo last update");
  $("#set-vendors").replaceChildren(el("h2", {}, "MAC manufacturers"), panel("IEEE list",
    el("p", {}, `${v.count.toLocaleString()} prefixes, dated ${v.date || "unknown"} (${v.source}).`),
    ...(oldList() ? [el("div", { class: "note" }, "This list is more than six months old, so newer devices may have no manufacturer. Choose Check for updates to get the latest one.")] : []),
    el("p", { class: "muted" }, "This downloads the full public list from IEEE and shows what would change. Nothing changes until you choose Apply. Your devices' MAC addresses are never sent anywhere."), el("div", { class: "row" }, update, undo || "")),
    panel("Your corrections", el("p", { class: "muted" }, "These win over the IEEE list and are kept when the list or the app is updated."), fixes.node),
    footer(el("button", { class: "primary", "data-save": "vendors", onclick: tryDo(async () => {
      S.corrections = await api("/api/corrections", { items: fixes.read() });
      if (scan && scan.state !== "running") await openScan(scan.id, true);
      drawVendors(); say("Saved your corrections.");
    }) }, "Save corrections")));
  drawn("vendors");
}

const SPEEDS = [["gentle", "Gentle: fewer addresses at once"], ["normal", "Normal"], ["thorough", "Thorough: wait longer and check again"]];
/* What each scan setting does and when to change it. Suggested numbers are added from the speed choices. */
const TIPS = {
  speed: "Fills in the settings below for you. Normal suits most networks. Use Gentle if scans strain the network or devices. Use Thorough if devices are missing. It is slower, mostly on networks this computer is not connected to.",
  workers: "How many addresses are asked at the same time. On your own network the app uses twice this number. Lower it if scans miss devices on slow Wi-Fi or strain the network. Raising it makes scans faster.",
  pingTimeout: "How long to wait for a reply to each ping, in milliseconds (1000 is one second). Raise it if devices on slow Wi-Fi or distant networks are missed.",
  pingAttempts: "How many times to ping an address before moving on. Raise it if devices show up in some scans and not in others.",
  tcpTimeout: "How long to wait for a device's ports to answer. Raise it if devices are found but their ports or web pages are missing.",
  fallbackTimeout: "Used only on networks this computer is not connected to. When an address ignores ping, the app tries a few common ports for this long. Raise it if devices there are missed.",
  webTimeout: "How long to wait for a device's web page, which often gives its model. Raise it if slow devices show no page title or model.",
  ports: "The ports checked on every device that is found. Open ports help identify a device. Add one if your equipment uses a port that is not listed. A longer list makes scans slower.",
  reservedWords: "Used by Compare with list. A row in your Excel list with one of these words is treated as reserved, so it is not reported as missing. Add any other words you use for this.",
  extraCheck: "Waits three seconds, then asks silent addresses once more. This helps most on networks this computer is not connected to, where it also tries more ports. Suggested: off, unless devices are missing. Thorough turns it on.",
  askDevices: "Helps find a device's name, maker and model. Suggested: on. Turn it off if you only want to find addresses and open ports.",
};
/* A small "?" that shows a tip on hover, on keyboard focus or when clicked. */
function tip(name, text) {
  const id = "tip-" + name, bubble = el("span", { class: "tip", id, role: "tooltip", hidden: true }, text);
  const hide = () => { bubble.hidden = true; };
  const show = () => {
    $$(".tip").forEach(t => t.hidden = true);
    bubble.hidden = false;
    const at = button.getBoundingClientRect(), size = bubble.getBoundingClientRect();
    bubble.style.left = Math.max(8, Math.min(at.left - 12, innerWidth - size.width - 8)) / scale() + "px";
    bubble.style.top = (at.bottom + size.height + 12 > innerHeight ? at.top - size.height - 6 : at.bottom + 6) / scale() + "px";
  };
  const button = el("button", { type: "button", class: "help", "aria-label": "About this setting", "aria-describedby": id,
    onclick: show, onfocus: show, onblur: hide, onmouseenter: show, onmouseleave: () => { if (document.activeElement !== button) hide(); },
    onkeydown: e => { if (e.key === "Escape" && !bubble.hidden) { e.preventDefault(); e.stopPropagation(); hide(); } } }, "?");
  return [button, bubble];
}
$("#settings-body").addEventListener("scroll", () => $$(".tip").forEach(t => t.hidden = true));

function drawScanSettings() {
  const s = S.settings, { original, speeds } = S.scanDefaults, box = $("#set-scan");
  const tipFor = k => TIPS[k] + (k in speeds.normal && k !== "extraCheck" ? ` Suggested: ${speeds.normal[k]} (Gentle ${speeds.gentle[k]}, Thorough ${speeds.thorough[k]}).` : "");
  const field = (k, label, node, style) => {
    node.id = "scan-" + k;
    return el("div", { class: "field", style }, el("span", { class: "with-tip" }, el("label", { for: node.id }, label), tip(k, tipFor(k))), node);
  };
  const text = (k, label) => field(k, label, el("input", { type: "text", "data-s": k, value: s[k] }));
  const number = (k, label) => field(k, label, el("input", { type: "text", inputmode: "numeric", "data-s": k, value: s[k], oninput: () => showSpeed() }));
  const check = (k, label) => el("div", { class: "check", style: "margin-top:12px" },
    el("input", { type: "checkbox", id: "scan-" + k, "data-s": k, checked: s[k], onchange: () => showSpeed() }), el("span", {}, el("label", { for: "scan-" + k }, label), " ", tip(k, tipFor(k))));
  const input = k => $(`[data-s=${k}]`, box);
  const read = k => input(k).type === "checkbox" ? input(k).checked : input(k).value.trim();
  const put = values => {
    for (const [k, v] of Object.entries(values)) input(k).type === "checkbox" ? input(k).checked = v : input(k).value = v;
    showSpeed(); markUnsaved();
  };
  const speed = el("select", { "data-pick": true, onchange: () => { if (speeds[speed.value]) put(speeds[speed.value]); } },
    SPEEDS.map(([v, t]) => el("option", { value: v }, t)), el("option", { value: "custom", disabled: true }, "Custom"));
  const showSpeed = () => {
    speed.value = SPEEDS.map(x => x[0]).find(n => Object.entries(speeds[n]).every(([k, v]) => String(read(k)) === String(v))) || "custom";
  };
  box.replaceChildren(el("h2", {}, "Scan settings"),
    panel("Speed", el("p", { class: "muted" }, "Pick a speed, or change the numbers yourself."),
      field("speed", "Scan speed", speed, "max-width:340px;margin-bottom:12px"),
      el("div", { class: "numbers" }, number("workers", "Addresses checked at once"), number("pingTimeout", "Ping wait (ms)"), number("pingAttempts", "Ping attempts"),
        number("tcpTimeout", "Port wait (ms)"), number("fallbackTimeout", "Quick port wait (ms)"), number("webTimeout", "Web page wait (ms)")),
      check("extraCheck", "Check silent addresses once more (slower)")),
    panel("What to ask devices", text("ports", "Ports to check"),
      check("askDevices", "Read the names and greetings devices offer (SSH, Telnet, PJLink, Bonjour, UPnP, Kasa, Tapo, UniFi, Google, Nest, Roku, Samsung and Vizio TVs, printers). The app never signs in or changes a device.")),
    panel("Your Excel list", text("reservedWords", "Words that mark a row in your list as reserved or not deployed")),
    footer(el("button", { class: "primary", "data-save": "scan", onclick: tryDo(async () => {
      S.settings = await api("/api/settings", Object.fromEntries($$("[data-s]", box).map(i => [i.dataset.s, read(i.dataset.s)])));
      drawScanSettings(); say("Saved the scan settings.");
    }) }, "Save scan settings"),
    el("button", { onclick: () => {
      put(original);
      say("Filled in the original scan settings. Your reserved words were not changed. Choose Save scan settings to keep them.");
    } }, "Reset to defaults")));
  showSpeed(); drawn("scan");
}

/* ---------- start ---------- */
$("#quit").onclick = tryDo(async () => {
  if (scan?.state === "running" && !await ask("Quit during a scan?", "The devices found so far will be saved.", "Quit")) return;
  await api("/api/quit", {});
  document.body.replaceChildren(el("main", {}, el("h1", {}, "Network Scanner has stopped"), el("p", {}, "You can close this tab. Use the .bat file to start it again.")));
  scan = null;
  window.close();  // browsers allow this for a tab the app opened; in any other, the message above stays
});
tryDo(async () => {
  S = await api("/api/state");
  $("#version").textContent = S.version;
  tabName = `${APP} ${S.version}`;
  document.title = tabName;
  fillProfile(); drawColumns(); openTab("scan");
  try {
    const restored = sessionStorage.getItem("restored");
    if (restored) { sessionStorage.removeItem("restored"); say(`Restored the backup from ${restored}.`); }
    const [wanted, got] = JSON.parse(sessionStorage.getItem("updated") || "[]");
    sessionStorage.removeItem("updated");
    if (wanted) wanted === got ? say(`Version ${got} is installed.`) : say(`Version ${wanted} could not be installed, so ${got} was put back. The black window says why.`, "error");
  } catch { }
  if (S.damaged.length) say(`The file with your ${S.damaged.join(" and ")} was damaged, so the app started without it. The damaged file is still in the data folder, with ".damaged" after its name. To get the information back, restore a backup under Settings, Backup.`, "error");
  checkAtStart();
  if (S.live) follow(S.live);
  else if (S.scans[0]) await openScan(S.scans[0].id);
})();
