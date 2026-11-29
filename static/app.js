/* Клиенты: переходы между страницами, загрузка данных, радар поиска, карточка заведения.
   Страница никогда не перерисовывается по таймеру: опрос задачи поиска меняет только радар. */
"use strict";

const REDUCED = matchMedia("(prefers-reduced-motion: reduce)").matches;
const PAGE_MS = REDUCED ? 0 : 280;
const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

/* ---------- индикатор прогресса: только если дольше 300 мс ---------- */
let progressCount = 0;
function withProgress(promise) {
  progressCount++;
  const t = setTimeout(() => { $("#progress").hidden = false; }, 300);
  return promise.finally(() => {
    clearTimeout(t);
    if (--progressCount === 0) $("#progress").hidden = true;
  });
}

/* ---------- сообщения ---------- */
let flashTimer = 0;
function flash(text, kind = "ok", keep = false) {
  const box = $("#flash");
  clearTimeout(flashTimer);
  box.className = "flash " + (kind === "ok" ? "" : kind);
  $("p", box).textContent = text;
  box.hidden = false;
  // Успех исчезает сам; предупреждения и ошибки висят, пока их не закроют.
  if (kind === "ok" && !keep) flashTimer = setTimeout(() => { box.hidden = true; }, 4500);
}
function clearFlash() { $("#flash").hidden = true; }

/* ---------- запросы к серверу ---------- */
class ApiError extends Error {
  constructor(message, status, data) { super(message); this.status = status; this.data = data; }
}
async function api(path, opts = {}) {
  const init = { method: opts.method || "GET", headers: {}, credentials: "same-origin" };
  if (opts.body !== undefined) { init.headers["Content-Type"] = "application/json"; init.body = JSON.stringify(opts.body); }
  let res;
  try {
    res = await withProgress(fetch(path, init));
  } catch (e) {
    throw new ApiError("Нет связи с сервером. Проверь интернет; если сайт спал, первое открытие идёт около минуты.", 0);
  }
  let data = null;
  try { data = await res.json(); } catch (e) { data = null; /* не JSON — ниже будет понятная ошибка */ }
  if (res.status === 401 && !opts.allow401) { location.assign("/login"); throw new ApiError("Нужно войти.", 401, data); }
  if (!res.ok) {
    const msg = (data && typeof data.detail === "string") ? data.detail : `Сервер ответил ошибкой ${res.status}.`;
    throw new ApiError(msg, res.status, data);
  }
  return data;
}

/* ---------- тема ---------- */
function applyTheme(theme) {
  document.documentElement.dataset.theme = theme;
  try { localStorage.setItem("theme", theme); } catch (e) { /* приватный режим: тема просто не запомнится в браузере */ }
}

/* ---------- переходы между страницами (с предзагрузкой) ---------- */
const prefetched = new Map();
function prefetch(url) {
  if (!prefetched.has(url)) {
    const p = fetch(url, { credentials: "same-origin" }).then((r) => {
      if (r.redirected && new URL(r.url).pathname === "/login") location.assign("/login");
      if (!r.ok) throw new Error("HTTP " + r.status);
      return r.text();
    });
    p.catch(() => prefetched.delete(url));
    prefetched.set(url, p);
  }
  return prefetched.get(url);
}

let pageCleanup = null;
let navigating = false;

async function navigate(url, { push = true, notice = null } = {}) {
  const target = new URL(url, location.href);
  if (navigating) return;
  if (push && target.pathname === location.pathname) { closeMenu(); return; }
  navigating = true;
  closeMenu();
  const main = $("#main");
  const htmlP = withProgress(prefetch(target.pathname));
  if (PAGE_MS) { main.classList.remove("entering"); main.classList.add("leaving"); }
  try {
    const [html] = await Promise.all([htmlP, sleep(PAGE_MS)]);
    const doc = new DOMParser().parseFromString(html, "text/html");
    const next = $("#main", doc);
    if (!next) throw new Error("нет содержимого");
    if (pageCleanup) { pageCleanup(); pageCleanup = null; }
    clearFlash();
    main.innerHTML = next.innerHTML;
    main.dataset.page = next.dataset.page;
    document.body.dataset.page = next.dataset.page;
    document.title = doc.title;
    if (push) history.pushState({}, "", target.pathname);
    window.scrollTo(0, 0);
    main.classList.remove("leaving");
    if (PAGE_MS) { void main.offsetWidth; main.classList.add("entering"); }
    prefetched.delete(target.pathname); // в следующий раз — свежая копия
    initPage();
    if (notice) flash(...notice);
  } catch (e) {
    // Мягкий переход не удался — обычная загрузка страницы, чтобы ничего не потерялось.
    if (notice) { try { sessionStorage.setItem("notice", JSON.stringify(notice)); } catch (x) { /* сообщение просто не покажется */ } }
    location.assign(target.pathname);
  } finally {
    navigating = false;
  }
}

document.addEventListener("click", (ev) => {
  const a = ev.target.closest("a[data-link]");
  if (!a || ev.metaKey || ev.ctrlKey || ev.shiftKey || ev.button !== 0) return;
  ev.preventDefault();
  navigate(a.getAttribute("href"));
});
for (const type of ["pointerenter", "touchstart", "focusin"]) {
  document.addEventListener(type, (ev) => {
    const a = ev.target.closest && ev.target.closest("a[data-link]");
    if (a) prefetch(a.getAttribute("href"));
  }, { capture: true, passive: true });
}
window.addEventListener("popstate", () => navigate(location.pathname, { push: false }));

function closeMenu() {
  const top = $(".top"); top.classList.remove("open");
  $(".menu-toggle").setAttribute("aria-expanded", "false");
}
$(".menu-toggle").addEventListener("click", () => {
  const top = $(".top"); const open = !top.classList.contains("open");
  top.classList.toggle("open", open);
  $(".menu-toggle").setAttribute("aria-expanded", String(open));
});
$(".flash-x").addEventListener("click", clearFlash);
// После анимации входа снимаем класс: иначе страница остаётся отдельным слоем,
// и открытая карточка оказывается под шапкой и сообщением.
$("#main").addEventListener("animationend", (ev) => {
  if (ev.target === ev.currentTarget) ev.currentTarget.classList.remove("entering");
});

// «Выйти» — в меню и в «Настройках»
document.addEventListener("click", async (ev) => {
  if (!ev.target.closest("[data-logout]")) return;
  try { await api("/api/logout", { method: "POST" }); } catch (e) { /* выход всё равно: без cookie сервер пустит только на /login */ }
  try { localStorage.removeItem("theme"); } catch (e) { /* приватный режим: тема и так не запомнена */ }
  location.assign("/login");
});

function markMenu() {
  for (const a of $$(".menu a")) {
    if (a.getAttribute("href") === location.pathname) a.setAttribute("aria-current", "page");
    else a.removeAttribute("aria-current");
  }
}

/* ---------- страницы ---------- */
const PAGES = {};

function initPage() {
  markMenu();
  const page = document.body.dataset.page;
  const fn = PAGES[page];
  if (fn) pageCleanup = fn() || null;
  if (page !== "login") {
    // Заранее подгружаем пункты меню, когда браузер свободен.
    const idle = window.requestIdleCallback || ((f) => setTimeout(f, 800));
    idle(() => $$(".menu a").forEach((a) => prefetch(a.getAttribute("href"))));
  }
}

let cache = null; // настройки + справочники
async function loadSettings(force = false) {
  if (!cache || force) cache = await api("/api/settings");
  applyTheme(cache.settings.theme);
  return cache;
}
const title = (list, id) => (list.find((x) => x.id === id) || {}).title || id;

/* ===== вход ===== */
PAGES.login = () => {
  const card = $(".login-card");
  const show = async () => {
    let st;
    try { st = await api("/api/auth/state", { allow401: true }); }
    catch (e) { showErr(e.message); card.hidden = false; return; }
    if (st.logged_in) { location.assign("/"); return; }
    if (st.configured) { $("#login-form").hidden = false; }
    else {
      $("#setup-form").hidden = false;
      if (st.hash_env_present) $("#setup-reason").textContent =
        "В Render есть PASSWORD_HASH, но строка не похожа на хэш (лишний символ или обрезана). Получи строку заново и замени значение.";
    }
    card.hidden = false;
    const f = $("#pw") && !$("#login-form").hidden ? $("#pw") : $("#pw1");
    if (f && matchMedia("(hover: hover)").matches) f.focus();
  };
  // Точка разворачивается в экран, потом появляется форма.
  setTimeout(show, REDUCED ? 0 : 1050);

  const showErr = (t) => { const e = $("#login-error"); e.textContent = t; e.hidden = !t; };
  $("#login-form").addEventListener("submit", async (ev) => {
    ev.preventDefault(); showErr("");
    const btn = $("#login-form .btn"); btn.disabled = true;
    try { await api("/api/login", { method: "POST", body: { password: $("#pw").value }, allow401: true }); location.assign("/"); }
    catch (e) { showErr(e.message); btn.disabled = false; }
  });
  $("#setup-form").addEventListener("submit", async (ev) => {
    ev.preventDefault(); showErr("");
    try {
      const r = await api("/api/setup/hash", { method: "POST", body: { password: $("#pw1").value, password2: $("#pw2").value } });
      $("#hash-name").textContent = r.name;
      $("#hash-value").textContent = r.value;
      $("#setup-form").hidden = true; $("#setup-result").hidden = false;
    } catch (e) { showErr(e.message); }
  });
  $("#setup-result").addEventListener("click", async (ev) => {
    const b = ev.target.closest("[data-copy]"); if (!b) return;
    const text = $("#" + b.dataset.copy).textContent;
    try { await navigator.clipboard.writeText(text); b.textContent = "Скопировано"; }
    catch (e) {
      const r = document.createRange(); r.selectNodeContents($("#" + b.dataset.copy));
      const s = getSelection(); s.removeAllRanges(); s.addRange(r);
      b.textContent = "Выделено — скопируй вручную";
    }
  });
};

/* ===== фильтры: ниша, город, количество и карты на одной странице, одна кнопка «Сохранить» ===== */
PAGES.filters = () => {
  let alive = true;
  let data = null;
  let saved = null;   // что лежит в настройках
  let draft = null;   // что отмечено сейчас

  const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);
  const titleOf = (list, id) => (list.find((x) => x.id === id) || {}).title || id;
  const tile = (key, it, i) =>
    `<button type="button" class="tile" data-key="${key}" data-id="${esc(it.id)}" aria-pressed="false" style="animation-delay:${Math.min(i, 20) * 40}ms">${esc(it.title)}</button>`;

  function mark() {
    for (const t of $$(".tile[data-key]")) {
      const k = t.dataset.key;
      const on = k === "amount" ? draft.amount === Number(t.dataset.id) : draft[k].includes(t.dataset.id);
      t.classList.toggle("on", on); t.setAttribute("aria-pressed", String(on));
    }
    for (const input of $$("#sources input[data-id]")) input.checked = !!draft.sources[input.dataset.id];
    const c = data.catalog;
    $("#sum-niches").textContent = draft.niches.length ? "· " + draft.niches.map((x) => titleOf(c.niches, x)).join(", ") : "· ничего не выбрано";
    $("#sum-cities").textContent = draft.cities.length ? "· " + draft.cities.map((x) => titleOf(c.cities, x)).join(", ") : "· ничего не выбрано";
    const dirty = !same(draft, saved);
    const problems = [];
    if (!draft.niches.length) problems.push("выбери хотя бы одну нишу");
    if (!draft.cities.length) problems.push("выбери хотя бы один город");
    $("#save").disabled = !dirty || problems.length > 0;
    $("#dirty").textContent = problems.length ? "Нельзя сохранить: " + problems.join(", ") + "."
      : dirty ? "Есть несохранённые изменения." : "Всё сохранено.";
  }

  (async () => {
    try { data = await loadSettings(true); } catch (e) { flash(e.message, "err", true); return; }
    if (!alive) return;
    const s = data.settings, c = data.catalog;
    saved = { niches: [...s.niches], cities: [...s.cities], amount: s.amount, sources: { ...s.sources } };
    draft = JSON.parse(JSON.stringify(saved));
    let i = 0;
    $("#f-niches").innerHTML = c.niche_groups.map((g) => {
      const inGroup = c.niches.filter((it) => it.group === g);
      return inGroup.length ? `<h3 class="tile-group">${esc(g)}</h3>${inGroup.map((it) => tile("niches", it, i++)).join("")}` : "";
    }).join("");
    $("#f-cities").innerHTML = c.cities.map((it, j) => tile("cities", it, j)).join("");
    $("#f-amount").innerHTML = c.amounts.map((n, j) => tile("amount", { id: n, title: String(n) }, j)).join("");
    $("#sources").innerHTML = c.sources.map((x, j) => `
      <li class="source${x.available ? "" : " soon"}" style="animation-delay:${j * 40}ms">
        <div class="src-main">
          <div class="src-name"><b>${esc(x.title)}</b><small>${esc(x.available ? (x.note || "Работает") : (x.note || "Подключим позже"))}</small></div>
          ${x.available ? "" : `<span class="soon-badge">${x.checkable ? "Нет ключа" : "Скоро"}</span>`}
          <label class="switch" aria-label="${esc(x.title)}"><input type="checkbox" data-id="${esc(x.id)}" ${x.available ? "" : "disabled"}><span></span></label>
        </div>
        ${x.checkable ? `<div class="src-check"><button class="btn small ghost" type="button" data-check="${esc(x.id)}">Проверить ключ</button><p class="src-result" role="status" hidden></p></div>` : ""}
      </li>`).join("");
    mark();
  })();

  const main = $("#main");
  const onClick = async (ev) => {
    const t = ev.target.closest(".tile[data-key]");
    if (t && draft) {
      const k = t.dataset.key;
      if (k === "amount") draft.amount = Number(t.dataset.id);
      else draft[k] = draft[k].includes(t.dataset.id) ? draft[k].filter((x) => x !== t.dataset.id) : [...draft[k], t.dataset.id];
      mark();
      return;
    }
    const chk = ev.target.closest("button[data-check]");
    if (chk) {
      const out = $(".src-result", chk.parentElement);
      chk.disabled = true; chk.textContent = "Проверяю…"; out.hidden = true;
      try {
        const r = await api(`/api/sources/${chk.dataset.check}/check`, { method: "POST" });
        out.textContent = r.message; out.className = "src-result " + (r.ok ? "ok" : "err");
      } catch (e) { out.textContent = "Проверка не прошла: " + e.message; out.className = "src-result err"; }
      out.hidden = false; chk.disabled = false; chk.textContent = "Проверить ключ";
    }
  };
  const onChange = (ev) => {
    const input = ev.target.closest("#sources input[data-id]"); if (!input || !draft) return;
    draft.sources = { ...draft.sources, [input.dataset.id]: input.checked };
    mark();
  };
  main.addEventListener("click", onClick);
  main.addEventListener("change", onChange);

  $("#save").addEventListener("click", async () => {
    const btn = $("#save"); btn.disabled = true; btn.textContent = "Сохраняю…";
    try {
      const r = await api("/api/settings", { method: "PUT", body: draft });
      cache = { ...cache, settings: r.settings };
      const s = r.settings;
      saved = { niches: [...s.niches], cities: [...s.cities], amount: s.amount, sources: { ...s.sources } };
      draft = JSON.parse(JSON.stringify(saved));
      if (!r.changed.length) flash("Ничего не изменилось: эти значения уже были сохранены.", "warn");
      else if (!Object.values(s.sources).some(Boolean)) flash("Сохранено. Ни одна карта не включена — поиск не запустится.", "warn", true);
      else flash("Сохранено. Поиск на странице «Список» возьмёт эти значения.");
    } catch (e) {
      flash("Не сохранилось, на странице остался твой выбор: " + e.message, "err", true);
    }
    btn.textContent = "Сохранить";
    if (draft) mark();
  });

  return () => { alive = false; main.removeEventListener("click", onClick); main.removeEventListener("change", onChange); };
};

/* ===== окно поверх страницы (промт и т. п.) ===== */
let dlgFocus = null;
function openDialog(html) {
  dlgFocus = document.activeElement;
  $("#dlg-body").innerHTML = html;
  $("#dlg-layer").hidden = false;
  $("#dlg").focus();
}
function closeDialog() {
  $("#dlg-layer").hidden = true;
  $("#dlg-body").innerHTML = "";
  if (dlgFocus && dlgFocus.focus) dlgFocus.focus();
}
$("#dlg-layer").addEventListener("click", (ev) => { if (ev.target.closest("[data-dlg-close]")) closeDialog(); });
document.addEventListener("keydown", (ev) => { if (ev.key === "Escape" && !$("#dlg-layer").hidden) { ev.stopImmediatePropagation(); closeDialog(); } }, true);

async function copyText(text) {
  try { await navigator.clipboard.writeText(text); return true; }
  catch (e) {
    // iPad без разрешения на буфер: копируем через скрытое поле
    const ta = document.createElement("textarea");
    ta.value = text; ta.setAttribute("readonly", ""); ta.style.position = "fixed"; ta.style.opacity = "0";
    document.body.appendChild(ta); ta.select();
    let ok = false;
    try { ok = document.execCommand("copy"); } catch (x) { ok = false; }
    ta.remove();
    return ok;
  }
}

/** Окно с промтом: «Скопировать», «Открыть Claude Code». */
function promptDialog(task, { note = "", warnings = [] } = {}) {
  openDialog(`
    <h2 id="dlg-title">Промт: ${esc(task.name)}</h2>
    ${note ? `<p class="note">${esc(note)}</p>` : ""}
    ${warnings.map((w) => `<p class="note warn">${esc(w)}</p>`).join("")}
    <p class="muted small">Папка макета: <code>mockups/${esc(task.slug)}/</code>. Скопируй текст и вставь его в Claude Code в репозитории klienty.</p>
    <textarea class="prompt-text" id="prompt-text" readonly>${esc(task.prompt)}</textarea>
    <p class="muted small" id="copy-result" role="status"></p>
    <div class="dlg-actions">
      <button class="btn" type="button" id="copy-prompt">Скопировать</button>
      <a class="btn ghost" href="https://claude.ai/code" target="_blank" rel="noopener">Открыть Claude Code</a>
      <a class="btn ghost" href="/makety" data-link data-dlg-close>Все задачи</a>
    </div>`);
  $("#copy-prompt").addEventListener("click", async () => {
    const ok = await copyText(task.prompt);
    const out = $("#copy-result");
    out.textContent = ok ? "Скопировано. Вставь в Claude Code." : "Не скопировалось автоматически: выдели текст в поле и скопируй вручную.";
    out.className = "small " + (ok ? "ok-text" : "err-text");
  });
}

/* ===== макеты: задачи «Сборка М» ===== */
PAGES.makety = () => {
  let alive = true;
  let status = "queued"; // по умолчанию открыта очередь
  let tasks = [];
  const fmt = (d) => new Date(d).toLocaleDateString("ru-RU", { day: "numeric", month: "long", year: "numeric" });

  function taskHtml(t, i) {
    return `<li class="task" data-id="${t.id}" style="animation-delay:${Math.min(i, 25) * 40}ms">
      <div class="task-top"><b>${esc(t.name)}</b><span class="badge task-${t.status}">${esc(t.status_title)}</span></div>
      <p class="muted small">${esc(t.niche)} · ${esc(t.city)} · ${esc(t.mode)} · ${esc(fmt(t.created_at))} · №${t.id}</p>
      <p class="muted small">Папка: <code>mockups/${esc(t.slug)}/</code>${t.mockup_url ? ` · <a href="${esc(t.mockup_url)}" target="_blank" rel="noopener">${esc(t.mockup_url)}</a>` : ""}</p>
      <div class="task-actions">
        ${t.mockup_url ? `<a class="btn small" href="${esc(t.mockup_url)}" target="_blank" rel="noopener">Открыть макет</a>` : ""}
        <button class="btn small ghost" type="button" data-act="prompt">Промт</button>
        <button class="btn small ghost" type="button" data-act="edit" aria-expanded="false">Изменить статус</button>
        <button class="btn small ghost" type="button" data-act="delete">Удалить задачу</button>
      </div>
      <form class="task-edit" hidden>
        <div class="seg" role="group" aria-label="Статус">
          ${Object.entries({ queued: "В очереди", built: "Собран", error: "Ошибка" }).map(([k, v]) =>
            `<button type="button" data-set="${k}" class="${k === t.status ? "on" : ""}" aria-pressed="${k === t.status}">${v}</button>`).join("")}
        </div>
        <label>Адрес макета (только https://)</label>
        <input type="url" inputmode="url" name="url" autocomplete="off" placeholder="https://…" value="${esc(t.mockup_url || "")}">
        <p class="task-msg error" role="alert" hidden></p>
        <div class="task-actions"><button class="btn small" type="submit">Сохранить</button><button class="btn small ghost" type="button" data-act="cancel">Отмена</button></div>
      </form></li>`;
  }

  async function load() {
    const ul = $("#tasks");
    try {
      const r = await api("/api/mockups" + (status ? "?status=" + status : ""));
      if (!alive) return;
      tasks = r.tasks;
      drawCounts(r.counts);
    } catch (e) { ul.innerHTML = ""; flash("Задачи не загрузились: " + e.message, "err", true); return; }
    ul.innerHTML = tasks.map(taskHtml).join("");
    const empty = $("#tasks-empty");
    empty.hidden = tasks.length > 0;
    empty.textContent = status === "queued" ? "Очередь пуста. Новая задача появится после «Сборка М» в карточке заведения."
      : status ? "Задач с таким статусом нет." : "Задач пока нет. Нажми «Сборка М» в карточке.";
  }

  // счётчики на вкладках: «В очереди 2», «Собран 5»…
  function drawCounts(c) {
    const all = Object.values(c || {}).reduce((a, b) => a + b, 0);
    for (const el of $$("#task-filter [data-cnt]")) {
      const n = el.dataset.cnt ? (c || {})[el.dataset.cnt] || 0 : all;
      el.textContent = n ? String(n) : "";
    }
  }

  const tabTitle = (t) => t.charAt(0).toUpperCase() + t.slice(1);

  const main = $("#main");
  const onClick = async (ev) => {
    const f = ev.target.closest("#task-filter button[data-st]");
    if (f) {
      status = f.dataset.st;
      $$("#task-filter button").forEach((b) => { b.classList.toggle("on", b === f); b.setAttribute("aria-pressed", String(b === f)); });
      load();
      return;
    }
    const li = ev.target.closest(".task[data-id]"); if (!li) return;
    const id = Number(li.dataset.id);
    const set = ev.target.closest("button[data-set]");
    if (set) {
      $$("button[data-set]", li).forEach((b) => { b.classList.toggle("on", b === set); b.setAttribute("aria-pressed", String(b === set)); });
      return;
    }
    const act = ev.target.closest("[data-act]"); if (!act) return;
    const form = $(".task-edit", li);
    if (act.dataset.act === "prompt") {
      try { promptDialog(await api(`/api/mockups/${id}`)); } catch (e) { flash("Промт не открылся: " + e.message, "err"); }
    } else if (act.dataset.act === "edit") {
      form.hidden = !form.hidden; act.setAttribute("aria-expanded", String(!form.hidden));
    } else if (act.dataset.act === "cancel") {
      form.hidden = true;
    } else if (act.dataset.act === "delete") {
      if (!confirm("Удалить задачу? Промт и адрес макета пропадут. Папка mockups/ в репозитории не тронется.")) return;
      try { await api(`/api/mockups/${id}`, { method: "DELETE" }); flash("Задача удалена."); load(); }
      catch (e) { flash("Не удалилось: " + e.message, "err"); }
    }
  };
  const onSubmit = async (ev) => {
    const form = ev.target.closest(".task-edit"); if (!form) return;
    ev.preventDefault();
    const li = form.closest(".task[data-id]"), id = Number(li.dataset.id);
    const msg = $(".task-msg", form);
    const st = ($("button[data-set].on", form) || {}).dataset?.set;
    const url = form.url.value.trim();
    const fail = (t) => { msg.textContent = t; msg.hidden = false; };
    msg.hidden = true;
    if (url && !url.startsWith("https://")) return fail("Адрес макета должен начинаться с https://");
    if (st === "built" && !url) return fail("Статус «собран» нельзя поставить без адреса макета.");
    try {
      const r = await api(`/api/mockups/${id}`, { method: "PUT", body: { status: st, mockup_url: url } });
      if (!r.changed) return fail("Ничего не изменилось: статус и адрес уже такие.");
      if (status && r.task.status !== status) {
        // задача больше не подходит к открытой вкладке — плавно уходит из окна
        if (!REDUCED) { li.classList.add("fade-out"); await sleep(220); }
        flash(`${status === "queued" ? `Задача №${id} ушла из очереди` : `Задача №${id}`}: «${r.task.status_title}». Она во вкладке «${tabTitle(r.task.status_title)}».`);
      } else {
        flash(`Задача №${id}: «${r.task.status_title}».`);
      }
      load();
    } catch (e) { fail("Не сохранилось: " + e.message); }
  };
  main.addEventListener("click", onClick);
  main.addEventListener("submit", onSubmit);
  load();
  return () => { alive = false; main.removeEventListener("click", onClick); main.removeEventListener("submit", onSubmit); };
};

/* ===== настройки ===== */
PAGES.settings = () => {
  const seg = $("#theme");
  const mark = (t) => $$("button", seg).forEach((b) => { b.classList.toggle("on", b.dataset.theme === t); b.setAttribute("aria-pressed", String(b.dataset.theme === t)); });
  loadSettings().then((d) => mark(d.settings.theme)).catch((e) => flash(e.message, "err"));
  fetch("/api/health").then((r) => r.json()).then((h) => {
    $("#about").textContent = `Версия ${h.version}. База: ${h.db === "ok" ? "работает" : h.db}.`;
  }).catch(() => { $("#about").textContent = "Не удалось узнать состояние сервера."; });
  seg.addEventListener("click", async (ev) => {
    const b = ev.target.closest("button[data-theme]"); if (!b) return;
    const prev = document.documentElement.dataset.theme || "light";
    applyTheme(b.dataset.theme); mark(b.dataset.theme);
    try {
      const r = await api("/api/settings", { method: "PUT", body: { theme: b.dataset.theme } });
      cache = cache && { ...cache, settings: r.settings };
      if (r.changed.length) flash(`Оформление: ${b.textContent.trim().toLowerCase()}.`);
      else flash("Это оформление уже выбрано — ничего не изменилось.", "warn");
    } catch (e) {
      applyTheme(prev); mark(prev);
      flash("Оформление не сохранилось, вернул прежнее: " + e.message, "err");
    }
  });
};

/* ===== история поиска ===== */
PAGES.history = () => {
  let alive = true;
  const STATUS = { done: ["Готово", "ok"], error: ["Ошибка", "err"], cancelled: ["Отменён", "warn"],
                   running: ["Идёт", "run"], queued: ["Идёт", "run"] };
  (async () => {
    let r;
    try { r = await api("/api/jobs"); } catch (e) { $("#history").innerHTML = ""; flash("История не загрузилась: " + e.message, "err"); return; }
    if (!alive) return;
    $("#history-empty").hidden = r.jobs.length > 0;
    $("#history").innerHTML = r.jobs.map((j, i) => {
      const [label, kind] = STATUS[j.status] || [j.status, ""];
      const when = new Date(j.created_at).toLocaleString("ru-RU", { day: "numeric", month: "long", hour: "2-digit", minute: "2-digit" });
      const result = j.status === "done" ? `Найдено на карте: ${j.found}, в выдаче: ${j.result_count}`
        : j.status === "error" ? j.error : j.status === "cancelled" ? "Отменён, в список ничего не добавлено" : "Поиск ещё идёт";
      const data = j.map_data_at ? ` · данные карты на ${new Date(j.map_data_at).toLocaleDateString("ru-RU")}` : "";
      const body = `
        <div class="hist-top"><b>№${j.id} · ${esc(when)}</b><span class="hist-status ${kind}">${esc(label)}</span></div>
        <p>${esc(j.niche_title)} · ${esc(j.city_title)}</p>
        <p class="muted">Искал: ${esc(j.categories_title.toLowerCase())} · сколько: ${j.amount}${esc(data)}</p>
        <p class="hist-result">${esc(result)}</p>`;
      const open = j.status === "done" && j.result_count > 0;
      return `<li class="hist" style="animation-delay:${Math.min(i, 20) * 40}ms">${open
        ? `<a class="hist-open" href="/search/${j.id}" data-link>${body}<span class="hist-go">Открыть итог →</span></a>`
        : body}</li>`;
    }).join("");
  })();
  return () => { alive = false; };
};

/* ===== главная: поиск и список ===== */
PAGES.list = () => {
  let alive = true;
  // /search/N — итог одного поиска: только его заведения, без панели поиска
  const resultMatch = location.pathname.match(/^\/search\/(\d+)$/);
  const resultJob = resultMatch ? Number(resultMatch[1]) : null;
  // /work — все взятые в работу, по всем нишам и городам
  const workMode = location.pathname === "/work";
  const fixedMode = !!resultJob || workMode; // страницы без панели поиска
  let stages = [];  // «В работе»: какие этапы показаны; по умолчанию все незавершённые
  let pollTimer = 0;
  let places = [];
  let cats = ["site", "card", "upgrade", "manual"]; // что ищем (и показываем); берётся из настроек
  let showSkipped = false;
  let shownDots = 0;
  let currentJobId = null;

  const stageNames = ["search", "check", "score"];

  function drawChips(d) {
    const s = d.settings, c = d.catalog;
    const src = c.sources.filter((x) => s.sources[x.id]).map((x) => x.title).join(", ") || "ни одной";
    const vals = [s.niches.map((x) => title(c.niches, x)).join(", "), s.cities.map((x) => title(c.cities, x)).join(", "), String(s.amount), src];
    $$("#chips .chip").forEach((chip, i) => { chip.classList.remove("skel"); $("b", chip).textContent = vals[i]; });
    $("#search-btn").disabled = false;
  }

  function rowHtml(p, i) {
    const cats = cache.catalog.categories, st = cache.catalog.statuses;
    const badge = p.status === "new" ? "" : `<span class="badge ${p.status}">${esc(st[p.status])}</span>`;
    const nosite = p.site_on_map === "no" ? '<span class="badge nosite" title="2ГИС отметил: в карточке нет сайта">в 2ГИС без сайта</span>' : "";
    const stale = p.stale ? `<span class="badge stale" title="Запись на карте давно не обновлялась">${p.source_updated_at ? "карта " + p.source_updated_at.slice(0, 4) : "старая запись"}</span>` : "";
    const taken = workMode && p.status_at ? "этап с " + new Date(p.status_at).toLocaleDateString("ru-RU", { day: "numeric", month: "long" }) : "";
    const addr = [taken, workMode ? p.niche_title : "", p.city_title, [p.street, p.housenumber].filter(Boolean).join(", ")].filter(Boolean).join(" · ");
    const contacts = [];
    if (p.category === "manual") contacts.push('<span class="muted">контакты — в карточке 2ГИС</span>');
    else if (!p.phone && p.contacts_url) contacts.push(`<a href="${esc(p.contacts_url)}" target="_blank" rel="noopener">Контакты в 2ГИС</a>`);
    else if (p.phone) contacts.push(`<a href="tel:${esc(p.phone.replace(/[^\d+]/g, ""))}">${esc(p.phone)}</a>${p.more_phones ? `<span class="muted">+${p.more_phones}</span>` : ""}`);
    for (const l of p.links) contacts.push(`<a href="${esc(l.url)}" target="_blank" rel="noopener nofollow">${esc(l.label)}</a>`);
    if (p.no_site_on_map) contacts.push(`<a class="find-site" href="${esc(p.find_site_url)}" target="_blank" rel="noopener">Найти сайт?</a>`);
    return `<li class="row${p.status === "skipped" ? " is-skipped" : ""}" tabindex="0" data-id="${p.id}" style="animation-delay:${Math.min(i, 25) * 40}ms">
      <div class="row-name"><b>${esc(p.name)}${badge}${nosite}${stale}</b>${addr ? `<small>${esc(addr)}</small>` : ""}
        <span class="row-contacts">${contacts.length ? contacts.join("") : '<span class="muted">контактов на карте нет</span>'}</span></div>
      <span class="cat">${esc(cats[p.category] || "")}</span>
      ${p.category === "manual"
        ? '<span class="score manual" title="Без оценки: контакты не известны">?</span>'
        : `<span class="score${p.score >= 60 ? " hi" : ""}" title="Оценка">${p.score}</span>`}</li>`;
  }

  async function drawChannelStats() {
    let r;
    try { r = await api("/api/contact-log/stats"); } catch (e) { return; /* статистика не главное — список и без неё работает */ }
    const box = $("#channel-stats");
    if (!r.channels.length) { box.hidden = true; return; }
    box.innerHTML = `<h2>Какой канал работает</h2><table><thead><tr><th>Канал</th><th title="Сколько раз связался">Всего</th><th title="Ответили">Да</th><th title="Не ответили">Нет</th><th title="Ждём ответа">Ждём</th><th title="Процент ответа">%</th></tr></thead><tbody>${
      r.channels.map((c) => `<tr><td>${esc(c.title)}</td><td>${c.total}</td><td>${c.answered}</td><td>${c.no_answer}</td><td>${c.waiting}</td><td><b>${c.rate === null ? "—" : c.rate + "%"}</b></td></tr>`).join("")
    }</tbody></table><p class="muted small">«Всего» — сколько раз связывался, «Да» — ответили, «Нет» — не ответили. % ответа считается по «да» и «нет», «ждём» не учитывается.</p>`;
    box.hidden = false;
  }

  function drawWorkHead() {
    const pipe = cache.catalog.pipeline, st = cache.catalog.statuses;
    const count = (s) => places.filter((p) => p.status === s).length;
    const active = places.filter((p) => !cache.catalog.closed.includes(p.status)).length;
    $("#result-title").textContent = "В работе";
    $("#result-meta").textContent = `Идёт работа: ${active}. Сначала недавно изменённые. Этап меняется в карточке.`;
    $("#list-title").textContent = "Заведения";
    $("#show-skipped").closest("label").hidden = true;
    const bar = $("#stage-filter");
    bar.hidden = false;
    bar.innerHTML = `<button type="button" data-stage="*">Все в работе <b>${active}</b></button>` +
      pipe.map((s) => `<button type="button" data-stage="${s}">${esc(st[s])} <b>${count(s)}</b></button>`).join("");
    markStages();
  }
  function markStages() {
    const activeAll = cache.catalog.pipeline.filter((s) => !cache.catalog.closed.includes(s));
    for (const b of $$("#stage-filter button")) {
      const on = b.dataset.stage === "*" ? stages.length === activeAll.length && activeAll.every((s) => stages.includes(s))
        : stages.length === 1 && stages[0] === b.dataset.stage;
      b.classList.toggle("on", on); b.setAttribute("aria-pressed", String(on));
    }
  }

  function drawResultHead(job) {
    const when = new Date(job.created_at).toLocaleString("ru-RU", { day: "numeric", month: "long", hour: "2-digit", minute: "2-digit" });
    const data = job.map_data_at ? ` · данные карты на ${new Date(job.map_data_at).toLocaleDateString("ru-RU")}` : "";
    $("#result-title").textContent = `Итог поиска №${job.id}`;
    $("#result-meta").textContent = `${when} · ${job.niche_title} · ${job.city_title} · искал: ${job.categories_title.toLowerCase()}${data}. Найдено на карте: ${job.found}, в выдаче: ${job.result_count}.`;
    $("#list-title").textContent = "Что выдал этот поиск";
  }

  function drawRows() {
    // в итоге поиска показываем всё, что он выдал, независимо от «Что ищу»
    const visible = workMode ? places.filter((p) => stages.includes(p.status))
      : places.filter((p) => (resultJob || cats.includes(p.category)) && (showSkipped || p.status !== "skipped"));
    $("#rows").innerHTML = visible.map(rowHtml).join("");
    const empty = $("#empty");
    if (!places.length) {
      empty.textContent = workMode ? "Пока никого. В карточке заведения нажми «1 — беру в работу», и оно появится здесь."
        : resultJob ? "Этот поиск ничего не выдал: новых подходящих заведений не нашлось." : "Пока пусто. Нажми «Найти клиентов».";
      empty.hidden = false;
    }
    else if (!visible.length) {
      const hiddenSkipped = places.filter((p) => p.status === "skipped" && cats.includes(p.category)).length;
      empty.textContent = hiddenSkipped ? `В выбранных категориях только пропущенные (${hiddenSkipped}). Включи «Показывать пропущенные».` : "В выбранных категориях пока никого нет. Нажми «Найти клиентов».";
      empty.hidden = false;
    } else empty.hidden = true;
  }

  async function loadPlaces() {
    try {
      if (workMode) {
        const r = await api("/api/places/work");
        if (!alive) return;
        places = r.places;
        drawWorkHead();
        drawRows();
        drawChannelStats();
        return;
      }
      if (resultJob) {
        const r = await api(`/api/jobs/${resultJob}/places`);
        if (!alive) return;
        places = r.places;
        drawResultHead(r.job);
        drawRows();
        return;
      }
      const r = await api("/api/places");
      if (!alive) return;
      places = r.places;
      $("#list-title").textContent = `${r.niche} · ${r.city}`;
      drawRows();
    } catch (e) {
      $("#rows").innerHTML = "";
      flash("Список не загрузился: " + e.message, "err");
    }
  }

  /* --- радар --- */
  function radarPoints(job) {
    const dots = $("#radar-dots");
    if (!job.points.length) return;
    const [lat0, lon0] = job.center || [
      job.points.reduce((a, p) => a + p[0], 0) / job.points.length,
      job.points.reduce((a, p) => a + p[1], 0) / job.points.length];
    const k = Math.cos(lat0 * Math.PI / 180);
    const xy = job.points.map(([lat, lon]) => [(lon - lon0) * k, lat - lat0]);
    const maxR = Math.max(1e-6, ...xy.map(([x, y]) => Math.hypot(x, y)));
    for (let i = shownDots; i < xy.length; i++) {
      const [x, y] = xy[i];
      const d = document.createElement("span");
      d.className = "dot";
      d.style.left = (50 + (x / maxR) * 44) + "%";
      d.style.top = (50 - (y / maxR) * 44) + "%";
      d.style.animationDelay = REDUCED ? "0ms" : Math.min(i - shownDots, 60) * 35 + "ms";
      dots.appendChild(d);
    }
    shownDots = xy.length;
  }

  function drawJob(job) {
    const running = job.status === "queued" || job.status === "running";
    // Радар виден, пока поиск идёт, и после завершения поиска, за которым следила эта страница.
    $("#job").hidden = !(running || (job.status === "done" && currentJobId === job.id));
    $("#radar").classList.toggle("done", !running);
    const idx = stageNames.indexOf(job.stage);
    $$("#stages li").forEach((li, i) => {
      li.classList.toggle("active", running && i === idx);
      li.classList.toggle("done", job.status === "done" || i < idx);
    });
    let count = job.found, label = "найдено на карте", sub = `${job.niche_title} · ${job.city_title} · ищу: ${job.categories_title.toLowerCase()}`;
    if (job.stage === "check") { count = job.checked; label = `из ${job.to_check} сайтов проверено`; sub += ` · найдено ${job.found}`; }
    if (job.stage === "score") { count = job.scored; label = `из ${job.found} оценено`; }
    if (job.status === "done") { count = job.result_count; label = "в списке"; }
    $("#job-count").textContent = count;
    $("#job-count-label").textContent = label;
    $("#job-sub").textContent = sub;
    radarPoints(job);
    $("#search-btn").disabled = running;
    $("#search-btn").textContent = running ? "Идёт поиск…" : "Найти клиентов";
    const cancelBtn = $("#cancel-btn");
    cancelBtn.hidden = !running;
    cancelBtn.disabled = !!job.cancel_requested;
    cancelBtn.textContent = job.cancel_requested ? "Останавливаю…" : "Отменить поиск";

    const errBox = $("#job-error");
    if (job.status === "error") {
      $("#job").hidden = true;
      $("#job-error-text").textContent = `Поиск №${job.id} (${job.niche_title}, ${job.city_title}) не завершён: ${job.error}`;
      errBox.hidden = false; errBox.dataset.job = job.id;
    } else errBox.hidden = true;
  }

  async function poll(jobId) {
    if (!alive) return;
    let job;
    try { job = (await api(`/api/jobs/${jobId}`)).job; }
    catch (e) {
      flash("Не удаётся узнать, как идёт поиск: " + e.message + " Пробую ещё раз…", "warn");
      pollTimer = setTimeout(() => poll(jobId), 4000); return;
    }
    if (!alive) return;
    drawJob(job);
    if (job.status === "queued" || job.status === "running") { pollTimer = setTimeout(() => poll(jobId), 1200); return; }
    currentJobId = null;
    if (job.status === "done") {
      const dataNote = job.map_data_at ? ` Данные карты на ${new Date(job.map_data_at).toLocaleDateString("ru-RU")}.` : "";
      const notice = [job.message + dataNote, job.result_count ? "ok" : "warn", true]; // итог не прячется сам
      $("#job-count-label").textContent = "в выдаче — готово";
      $("#job").classList.add("finished");
      await sleep(REDUCED ? 0 : 900);          // дать увидеть итоговое число
      if (!alive) return;
      const panel = $("#job");
      if (!REDUCED) {
        panel.style.height = panel.offsetHeight + "px";
        void panel.offsetHeight;
        panel.classList.add("collapsing");      // плавно сворачивается
        await sleep(320);
      }
      if (!alive) return;
      navigate(`/search/${job.id}`, { notice });
    } else if (job.status === "cancelled") {
      $("#job").hidden = true;
      flash(job.message || "Поиск отменён. В список ничего не добавлено.", "warn", true);
    }
  }

  async function startSearch() {
    clearFlash();
    $("#search-btn").disabled = true;
    shownDots = 0; $("#radar-dots").innerHTML = "";
    try {
      const r = await api("/api/search", { method: "POST" });
      currentJobId = r.job_id;
    } catch (e) {
      if (e.status === 409 && e.data && e.data.job_id) { currentJobId = e.data.job_id; flash(e.message, "warn"); }
      else { flash("Поиск не запустился: " + e.message, "err"); $("#search-btn").disabled = false; return; }
    }
    $("#job-error").hidden = true;
    $("#job").hidden = false;
    poll(currentJobId);
  }

  $("#search-btn").addEventListener("click", startSearch);
  $("#cancel-btn").addEventListener("click", async () => {
    const id = currentJobId; if (!id) return;
    const btn = $("#cancel-btn"); btn.disabled = true; btn.textContent = "Останавливаю…";
    try { await api(`/api/jobs/${id}/cancel`, { method: "POST" }); }
    catch (e) {
      // 409 — поиск успел закончиться сам; опрос покажет итог
      flash((e.status === 409 ? "" : "Отмена не сработала: ") + e.message, "warn");
      btn.disabled = false; btn.textContent = "Отменить поиск";
    }
  });
  $("#retry-btn").addEventListener("click", async () => {
    const id = $("#job-error").dataset.job;
    shownDots = 0; $("#radar-dots").innerHTML = "";
    try {
      const r = await api(`/api/jobs/${id}/retry`, { method: "POST" });
      currentJobId = r.job_id;
    } catch (e) {
      if (e.status === 409 && e.data && e.data.job_id) currentJobId = e.data.job_id;
      else { flash("Повтор не запустился: " + e.message, "err"); return; }
    }
    $("#job-error").hidden = true; $("#job").hidden = false;
    poll(currentJobId);
  });

  const ALL_CATS = ["site", "card", "upgrade", "manual"];
  function markCats() {
    for (const b of $$("#cat-filter button")) {
      const on = b.dataset.cat === "*" ? cats.length === ALL_CATS.length : cats.includes(b.dataset.cat);
      b.classList.toggle("on", on); b.setAttribute("aria-pressed", String(on));
    }
  }
  $("#cat-filter").addEventListener("click", async (ev) => {
    const b = ev.target.closest("button[data-cat]"); if (!b) return;
    const prev = cats;
    let next;
    if (b.dataset.cat === "*") next = [...ALL_CATS];
    else next = cats.includes(b.dataset.cat) ? cats.filter((x) => x !== b.dataset.cat) : [...cats, b.dataset.cat];
    if (!next.length) { flash("Нужна хотя бы одна категория — эту не выключаю.", "warn"); return; }
    if (next.length === prev.length && next.every((x) => prev.includes(x))) { flash("Уже выбраны все категории — ничего не изменилось.", "warn"); return; }
    cats = ALL_CATS.filter((x) => next.includes(x));
    markCats(); drawRows();
    try {
      const r = await api("/api/settings", { method: "PUT", body: { categories: cats } });
      cache = { ...cache, settings: r.settings };
      loadPlaces(); // сервер отдаёт заведения только выбранных категорий
      flash("Следующий поиск будет искать: " + cats.map((c) => cache.catalog.categories[c].toLowerCase()).join(", ") + ".");
    } catch (e) {
      cats = prev; markCats(); drawRows();
      flash("Фильтр не сохранился, вернул прежний: " + e.message, "err");
    }
  });
  $("#show-skipped").addEventListener("change", (ev) => { showSkipped = ev.target.checked; drawRows(); });

  /* --- карточка --- */
  let openId = null;
  let openCardData = null; // данные открытой карточки — чтобы перерисовать её после отметки
  let lastFocus = null;
  const layer = $("#card-layer");

  function closeCard() {
    layer.hidden = true; openId = null;
    if (lastFocus) lastFocus.focus();
  }

  function cardHtml(p) {
    const cats = cache.catalog.categories, st = cache.catalog.statuses;
    const addr = [p.street, p.housenumber].filter(Boolean).join(", ") || "улица не указана на карте";
    const contacts = [];
    for (const ph of p.phones) contacts.push(`<li>Телефон: <a href="tel:${esc(ph.replace(/[^\d+]/g, ""))}">${esc(ph)}</a></li>`);
    if (p.website) contacts.push(`<li>Сайт: <a href="${esc(p.website)}" target="_blank" rel="noopener nofollow">${esc(p.website)}</a></li>`);
    for (const c of p.channels) contacts.push(`<li>${esc(c.label)}: ${c.url ? `<a href="${esc(c.url)}" target="_blank" rel="noopener nofollow">${esc(c.value)}</a>` : esc(c.value)}</li>`);
    const parts = p.score_parts.map((x) => `<li><span>${esc(x.label)}</span><b>${x.points > 0 ? "+" : ""}${x.points}</b></li>`).join("");
    let site = "";
    if (p.website && p.site_check) {
      const s = p.site_check;
      site = s.opened
        ? `Открылся (код ${s.status_code}${s.final_url && s.final_url !== s.url ? `, переадресация на ${esc(s.final_url)}` : ""}). https: ${s.https ? "да" : "нет"}, мобильная версия: ${s.viewport ? "да" : "нет"}, год в подвале: ${s.footer_year || "не найден"}, текста на главной: ${s.text_len} симв., ссылок на другие страницы: ${s.internal_links}, битых из проверенных: ${s.broken_links} из ${s.tested_links}.`
        : `Сайт не открывается: ${esc(s.error)}${s.status_code ? ` (код ${s.status_code})` : ""}.`;
    }
    const manual = p.category === "manual";
    const fromOsm = p.contacts_from === "osm" ? '<p class="muted small">Контакты взяты из OpenStreetMap: 2ГИС их не отдаёт.</p>' : "";
    return `
      <h2 id="pc-name">${esc(p.name)}</h2>
      ${manual ? `<p><a class="btn full" href="${esc(p.object_url)}" target="_blank" rel="noopener">Открыть в 2ГИС: телефон и сайт</a></p>` : ""}
      <p class="muted">${esc(p.city_title)}, ${esc(addr)}</p>
      <p><b>${esc(cats[p.category] || "")}</b> · ${manual ? "без оценки" : `оценка <b>${p.score}</b> из 100`} · статус: <b id="pc-status">${esc(st[p.status])}</b></p>
      <section class="pc-sec"><h3>Связаться</h3>${manual ? "<p class='muted'>2ГИС не отдал контакты, в OpenStreetMap этого заведения нет — смотри карточку в 2ГИС.</p>"
        : contactButtons(p) || (p.source_title === "2ГИС" ? `<p><a class="btn full" href="${esc(p.object_url)}" target="_blank" rel="noopener">Открыть в 2ГИС: телефон и мессенджеры</a></p><p class="muted small">2ГИС не отдаёт контакты бесплатному ключу, в OpenStreetMap их нет.</p>` : "<p class='muted'>На карте контактов нет.</p>")}${manual ? "" : fromOsm}
        <p class="contact-ask" id="contact-ask" hidden></p></section>

      ${siteBlock(p)}
      <section class="pc-sec"><h3>Что предложить</h3><p>${esc(p.offer)}</p></section>
      ${manual ? `<section class="pc-sec"><h3>Почему без оценки</h3><p>Оценку считают по сайту и контактам, а их карта не отдала. Посмотри в 2ГИС и реши сам.</p></section>`
        : `<section class="pc-sec"><h3>Из чего сложилась оценка</h3><ul class="parts">${parts}<li class="total"><span>Итого (от 0 до 100)</span><b>${p.score}</b></li></ul></section>`}
      ${site ? `<section class="pc-sec"><h3>Проверка сайта</h3><p>${site}</p></section>` : ""}

      <section class="pc-sec"><h3>На карте</h3><p>${p.source_updated_at
        ? `Запись обновлена или проверена: <b>${new Date(p.source_updated_at).toLocaleDateString("ru-RU")}</b>${p.stale ? " — давно, проверь по телефону, работает ли." : "."}`
        : "Дата обновления записи неизвестна — проверь по телефону, работает ли."}<br>
        <a href="${esc(p.object_url)}" target="_blank" rel="noopener">Открыть объект в ${esc(p.source_title)}</a><br><small class="muted">${esc(p.attribution)}</small></p></section>
      ${stageButtons(p)}
      ${mockupButton(p)}
      ${contactLogHtml(p)}
      <p class="pc-status error" id="pc-error" role="alert" hidden></p>`;
  }

  // Кнопки связи: только те каналы, что есть у заведения. Кнопка лишь открывает ссылку.
  const CH_OF = { WhatsApp: "whatsapp", Telegram: "telegram", Instagram: "instagram", VK: "vk", "Почта": "email" };
  function contactButtons(p) {
    const main = [], extra = [];
    const tel = (ph) => "tel:" + ph.replace(/[^\d+]/g, "");
    p.phones.forEach((ph, i) => main.push(
      `<a class="cbtn call" href="${esc(tel(ph))}" data-log="call"><span>${i ? "Ещё номер" : "Позвонить"}</span><small>${esc(ph)}</small></a>`));
    const order = ["WhatsApp", "Telegram", "Instagram", "VK"];
    for (const label of order) for (const c of p.channels.filter((x) => x.label === label && x.url)) {
      main.push(`<a class="cbtn ${CH_OF[label]}" href="${esc(c.url)}" target="_blank" rel="noopener nofollow" data-log="${CH_OF[label]}"><span>${label === "VK" ? "ВКонтакте" : label}</span><small>${esc(c.value.replace(/^https?:\/\/(www\.)?/, ""))}</small></a>`);
    }
    if (p.website) main.push(`<a class="cbtn site" href="${esc(p.website)}" target="_blank" rel="noopener nofollow" data-log="site"><span>Сайт</span><small>${esc(p.website.replace(/^https?:\/\/(www\.)?/, ""))}</small></a>`);
    for (const c of p.channels.filter((x) => !order.includes(x.label) && x.url)) {
      extra.push(`<a class="cbtn extra" href="${esc(c.url)}" target="_blank" rel="noopener nofollow" data-log="${CH_OF[c.label] || "other"}"><span>${esc(c.label)}</span><small>${esc(c.value.replace(/^(mailto:|https?:\/\/(www\.)?)/, ""))}</small></a>`);
    }
    if (!main.length && !extra.length) return "";
    return `<div class="cbtns">${main.join("")}${extra.join("")}</div>
      <p class="muted small">Кнопка только открывает звонок или приложение — агент ничего не отправляет.</p>`;
  }

  // Отметки контакта: канал, дата, ответили ли
  function contactLogHtml(p) {
    const chs = cache.catalog.contact_channels, log = p.contact_log || [];
    const when = (d) => new Date(d).toLocaleString("ru-RU", { day: "numeric", month: "long", hour: "2-digit", minute: "2-digit" });
    const ans = (e) => e.answered === true ? "ответили" : e.answered === false ? "не ответили" : "ждём ответа";
    const items = log.map((e) => `<li class="clog-item a-${e.answered === true ? "yes" : e.answered === false ? "no" : "wait"}" data-entry="${e.id}">
        <div><b>${esc(chs[e.channel] || e.channel)}</b> · ${esc(when(e.contacted_at))} · <span class="clog-ans">${ans(e)}</span></div>
        <div class="clog-btns">
          <button type="button" data-answer="yes" ${e.answered === true ? "disabled" : ""}>Ответили</button>
          <button type="button" data-answer="no" ${e.answered === false ? "disabled" : ""}>Не ответили</button>
          <button type="button" data-answer="wait" ${e.answered === null ? "disabled" : ""}>Ждём</button>
          <button type="button" class="clog-del" aria-label="Удалить отметку">×</button>
        </div></li>`).join("");
    return `<section class="pc-sec clog"><h3>Отметки контакта</h3>
      ${log.length ? `<ul class="clog-list">${items}</ul>` : `<p class="muted">Пока не связывался. Нажми кнопку связи выше — агент спросит, отметить ли.</p>`}
      <details class="clog-manual"><summary>Отметить вручную</summary>
        <div class="clog-chips">${Object.entries(chs).map(([k, t]) => `<button type="button" data-log-manual="${k}">${esc(t)}</button>`).join("")}</div>
      </details></section>`;
  }

  async function logContact(channel) {
    const id = openId; if (!id) return;
    const chs = cache.catalog.contact_channels, st = cache.catalog.statuses;
    try {
      const r = await api(`/api/places/${id}/contact-log`, { method: "POST", body: { channel } });
      openCardData.contact_log = r.contact_log;
      if (r.status_changed) {
        openCardData.status = r.status;
        const row = places.find((x) => x.id === id); if (row) { row.status = r.status; row.status_at = new Date().toISOString(); }
        drawRows();
      }
      $("#pc-body").innerHTML = cardHtml(openCardData);
      flash(`Отмечено: ${chs[channel]}${r.status_changed ? `. Этап — «${st[r.status]}»` : ""}.`);
    } catch (e) { flash("Отметка не сохранилась: " + e.message, "err"); }
  }

  async function answerContact(entryId, answered) {
    try {
      const r = await api(`/api/contact-log/${entryId}/answer`, { method: "POST", body: { answered } });
      openCardData.contact_log = r.contact_log;
      $("#pc-body").innerHTML = cardHtml(openCardData);
    } catch (e) { flash("Не сохранилось: " + e.message, "err"); }
  }

  async function deleteContact(entryId) {
    try {
      const r = await api(`/api/contact-log/${entryId}`, { method: "DELETE" });
      openCardData.contact_log = r.contact_log;
      $("#pc-body").innerHTML = cardHtml(openCardData);
      flash("Отметка удалена.");
    } catch (e) { flash("Не удалилось: " + e.message, "err"); }
  }

  // «На карте сайта нет — проверь»: поиск в Яндексе и поле для адреса, если сайт нашёлся
  function siteBlock(p) {
    if (p.site_on_map === "no" && !p.website && !p.website_manual) {
      return `<section class="pc-sec site-box ok"><h3>Сайта нет — проверено 2ГИС</h3>
        <p>В карточке 2ГИС у заведения нет сайта: это отметка самой карты, не догадка агента.</p></section>`;
    }
    const noSite = !p.website && ["site", "card", "manual"].includes(p.category);
    const manual = p.website_manual
      ? `<p class="muted small">Адрес сайта вписан тобой: ${esc(p.website_manual)}.</p>` : "";
    if (!noSite && !p.website_manual) return "";
    return `<section class="pc-sec site-box"><h3>Есть ли у них сайт?</h3>
      ${noSite ? `<p>${p.site_on_map === "yes" ? "В 2ГИС у них сайт есть, но адрес закрыт бесплатным ключом. Найди его и проверь, не старый ли:" : "На карте сайт не указан, но он может быть. Проверь за минуту:"}</p>
      <p><a class="btn ghost full" href="${esc(p.find_site_url)}" target="_blank" rel="noopener">Найти сайт в Яндексе</a></p>` : manual}
      <form class="site-form" data-id="${p.id}">
        <label for="site-url">${p.website_manual ? "Другой адрес сайта" : "Нашёл сайт — впиши адрес"}</label>
        <div class="site-row"><input id="site-url" type="text" inputmode="url" autocomplete="off" placeholder="например, kolesa34.ru" value="${esc(p.website_manual)}">
        <button class="btn small" type="submit">Проверить сайт</button></div>
        ${p.website_manual ? '<button class="btn ghost small clear-site" type="button">Сайта нет — убрать адрес</button>' : ""}
        <p class="site-result" role="status" hidden></p>
      </form></section>`;
  }

  async function saveSite(form, url) {
    const id = Number(form.dataset.id);
    const out = $(".site-result", form), btn = $("button[type=submit]", form);
    btn.disabled = true; btn.textContent = "Проверяю…"; out.hidden = true;
    try {
      const r = await api(`/api/places/${id}/website`, { method: "POST", body: { url } });
      const p = { ...r.place, contact_log: openCardData ? openCardData.contact_log : [] }, cats = cache.catalog.categories;
      openCardData = p;
      const row = places.find((x) => x.id === id);
      if (row) Object.assign(row, { category: p.category, score: p.score, no_site_on_map: false });
      const verdict = !url ? "Адрес убран, категория пересчитана по данным карты."
        : p.category ? `Сайт проверен: «${cats[p.category]}», оценка ${p.score}.`
        : "Сайт проверен: в порядке — предлагать нечего, заведение уйдёт из списка.";
      $("#pc-body").innerHTML = cardHtml(p);
      flash(verdict, p.category ? "ok" : "warn");
      drawRows();
    } catch (e) {
      out.textContent = "Не сохранилось: " + e.message; out.className = "site-result error"; out.hidden = false;
      btn.disabled = false; btn.textContent = "Проверить сайт";
    }
  }

  // До «беру в работу» — две кнопки; после — этапы проекта, текущий подсвечен
  function stageButtons(p) {
    const st = cache.catalog.statuses, pipe = cache.catalog.pipeline;
    if (!pipe.includes(p.status)) {
      return `<div class="pc-actions">
        <button class="btn" type="button" data-status="work">1 — беру в работу</button>
        <button class="btn ghost" type="button" data-status="skipped">2 — пропускаю</button>
        <button class="btn ghost reset" type="button" data-status="new" ${p.status === "new" ? "hidden" : ""}>Вернуть в «новое»</button>
      </div>`;
    }
    return `<section class="pc-sec"><h3>Этап проекта</h3>
      <div class="stage-actions">${pipe.map((s) => `<button type="button" class="stage-btn${s === p.status ? " on" : ""}" data-status="${s}" aria-pressed="${s === p.status}">${esc(st[s])}</button>`).join("")}</div>
      <button class="btn ghost full reset" type="button" data-status="new">Вернуть в «новое» (убрать из работы)</button></section>`;
  }

  // «Сборка М»: снимок карточки и промт для Claude Code
  function mockupButton(p) {
    const can = ["site", "card", "upgrade"].includes(p.category);
    return `<section class="pc-sec"><h3>Макет</h3>
      <button class="btn ghost full" type="button" data-mockup ${can ? "" : "disabled"}>${p.queued_task_id ? `Уже в очереди (задача №${p.queued_task_id})` : "Сборка М"}</button>
      <p class="muted small">${can ? "Агент сохранит снимок карточки и соберёт промт. Макет делает Claude Code по этому промту."
        : "Сборка доступна для «создания сайта», «создания визитки» и «доработки»."}</p></section>`;
  }

  async function makeMockup(btn) {
    const id = openId; if (!id) return;
    btn.disabled = true;
    try {
      const r = await api(`/api/places/${id}/mockup`, { method: "POST" });
      if (openCardData && openCardData.id === id) {
        openCardData.queued_task_id = r.task.id;
        $("#pc-body").innerHTML = cardHtml(openCardData);
      }
      promptDialog(r.task, { warnings: r.warnings, note: r.existing
        ? `Задача №${r.task.id} уже в очереди — вторую не создаю. Ниже её промт.`
        : `Задача №${r.task.id} поставлена в очередь. Она видна на странице «Макеты».` });
    } catch (e) { flash("Задача не создалась: " + e.message, "err", true); btn.disabled = false; }
  }

  async function openCard(id, rowEl) {
    lastFocus = rowEl;
    openId = id;
    $("#pc-body").innerHTML = '<div class="skel" style="height:28px;width:70%;border-radius:8px;margin-bottom:12px"></div><div class="skel" style="height:16px;width:50%;border-radius:6px;margin-bottom:24px"></div><div class="skel" style="height:120px;border-radius:12px"></div>';
    layer.hidden = false;
    $("#place-card").focus();
    try {
      const p = await api(`/api/places/${id}`);
      if (openId !== id) return;
      openCardData = p;
      $("#pc-body").innerHTML = cardHtml(p);
    } catch (e) {
      $("#pc-body").innerHTML = `<p class="error">Карточка не открылась: ${esc(e.message)}</p>`;
    }
  }

  async function setStatus(status) {
    const id = openId; if (!id) return;
    const err = $("#pc-error"); if (err) err.hidden = true;
    const st = cache.catalog.statuses;
    try {
      const r = await api(`/api/places/${id}/status`, { method: "POST", body: { status } });
      const p = places.find((x) => x.id === id);
      if (!r.changed) { flash(`Статус уже «${st[status]}» — ничего не изменилось.`, "warn"); return; }
      if (p) { p.status = status; p.status_at = new Date().toISOString(); }
      flash(`«${p ? p.name : "Запись"}»: ${st[status].toLowerCase()}.`);
      closeCard();
      const row = $(`.row[data-id="${id}"]`);
      if (row && ((status === "skipped" && !showSkipped) || (workMode && !stages.includes(status))) && !REDUCED) {
        row.classList.add("fade-out");
        await sleep(220);
      }
      drawRows();
      if (workMode) drawWorkHead();
    } catch (e) {
      if (err) { err.textContent = "Статус не сохранился: " + e.message; err.hidden = false; }
      else flash("Статус не сохранился: " + e.message, "err");
    }
  }

  $("#rows").addEventListener("click", (ev) => {
    if (ev.target.closest(".row-contacts a")) return; // звонок или соцсеть, а не карточка
    const row = ev.target.closest(".row[data-id]"); if (row) openCard(Number(row.dataset.id), row);
  });
  $("#rows").addEventListener("keydown", (ev) => {
    const row = ev.target.closest(".row[data-id]");
    if (row && (ev.key === "Enter" || ev.key === " ")) { ev.preventDefault(); openCard(Number(row.dataset.id), row); }
  });
  layer.addEventListener("submit", (ev) => {
    const form = ev.target.closest(".site-form"); if (!form) return;
    ev.preventDefault();
    const url = $("#site-url", form).value.trim();
    if (!url) { const o = $(".site-result", form); o.textContent = "Впиши адрес сайта."; o.className = "site-result error"; o.hidden = false; return; }
    saveSite(form, url);
  });
  layer.addEventListener("click", (ev) => {
    const cb = ev.target.closest("a[data-log]");
    if (cb) { // ссылка открывается сама; спрашиваем, отметить ли контакт
      const chs = cache.catalog.contact_channels, ask = $("#contact-ask");
      ask.innerHTML = `Связался через «${esc(chs[cb.dataset.log])}»? <button type="button" class="btn small" data-log-confirm="${cb.dataset.log}">Отметить</button> <button type="button" class="btn small ghost" data-ask-no>Нет</button>`;
      ask.hidden = false;
      return;
    }
    const conf = ev.target.closest("[data-log-confirm]"); if (conf) { logContact(conf.dataset.logConfirm); return; }
    if (ev.target.closest("[data-ask-no]")) { $("#contact-ask").hidden = true; return; }
    const man = ev.target.closest("[data-log-manual]"); if (man) { logContact(man.dataset.logManual); return; }
    const ansBtn = ev.target.closest("[data-answer]");
    if (ansBtn) {
      const v = ansBtn.dataset.answer; answerContact(Number(ansBtn.closest("[data-entry]").dataset.entry), v === "yes" ? true : v === "no" ? false : null);
      return;
    }
    const del = ev.target.closest(".clog-del"); if (del) { deleteContact(Number(del.closest("[data-entry]").dataset.entry)); return; }
    const mk = ev.target.closest("button[data-mockup]"); if (mk) { makeMockup(mk); return; }
    const clear = ev.target.closest(".clear-site");
    if (clear) { saveSite(clear.closest(".site-form"), ""); return; }
    if (ev.target.closest("[data-close]")) closeCard();
    const b = ev.target.closest("button[data-status]"); if (b) setStatus(b.dataset.status);
  });
  const onKey = (ev) => {
    if (layer.hidden || !$("#dlg-layer").hidden) return;
    if (ev.key === "Escape") closeCard();
    else if (ev.key === "1" && $(".pc-actions")) setStatus("work");
    else if (ev.key === "2" && $(".pc-actions")) setStatus("skipped");
  };
  document.addEventListener("keydown", onKey);

  /* --- старт страницы --- */
  if (fixedMode) {
    $("#result-head").hidden = false;
    $(".search-bar").hidden = true;
    $("#job").hidden = true;
    $("#job-error").hidden = true;
    (async () => {
      try { await loadSettings(true); } catch (e) { flash(e.message, "err"); return; }
      stages = cache.catalog.pipeline.filter((x) => !cache.catalog.closed.includes(x));
      loadPlaces();
    })();
    $("#stage-filter").addEventListener("click", (ev) => {
      const b = ev.target.closest("button[data-stage]"); if (!b) return;
      stages = b.dataset.stage === "*" ? cache.catalog.pipeline.filter((x) => !cache.catalog.closed.includes(x)) : [b.dataset.stage];
      markStages(); drawRows();
    });
    return () => { alive = false; clearTimeout(pollTimer); document.removeEventListener("keydown", onKey); };
  }
  (async () => {
    try { const d = await loadSettings(true); drawChips(d); cats = [...d.settings.categories]; markCats(); }
    catch (e) { flash(e.message, "err"); return; }
    loadPlaces();
    try {
      const { job } = await api("/api/jobs/latest");
      if (!alive || !job) return;
      if (job.status === "queued" || job.status === "running") {
        currentJobId = job.id; $("#job").hidden = false; poll(job.id);
      } else if (job.status === "error") drawJob(job);
    } catch (e) { flash("Не удалось узнать состояние поиска: " + e.message, "warn"); }
  })();

  return () => { alive = false; clearTimeout(pollTimer); document.removeEventListener("keydown", onKey); };
};

initPage();
try {
  const n = sessionStorage.getItem("notice");
  if (n) { sessionStorage.removeItem("notice"); flash(...JSON.parse(n)); }
} catch (e) { /* хранилище недоступно — сообщение после полной перезагрузки не покажется */ }
