/* Логика макета: адреса экранов, общее состояние, клики. Решение по дублю/вопросу меняет все экраны сразу. */
"use strict";

const $ = (sel, root = document) => root.querySelector(sel);
const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
const P = (id) => PROJECTS.find((p) => p.id === id);

const S = {
  route: { screen: "project", project: "les", tab: "conveyor", sub: "" },
  station: null,        // конвейер: выбранная станция ленты
  q: "",                // поиск вещи
  part: "",             // часть состава проекта в «Списке вещей»
  thing: null,          // выбранная вещь "вид/вещь"
  cell: null,           // выбранный шаг вещи "вид/вещь/шаг"
  take: null,           // выбранный дубль в панели шага
  answered: {},         // id вопроса → ответ
  postponed: {},        // ключ строки «Ждут меня» → срок
  stageAccepted: {},
  compare: null,        // сравнение дублей открыто прямо в решении
  frames: null,         // кадры проверки — прямо под проверками
  jobLog: null,
  runLog: null,
  taskSel: "t6",
  stageSel: null,
  inboxKind: "",
  inboxProject: "",
  duty: false,
  marks: true,
  openMb: null,
  comments: {},
  jobs: [
    { id: "j1", name: "Видео → движение: «У двери: открыть»", project: "les", st: "fail", why: "мало памяти видеокарты" },
    { id: "j2", name: "Кадры и проверка: «Бег», дубль 2", project: "les", st: "fail", why: "файл занят другой программой" },
    { id: "j3", name: "Видео → движение: «У двери: открыть»", project: "les", st: "run", pct: 40 },
  ],
  findings: [
    { id: "f1", text: "Skill «buildbible-task» у Claude Code устарел", act: "Обновить" },
    { id: "f2", text: "Skill «buildbible-task» у Codex устарел", act: "Обновить" },
  ],
  gpuFlag: false,
};

/* ---------- адреса: у каждого экрана свой ---------- */
function parseHash() {
  const h = location.hash.replace(/^#\/?/, "");
  const [path, query] = h.split("?");
  const parts = path.split("/").filter(Boolean);
  const qs = new URLSearchParams(query || "");
  document.body.classList.toggle("solo", qs.get("solo") === "1");
  if (parts[0] === "inbox") S.route = { screen: "inbox" };
  else if (parts[0] === "workshop") S.route = { screen: "workshop", step: decodeURIComponent(parts[1] || "") };
  else if (parts[0] === "tools") S.route = { screen: "machine-tools" };
  else if (parts[0] === "p" && P(parts[1])) {
    let tab = parts[2] || "conveyor", sub = parts[3] || "";
    if (tab === "tasks" && sub === "questions") { S.route = { screen: "inbox" }; S.inboxProject = parts[1]; return; }
    const old = OLD_TABS[`${tab}/${sub}`] || OLD_TABS[tab]; if (old) [tab, sub] = old;
    if (S.route.project !== parts[1]) { S.thing = null; S.cell = null; S.station = null; S.q = ""; S.part = ""; }
    S.route = { screen: "project", project: parts[1], tab, sub };
    if (qs.get("cell")) { S.cell = qs.get("cell"); S.thing = S.cell.split("/").slice(0, 2).join("/"); }
  }
}
function go(hash) { if (location.hash === hash) render(); else location.hash = hash; }
function projHash(tab, sub) { return `#/p/${S.route.project || "les"}/${tab}${sub ? "/" + sub : ""}`; }
window.addEventListener("hashchange", () => { S.openMb = null; closePop(); parseHash(); render(); });

/* ---------- счёт: всё из одного состояния ---------- */
function cellOf(pid, kid, tid, i) {
  const k = CONVEYOR[pid].find((x) => x.id === kid); const t = k.things.find((x) => x.id === tid);
  return { k, t, v: t.cells[i], step: k.steps[i] };
}
function openQuestions(pid) { return QUESTIONS.filter((q) => (!pid || q.project === pid) && !S.answered[q.id]); }
function stageWaits(pid) { return STAGE_WAITS.filter((s) => (!pid || s.project === pid) && !S.stageAccepted[s.project]); }
function decisionCells(pid) {
  const out = [];
  for (const k of CONVEYOR[pid] || []) for (const t of k.things) {
    t.cells.forEach((v, i) => { if (v === "wait" || v === "old") out.push({ k, t, i, kind: v === "wait" ? "take" : "old", cell: `${k.id}/${t.id}/${i}` }); });
    if (stationOf(t) === "product") { const i = t.cells.length - 1; out.push({ k, t, i, kind: "game", cell: `${k.id}/${t.id}/${i}` }); }
  }
  return out;
}
function waitsFor(pid) {
  const n = { take: 0, q: 0, stage: 0, old: 0, game: 0, fail: 0, all: 0 };
  for (const i of inboxItems()) if (i.p.id === pid && !S.postponed[i.key]) { n[i.kind]++; n.all++; }
  n.takes = n.take; n.qs = n.q; n.st = n.stage;
  return n;
}
function inboxItems() {
  const items = [];
  for (const p of PROJECTS) {
    for (const w of decisionCells(p.id)) {
      const d = DETAILS[`${p.id}/${w.cell}`], step = w.k.steps[w.i], next = w.i + 1 < w.k.steps.length ? `${w.t.name} · ${w.k.steps[w.i + 1]}` : "публикация вещи";
      if (w.kind === "take") items.push({ key: `take:${p.id}/${w.cell}`, kind: "take", p, title: `${w.t.name} · ${step}`, sub: d ? d.wants : "Ждёт приёмки результата.",
        since: d ? "сегодня" : "вчера", blocks: next, cell: w.cell });
      else if (w.kind === "old") items.push({ key: `old:${p.id}/${w.cell}`, kind: "old", p, title: `${w.t.name} · ${step}`,
        sub: STALE_WHY[p.id] || "Вышла новая версия входа.", since: "вчера", blocks: next, cell: w.cell });
      else items.push({ key: `game:${p.id}/${w.cell}`, kind: "game", p, title: `${w.t.name} · проверить в сборке`,
        sub: BUILDS[p.id] ? `Все шаги приняты. Посмотри в сборке №${BUILDS[p.id].n}.` : "Все шаги приняты. Посмотри в продукте.", since: "вчера", blocks: "публикация вещи", cell: w.cell });
    }
    for (const q of openQuestions(p.id)) items.push({ key: `q:${q.id}`, kind: "q", p, title: q.text, sub: `Спрашивает ${q.from}`,
      since: q.since, blocks: q.blocks, q });
    for (const s of stageWaits(p.id)) items.push({ key: `st:${p.id}`, kind: "stage", p, title: s.text, sub: "Приёмка этапа", since: "вчера", blocks: "следующий этап" });
  }
  for (const j of S.jobs.filter((j) => j.st === "fail")) items.push({ key: `job:${j.id}`, kind: "fail", p: P(j.project), title: j.name,
    sub: `Упало: ${j.why}`, since: "сегодня 07:40", blocks: "", job: j });
  return items;
}
// Всё решается в одном месте — в «Ждут меня». Остальные экраны только ведут туда.
function goInbox(pid) { S.inboxProject = pid || ""; S.inboxKind = ""; S.inboxSel = null; S.inboxGrid = false; go("#/inbox"); }
function goDecide(pid, cell) {
  const it = inboxItems().find((i) => i.p.id === pid && i.cell === cell);
  S.inboxProject = ""; S.inboxGrid = false; S.inboxSel = it ? it.key : null; S.inboxKind = it && S.postponed[it.key] ? "later" : ""; go("#/inbox");
}
function goKey(key) { S.inboxProject = ""; S.inboxGrid = false; S.inboxKind = S.postponed[key] ? "later" : ""; S.inboxSel = key; go("#/inbox"); }
function inboxCount() { return inboxItems().filter((i) => !S.postponed[i.key]).length; }

/* ---------- отрисовка ---------- */
function render() {
  document.body.classList.toggle("marks", S.marks);
  renderHeader(); renderMb(); renderSide();
  const m = $("#main");
  if (S.route.screen === "inbox") { m.innerHTML = inboxScreen(); const on = m.querySelector(".inbox-row.on"); if (on) on.scrollIntoView({ block: "nearest" }); }
  else if (S.route.screen === "machine-tools") m.innerHTML = machineToolsScreen();
  else if (S.route.screen === "workshop") m.innerHTML = workshopScreen();
  else m.innerHTML = projectScreen();
  renderMockPill();
}

function renderHeader() {
  const cur = S.route.project || "les";
  $("#hdr").innerHTML = `
    <div class="brand"><h1>BuildBible Studio</h1><span class="brand-badge">Autonomous Core v0.2</span></div>
    <div class="hdr-mid">
      <select class="project-select" onchange="go('#/p/'+this.value+'/conveyor')">
        ${PROJECTS.map((p) => `<option value="${p.id}" ${p.id === cur ? "selected" : ""}>${esc(p.name)}</option>`).join("")}
      </select>
      <button title="Обновить" onclick="render()">↻</button>
      <button class="duty ${S.duty ? "on" : ""}" onclick="S.duty=!S.duty;render()" title="Агент просыпается сам и смотрит, что изменилось">
        ○ <b>Дежурство</b> ${S.duty ? "вкл" : "выкл"}</button>
    </div>
    <div class="hdr-right">
      <button onclick="modal('Снимок', snapshotBody())">Снимок</button>
      <button class="primary" onclick="modal('Новый проект', newProjectBody())">+ Новый проект</button>
    </div>`;
}

/* ---------- полоса компьютера: вид прежний, каждая ячейка открывается ---------- */
const MB_CELLS = ["status", "gpu", "ram", "disk", "jobs", "agents", "services", "findings"];
function renderMb() {
  const fails = S.jobs.filter((j) => j.st === "fail").length, runs = S.jobs.filter((j) => j.st === "run").length;
  const cell = (id, label, value, extra = "", cls = "") =>
    `<button class="mb-cell ${cls} ${S.openMb === id ? "open" : ""}" onclick="toggleMb('${id}', this)" data-mb="${id}">
      <span class="mb-label">${label}</span><span class="mb-value">${value}</span>${extra}</button>`;
  const busy = true;
  $("#mb").innerHTML =
    cell("status", "Компьютер", `<b>занят</b> <span class="mut">· ComfyUI на видеокарте</span>`, "", `mb-status ${busy ? "busy" : ""}`) +
    cell("gpu", "Видеокарта, занято", "11 из 16 ГБ", `<span class="mb-meter"><span class="mb-fill warm" style="width:69%"></span></span>`) +
    cell("ram", "Память, занято", "42 из 64 ГБ", `<span class="mb-meter"><span class="mb-fill" style="width:66%"></span></span>`) +
    cell("disk", "Диск D:", "свободно 78 ГБ", `<span class="mb-meter"><span class="mb-fill warm" style="width:84%"></span></span>`) +
    cell("jobs", "Задания", fails ? `<span class="stopc">${fails} упали</span>${runs ? ` · ${runs} идёт` : ""}` : `${runs} идёт`) +
    cell("agents", "Агенты", S.noAI ? `<span class="mut">выключены</span>` : `<span class="mb-dot on"></span>Claude Code <span class="mb-dot on" style="margin-left:8px"></span>Codex <span class="mut">ещё 5</span><span class="mb-caret">▾</span>`) +
    cell("services", "Службы", `1 из 21<span class="mb-caret">▾</span>`) +
    (S.findings.length ? cell("findings", "Замечания", `<b class="sig">${S.findings.length}</b>`) : "") +
    `<span class="mb-gap"></span><button class="mb-stop" onclick="modal('Остановить всё', stopAllBody())">Остановить всё</button>` +
    (S.openMb ? `<div class="mb-panel" id="mbp">${mbPanel(S.openMb)}</div>` : "");
  if (S.openMb) {
    const btn = $(`[data-mb="${S.openMb}"]`), pnl = $("#mbp");
    if (btn && pnl) { const r = btn.getBoundingClientRect(); pnl.style.left = Math.max(8, Math.min(r.left, window.innerWidth - pnl.offsetWidth - 12)) + "px"; pnl.style.top = (r.bottom + 6) + "px"; }
  }
}
function toggleMb(id) { S.openMb = S.openMb === id ? null : id; renderMb(); }
document.addEventListener("click", (e) => {
  if (!document.contains(e.target)) return;   // кнопка уже перерисована своим же кликом
  if (S.openMb && !e.target.closest(".mb")) { S.openMb = null; renderMb(); }
  if (!e.target.closest(".pop") && !e.target.closest("[data-pop]")) closePop();
});

function mbPanel(id) {
  const row = (name, small, acts = "") => `<div class="prow"><div>${name}${small ? `<small>${small}</small>` : ""}</div><div class="acts">${acts}</div></div>`;
  const meter = (pct, cls = "") => `<div class="bar"><i class="${cls}" style="width:${pct}%"></i></div>`;
  switch (id) {
    case "status": return `<h4>Компьютер занят</h4>
      <div class="mut small">«Свободен» — только когда видеокарту никто не держит: ни задания, ни агенты, ни сторонние программы.</div>
      ${row("ComfyUI держит 7,9 ГБ видеокарты", "сторонняя программа · модель загружена 40 мин назад, генераций нет 25 мин", `<button class="sm" onclick="this.textContent='Выгружено';this.disabled=true">Выгрузить модели</button>`)}
      ${row("Claude работает", "«Арки леса» · инвентарь: тесты · лёгкая работа", `<button class="sm" onclick="go('#/p/les/agents')">Открыть</button>`)}
      ${row("Задание «Видео → движение»", "идёт, 40% · ждёт видеокарту", `<button class="sm" onclick="toggleMb('jobs')">Задания</button>`)}`;
    case "gpu": return `<h4>Видеокарта <span class="mut small">11 из 16 ГБ</span></h4>
      ${row("ComfyUI", "сторонняя программа · 7,9 ГБ" + meter(49, "ext"), `<button class="sm" onclick="this.textContent='Выгружено';this.disabled=true">Выгрузить</button>`)}
      ${row("Blender", "сторонняя программа · 2,1 ГБ" + meter(13, "ext"), "")}
      ${row("Видео → движение (задание BuildBible)", "ждёт 6 ГБ свободных" + meter(0), `<button class="sm" onclick="toggleMb('jobs')">К заданию</button>`)}
      ${row("Браузер, система", "1,0 ГБ" + meter(6), "")}
      <div class="prow"><div>Сказать агентам: видеокарта занята<small>агенты не запускают тяжёлые генерации, пока флажок стоит</small></div>
        <div class="acts"><button class="sm ${S.gpuFlag ? "warn" : ""}" onclick="S.gpuFlag=!S.gpuFlag;renderMb()">${S.gpuFlag ? "✓ Сказано" : "Сказать"}</button></div></div>`;
    case "ram": return `<h4>Память <span class="mut small">42 из 64 ГБ</span></h4>
      ${row("Blender", "14,2 ГБ" + meter(22), "")}${row("ComfyUI", "9,8 ГБ" + meter(15), "")}${row("Браузер", "6,1 ГБ" + meter(10), "")}
      ${row("Студия и службы BuildBible", "1,2 ГБ" + meter(2), "")}${row("Прочее", "10,7 ГБ" + meter(17), "")}`;
    case "disk": return `<h4>Диск D: <span class="mut small">свободно 78 ГБ из 480</span></h4>
      ${row("Кэши моделей", "210 ГБ", `<button class="sm" onclick="go('#/p/les/cleanup')">Уборка</button>`)}
      ${row("Рендеры и дубли проектов", "96 ГБ · из них отклонённых дублей 31 ГБ", `<button class="sm" onclick="go('#/p/les/cleanup')">Уборка</button>`)}
      ${row("Сборки игр", "40 ГБ", "")}`;
    case "jobs": return `<h4>Задания</h4>
      ${S.jobs.map((j) => row(`${j.st === "fail" ? '<span class="stopc">✕</span>' : j.st === "run" ? "▶" : '<span class="okc">✓</span>'} ${esc(j.name)}`,
        (j.st === "fail" ? `упало: ${esc(j.why)}` : j.st === "run" ? `идёт · ${j.pct}%` + meter(j.pct) : "готово") + (S.jobLog === j.id ? jobLog() : ""),
        j.st === "fail" ? `<button class="sm" onclick="S.openMb=null;goKey('job:${j.id}')">В «Ждут меня»</button><button class="sm" onclick="S.jobLog=S.jobLog==='${j.id}'?null:'${j.id}';renderMb()">Журнал</button>`
          : j.st === "run" ? `<button class="sm bad" onclick="cancelJob('${j.id}')">Отменить</button>` : "")).join("")}
      <div class="mut small" style="margin-top:6px">Сегодня готово 5 · <a onclick="go('#/p/les/timeline')">все в таймлайне</a></div>`;
    case "agents": return `<h4>Агенты</h4>
      ${row('<span class="mb-dot on"></span>Claude Code', "работает · «Арки леса» · Инвентарь · Тесты", `<button class="sm" onclick="go('#/p/les/agents')">Запуск</button>`)}
      ${row('<span class="mb-dot on"></span>Codex', "работает · «Арки леса» · Враги: поведение · Код", `<button class="sm" onclick="go('#/p/les/agents')">Запуск</button>`)}
      ${row('<span class="mb-dot off"></span>Неон', "не подключён", `<button class="sm">Подключить</button>`)}
      ${row('<span class="mb-dot off"></span>ещё 4', "не подключены", "")}`;
    case "services": return `<h4>Службы <span class="mut small">1 из 21 запущена</span></h4>
      ${row('<span class="mb-dot on"></span>ComfyUI', "порт 8188 · запущена", `<button class="sm bad">Остановить</button>`)}
      ${row('<span class="mb-dot off"></span>Ателье одежды', "выключена", `<button class="sm" onclick="this.textContent='Запускается…'">Запустить</button>`)}
      ${row('<span class="mb-dot off"></span>Сервер кадров', "выключена", `<button class="sm" onclick="this.textContent='Запускается…'">Запустить</button>`)}
      <div class="mut small" style="margin-top:6px">ещё 18 выключены · <a>показать все</a></div>`;
    case "findings": return `<h4>Замечания</h4>
      ${S.findings.map((f) => row(esc(f.text), "найдено при запуске Студии", `<button class="sm" onclick="fixFinding('${f.id}')">${f.act}</button>`)).join("")}`;
  }
  return "";
}
function retryJob(id) { const j = S.jobs.find((x) => x.id === id); j.st = "run"; j.pct = 0; S.inboxSel = null; S.inboxDone = "Задание запущено снова."; render(); }
function cancelJob(id) { S.jobs = S.jobs.filter((x) => x.id !== id); render(); }
function fixFinding(id) { S.findings = S.findings.filter((x) => x.id !== id); if (!S.findings.length) S.openMb = null; render(); }

/* ---------- левое меню ---------- */
let sideFilter = "";
function renderSide() {
  const n = inboxCount();
  const cur = S.route.screen === "project" ? S.route.project : "";
  const projs = PROJECTS.filter((p) => !sideFilter || p.name.toLowerCase().includes(sideFilter.toLowerCase()));
  $("#side").innerHTML = `
    <div class="it inbox ${S.route.screen === "inbox" ? "cur" : ""}" onclick="go('#/inbox')" data-mark="одна очередь решений">
      <span class="nm">Ждут меня</span><span class="badge">${n}</span></div>
    <div class="daily" data-mark="работа открытого проекта — сразу под «Ждут меня»">
      <div class="dh">${esc(P(S.route.project || "les").name)}</div>
      ${["Просмотр и оценка", "Анимация персонажа", "Сжать видео"].map((n) => `<div class="it" onclick="modal('${n}', reviewNote('${n}'))"><span class="nm">● ${n}</span></div>`).join("")}</div>
    <div class="h" style="cursor:default">Мои проекты</div>
    <input placeholder="Найти проект ( / )" value="${esc(sideFilter)}" oninput="sideFilter=this.value;renderSide();this.focus();this.setSelectionRange(this.value.length,this.value.length)">
    ${projs.map((p) => { const w = waitsFor(p.id).all; return `
      <div class="it ${p.id === cur ? "cur" : ""}" onclick="go('#/p/${p.id}/conveyor')">
        ${avatar(p)}<span class="nm">${esc(p.name)}</span>${w ? `<span class="badge">${w}</span>` : ""}</div>`; }).join("")}
    <div class="h" onclick="this.nextElementSibling.hidden=!this.nextElementSibling.hidden">Инструменты <span>▾</span></div>
    <div>
      <div class="it ${S.route.screen === "machine-tools" ? "cur" : ""}" onclick="go('#/tools')"><span class="nm">Все инструменты машины</span><span class="badge grey">41</span></div>
      <div class="it"><span class="nm mut">Встроенные</span></div><div class="it"><span class="nm mut">Готовые</span></div>
    </div>
    <div class="h" onclick="this.nextElementSibling.hidden=!this.nextElementSibling.hidden">Будущие экраны <span>▾</span></div>
    <div><div class="it"><span class="nm dim">Уборка по всем проектам</span></div><div class="it"><span class="nm dim">Память агентов</span></div>
      <div class="it"><span class="nm dim">Разведка инструментов</span></div></div>
    <div class="h" onclick="this.nextElementSibling.hidden=!this.nextElementSibling.hidden">Прежние экраны <span>▸</span></div>
    <div hidden><div class="it"><span class="nm dim">Производство (старое)</span></div><div class="it"><span class="nm dim">Обзор (старый)</span></div></div>`;
}
function avatar(p, size = 22) {
  return p.img ? `<span class="av" style="width:${size}px;height:${size}px;background-image:url('${p.img}'),linear-gradient(${p.color},${p.color})"></span>`
    : `<span class="av" style="width:${size}px;height:${size}px;background:${p.color}">${esc(p.name[0])}</span>`;
}

/* ---------- страница проекта ---------- */
const TABS = [
  ["conveyor", "Конвейер", "было «Производство»"], ["path", "Путь проекта", ""], ["timeline", "Таймлайн", ""], ["tasks", "Задачи", ""],
  ["agents", "Агенты", ""], ["docs", "Документы", ""], ["files", "Рабочие файлы", ""], ["cleanup", "Уборка", ""], ["tools", "Инструменты", ""],
];
// Старые адреса ведут туда же
const OLD_TABS = { overview: ["path", ""], production: ["conveyor", ""], "path/timeline": ["timeline", ""], "files/docs": ["docs", ""],
  "files/cleanup": ["cleanup", ""], "tasks/runs": ["agents", ""] };
function projectScreen() {
  const p = P(S.route.project), tab = S.route.tab;
  const w = waitsFor(p.id);
  const tname = (TABS.find((t) => t[0] === tab) || [])[1] || "";
  return `
    <div class="solo-head">${avatar(p, 28)}<b style="font-size:18px">${esc(p.name)} · ${esc(tname)}</b>
      <button class="sm" onclick="location.hash=location.hash.replace(/[?&]solo=1/,'');window.focus()">← в Студию</button></div>
    ${plaque(p, w)}
    <div class="tabs">
      ${TABS.map(([id, name, mark]) => `<span class="tab ${tab === id ? "on" : ""}" onclick="S.cell=null;S.thing=null;go(projHash('${id}'))" ${mark ? `data-mark="${mark}"` : ""}>
        ${id === "cleanup" ? `<span class="stub">○</span> ` : ""}${name}</span>`).join("")}
      <button class="sm solo-btn" title="Открыть этот экран отдельной вкладкой на весь экран" onclick="openSolo()" data-mark="экран — отдельной вкладкой">⤢ Отдельно</button>
    </div>
    <div id="tabbody">${tabBody(p, tab)}</div>`;
}
function openSolo() { const h = location.hash || projHash("conveyor"); window.open(location.pathname + h + (h.includes("?") ? "&" : "?") + "solo=1", "_blank"); }

function plaque(p, w) {
  const route = ROUTES[p.kind], st = route[p.stage];
  return `<div class="plaque" data-mark="V-94: плашка в одну строку">
    <div class="pic" style="background-image:url('${p.img || ""}'),linear-gradient(135deg,${p.color},#15283a)"></div>
    <div class="pname">${esc(p.name)}</div>
    <div class="pf" onclick="go(projHash('path'))"><span class="l">Этап</span>${esc(st)}</div>
    <div class="pf" onclick="goInbox('${p.id}')" title="Решения этого проекта — в «Ждут меня»">
      <span class="l">Ждут тебя</span>${w.all ? `<b class="sig">${w.all}</b><span class="sig">${[w.take && plural(w.take, "дубль", "дубля", "дублей"), w.q && plural(w.q, "вопрос", "вопроса", "вопросов"), w.old && `${w.old} устар.`, w.game && `${w.game} в сборке`, w.stage && "этап", w.fail && `${w.fail} упало`].filter(Boolean).join(" · ")}</span>` : `<span class="okc">ничего</span>`}</div>
    ${S.noAI ? `<div class="pf"><span class="l">Сейчас</span><span class="mut">агенты выключены</span></div>` : ""}${p.agentNow && !S.noAI ? `<div class="pf now" title="${esc(p.agentNow.who)}: ${esc(p.agentNow.what)}" onclick="go(projHash('agents'))"><span class="l">Сейчас</span><span class="agent-now">${esc(p.agentNow.who)}: ${esc(p.agentNow.what)}</span></div>` : ""}
    <div class="pf" onclick="go(projHash('tasks'))" title="в работе · ждут · не начаты"><span class="l">Работа</span>${p.work[0]} · ${p.work[1]} · ${p.work[2]}</div>
    <div class="btns">
      <button data-pop onclick="popFiles(this)">Файлы ▾</button>
      <button onclick="modal('Подключить агента', connectBody())">Подключить агента</button>
      <button data-pop onclick="popMore(this)" title="Ещё">⋯</button>
    </div></div>`;
}
function plural(n, a, b, c) { const m = n % 10, mm = n % 100; return `${n} ${m === 1 && mm !== 11 ? a : m >= 2 && m <= 4 && (mm < 10 || mm >= 20) ? b : c}`; }

function tabBody(p, tab) {
  switch (tab) {
    case "conveyor": return conveyorTab(p);
    case "path": return pathTab(p);
    case "timeline": return timelineTab(p);
    case "tasks": return tasksTab(p);
    case "agents": return agentsTab(p);
    case "docs": return docsTab(p);
    case "files": return filesTab(p);
    case "cleanup": return cleanupTab(p);
    case "tools": return toolsTab(p);
  }
  return "";
}
/* ---------- конвейер: восемь механизмов ----------
   Вещь сама стоит на станции по состоянию своих шагов. Решение по дублю двигает её по ленте. */
const STATIONS = [
  ["list", "Список вещей", "механизм 1"],
  ["work", "В работе", ""],
  ["checks", "Автопроверки", "механизм 4"],
  ["review", "Ждут тебя", "механизм 5"],
  ["product", "В продукте", "механизм 6"],
  ["published", "Опубликовано", "механизм 2"],
  ["release", "Выпуск", "механизм 8"],
];
function thingsOf(pid) { return (CONVEYOR[pid] || []).flatMap((k) => k.things.map((t) => ({ k, t, key: `${k.id}/${t.id}` }))); }
function stationOf(t) {
  const c = t.cells, last = c.length - 1;
  if (c.includes("old")) return "stale";
  if (c.includes("wait")) return "review";
  if (t.chk) return "checks";
  if (c.every((v) => v === "no")) return "new";
  if (c.slice(0, last).every((v) => v === "ok" || v === "skip")) return c[last] === "ok" || c[last] === "skip" ? "published" : c[last] === "no" ? "product" : "work";
  return "work";
}
const LIVE = (v) => v === "wait" || v === "old" || v === "redo" || v === "chk" || v.startsWith("work:") || v.startsWith("job:");
function curStep(t) {
  let i = t.cells.findIndex(LIVE);
  if (i < 0 && t.chk) i = t.chk.step;
  if (i < 0) i = t.cells.findIndex((v) => v === "no");
  return i < 0 ? t.cells.length - 1 : i;
}
function verOf(pid, key, t) { return VERS[`${pid}/${key}`] || (stationOf(t) === "published" || stationOf(t) === "product" ? 1 : 0); }
function thingLine(pid, k, t) {
  const i = curStep(t), v = t.cells[i], st = k.steps[i];
  if (v === "wait") return `<span class="sig">ждёт тебя · ${esc(st)}</span>`;
  if (v === "old") return `<span class="oldc">устарело · ${esc(st)}</span>`;
  if (v === "redo") return `<span class="stopc">переделать · ${esc(st)}</span>`;
  if (t.chk) return `<span class="${t.chk.st === "bad" ? "stopc" : "linkc"}">${esc(t.chk.text)}</span>`;
  if (v.startsWith("work:")) return `<span class="linkc">${esc(v.slice(5))} · ${esc(st)}</span>`;
  if (v.startsWith("job:")) return `<span class="linkc">задание ${v.slice(4)}% · ${esc(st)}</span>`;
  const s = stationOf(t);
  if (s === "published") return `<span class="mut">v${verOf(pid, `${k.id}/${t.id}`, t)} · не меняется</span>`;
  if (s === "product") return `<span>проверить: ${esc(st)}</span>`;
  if (s === "new") return `<span class="mut">не начато</span>`;
  return `<span class="mut">дальше: ${esc(st)}</span>`;
}
function stationCount(pid, id) {
  const all = thingsOf(pid);
  if (id === "list") return all.length;
  if (id === "release") return (RELEASES[pid] || []).length ? RELEASES[pid][0].v : "—";
  return all.filter((x) => stationOf(x.t) === id).length;
}
function conveyorTab(p) {
  const all = thingsOf(p.id);
  const n = (id) => all.filter((x) => stationOf(x.t) === id).length;
  if (!S.station) S.station = "list";
  const crit = CRITERIA[p.id] || [], route = ROUTES[p.kind];
  const unmet = crit.filter((c) => !c[1]);
  const sub = { list: `${n("new")} не начаты`, work: "люди, агенты, задания", checks: n("checks") ? `${all.filter((x) => x.t.chk && x.t.chk.st === "bad").length} не прошли` : "чисто",
    review: "решение — в самой вещи", product: BUILDS[p.id] ? `сборка №${BUILDS[p.id].n}${PLAYTESTS[p.id] ? ` · проба №${PLAYTESTS[p.id][0].n}` : ""}` : "проверка в продукте", published: "версии не меняются",
    release: RELEASES[p.id] && RELEASES[p.id][0] ? `${RELEASES[p.id][0].places.length} места` : "ещё не было" };
  const lbl = STATION_LABEL[p.kind] || {};
  const belt = STATIONS.map(([id, name0, mark], ix) => { const name = lbl[id] || name0; return `${ix ? '<span class="arr">→</span>' : ""}
    <div class="stn2 ${S.station === id ? "on" : ""} ${id === "review" && n("review") ? "hot" : ""}" onclick="pickStation('${id}')" ${mark ? `data-mark="${mark}"` : ""}>
      <div class="nm">${name}</div><b>${stationCount(p.id, id)}</b><div class="sb">${sub[id]}</div></div>`; }).join("");
  const stale = n("stale");
  const back = stale ? `<div class="back ${S.station === "stale" ? "on" : ""}" onclick="pickStation('stale')" data-mark="механизм 3: устаревание">
      <span class="oldc">↺ Вернулись на доделку: ${stale}</span><span class="mut">${esc((STALE_WHY[p.id] || "Вышла новая версия того, на что они опираются."))}</span><span class="go">показать</span></div>` : "";
  const mile = crit.length ? `<div class="mile" data-mark="механизм 7: веха с критериями" onclick="go(projHash('path'))">
      <span class="l">Веха</span><b>${esc(route[p.stage])}</b><span class="${unmet.length ? "" : "okc"}">${crit.length - unmet.length} из ${crit.length} критериев</span>
      ${unmet.length ? `<span class="mut">не хватает: ${esc(unmet.map((c) => c[0]).join("; "))}</span>` : ""}<span class="go">путь проекта →</span></div>` : "";
  if (S.thing) return thingPage(p, S.thing);
  return `${mile}<div class="belt">${belt}</div>${back}${(S.station === "list" ? compositionRow(p) : "") + stationBody(p, S.station)}`;
}
function pickStation(id) {
  S.station = id; S.thing = null; S.cell = null; history.replaceState(null, "", projHash("conveyor")); rerenderTab();
}
function pickThing(key) {
  S.thingDone = null;
  const [kid, tid] = key.split("/"); const k = CONVEYOR[S.route.project].find((x) => x.id === kid); const t = k.things.find((x) => x.id === tid);
  S.thing = key; S.cell = `${key}/${curStep(t)}`; S.take = null; S.redoOpen = false;
  history.replaceState(null, "", projHash("conveyor") + "?cell=" + S.cell); rerenderTab();
}
function pickCell(key) {
  S.cell = key; S.thing = key.split("/").slice(0, 2).join("/"); S.take = null; S.redoOpen = false;
  history.replaceState(null, "", projHash("conveyor") + "?cell=" + key); rerenderTab();
}
function compositionRow(p) {
  const comp = COMPOSITION[p.kind]; if (!comp) return "";
  const partOf = (k) => k.part || "";
  const done = (xs) => xs.filter((x) => stationOf(x.t) === "published").length;
  return comp ? `<div class="comp" data-mark="из чего состоит ${esc(p.kind)}"><div class="comp-h">Из чего состоит ${esc(p.kind)}</div>${comp.map(([pid, name, note], ix) => {
        const st = pid.startsWith("@") ? pid.slice(1) : null;
        const xs = st ? [] : thingsOf(p.id).filter((x) => partOf(x.k) === pid);
        const val = st === "product" ? (BUILDS[p.id] ? `№${BUILDS[p.id].n}` : "—") : st === "playtest" ? (PLAYTESTS[p.id] ? `${PLAYTESTS[p.id][0].notes.length} замеч.` : "—")
          : st === "release" ? ((RELEASES[p.id] || [])[0] || {}).v || "—" : `${done(xs)} из ${xs.length}`;
        const on = st ? `pickStation('${st === "playtest" ? "product" : st}')` : `S.part=S.part==='${pid}'?'':'${pid}';rerenderTab()`;
        return `<div class="cp ${S.part === pid ? "on" : ""} ${st ? "st" : ""}" onclick="${on}"><div class="nm">${ix + 1}. ${esc(name)}</div><b>${esc(val)}</b><div class="sb">${esc(note)}</div></div>`; }).join("")}</div>` : "";
}
function thingCard(p, x) {
  const img = THING_IMG[`${p.id}/${x.key}`];
  return `<div class="tc ${S.thing === x.key ? "on" : ""}" onclick="pickThing('${x.key}')">
    <div class="th" style="${img ? `background-image:url('${img}')` : ""}">${img ? "" : esc(x.k.name[0])}</div>
    <div class="tx"><div class="n">${esc(x.t.name)} ${x.t.ai ? '<span class="ai" title="сделано ИИ">ИИ</span>' : ""}${x.t.tmp ? ' <span class="tmp" title="временное">врем.</span>' : ""}</div>
      <div class="small mut">${esc(x.k.name)}</div><div class="small">${thingLine(p.id, x.k, x.t)}</div></div></div>`;
}
function stationBody(p, id) {
  let list = thingsOf(p.id);
  if (S.q) list = list.filter((x) => x.t.name.toLowerCase().includes(S.q.toLowerCase()));
  const cards = (xs) => xs.length ? `<div class="things">${xs.map((x) => thingCard(p, x)).join("")}</div>` : `<div class="empty">Здесь сейчас пусто.</div>`;
  const head = (title, note, extra = "") => `<div class="sthead"><h3>${title}</h3><span class="mut small">${note}</span><span style="margin-left:auto"></span>${extra}</div>`;
  if (id === "list") {
    const comp = COMPOSITION[p.kind];
    let kinds = CONVEYOR[p.id] || [];
    const partOf = (k) => k.part || "";
    if (S.part) kinds = kinds.filter((k) => partOf(k) === S.part);
    let lastPart = null;
    return head("Список вещей", comp ? "Вещи по частям, как на плитках выше. Нажми плитку — останется одна часть." : "Всё, что должно быть в проекте. От этого списка начинается работа." + (S.part ? ` <a onclick="S.part='';rerenderTab()">показать все части</a>` : ""),
      `<input placeholder="Найти вещь" value="${esc(S.q)}" oninput="S.q=this.value;rerenderTab(true)" style="width:180px" id="cvq">
       <button onclick="modal('Вещи из замысла', fromIdeaBody())">Из замысла</button><button onclick="modal('Новая вещь', newThingBody())">+ Вещь</button>`) +
      kinds.map((k) => { const xs = list.filter((x) => x.k === k);
        const ph = comp && partOf(k) !== lastPart ? `<div class="parth">${esc((comp.find((c) => c[0] === partOf(k)) || [, ""])[1])}</div>` : ""; lastPart = partOf(k);
        return xs.length ? `${ph}<div class="kindh">${esc(k.name)} <span class="mut small">${xs.length} · шаги: ${esc(k.steps.join(" → "))}</span></div>${cards(xs)}` : ""; }).join("");
  }
  if (id === "release") {
    const rs = RELEASES[p.id] || [], pub = list.filter((x) => stationOf(x.t) === "published").length;
    return head("Выпуск", "Опубликованная версия уходит в несколько мест, у каждого свой экспорт и свои проверки.") +
      `<div class="panel rel next"><div class="row"><b>Следующий выпуск ${rs[0] ? "v0." + (+rs[0].v.split(".")[1] + 1) : "v0.1"}</b><span class="mut">готово к выпуску: ${pub} опубликованных вещей</span>
        <button class="primary sm" onclick="modal('Собрать выпуск', publishBody())">Собрать выпуск</button></div></div>` +
      (rs.length ? rs.map((r) => `<div class="panel rel"><div class="row"><b>${r.v}</b><span class="mut">${r.date} · ${r.n} вещей</span></div>
        ${r.places.map(([pl, what]) => `<div class="row small"><span>→ ${esc(pl)}</span><span class="mut">${esc(what)}</span></div>`).join("")}</div>`).join("")
        : `<div class="empty">Выпусков ещё не было.</div>`);
  }
  const xs = list.filter((x) => stationOf(x.t) === id);
  if (id === "stale") return head("Вернулись на доделку", esc(STALE_WHY[p.id] || "Вышла новая версия входа.") + " Открой вещь — решение в ней.",
    `<button onclick="goInbox('${p.id}')">По очереди →</button>`) + cards(xs);
  if (id === "review") return head("Ждут тебя", "Открой вещь — принять или вернуть можно прямо в ней.",
    `<button onclick="goInbox('${p.id}')">По очереди в «Ждут меня» →</button>`) + cards(xs);
  if (id === "product") { const b = BUILDS[p.id];
    return head((STATION_LABEL[p.kind] || {}).product || "В продукте", "Вещь не готова, пока её не увидели там, где она будет жить и пока её не попробовали люди.") +
      (b ? `<div class="panel rel"><div class="row"><b>Сборка №${b.n}</b><span class="mut">${b.when} · <span class="okc">${b.st}</span> · ${b.note}</span>
        <span><button class="sm" onclick="this.textContent='Открыто'">Открыть сборку</button> <button class="sm" onclick="this.textContent='Собирается…';this.disabled=true">Собрать заново</button></span></div></div>` : "") +
      (PLAYTESTS[p.id] || []).map((t) => `<div class="panel rel" data-mark="проба игроками"><div class="row"><b>Проба игроками №${t.n}</b><span class="mut">${esc(t.when)} · ${esc(t.who)}</span>
        <button class="sm" onclick="this.textContent='Назначено';this.disabled=true">Назначить следующую</button></div>
        ${t.notes.map(([n, key]) => `<div class="row small"><span>${esc(n)}</span><a onclick="pickThing('${key}')">к вещи →</a></div>`).join("")}</div>`).join("") +
      `<div class="sthead"><span class="kindh" style="margin:0">Ждут проверки в сборке</span><span style="margin-left:auto"></span><button onclick="goInbox('${p.id}')">По очереди →</button></div>` + cards(xs); }
  const notes = { work: ["В работе", "Шаги, которые сейчас делают люди, агенты и задания."],
    checks: ["Автопроверки", "Машина проверяет дубль раньше тебя. Не прошёл — цикл ИИ останавливается, тебе он не приходит."],
    published: ["Опубликовано", "Утверждённая версия больше не меняется. Исправление — новая версия."] }[id];
  return head(notes[0], notes[1]) + cards(xs);
}
function thingPage(p, key) {
  const [kid, tid] = key.split("/"); const k = (CONVEYOR[p.id] || []).find((x) => x.id === kid); const t = k && k.things.find((x) => x.id === tid);
  if (!t) { S.thing = null; return stationBody(p, S.station); }
  const si = S.cell && S.cell.startsWith(key + "/") ? +S.cell.split("/")[2] : curStep(t);
  const ver = verOf(p.id, key, t), deps = DEPS[`${p.id}/${key}`] || [], st = stationOf(t);
  const lbl = STATION_LABEL[p.kind] || {};
  const stName = { new: "не начато", stale: "вернулась на доделку", ...Object.fromEntries(STATIONS.map((s) => [s[0], (lbl[s[0]] || s[1]).toLowerCase()])) }[st];
  const backName = (STATIONS.find((s) => s[0] === S.station) || [, "Список вещей"])[1];
  const chain = k.steps.map((s, i) => { const v = t.cells[i]; const c = v === "ok" ? "ok" : v === "skip" ? "skip" : v === "no" ? "no" : v.split(":")[0];
    return `<span class="sp ${c} ${i === si ? "on" : ""}" onclick="pickCell('${key}/${i}')" title="${esc(s)}">${esc(s)}</span>`; }).join('<span class="ar">›</span>');
  const depRows = deps.map(([dk, dn, dv]) => { const cur = VERS[`${p.id}/${dk}`] || 1;
    return `<div class="row"><a onclick="pickThing('${dk}')">${esc(dn)} v${dv}</a>${dv < cur ? `<span class="oldc">вышла v${cur} — устарело</span>` : `<span class="mut">свежая</span>`}</div>`; }).join("");
  const rel = (RELEASES[p.id] || [])[0];
  const done = S.thingDone ? `<div class="done-line"><span class="okc">${esc(S.thingDone.text)}</span>${S.thingDone.next
      ? `<a onclick="pickCell('${S.thingDone.next.cell}')">Дальше: ${esc(S.thingDone.next.title)} →</a>` : `<span class="mut">в этом проекте больше ничего не ждёт</span>`}</div>` : "";
  return `<div class="thingpage" data-mark="вещь открывается вместо шапки конвейера; решение — прямо здесь">
    <div class="tp-h"><a onclick="pickStation(S.station)">← Конвейер · ${esc(lbl[S.station] || backName)}</a>
      <h2>${esc(t.name)} ${t.ai ? '<span class="ai">ИИ</span>' : ""}${t.tmp ? ' <span class="tmp">врем.</span>' : ""}</h2><span class="mut">${esc(k.name)} · сейчас: ${esc(stName)}</span></div>
    ${done}<div class="chain big">${chain}</div>
    <div class="tp-grid"><div>${stepPanel(p, `${key}/${si}`, "thing")}</div>
      <div class="tp-side">
        ${t.chk ? `<h5>Автопроверки</h5><div class="row"><span>${esc(t.chk.text)}</span>${t.chk.st === "bad" ? `<a onclick="toggleFrames('${key}/${si}')">кадры</a>` : '<span class="linkc">идут</span>'}</div>
          <div class="small mut">${esc(t.chk.note)}</div>` : ""}
        <h5>Версии</h5><div class="row"><span>${ver ? `опубликована <b>v${ver}</b> · не меняется` : `<span class="mut">ещё не публиковалась: публикуется, когда пройдены все шаги</span>`}</span>${ver > 1 ? `<span class="mut small">${Array.from({ length: ver - 1 }, (_, j) => "v" + (j + 1)).join(" · ")} в истории</span>` : ""}</div>
        ${depRows ? `<h5>Опирается на</h5>${depRows}` : ""}
        ${st === "published" && rel ? `<h5>Выпущено</h5><div class="row"><span>${rel.v}</span><span class="mut small">${rel.places.map((x) => x[0]).join(", ")}</span></div>` : ""}
        <h5>Задачи вещи</h5><div class="row"><a onclick="go(projHash('tasks'))">открыть задачи</a><span></span></div>
      </div></div></div>`;
}
function rerenderTab(keepFocus) {
  const p = P(S.route.project); $("#tabbody").innerHTML = tabBody(p, S.route.tab);
  renderSide(); const pl = $(".plaque"); if (pl) pl.outerHTML = plaque(p, waitsFor(p.id));
  if (keepFocus) { const q = $("#cvq"); if (q) { q.focus(); q.setSelectionRange(q.value.length, q.value.length); } }
}
/* ---------- панель шага ---------- */
function detailFor(pid, key, k, t, i, v) {
  const d = DETAILS[`${pid}/${key}`];
  if (d) return d;
  const st = k.steps[i];
  const base = { takes: [], checks: [], input: i ? `${k.steps[i - 1]} ✓` : "Замысел ✓", consumers: i + 1 < k.steps.length ? [`шаг «${k.steps[i + 1]}»`] : ["выпуск"] };
  if (v === "ok") return { ...base, changed: "Принято.", wants: "", takes: [{ n: 1, state: "acc", by: "—" }] };
  if (v === "no") return { ...base, changed: "Не начато.", wants: "", none: true };
  if (v === "skip") return { ...base, changed: "Шаг пропущен для этой вещи.", wants: "", none: true };
  if (v.startsWith("work:")) return { ...base, changed: `Делает ${v.slice(5)}.`, wants: "", working: v.slice(5) };
  if (v.startsWith("job:")) return { ...base, changed: `Идёт задание, ${v.slice(4)}%.`, wants: "", working: "задание" };
  if (v === "chk") return { ...base, changed: t.chk ? `Дубль на автопроверке: ${t.chk.text}.` : "Дубль на автопроверке.", wants: "", takes: [{ n: 1, state: "cur", by: t.ai ? "ИИ" : "—", img: k.id === "anim" && t.chk && t.chk.st === "bad" ? "img/run1.jpg" : "" }] };
  if (v === "old") return { ...base, changed: "Устарело: вышла новая версия входа.", wants: "Перепроверить.", stale: true, takes: [{ n: 1, state: "cur", by: "—" }] };
  if (v === "redo") return { ...base, changed: "Дубль отклонён.", wants: "Переделать по замечанию.", redo: true, takes: [{ n: 1, state: "rej", by: "—" }] };
  return { ...base, changed: "Готов дубль.", wants: "Ждёт приёмки.", takes: [{ n: 1, state: "cur", by: "—" }] };
}
function refresh() { if (S.route.screen === "project") rerenderTab(); else render(); }
function nextAfter(text) {
  // На странице вещи после решения — строка итога и следующее, что ждёт тебя в этом проекте.
  if (S.route.screen !== "project") return;
  const nx = inboxItems().find((i) => i.p.id === S.route.project && i.cell && !S.postponed[i.key]);
  S.thingDone = { text, next: nx ? { cell: nx.cell, title: nx.title } : null };
}
function stepPanel(p, key, where = "inbox") {
  // Решение (👍/👎, устарело, проверка в сборке) — одно, хранится у шага. Кнопки стоят там, где шаг открыт:
  // на странице вещи, в «Ждут меня» (очередь открывает тот же шаг) и в «Просмотре и оценке».
  const [kid, tid, si] = key.split("/"); const i = +si;
  const { k, t, v, step } = cellOf(p.id, kid, tid, i);
  const d = detailFor(p.id, key, k, t, i, v);
  const takes = d.takes || [];
  const curTake = takes.find((x) => x.n === S.take) || takes.find((x) => x.state === "cur") || takes[takes.length - 1];
  const ways = (WAYS[step] || WAYS["*"]).filter(([w]) => !S.noAI || !w.startsWith("Поручить"));
  const accepted = v === "ok";
  const prevTake = takes.find((x) => x !== curTake);
  const blocked = (d.checks || []).find((c) => c[1] === "bad");
  const A = `'${key}', '${p.id}'`;
  const inProduct = i === k.steps.length - 1 && v === "no" && t.cells.slice(0, i).every((x) => x === "ok" || x === "skip");
  const pending = v === "wait" || v === "old" || inProduct;
  const pic = (x) => `<div class="prev">${x.img ? `<img src="${x.img}" alt="" onerror="this.remove()">` : lookHtml(x, kid) || `<span>превью дубля ${x.n}</span>`}${x.video ? `<span class="play">▶ 0:01 / 0:02</span>` : ""}</div>`;
  const comparing = S.compare === key && prevTake;
  const view = curTake ? (comparing ? `<div class="cmp">${[prevTake, curTake].map((x) => `<div><div class="mut small" style="margin-bottom:4px">дубль ${x.n} ${x.state === "rej" ? "· отклонён" : x.state === "cur" ? "· новый" : ""}</div>${pic(x)}</div>`).join("")}</div>
      <div class="gate" style="justify-content:center"><button class="sm">⏮</button><button class="sm">▶ Оба с одного кадра</button><button class="sm">⏭</button></div>` : pic(curTake)) : "";
  let gate = "";
  if (inProduct) {
    const b = BUILDS[p.id];
    gate = `<div class="small mut">Все шаги приняты. Посмотри вещь там, где она будет жить${b ? ` — в сборке №${b.n} (${esc(b.when)})` : ""}.</div>
      <div class="gate"><button onclick="this.textContent='Открыто в сборке'">Открыть в сборке</button>
        <button class="primary" onclick="inGame(${A}, true)">👍 В продукте всё хорошо</button><button class="bad" onclick="inGame(${A}, false)">👎 В продукте не так</button></div>`;
  } else if (v === "wait") {
    gate = `<div class="gate">
        <button class="primary" ${blocked ? `disabled title="Не пройдена обязательная проверка"` : ""} onclick="decide(${A}, true)">👍 Принять дубль ${curTake ? curTake.n : ""}</button>
        <button class="bad" onclick="S.redoOpen=!S.redoOpen;refresh()">👎 На доработку</button>
      </div>${blocked ? `<div class="small stopc" style="margin-top:4px">Принять нельзя: «${esc(blocked[0])}» — ${esc(blocked[2])}</div>` : ""}
      <div class="redo-box ${S.redoOpen ? "on" : ""}">
        <div class="kinds"><span class="chip on" onclick="pickKind(this)">техника</span><span class="chip" onclick="pickKind(this)">вкус</span><span class="chip" onclick="pickKind(this)">в игре</span></div>
        <textarea id="redoText" placeholder="Что исправить"></textarea>
        <div class="gate"><button class="bad" onclick="decide(${A}, false)">Отправить на доработку</button></div>
      </div>`;
  } else if (v === "old") {
    gate = `<div class="gate" data-mark="три выхода из «устарело»">
        <button class="primary" onclick="restale(${A}, 'check')">Перепроверить</button>
        <button onclick="restale(${A}, 'redo')">Переделать на новом входе</button>
        <button onclick="restale(${A}, 'keep')">Оставить на прежнем</button></div>`;
  }
  const checks = (d.checks || []).map(([n, st, note]) => `<div class="row"><span>${esc(n)}</span><span class="r ${st === "ok" ? "okc" : st === "bad" ? "stopc" : "sig"}">
      ${st !== "ok" && curTake && curTake.img ? `<a onclick="toggleFrames('${key}')">${esc(note)}</a>` : `<span class="${st === "ok" ? "mut " : ""}small">${esc(note)}</span>`}</span></div>`).join("");
  const frames = S.frames === key ? `<div class="frames">${[12, 13, 14, 15, 16, 17].map((f, ix) => `<div class="${ix === 2 || ix === 3 ? "badf" : ""}">
      <img src="img/run2.jpg" alt="" onerror="this.remove()"><span>кадр ${f}${ix === 2 || ix === 3 ? " · здесь" : ""}</span></div>`).join("")}</div>
      <div class="small mut">Подсвечены кадры, где проверка нашла замечание.</div>` : "";
  const okN = (d.checks || []).filter((c) => c[1] === "ok").length;
  const cm = (DETAILS[`${p.id}/${key}`] ? [{ who: "автопроверка", text: `${okN} из ${(d.checks || []).length} пройдено.` }] : []).concat(S.comments[key] || []);
  return `<div class="step">
    <div class="hd"><div class="path">${where === "inbox" ? `${esc(p.name)} · ${esc(k.name)} · ${esc(t.name)}` : "Шаг"}</div>
      <div class="ttl">${esc(step)}${curTake ? ` · дубль ${curTake.n}` : ""} ${t.ai && where === "inbox" ? '<span class="ai">ИИ</span>' : ""}
        ${where === "inbox" ? `<button class="sm x" onclick="S.thing='${kid}/${tid}';S.cell='${key}';go('#/p/${p.id}/conveyor?cell=${key}')">Вещь целиком</button>` : ""}</div>
      <div class="small mut">${inProduct ? "Все шаги приняты, осталось посмотреть в сборке." : esc(d.changed)}</div>
      ${d.wants && v !== "ok" && pending ? `<div class="wants">${esc(d.wants)}</div>` : ""}
    </div>
    ${inProduct ? (gate ? `<div class="sec">${gate}</div>` : "") : d.none ? `<div class="sec"><h5>Начать шаг</h5>${ways.map(([w, a]) => `<div class="row"><span>${esc(w)}</span><button class="sm" onclick="startWay(this, ${A})">${a}</button></div>`).join("")}</div>`
      : `<div class="sec">${d.working ? `<div class="row"><span class="agent-now">Делает ${esc(d.working)}</span><button class="sm" onclick="go('#/p/${p.id}/agents')">Агенты</button></div>` : ""}
        ${view}
        ${takes.length > 1 ? `<div class="takes">${takes.map((x) => `<div class="take ${x === curTake ? "on" : ""} ${x.state === "rej" ? "rej" : ""}" onclick="S.take=${x.n};refresh()">
          <div class="t">${x.img ? `<img src="${x.img}" alt="" onerror="this.remove()">` : `<span class="lk-mini">${LOOK_NAME[x.look || LOOK_BY_KIND[kid]] || ""}</span>`}</div>дубль ${x.n}${x.state === "rej" ? " ✕" : ""}</div>`).join("")}
          ${prevTake ? `<button class="sm" style="align-self:center" onclick="S.compare=S.compare==='${key}'?null:'${key}';refresh()">${comparing ? "Один дубль" : `Сравнить с дублем ${prevTake.n}`}</button>` : ""}</div>` : ""}
        ${curTake && curTake.note ? `<div class="small mut" style="margin-top:6px">${esc(curTake.note)}</div>` : ""}
        ${gate}</div>
      ${checks ? `<div class="sec"><h5>Автопроверки <span>${okN} из ${d.checks.length} пройдено</span></h5>${checks}${frames}</div>` : ""}
      ${curTake ? `<div class="sec"><h5>Комментарии</h5>${cm.map((c) => `<div class="cmt"><b>${esc(c.who)}</b> ${esc(c.text)}</div>`).join("") || '<div class="mut small">Пока нет.</div>'}
        <div class="row" style="gap:6px"><input id="cm-${key.replace(/\//g, "-")}" placeholder="Комментарий к дублю" style="flex:1"><button class="sm" onclick="addComment('${key}')">Добавить</button></div></div>` : ""}
      <div class="sec"><h5>${accepted ? "Переделать заново" : "Ещё дубль"} <a onclick="openWorkshop('${esc(step)}')">мастерская — отдельной вкладкой ↗</a></h5>
        ${ways.map(([w, a]) => `<div class="row"><span>${esc(w)}</span><button class="sm" onclick="startWay(this, ${A})">${a}</button></div>`).join("")}</div>`}
    <div class="sec"><details ${d.stale ? "open" : ""}><summary>Вход, кто сделал, кому уходит</summary>
      <div class="small" style="margin-top:6px"><div class="row"><span class="mut">Вход</span><span>${esc(d.input)}</span></div>
      <div class="row"><span class="mut">Кто сделал</span><span>${esc(curTake ? curTake.by : "—")}</span></div>
      <div class="row"><span class="mut">Уходит в</span><span>${(d.consumers || []).map(esc).join(", ")}</span></div></div></details></div>
  </div>`;
}
const LOOK_NAME = { play: "проба", map: "карта", ui: "экран", code: "код", wave: "звук", text: "текст" };
function lookHtml(x, kid) {
  // Дубль, который не картинка: проба игроками, карта уровня, экран, код, звук, текст
  const look = x.look || LOOK_BY_KIND[kid];
  if (look === "play") { const of = x.of || 4; const rows = x.rows || [["Понятно, что делать", 3], ["Интересно", 3]];
    return `<div class="lk lk-play"><div class="lk-h">Проба игроками · ${of} игрока</div>${rows.map(([q, n]) => `<div class="lk-r"><span>${esc(q)}</span>
      <span class="lk-bar"><i class="${n / of < .6 ? "lo" : ""}" style="width:${Math.max(n / of * 100, 2)}%"></i></span><b>${n} из ${of}</b></div>`).join("")}</div>`; }
  if (look === "map") { const pts = [[34, 60], [62, 38], [98, 52], [128, 30]].slice(0, x.marks ?? 0);
    const trees = [[20, 20], [50, 78], [80, 18], [112, 74], [140, 60], [26, 44], [90, 80], [146, 16]];
    return `<div class="lk lk-map"><svg viewBox="0 0 160 90" preserveAspectRatio="xMidYMid meet">
      ${trees.map(([a, b]) => `<circle cx="${a}" cy="${b}" r="7" fill="#1f4a35"/>`).join("")}
      <polyline points="8,70 34,60 62,38 98,52 128,30 152,22" fill="none" stroke="#c9b98a" stroke-width="5" stroke-linecap="round" stroke-linejoin="round"/>
      <circle cx="8" cy="70" r="3" fill="#8cc4ef"/><rect x="148" y="17" width="8" height="10" fill="#e6c46a"/>
      ${pts.map(([a, b]) => `<circle cx="${a}" cy="${b}" r="6" fill="none" stroke="#ea6a52" stroke-width="2"/>`).join("")}</svg>
      <div class="lk-cap">карта прохода бота${pts.length ? ` · <span class="stopc">${pts.length} застревания</span>` : ""}</div></div>`; }
  if (look === "ui") { const items = x.items || ["Кнопка", "Кнопка"];
    return `<div class="lk lk-ui ${x.small ? "small" : ""}"><div class="lk-title">АРКИ ЛЕСА</div>${items.map((t) => `<div class="lk-btn">${esc(t)}</div>`).join("")}</div>`; }
  if (look === "code") { const lines = x.lines || [[" ", "…"]];
    return `<div class="lk lk-code"><div class="lk-h">${esc(x.files || "изменения кода")}</div><pre>${lines.map(([m, l]) => `<span class="${m === "+" ? "add" : m === "-" ? "del" : ""}">${m} ${esc(l)}</span>`).join("\n")}</pre></div>`; }
  if (look === "wave") { const bars = Array.from({ length: 64 }, (_, i) => 6 + Math.abs(Math.sin(i * 0.37 + x.n) * 22 + Math.sin(i * 1.7) * 8) * (i > 40 ? 1.4 : 1));
    return `<div class="lk lk-wave"><svg viewBox="0 0 256 80" preserveAspectRatio="none">${bars.map((h, i) => `<rect x="${i * 4}" y="${40 - h / 2}" width="2.5" height="${h}" fill="${i > 40 ? "#f2a93b" : "#8cc4ef"}"/>`).join("")}</svg>
      <div class="lk-cap">покой · <span class="sig">бой с 1:20</span></div></div>`; }
  if (look === "text") return `<div class="lk lk-text">${esc(x.text || "Текст шага")}</div>`;
  return "";
}
function toggleFrames(key) { S.frames = S.frames === key ? null : key; refresh(); }
function addComment(key) { const el = document.getElementById("cm-" + key.replace(/\//g, "-")); if (!el || !el.value) return;
  S.comments[key] = (S.comments[key] || []).concat([{ who: "вы", text: el.value }]); refresh(); }
function openWorkshop(step) { window.open(location.pathname + "#/workshop/" + encodeURIComponent(step), "_blank"); }
function pickKind(el) { el.parentElement.querySelectorAll(".chip").forEach((c) => c.classList.remove("on")); el.classList.add("on"); }
function decide(key, pid, ok) {
  if (typeof pid === "boolean") { ok = pid; pid = S.route.project; }
  const [kid, tid, si] = key.split("/"); const i = +si;
  const { k, t } = cellOf(pid, kid, tid, i);
  const text = ok ? "" : ($("#redoText") || {}).value || "";
  t.cells[i] = ok ? "ok" : "redo";
  S.redoOpen = false; S.compare = null; S.comments[key] = (S.comments[key] || []).concat([{ who: "вы", text: ok ? "👍 принято" : `👎 ${text || "на доработку"}` }]);
  S.inboxSel = null; S.inboxDone = ok ? `Принято: ${t.name} · ${k.steps[i]}.` : `На доработку: ${t.name} · ${k.steps[i]}.`;
  nextAfter(S.inboxDone); refresh();
}
function inGame(key, pid, ok) {
  const [kid, tid, si] = key.split("/"); const { t } = cellOf(pid, kid, tid, +si);
  t.cells[+si] = ok ? "ok" : "redo"; S.inboxSel = null;
  S.inboxDone = ok ? `${t.name}: опубликовано, попадёт в следующий выпуск.` : `${t.name}: вернулось на доделку — «в продукте не так».`;
  nextAfter(S.inboxDone); refresh();
}
function restale(key, pid, how) {
  const [kid, tid, si] = key.split("/"); const { t } = cellOf(pid, kid, tid, +si);
  t.cells[+si] = how === "check" ? "job:5" : how === "redo" ? "work:Codex" : "ok"; S.inboxSel = null;
  S.inboxDone = how === "check" ? `${t.name}: автопроверки запущены на новом входе.` : how === "redo" ? `${t.name}: поручено переделать на новом входе.` : `${t.name}: оставлено на прежнем входе.`;
  nextAfter(S.inboxDone); refresh();
}
function startWay(btn, key, pid) { btn.textContent = "Запущено ✓"; btn.disabled = true; }

/* ---------- сравнение, просмотр, кадры ---------- */
/* ---------- просмотр и оценка ---------- */
/* ---------- задачи · вопросы · запуски ---------- */
function tasksTab(p) {
  const ts = TASKS[p.id] || [];
  let lastSec = "";
  return ts.length ? `<div class="chips"><span class="chip on">Все<span class="n">96</span></span><span class="chip">Сдано, ждёт тебя<span class="n">3</span></span><span class="chip">В работе<span class="n">31</span></span>
      <span class="chip">Не начаты<span class="n">43</span></span><span class="chip">Ждут или заблокированы<span class="n">19</span></span>
      <input placeholder="Найти задачу" style="margin-left:auto;width:200px"><button onclick="modal('Новая задача', newTaskBody())">+ Новая задача</button></div>
    <div class="panel tasklist">${ts.map((t) => { const h = t.sec !== lastSec ? `<div class="grp-h">${esc(t.sec)}</div>` : ""; lastSec = t.sec; const on = t.id === S.taskSel; return h + `
      <div class="task ${on ? "on" : ""}" onclick="S.taskSel=S.taskSel==='${t.id}'?null:'${t.id}';rerenderTab()">
        <div class="tt"><b>${esc(t.title)}</b><div class="small mut">${t.cell ? `▦ ${esc(t.cell)}` : ""}${t.who ? ` · ${esc(t.who)}` : ""}
          ${t.q && !S.answered[t.q] ? ' · <span class="sig">ждёт твоего ответа</span>' : ""}</div></div>
        ${taskSt(t.st)}</div>${on ? taskDetail(t) : ""}`; }).join("")}
      <div class="small mut" style="padding:8px 12px">Показаны 10 из 96 — макет.</div></div>` : `<div class="empty">Задач нет.</div>`;
}
function taskSt(st) { return { no: '<span class="st">не начата</span>', wait: '<span class="st s-wait">сдана, ждёт тебя</span>', work: '<span class="st s-work">в работе</span>',
  block: '<span class="st s-block">ждёт ответа</span>', done: '<span class="st s-done">сделана</span>' }[st] || ""; }
function taskDetail(t) {
  const q = t.q && QUESTIONS.find((x) => x.id === t.q);
  const ck = t.cell ? cellKeyByLabel(t.cell) : "";
  return `<div class="taskx">
    ${t.cell ? `<div class="row"><span class="mut">Вещь и шаг</span><a onclick="go(projHash('conveyor')+'?cell=${ck}')">${esc(t.cell)}</a></div>` : ""}
    ${t.who ? `<div class="row"><span class="mut">Исполнитель</span><span>${esc(t.who)}</span></div>` : ""}
    ${q ? (S.answered[q.id] ? `<div class="done-box">Ответ: ${esc(S.answered[q.id])}</div>` : `<div class="wants">${esc(q.from)} спрашивает: ${esc(q.text)} <a onclick="goKey('q:${q.id}')">Ответить в «Ждут меня» →</a></div>`) : ""}
    ${t.st === "wait" && ck ? `<div class="wants">Результат сдан. <a onclick="go(projHash('conveyor')+'?cell=${ck}')">Открыть и решить →</a></div>` : ""}
    <div class="gate"><button class="sm">Делаю сам</button><button class="sm">Поручить агенту</button><button class="sm">Примечание</button><button class="sm">Отменить задачу</button></div>
    <div class="small dim">Строка в файле задач проекта.</div></div>`;
}
function cellKeyByLabel(label) {
  const [tn, sn] = (label || "").split(" · ");
  for (const k of CONVEYOR[S.route.project] || []) for (const t of k.things) if (t.name === tn) { const i = k.steps.indexOf(sn); if (i >= 0) return `${k.id}/${t.id}/${i}`; }
  return "";
}
function agentsTab(p) {
  const runs = RUNS[p.id] || [];
  return runs.length ? runs.map((r, ix) => `<div class="panel" style="margin-bottom:10px"><div class="ph"><span class="${r.state === "работает" ? "agent-now" : ""}"><b>${esc(r.who)}</b></span>
      <span class="st ${r.state === "сдал" ? "s-wait" : "s-work"}">${esc(r.state)}</span><span>${esc(r.what)}</span><span class="mut small" style="margin-left:auto">${esc(r.since)}</span></div>
      <div class="pb"><div>${esc(r.now)}</div>
      ${S.runLog === ix ? `<div class="small mut" style="margin-top:4px">${r.log.map(esc).join(" → ")}</div>` : ""}
      ${r.q && !S.answered[r.q] ? `<div class="wants">Ждёт ответа: ${esc(QUESTIONS.find((q) => q.id === r.q).text)} <a onclick="goKey('q:${r.q}')">Ответить в «Ждут меня» →</a></div>` : ""}
      ${r.state === "сдал" && r.cell ? `<div class="wants">Сдал результат. <a onclick="go(projHash('conveyor')+'?cell=${r.cell}')">Открыть и решить →</a></div>` : ""}
      <div class="gate"><button class="sm" onclick="S.runLog=S.runLog===${ix}?null:${ix};rerenderTab()">${S.runLog === ix ? "Скрыть журнал" : "Журнал"}</button>
        <button class="sm" onclick="S.taskSel='${r.task}';go(projHash('tasks'))">Задача</button>${r.state === "сдал" ? "" : `<button class="sm bad">Остановить</button>`}</div></div></div>`).join("")
    : `<div class="empty">Агенты в этом проекте сейчас не работают.</div>`;
}
function answer(id, text) { S.answered[id] = text; if (S.route.screen === "inbox") { S.inboxSel = null; S.inboxDone = "Ответ отправлен."; } if (S.route.screen === "inbox") render(); else rerenderTab(); }

/* ---------- путь проекта ---------- */
function pathTab(p) {
  const route = ROUTES[p.kind]; const sel = S.stageSel ?? p.stage;
  const crit = sel === p.stage ? (CRITERIA[p.id] || [["Критерии этапа не заданы", false, "задать в рельсах"]]) : sel < p.stage ? [["Этап принят", true, "владелец"]] : [["Критерии появятся, когда этап станет текущим", false, ""]];
  const okN = crit.filter((c) => c[1]).length; const accepted = S.stageAccepted[p.id] && sel === p.stage;
  const waiting = sel === p.stage && stageWaits(p.id).length;
  return `<div class="panel" data-mark="было «Обзор»: путь проекта"><div class="ph"><h3>Путь проекта</h3><span class="mut small">принято ${p.stage} из ${route.length}</span>
        <span style="margin-left:auto"></span><button class="sm ghost">Настроить комплект</button><button class="sm ghost">Пересобрать маршрут</button></div>
      <div class="pb"><div class="track">${route.map((r, ix) => `<div class="stn ${ix < p.stage ? "done" : ix === p.stage ? "here" : ""} ${ix === sel ? "sel" : ""}" onclick="S.stageSel=${ix};rerenderTab()">
        ${ix === p.stage ? '<span class="here-tag">мы здесь</span>' : ""}<div class="dot"></div><div class="nm">${esc(r)}</div>
        <div class="sub">${ix < p.stage ? "принят" : ix === p.stage ? `критерии ${okN} из ${crit.length}` : ""}</div></div>`).join("")}</div></div></div>
    <div class="panel" style="margin-top:16px"><div class="ph"><h3>${esc(route[sel])}</h3>${accepted || sel < p.stage ? '<span class="st s-done">принят</span>' : sel === p.stage ? '<span class="st s-wait">текущий</span>' : '<span class="st">впереди</span>'}</div>
      <div class="pb">${crit.map(([t, ok, ev]) => `<div class="crit"><span class="ic ${ok ? "ok" : "no"}"></span><div>${esc(t)}<div class="small mut">${esc(ev)}</div></div>
        ${!ok && ev.startsWith("ждёт: ") ? `<a onclick="go(projHash('conveyor')+'?cell=${cellKeyByLabel(ev.slice(6))}')">к вещи →</a>` : "<span></span>"}</div>`).join("")}
        ${sel === p.stage && !accepted ? (waiting ? `<div class="wants">Этап готов к приёмке. <a onclick="goKey('st:${p.id}')">Принять в «Ждут меня» →</a></div>`
          : `<div class="small mut" style="margin-top:10px">Когда все критерии выполнены, приёмка этапа придёт в «Ждут меня».</div><div class="gate"><button class="sm">Поручить агенту сверить</button></div>`) : ""}</div></div>`;
}
/* ---------- таймлайн ---------- */
function timelineTab(p) {
  const evs = EVENTS[p.id] || []; const f = S.tlFilter || "";
  const shown = evs.filter((e) => !f || e[2] === f);
  let lastDay = "";
  const chip = (id, label) => `<span class="chip ${f === id ? "on" : ""}" onclick="S.tlFilter='${id}';rerenderTab()">${label}</span>`;
  return `<div>
    <div class="chips" data-mark="V-95: фильтры и ссылки на вещи">${chip("", "Всё")}${chip("e-dec", "Решения")}${chip("e-take", "Дубли")}${chip("e-agent", "Агенты")}${chip("e-file", "Файлы")}</div>
    <div class="panel"><div class="pb">${shown.map((e) => { const day = e[0] !== lastDay ? `<div class="day"><span>${e[0]}</span></div>` : ""; lastDay = e[0];
      return day + `<div class="ev ${e[2]}"><div class="when">${e[1]}</div><div>${esc(e[3])}</div>${e[4] ? `<a class="small" onclick="go(projHash('conveyor')+'?cell=${cellKeyByLabel(e[4])}')">▦ ${esc(e[4])}</a>` : ""}</div>`; }).join("") || '<div class="empty">Пусто.</div>'}</div></div></div>`;
}

/* ---------- документы, файлы, инструменты, уборка ---------- */
function docsTab() {
  const sel = S.docSel || 0;
  return `<div class="two"><div class="panel"><div class="pb tree">${DOCS.map((d, ix) => `<div class="n ${ix === sel ? "on" : ""}" onclick="S.docSel=${ix};rerenderTab()">${esc(d[0])}</div>`).join("")}</div></div>
    <div class="panel"><div class="ph"><h3>${esc(DOCS[sel][0])}</h3><span style="margin-left:auto"></span><button class="sm">Открыть файл</button><button class="sm">Править</button></div>
      <div class="pb doc"><p>${esc(DOCS[sel][1])}</p></div></div></div>`;
}
function filesTab(p) {
  const by = S.filesBy || "thing";
  const rows = FILES.filter((f) => by !== "loose" || f[2].startsWith("—"));
  return `<div class="chips" data-mark="сюда переехал индекс «Производства»"><span class="chip ${by === "thing" ? "on" : ""}" onclick="S.filesBy='thing';rerenderTab()">По вещам</span>
      <span class="chip ${by === "tree" ? "on" : ""}" onclick="S.filesBy='tree';rerenderTab()">Папки</span>
      <span class="chip ${by === "loose" ? "on" : ""}" onclick="S.filesBy='loose';rerenderTab()">Не привязаны<span class="n">2</span></span>
      <input placeholder="Найти файл" style="margin-left:auto;width:220px"><button class="sm" onclick="popFiles(this)" data-pop>Папка проекта ▾</button></div>
    <div class="panel"><table class="ftable"><tr><th>Файл</th><th>Папка</th><th>Вещь · шаг · дубль</th><th>Изменён</th><th></th></tr>
      ${rows.map((f) => `<tr><td>${esc(f[1])}</td><td class="mut">${esc(f[0])}</td><td>${f[2].startsWith("—") ? `<span class="dim">${esc(f[2])}</span> <a class="small">привязать</a>` : `<a onclick="go(projHash('conveyor')+'?cell=${cellKeyByLabel(f[2].split(" · ").slice(0, 2).join(" · "))}')">${esc(f[2])}</a>`}</td>
        <td class="mut">${esc(f[3])}</td><td><button class="sm">Открыть</button></td></tr>`).join("")}</table></div>`;
}
function toolsTab() {
  const groups = [...new Set(TOOLS.map((t) => t.grp))];
  return groups.map((g) => `<h2 class="sec">${esc(g)}${g === "Не установлено" ? '<span class="mut small" style="font-weight:400">бледно, с ценой и требованиями</span>' : ""}</h2>
    <div class="tools">${TOOLS.filter((t) => t.grp === g).map((t) => `<div class="tool ${t.st}"><div class="t">${esc(t.name)}</div>
      <div class="uses">${t.st === "absent" ? "" : "шаги: "}${esc(t.uses)}</div>
      <div class="acts"><button class="sm" onclick="${t.st === "absent" ? `modal('Установить: ${esc(t.name)}', installBody('${esc(t.name)}'))` : "this.textContent='Открыто ✓'"}">${t.act}</button>
        ${t.st === "off" ? '<span class="small mut">выключена</span>' : ""}</div></div>`).join("")}</div>`).join("");
}
function cleanupTab() {
  return `<div class="panel" style="max-width:760px"><div class="ph"><span class="stub">○</span><h3>Уборка</h3><span class="st">запланировано</span></div>
    <div class="pb"><div class="mut" style="margin-bottom:10px">Что висит без дела: решение за тобой, ничего не удаляется молча.</div>
      <div class="row dim" style="border-top:1px solid var(--line-soft);padding:7px 0"><span>Файлы без вещи</span><span>2</span></div>
      <div class="row dim" style="border-top:1px solid var(--line-soft);padding:7px 0"><span>Отклонённые дубли старше месяца</span><span>14 · 31 ГБ</span></div>
      <div class="row dim" style="border-top:1px solid var(--line-soft);padding:7px 0"><span>Версий больше трёх</span><span>5 вещей</span></div>
      <div class="row dim" style="border-top:1px solid var(--line-soft);padding:7px 0"><span>Задачи без движения 30 дней</span><span>7</span></div></div></div>`;
}
function workshopScreen() {
  return `<h2 class="sec">Мастерская · ${esc(S.route.step)}</h2>
    <div class="mut" style="margin-bottom:12px">Открыта отдельной вкладкой. Сдаёт дубль в шаг; решение по нему — в «Ждут меня».</div>
    <div class="prev" style="max-width:900px;cursor:default"><span>здесь открыт инструмент шага «${esc(S.route.step)}»</span></div>
    <div class="gate"><button class="primary" onclick="this.textContent='Дубль сдан';this.disabled=true">Сдать дубль в шаг</button><button onclick="window.close()">Закрыть вкладку</button></div>`;
}
function machineToolsScreen() {
  return `<h2 class="sec">Все инструменты машины</h2><div class="mut" style="margin-bottom:14px">Общий список. В проекте видны только подключённые к нему.</div>` + toolsTab();
}

/* ---------- ждут меня: слева очередь, справа само решение ---------- */
function inboxScreen() {
  const all = inboxItems();
  const live = all.filter((i) => !S.postponed[i.key]);
  const later = all.filter((i) => S.postponed[i.key]);
  const list = (S.inboxKind === "later" ? later : live).filter((i) => (!S.inboxKind || S.inboxKind === "later" || i.kind === S.inboxKind) && (!S.inboxProject || i.p.id === S.inboxProject));
  // порядок: что держит другую работу → самое старое
  const order = { fail: 0, q: 1, take: 2, old: 3, game: 4, stage: 5 };
  list.sort((a, b) => (b.blocks ? 1 : 0) - (a.blocks ? 1 : 0) || order[a.kind] - order[b.kind]);
  if (!list.find((i) => i.key === S.inboxSel)) S.inboxSel = list.length ? list[0].key : null;
  const sel = list.find((i) => i.key === S.inboxSel);
  const k = (id, label, n) => `<span class="chip ${S.inboxKind === id ? "on" : ""}" onclick="S.inboxKind='${id}';S.inboxSel=null;render()">${label}<span class="n">${n}</span></span>`;
  const projs = [...new Set(live.map((i) => i.p.id))];
  return `<h2 class="sec">Ждут меня <span class="badge">${live.length}</span>${S.inboxDone ? `<span class="okc small" style="font-weight:400">${esc(S.inboxDone)} Дальше — следующее.</span>` : ""}</h2>
    <div class="chips" data-mark="одна строка — одно решение">${k("", "Всё", live.length)}${k("take", "Дубли", live.filter((i) => i.kind === "take").length)}${k("q", "Вопросы", live.filter((i) => i.kind === "q").length)}${k("old", "Устарело", live.filter((i) => i.kind === "old").length)}${k("game", "В сборке", live.filter((i) => i.kind === "game").length)}
      ${k("stage", "Этапы", live.filter((i) => i.kind === "stage").length)}${k("fail", "Упало", live.filter((i) => i.kind === "fail").length)}<span class="sep"></span>${k("later", "Отложено", later.length)}
      <select style="margin-left:auto" onchange="S.inboxProject=this.value;S.inboxSel=null;render()"><option value="">Все проекты</option>${projs.map((id) => `<option value="${id}" ${S.inboxProject === id ? "selected" : ""}>${esc(P(id).name)}</option>`).join("")}</select>
      <button onclick="S.inboxGrid=!S.inboxGrid;render()">${S.inboxGrid ? "Списком" : "Сеткой"}</button></div>
    ${S.inboxGrid ? inboxGrid(list) : `<div class="split inbox-split" data-mark="очередь узкая, решение широкое; решил — открылось следующее">
      <div class="panel">${list.length ? list.map(inboxRow).join("") : '<div class="empty">Ничего не ждёт.</div>'}</div>
      <div class="sticky">${sel ? inboxDetail(sel) : ""}</div></div>`}`;
}
function inboxRow(i) {
  const kinds = { take: ["k-take", "дубль"], q: ["k-q", "вопрос"], old: ["k-old", "устарело"], game: ["k-game", "в сборке"], stage: ["k-stage", "этап"], fail: ["k-fail", "упало"] };
  const [kc, kl] = kinds[i.kind]; const later = S.postponed[i.key];
  return `<div class="inbox-row ${i.key === S.inboxSel ? "on" : ""}" onclick="S.inboxSel='${i.key}';S.inboxDone='';S.take=null;S.compare=null;S.frames=null;render()">
    <div class="top">${avatar(i.p, 18)}<span class="mut small">${esc(i.p.name)}</span><span class="kind ${kc}">${kl}</span><span class="mut small when">${esc(i.since)}</span></div>
    <b>${esc(i.title)}</b>
    <div class="small mut">${i.blocks ? `держит: ${esc(i.blocks)}` : esc(i.sub)}${later ? ` · <span class="sig">отложено ${esc(later)}</span>` : ""}</div></div>`;
}
function inboxDetail(i) {
  const later = S.postponed[i.key];
  const foot = `<div class="gate" style="padding:0 16px 12px">${later ? `<button class="sm" onclick="delete S.postponed['${i.key}'];render()">Вернуть</button>`
    : `<button class="sm" data-pop onclick="popLater(this, '${i.key}')">Отложить…</button>`}<button class="sm" onclick="go('#/p/${i.p.id}/conveyor')">Проект</button></div>`;
  if (i.cell) return `<div class="panel">${stepPanel(i.p, i.cell, "inbox")}${foot}</div>`;
  if (i.kind === "q") { const q = i.q; const t = q.task && (TASKS[q.project] || []).find((x) => x.id === q.task);
    return `<div class="panel"><div class="ph"><span class="kind k-q">вопрос</span><span class="mut small">${esc(i.p.name)}</span></div><div class="pb">
      <div style="font-size:17px;font-weight:600;font-family:var(--font-ui)">${esc(q.text)}</div>
      <div class="small mut" style="margin:4px 0 10px">Спрашивает ${esc(q.from)} · ${esc(q.since)} · держит: ${esc(q.blocks)}</div>
      ${t ? `<div class="row small"><span class="mut">Задача</span><a onclick="S.taskSel='${t.id}';go('#/p/${q.project}/tasks')">${esc(t.title)}</a></div>` : ""}
      <div class="gate">${q.options.map((o) => `<button onclick="answer('${q.id}', '${esc(o)}')">${esc(o)}</button>`).join("")}</div>
      <input placeholder="Свой ответ — Enter" style="width:100%;margin-top:8px" onkeydown="if(event.key==='Enter'&&this.value)answer('${q.id}', this.value)"></div>${foot}</div>`; }
  if (i.kind === "stage") return `<div class="panel"><div class="ph"><span class="kind k-stage">этап</span><span class="mut small">${esc(i.p.name)}</span></div><div class="pb">
      <div style="font-size:17px;font-weight:600;font-family:var(--font-ui)">${esc(i.title)}</div>
      ${["Все вещи этапа готовы", "Сборка 1.2 проверена в игре", "Плейтест без падений"].map((c) => `<div class="crit"><span class="ic ok"></span><div>${c}</div><span></span></div>`).join("")}
      <div class="gate"><button class="primary" onclick="S.stageAccepted['${i.p.id}']=true;S.inboxSel=null;S.inboxDone='Этап принят.';render()">Принять этап</button><button onclick="go('#/p/${i.p.id}/path')">Путь проекта</button></div></div>${foot}</div>`;
  return `<div class="panel"><div class="ph"><span class="kind k-fail">упало</span><span class="mut small">${esc(i.p.name)}</span></div><div class="pb">
      <div style="font-size:17px;font-weight:600;font-family:var(--font-ui)">${esc(i.title)}</div>${jobLog()}
      <div class="gate"><button class="primary" onclick="retryJob('${i.job.id}')">Повторить</button><button onclick="cancelJob('${i.job.id}')">Убрать</button></div></div>${foot}</div>`;
}
function inboxGrid(list) {
  const takes = list.filter((i) => i.kind === "take");
  return `<div class="grid">${takes.map((i) => { const d = DETAILS[`${i.p.id}/${i.cell}`]; const tk = d && d.takes.find((x) => x.state === "cur");
    const open = `S.inboxGrid=false;S.inboxSel='${i.key}';render()`;
    return `<div class="card waits"><div class="prev" onclick="${open}">${tk && tk.img ? `<img src="${tk.img}" alt="" onerror="this.remove()">` : tk ? lookHtml(tk, i.cell.split("/")[0]) : ""}</div>
      <div class="cb"><div class="t">${esc(i.title)}</div><div class="small mut">${esc(i.p.name)}</div>
      <div class="acts"><button class="sm primary" onclick="decide('${i.cell}', '${i.p.id}', true)">👍</button><button class="sm bad" onclick="${open};S.redoOpen=true">👎</button><button class="sm ghost" onclick="${open}">Открыть</button></div></div></div>`; }).join("")}</div>
    ${list.length > takes.length ? `<div class="mut small" style="margin-top:10px">Вопросы, этапы и упавшее — в виде списком.</div>` : ""}`;
}
/* ---------- всплывающие меню и окна ---------- */
function closePop() { document.querySelectorAll(".pop").forEach((x) => x.remove()); }
function pop(btn, html) {
  closePop(); const r = btn.getBoundingClientRect(); const d = document.createElement("div");
  d.className = "pop"; d.innerHTML = html; d.style.top = (r.bottom + 6 + window.scrollY) + "px";
  document.body.appendChild(d); d.style.left = Math.max(8, Math.min(r.left, window.innerWidth - d.offsetWidth - 12)) + "px";
}
function popFiles(btn) {
  const p = P(S.route.project);
  pop(btn, `<div class="mh">Папка проекта</div><div class="mi" style="cursor:text">${esc(p.path)} <span class="mut small">· только чтение</span></div>
    <div class="mline"></div><div class="mi" onclick="closePop()">Открыть папку</div><div class="mi" onclick="closePop()">Скопировать путь</div>
    <div class="mi" onclick="closePop();go(projHash('files'))">Рабочие файлы проекта</div>`);
}
function popMore(btn) {
  pop(btn, `<div class="mi" onclick="closePop();modal('Настройка подключения', connectSetupBody())">Настройка подключения</div>
    <div class="mi" onclick="closePop();go(projHash('cleanup'))">Уборка в проекте</div>
    <div class="mi" onclick="closePop();modal('Снимок', snapshotBody())">Снимок проекта</div><div class="mline"></div>
    <div class="mi" onclick="closePop()">Убрать из списка</div>`);
}
function popLater(btn, key) {
  pop(btn, ["до вечера", "до завтра", "на неделю"].map((t) => `<div class="mi" onclick="S.postponed['${key}']='${t}';closePop();render()">${t}</div>`).join(""));
}
function modal(title, body) {
  $("#layer").innerHTML = `<div class="modal-bg" onclick="if(event.target===this)closeModal()"><div class="modal"><div class="mhd"><h3>${esc(title)}</h3>
    <button class="sm x" onclick="closeModal()">✕</button></div><div class="mbd">${body}</div></div></div>`;
}
function closeModal() { $("#layer").innerHTML = ""; }
document.addEventListener("keydown", (e) => { if (e.key === "Escape") { closeModal(); closePop(); if (S.openMb) { S.openMb = null; renderMb(); } } });

const line = (a, b) => `<div class="row" style="border-top:1px solid var(--line-soft);padding:7px 0"><span>${a}</span><span>${b}</span></div>`;
function snapshotBody() { return `<div class="mut">Снимок состояния: задачи, вопросы, решения и версии — в один файл для истории.</div><div class="gate"><button class="primary" onclick="closeModal()">Сделать снимок</button></div>`; }
function newProjectBody() {
  return `<div style="display:grid;grid-template-columns:140px 1fr;gap:10px;align-items:center;max-width:620px">
    <span class="mut">Имя</span><input placeholder="Новый проект"><span class="mut">Папка</span><input placeholder="D:/work/…">
    <span class="mut">Рельсы</span><div class="chips" style="margin:0">${Object.keys(ROUTES).map((r, ix) => `<span class="chip ${ix === 0 ? "on" : ""}" onclick="pickKind(this)">${r}</span>`).join("")}<span class="chip">свои…</span></div></div>
    <div class="gate"><button class="primary" onclick="closeModal()">Создать</button><button onclick="closeModal()">Отмена</button></div>`;
}
function connectBody() { return `${line("Claude Code", '<span class="okc">подключён</span>')}${line("Codex", '<span class="okc">подключён</span>')}${line("Другой агент", "<button class='sm'>Показать команду</button>")}`; }
function connectSetupBody() { return `${line("Папка продукта", "только чтение")}${line("Проект-спутник", "рядом, своё пишется туда")}${line("Рельсы", "игра")}`; }
function stopAllBody() { return `<div>Остановить все задания и агентов BuildBible? Сторонние программы не трогаются.</div><div class="gate"><button class="bad" onclick="S.jobs=S.jobs.filter(j=>j.st!=='run');closeModal();render()">Остановить</button><button onclick="closeModal()">Отмена</button></div>`; }
function jobLog() { return `<pre style="font-size:12px;white-space:pre-wrap;color:var(--paper-dim)">07:38 старт: видео → движение, 412 кадров
07:39 модель загружается в видеокарту (нужно 6 ГБ)
07:40 ошибка: свободно 4,9 ГБ — видеокарту держит ComfyUI</pre><div class="gate"><button onclick="closeModal();S.openMb='gpu';renderMb()">Что держит видеокарту</button></div>`; }
function fromIdeaBody() { return `<div class="mut" style="margin-bottom:8px">Агент прочитал замысел и предлагает вещи. Добавятся только отмеченные.</div>
  ${["Анимация «Сесть у костра»", "Эффект «Светлячки»", "Звук «Треск костра»", "Локация «Тропа к арке»"].map((t) => `<label class="row" style="border-top:1px solid var(--line-soft);padding:7px 0;justify-content:flex-start;gap:10px"><input type="checkbox" checked> ${t}</label>`).join("")}
  <div class="gate"><button class="primary" onclick="closeModal()">Добавить отмеченные</button></div>`; }
function newThingBody() { return `<div style="display:grid;grid-template-columns:120px 1fr;gap:10px;align-items:center;max-width:520px"><span class="mut">Вид</span>
  <select>${(CONVEYOR[S.route.project] || []).map((k) => `<option>${esc(k.name)}</option>`).join("")}</select><span class="mut">Имя</span><input placeholder="Новая вещь"></div>
  <div class="small mut" style="margin-top:8px">Шаги возьмутся из вида вещи.</div><div class="gate"><button class="primary" onclick="closeModal()">Добавить</button></div>`; }
function newTaskBody() { return `<input placeholder="Что сделать" style="width:100%"><div class="gate"><button class="primary" onclick="closeModal()">Добавить</button></div>`; }
function publishBody() { return `${["движок: персонаж", "просмотр и оценка", "сайт игры: галерея"].map((t, ix) => `<label class="row" style="justify-content:flex-start;gap:10px;padding:6px 0"><input type="checkbox" ${ix < 2 ? "checked" : ""}> ${t}</label>`).join("")}<div class="gate"><button class="primary" onclick="closeModal()">Опубликовать</button></div>`; }
function installBody(name) { return `${line("Размер", "9 ГБ")}${line("Требования", "видеокарта от 12 ГБ")}${line("Цена", "бесплатно")}<div class="mut small" style="margin-top:8px">Ставится только по твоему решению.</div><div class="gate"><button class="primary" onclick="closeModal()">Установить</button><button onclick="closeModal()">Не сейчас</button></div>`; }

function reviewNote(n) {
  return n === "Просмотр и оценка" ? `<div>Готовый экран Студии, в макете не повторяется: все видео, картинки и звук проекта, серии итераций,
    оценка 👍 / на доработку / 👎 и комментарии, сначала то, что требует внимания. Дубль, который ждёт приёмки, принимается там же —
    это то же решение, что на странице вещи и в «Ждут меня».</div>` : `<div>Рабочее место Студии, открывается для выбранного проекта.</div>`;
}
/* ---------- пометки макета ---------- */
function renderMockPill() {
  let pill = $(".mockpill");
  if (!pill) { pill = document.createElement("div"); pill.className = "mockpill"; document.body.appendChild(pill); }
  pill.innerHTML = `Макет · данные выдуманы <label title="Проверка: Студия работает и без ИИ"><input type="checkbox" ${S.noAI ? "checked" : ""} onchange="S.noAI=this.checked;render()"> без ИИ</label><label><input type="checkbox" ${S.marks ? "checked" : ""} onchange="S.marks=this.checked;render()"> что изменено</label>`;
}

parseHash();
if (!location.hash) history.replaceState(null, "", "#/p/les/conveyor");
render();
