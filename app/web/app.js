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
    method: "POST", headers: { "X-Ping-Sweep": "1", ...(extra || { "Content-Type": "application/json" }) },
    body: extra ? body : JSON.stringify(body)
  };
  let reply;
  try { reply = await fetch(path, options); }
  catch { throw new Error("The app is not answering. If its window was closed, start it again with the .bat file."); }
  const data = await reply.json();
  if (!reply.ok) throw new Error(data.error || "Something went wrong.");
  return data;
}
function say(text, kind = "ok") {
  const box = $("#message");
  box.className = kind; box.hidden = false;
  box.replaceChildren(el("span", {}, text), el("button", { class: "plain", "aria-label": "Dismiss", onclick: () => box.hidden = true }, "\u2715"));
  clearTimeout(say.timer);
  if (kind === "ok") say.timer = setTimeout(() => box.hidden = true, 6000);
}
const tryDo = work => async (...args) => { try { await work(...args); } catch (e) { say(e.message, "error"); } };
function ask(title, text, yes, no = "Cancel") {
  const box = $("#ask");
  return new Promise(done => {
    const end = value => { box.close(); done(value); };
    box.oncancel = () => done(false);
    box.replaceChildren(el("h2", {}, title), el("p", {}, text), el("div", { class: "buttons" },
      el("button", { onclick: () => end(false) }, no), el("button", { class: "primary", onclick: () => end(true) }, yes)));
    box.showModal();
  });
}
const ipNumber = ip => ip.split(".").reduce((n, part) => n * 256 + Number(part), 0);
const when = iso => iso ? new Date(iso).toLocaleString([], { dateStyle: "medium", timeStyle: "short" }) : "";
const plural = (n, one, many = one + "s") => `${n.toLocaleString()} ${n === 1 ? one : many}`;
const profile = () => S.profiles[S.settings.activeProfile] || Object.values(S.profiles)[0];
const macText = prefix => (prefix.match(/.{1,2}/g) || []).join("-");
async function copy(text, what) {
  try { await navigator.clipboard.writeText(text); say(`Copied ${what}.`); }
  catch { say("The browser did not allow copying.", "error"); }
}

/* ---------- tabs ---------- */
function openTab(name) {
  $$("nav button").forEach(b => b.setAttribute("aria-selected", b.dataset.tab === name));
  $$("main > section").forEach(s => s.hidden = s.id !== "tab-" + name);
  if (name === "compare") tryDo(showCompare)();
  if (name === "history") tryDo(showHistory)();
  if (name === "settings") showSettings();
}
$$("nav button").forEach(b => b.onclick = () => openTab(b.dataset.tab));

/* ---------- scan form ---------- */
const buildingOf = () => profile().buildings.find(b => "b:" + b.name === $("#building").value);
const kind = () => $("input[name=kind]:checked")?.value || "custom";

function fillProfile() {
  $("#profile").replaceChildren(...Object.entries(S.profiles).map(([k, p]) => el("option", { value: k }, p.name)));
  $("#profile").value = S.settings.activeProfile;
  const nets = S.adapters.map(a => el("option", { value: "n:" + a.network }, `This computer's network (${a.network})`));
  $("#building").replaceChildren(...profile().buildings.map(b => el("option", { value: "b:" + b.name }, b.name)),
    ...nets, el("option", { value: "custom" }, "Other addresses"));
  // Start on the building this computer is plugged into, when the profile knows it.
  const here = profile().buildings.find(b => S.adapters.some(a => overlaps(b.static, a) || overlaps(b.dhcp, a)));
  if (here) $("#building").value = "b:" + here.name;
  else if (!profile().buildings.length && nets.length) $("#building").value = nets[0].value;
  pickBuilding();
}
function overlaps(text, adapter) {
  return (text || "").split(/[,;\n]/).some(part => {
    const ip = part.trim().match(/^\d+\.\d+\.\d+\.\d+/);
    return ip && ipNumber(ip[0]) >= adapter.first && ipNumber(ip[0]) <= adapter.last;
  });
}
function pickBuilding() {
  const b = buildingOf();
  const allow = { static: !!b?.static, dhcp: !!b?.dhcp, both: !!(b?.static && b?.dhcp), custom: true };
  $$("input[name=kind]").forEach(i => i.disabled = !allow[i.value]);
  $(`input[name=kind][value=${allow.static ? "static" : allow.dhcp ? "dhcp" : "custom"}]`).checked = true;
  pickKind();
}
function pickKind() {
  const b = buildingOf(), v = $("#building").value, k = kind();
  if (b) $("#range").value = { static: b.static, dhcp: b.dhcp, both: `${b.static}, ${b.dhcp}`, custom: b.block || b.static }[k];
  else $("#range").value = v.startsWith("n:") ? v.slice(2) : "";
  checkRange();
}
let checkTimer;
function checkRange() {
  clearTimeout(checkTimer);
  checkTimer = setTimeout(async () => {
    const hint = $("#hint"), text = $("#range").value.trim(), b = buildingOf();
    hint.className = "hint wide";
    if (!text) { hint.textContent = "Type a network such as 10.40.8.0/24, or a range such as 10.40.8.10-10.40.8.254."; return; }
    try {
      const r = await api("/api/check?range=" + encodeURIComponent(text));
      if (text !== $("#range").value.trim()) return;
      const parts = [plural(r.total, "address", "addresses") + "."];
      if (r.connected === "yes") parts.push(`This computer is on this network (${r.adapterIp}), so MAC addresses are available.`);
      else {
        hint.classList.add("warn");
        parts.push(r.connected === "part" ? "This computer is on only part of this range. MAC addresses will be missing for the rest."
          : "This computer is not on this network, so MAC addresses and manufacturers will be missing. Connect to the building's network to get them.");
      }
      if (b && kind() === "custom" && b.block && text === b.block) parts.push("This whole block is taken from your old script and is not confirmed.");
      if (b && !b.dhcp) parts.push("Add this building's DHCP range in Settings to scan it by name.");
      hint.textContent = parts.join(" ");
    } catch (e) { hint.classList.add("warn"); hint.textContent = e.message; }
  }, 250);
}
$("#building").onchange = pickBuilding;
$$("input[name=kind]").forEach(i => i.onchange = pickKind);
$("#range").oninput = () => { $("input[name=kind][value=custom]").checked = true; checkRange(); };
$("#profile").onchange = tryDo(async e => {
  S.settings = await api("/api/settings", { activeProfile: e.target.value });
  fillProfile();
  if (!$("#tab-settings").hidden) showSettings();
});

$("#scan-form").onsubmit = tryDo(async e => {
  e.preventDefault();
  const b = buildingOf();
  const body = { range: $("#range").value, kind: kind(), building: b?.name || "", static: b?.static || "", dhcp: b?.dhcp || "",
    thorough: $("#thorough").checked, profileKey: S.settings.activeProfile };
  let reply = await api("/api/scan/start", body);
  if (reply.confirm) {
    const text = (reply.confirm.private ? "" : "Some of these are public internet addresses, not a private network. Only scan networks you are allowed to. ")
      + (reply.confirm.total > 4096 ? `This covers ${reply.confirm.total.toLocaleString()} addresses and may take several minutes.` : "");
    if (!await ask("Start this scan?", text, "Start scan")) return;
    reply = await api("/api/scan/start", { ...body, confirmed: true });
  }
  follow(reply.id);
});
$("#stop").onclick = tryDo(async () => { $("#stop").disabled = true; await api("/api/scan/stop", {}); });

/* ---------- live scan ---------- */
async function follow(id) {
  scan = { id, state: "running", hosts: new Map(), notes: [], meta: {}, previous: null };
  $("#start").disabled = true; $("#stop").disabled = false;
  $("#progress").hidden = $("#results").hidden = false; $("#start-here").hidden = true;
  $("#gone").hidden = true; $("#search").value = ""; fillShow();
  let since = 0, misses = 0;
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
      : `${r.described} of ${plural(r.found, "device")} described`;
    $("#bar").value = r.total ? 0.85 * r.checked / r.total + (looking ? 0 : 0.15 * (r.found ? r.described / r.found : 1)) : 0;
    if (r.hosts.length || r.removed.length || r.state !== "running") drawResults();
    if (r.state !== "running") {
      if (r.state === "error") say("The scan ended early: " + r.error, "error");
      await new Promise(d => setTimeout(d, 300));  // let the app save it
      await openScan(id, true);
      S.scans = (await api("/api/state")).scans;
      break;
    }
    await new Promise(d => setTimeout(d, 600));
  }
  $("#start").disabled = false; $("#progress").hidden = true;
}
async function openScan(id, quiet) {
  const r = await api("/api/scan/" + id);
  scan = { id, state: r.state, hosts: new Map(r.hosts.map(h => [h.ip, h])), notes: r.notes, meta: r, started: r.started, previous: r.previous };
  $("#results").hidden = false; $("#start-here").hidden = true;
  if (!quiet) $("#search").value = "";
  fillShow(); drawResults();
}

/* ---------- results table ---------- */
const COLUMNS = [
  ["ip", "IP address", true], ["mac", "MAC address", true], ["vendor", "Manufacturer", true], ["hostname", "Hostname", true],
  ["announced", "Announced name", true],
  ["type", "Device type", true], ["model", "Model", true], ["range", "Range", true], ["change", "Since last scan", true], ["web", "Web page", true],
  ["portNames", "Open ports", false], ["title", "Page title", false], ["server", "Web server", false], ["cert", "Certificate", false],
  ["banner", "Service greeting", false], ["foundBy", "Found by", false], ["ttl", "TTL", false], ["rtt", "Response (ms)", false]
];
const hidden = () => new Set(S.settings.hiddenColumns || COLUMNS.filter(c => !c[2]).map(c => c[0]));
const changeOf = h => scan.previous?.changes[h.ip] || "";
const valueOf = (h, key) => key === "change" ? changeOf(h) : h[key] ?? "";

function fillShow() {
  $("#show").replaceChildren(...[["", "All devices"], ["Static", "Static range"], ["DHCP", "DHCP range"], ["changed", "Changed since last scan"],
    ["unknown", "Unknown manufacturer"], ["web", "Has a web page"]]
    .filter(([v]) => v !== "changed" || scan?.previous).map(([v, t]) => el("option", { value: v }, t)));
}
function drawColumns() {
  const off = hidden();
  $("#columns > div").replaceChildren(...COLUMNS.map(([key, label]) => el("label", { class: "check" },
    el("input", { type: "checkbox", checked: !off.has(key), onchange: tryDo(async e => {
      const next = hidden();
      e.target.checked ? next.delete(key) : next.add(key);
      S.settings = await api("/api/settings", { hiddenColumns: [...next] });
      drawResults();
    }) }), label)));
}
function drawResults() {
  const place = scan.meta.building || "Scan", hosts = [...scan.hosts.values()];
  $("#result-title").textContent = `${place}: ${plural(hosts.length, "device")}`;
  const state = { done: "", running: "Scanning now", cancelled: "Stopped early", error: "Ended with an error" }[scan.state];
  $("#result-sub").textContent = [scan.meta.range, when(scan.started), state,
    scan.previous && `compared with ${when(scan.previous.started)}`].filter(Boolean).join("  \u00b7  ");
  $("#notes").replaceChildren(...scan.notes.map(n => el("div", { class: "note" }, n)));
  $("#to-compare").disabled = $("#export").inert = scan.state === "running";
  $$("#export a").forEach(a => a.href = `/api/export/${scan.id}/${a.dataset.export}`);

  const off = hidden(), cols = COLUMNS.filter(c => !off.has(c[0]) && (c[0] !== "change" || scan.previous));
  $("#hosts thead").replaceChildren(el("tr", {}, cols.map(([key, label]) => el("th", {
    "aria-sort": sort.key === key ? (sort.dir > 0 ? "ascending" : "descending") : undefined },
    el("button", { onclick: () => { sort = { key, dir: sort.key === key ? -sort.dir : 1 }; drawResults(); } },
      label + (sort.key === key ? (sort.dir > 0 ? " \u25B4" : " \u25BE") : ""))))));

  const words = $("#search").value.toLowerCase().split(/\s+/).filter(Boolean), show = $("#show").value;
  const rows = hosts.filter(h => {
    if ((show === "Static" || show === "DHCP") && h.range !== show) return false;
    if (show === "changed" && !changeOf(h)) return false;
    if (show === "unknown" && h.vendor && h.vendor !== "Unknown") return false;
    if (show === "web" && !h.web) return false;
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
  $("#gone").hidden = !gone.length;
  $("#gone summary").textContent = `${plural(gone.length, "device")} from the last scan did not answer this time`;
  $("#gone ul").replaceChildren(...gone.map(h => el("li", {}, [h.ip, h.mac, h.hostname, h.model || h.vendor].filter(Boolean).join("  \u00b7  "))));
}
function cell(h, key) {
  const v = valueOf(h, key);
  if (key === "ip") return el("td", { class: "num" }, el("button", { class: "plain", style: "padding:0", onclick: e => { e.stopPropagation(); showDevice(h); } }, h.ip), h.self ? el("div", { class: "muted" }, "This computer") : null);
  if (key === "range" && v) return el("td", {}, el("span", { class: "tag " + (v === "Static" ? "info" : "") }, v));
  if (key === "change" && v) return el("td", {}, el("span", { class: "tag warn-tag" }, v));
  if (key === "web" && v) return el("td", { class: "num" }, el("a", { href: v, target: "_blank", rel: "noreferrer noopener" }, "Open"));
  if (key === "type" && !h.complete && scan.state === "running") return el("td", { class: "muted" }, "Checking\u2026");
  return el("td", { class: ["mac", "ttl", "rtt"].includes(key) ? "num" : "long" }, String(v));
}
$("#search").oninput = $("#show").onchange = drawResults;
$("#to-compare").onclick = () => { compareId = scan.id; openTab("compare"); };
document.addEventListener("click", e => $$("details.menu[open]").forEach(d => { if (!d.contains(e.target) || e.target.closest("a")) d.open = false; }));

/* ---------- one device ---------- */
function showDevice(h) {
  const box = $("#device");
  const facts = [["MAC address", h.mac || "Not available"], ["Manufacturer", h.vendor], ["Hostname", h.hostname && `${h.hostname} (${h.nameSource})`],
    ["Device type", h.type + (h.typeWhy ? ` (${h.typeWhy})` : "")], ["Model", h.model], ["Range", h.range], ["Since last scan", changeOf(h)],
    ["Open ports", h.portNames || "None of the checked ports"], ["Page title", h.title], ["Web login name", h.realm], ["Web server", h.server],
    ["Certificate", h.cert], ["Service greeting", h.banner], ["PJLink", h.pjlink], ["Reported maker", h.maker], ["Announced name", h.announced], ["Announced services", h.services], ["Windows name", h.netbios],
    ["Found by", h.foundBy], ["Response", h.rtt === null ? "" : `${h.rtt} ms, TTL ${h.ttl}`], ["Problem", h.problem]];
  fill(box, el("h2", {}, h.ip),
    el("dl", {}, facts.filter(f => f[1]).flatMap(([k, v]) => [el("dt", {}, k), el("dd", {}, v)])),
    el("div", { class: "buttons" },
      h.mac && el("button", { onclick: () => { box.close(); correct(h); } }, "Correct the manufacturer"),
      h.mac && el("button", { onclick: () => copy(h.mac, "the MAC address") }, "Copy MAC"),
      h.web && el("button", { onclick: () => window.open(h.web, "_blank", "noopener,noreferrer") }, "Open web page"),
      el("button", { class: "primary", onclick: () => box.close() }, "Close")));
  box.showModal();
}
function correct(h) {
  const box = $("#ask"), hex = h.mac.replaceAll("-", "");
  const existing = S.corrections.find(c => hex.startsWith(c.prefix));
  const prefix = el("input", { type: "text", value: macText(existing?.prefix || hex.slice(0, 6)) });
  const vendor = el("input", { type: "text", value: existing?.vendor || "" }), type = el("input", { type: "text", value: existing?.type || "" });
  box.oncancel = null;
  box.replaceChildren(el("h2", {}, "Correct the manufacturer"),
    el("p", {}, "Every device whose MAC address starts with this prefix will use your name, in this scan and all others."),
    el("div", { class: "numbers" }, el("label", { class: "field" }, "MAC starts with", prefix), el("label", { class: "field" }, "Manufacturer", vendor),
      el("label", { class: "field" }, "Device type (optional)", type)),
    el("div", { class: "buttons" }, el("button", { onclick: () => box.close() }, "Cancel"), el("button", { class: "primary", onclick: async () => {
      try {
        const rest = S.corrections.filter(c => c !== existing);
        S.corrections = await api("/api/corrections", { items: [...rest, { prefix: prefix.value, vendor: vendor.value, type: type.value }] });
        box.close();
        if (scan.state !== "running") await openScan(scan.id, true);
        say("Saved your correction.");
      } catch (e) { alertIn(box, e.message); }
    } }, "Save")));
  box.showModal(); vendor.focus();
}
function alertIn(box, text) {
  $(".note", box)?.remove();
  $(".buttons", box).before(el("div", { class: "note", role: "alert", style: "margin-top:12px" }, text));
}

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
  const picker = el("select", { onchange: tryDo(async e => { compareId = e.target.value; await showCompare(); }) }, scans.map(s => el("option", { value: s.id }, `${s.building || s.range}, ${when(s.started)}`)));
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
        el("td", {}, i.detail ? el("div", {}, i.detail) : null, i.fills.map(f => el("div", {}, `${f.field}: `, el("strong", {}, f.found), " ", el("button", { class: "plain", style: "padding:0 4px", "aria-label": `Copy ${f.found}`, onclick: () => copy(f.found, f.found) }, "Copy"))))))))));
}
const lines = (...parts) => parts.filter(Boolean).map((p, i) => el("div", { class: i ? "muted" : "" }, p));

/* ---------- history ---------- */
async function showHistory() {
  S.scans = (await api("/api/state")).scans;
  const box = $("#history");
  if (!S.scans.length) return box.replaceChildren(el("p", { class: "empty" }, "Finished scans are saved here."));
  box.replaceChildren(el("div", { class: "table-wrap" }, el("table", {},
    el("thead", {}, el("tr", {}, ["When", "Building", "Range", "Devices", "Result", ""].map(t => el("th", {}, t)))),
    el("tbody", {}, S.scans.map(s => el("tr", {},
      el("td", { class: "num" }, when(s.started)), el("td", {}, s.building || "\u2014"), el("td", { class: "long" }, s.range), el("td", { class: "num" }, s.found),
      el("td", {}, { done: "Complete", cancelled: "Stopped early", error: "Ended with an error" }[s.state] || s.state),
      el("td", { class: "num" }, el("button", { onclick: tryDo(async () => {
        if (scan?.state === "running") return say("Wait for the current scan to finish first.", "error");
        await openScan(s.id); openTab("scan");
      }) }, "Open"), " ", el("button", { class: "plain", onclick: tryDo(async () => {
        if (!await ask("Delete this scan?", `${s.building || s.range}, ${when(s.started)}. This cannot be undone.`, "Delete", "Keep it")) return;
        await api("/api/scan/delete", { id: s.id }); showHistory();
      }) }, "Delete"))))))));
}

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
const FIELDS = [["any", "Anything"], ["vendor", "Manufacturer"], ["hostname", "Hostname"], ["title", "Page title"], ["server", "Web server"], ["cert", "Certificate"], ["banner", "Service greeting"], ["announced", "Announced name"], ["model", "Model"]];

function showSettings() {
  const p = profile(), key = S.settings.activeProfile;
  const name = el("input", { type: "text", value: p.name });
  const buildings = editor([{ key: "name", label: "Building" }, { key: "static", label: "Static range", hint: "10.40.8.0/24" }, { key: "dhcp", label: "DHCP range", hint: "Not entered" },
    { key: "block", label: "Whole block (for Custom)" }, { key: "note", label: "Note" }], p.buildings, "Add building");
  const rules = editor([{ key: "field", label: "Look in", options: FIELDS }, { key: "contains", label: "For this text" }, { key: "type", label: "Then call it" }], p.rules, "Add device rule");
  const store = async (saveKey, profileName) => {
    const r = await api("/api/profile/save", { key: saveKey, profile: { name: profileName, buildings: buildings.read(), rules: rules.read().filter(x => x.contains || x.type) } });
    S.profiles = r.profiles;
    S.settings = await api("/api/settings", { activeProfile: r.key });
    fillProfile(); showSettings();
  };
  fill($("#set-profile"), el("h2", {}, "Profile"), p.problem ? el("div", { class: "note" }, "This profile file has a problem: " + p.problem) : null,
    el("p", { class: "muted" }, "A profile holds one site's buildings and address ranges. Ranges can be a network (10.40.8.0/24), a span (10.40.9.0-10.40.15.254), or several separated by commas."),
    el("label", { class: "field", style: "max-width:340px" }, "Profile name", name), el("h3", {}, "Buildings"), buildings.node,
    el("h3", {}, "Device rules"), el("p", { class: "muted" }, "Your rules are checked before the built-in ones."), rules.node,
    el("div", { class: "row" }, el("button", { class: "primary", onclick: tryDo(async () => { await store(key, name.value); say("Saved the profile."); }) }, "Save profile"),
      el("button", { onclick: tryDo(async () => { await store("", name.value === p.name ? p.name + " copy" : name.value); say("Made a new profile. You are now editing it."); }) }, "Save as a new profile"),
      el("button", { class: "plain", onclick: tryDo(async () => {
        if (!await ask("Delete this profile?", `${p.name} and its ${plural(p.buildings.length, "building")} will be removed. Saved scans are kept.`, "Delete", "Keep it")) return;
        const r = await api("/api/profile/delete", { key });
        S.profiles = r.profiles; S.settings = r.settings; fillProfile(); showSettings();
      }) }, "Delete profile")));

  const v = S.vendors;
  const fixes = editor([{ key: "prefix", label: "MAC starts with", hint: "00-12-5F" }, { key: "vendor", label: "Manufacturer" }, { key: "type", label: "Device type (optional)" }],
    S.corrections.map(c => ({ ...c, prefix: macText(c.prefix) })), "Add correction");
  const update = el("button", { onclick: tryDo(async () => {
    update.disabled = true;
    const timer = setInterval(async () => { try { update.textContent = (await api("/api/vendor-status")).status || "Updating"; } catch { } }, 700);
    try {
      S.vendors = await api("/api/vendors/update", {});
      if (scan && scan.state !== "running") await openScan(scan.id, true);
      say(`Updated the manufacturer list: ${S.vendors.count.toLocaleString()} prefixes, ${S.vendors.added.toLocaleString()} new.`);
    } finally { clearInterval(timer); showSettings(); }
  }) }, "Update vendor list");
  $("#set-vendors").replaceChildren(el("h2", {}, "MAC manufacturers"),
    el("p", {}, `${v.count.toLocaleString()} prefixes, dated ${v.date || "unknown"} (${v.source}).`),
    el("p", { class: "muted" }, "Updating downloads the full public list from IEEE. Your devices' MAC addresses are never sent anywhere."), el("div", { class: "row" }, update),
    el("h3", {}, "Your corrections"), el("p", { class: "muted" }, "These win over the IEEE list and are kept when the list or the app is updated."), fixes.node,
    el("div", { class: "row" }, el("button", { class: "primary", onclick: tryDo(async () => {
      S.corrections = await api("/api/corrections", { items: fixes.read() });
      if (scan && scan.state !== "running") await openScan(scan.id, true);
      showSettings(); say("Saved your corrections.");
    }) }, "Save corrections")));

  const s = S.settings, number = (k, label) => el("label", { class: "field" }, label, el("input", { type: "text", inputmode: "numeric", "data-s": k, value: s[k] }));
  const box = $("#set-scan");
  box.replaceChildren(el("h2", {}, "Scan settings"),
    el("div", { class: "numbers" }, number("workers", "Addresses checked at once"), number("pingTimeout", "Ping wait (ms)"), number("pingAttempts", "Ping attempts"),
      number("tcpTimeout", "Port wait (ms)"), number("fallbackTimeout", "Quick port wait (ms)"), number("webTimeout", "Web page wait (ms)")),
    el("label", { class: "field", style: "margin-top:12px" }, "Ports to check", el("input", { type: "text", "data-s": "ports", value: s.ports })),
    el("label", { class: "field", style: "margin-top:12px" }, "Words that mark a row in your list as reserved or not deployed", el("input", { type: "text", "data-s": "reservedWords", value: s.reservedWords })),
    el("label", { class: "check", style: "margin-top:12px" }, el("input", { type: "checkbox", id: "ask-devices", checked: s.askDevices }), "Read the names and greetings devices offer (SSH, Telnet, PJLink, Bonjour, UPnP). The app never signs in or changes a device."),
    el("div", { class: "row" }, el("button", { class: "primary", onclick: tryDo(async () => {
      const body = Object.fromEntries($$("[data-s]", box).map(i => [i.dataset.s, i.value.trim()]));
      S.settings = await api("/api/settings", { ...body, askDevices: $("#ask-devices").checked });
      showSettings(); say("Saved the scan settings.");
    }) }, "Save scan settings")));
  $("#about").textContent = `Network Scanner ${S.version}. Your profiles, settings and scans are in ${S.dataFolder}`;
}

/* ---------- start ---------- */
$("#quit").onclick = tryDo(async () => {
  if (scan?.state === "running" && !await ask("Quit during a scan?", "The devices found so far will be saved.", "Quit")) return;
  await api("/api/quit", {});
  document.body.replaceChildren(el("main", {}, el("h1", {}, "Network Scanner has stopped"), el("p", {}, "You can close this tab. Use the .bat file to start it again.")));
  scan = null;
});
tryDo(async () => {
  S = await api("/api/state");
  fillProfile(); drawColumns(); openTab("scan");
  if (S.live) follow(S.live);
  else if (S.scans[0]) await openScan(S.scans[0].id);
})();
