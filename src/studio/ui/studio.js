const el = id => document.getElementById(id);
let site = location.pathname.slice(1);
let data;
let dirty = false;
let busy = false;
let feedback;
const labels = {
  services: "Servicios", contact: "Contacto", opening_hours: "Horarios",
  phone: "Teléfono", whatsapp: "WhatsApp", email: "Correo", address: "Dirección",
  name: "Nombre", price: "Precio", description: "Descripción",
  monday: "Lunes", tuesday: "Martes", wednesday: "Miércoles", thursday: "Jueves",
  friday: "Viernes", saturday: "Sábado", sunday: "Domingo"
};
function node(tag, text, parent) {
  const item = document.createElement(tag);
  item.textContent = text;
  parent.append(item);
  return item;
}
function notify(text) {
  el("notice").textContent = text;
  el("notice").hidden = false;
  clearTimeout(feedback);
  feedback = setTimeout(() => el("notice").hidden = true, 5000);
}
async function api(path, body, method = "POST") {
  const response = await fetch("/api/" + path, body ? {
    method, headers: {"Content-Type":"application/json", "X-Studio":"1"},
    body: JSON.stringify(body)
  } : {});
  if (response.status === 401 && path !== "login") {
    if (data) {
      dirty = false;
      location.reload();
      throw Error("Sesión caducada.");
    }
    el("workspace").hidden = true;
    el("login").hidden = false;
    throw Error("Inicia sesión para continuar.");
  }
  if (response.status === 204) return;
  const result = await response.json();
  if (!response.ok) throw Error(typeof result.detail === "string" ? result.detail : "Revisa los datos.");
  return result;
}
function guard(fn) {
  return async event => {
    event?.preventDefault();
    if (busy) return;
    busy = true;
    try { await fn(event); }
    catch (error) { notify(error.message); }
    finally { busy = false; }
  };
}
function view(id) {
  document.querySelectorAll("article > section").forEach(section => section.hidden = section.id !== id);
  document.querySelectorAll("nav button").forEach(button => button.classList.toggle("active", button.dataset.view === id));
  document.querySelector("iframe").src = id === "preview" ? "/preview/" + site + "/" : "about:blank";
}
function sync() {
  dirty = [...el("fields").querySelectorAll("input")].some(input => input.value !== data.values[input.name]);
  el("save").disabled = !dirty;
  el("publish").disabled = dirty || data.live === data.revision;
  el("state").textContent = dirty ? "Cambios sin guardar" : "Versión " + data.revision + " guardada";
}
function editor() {
  const previous = el("tabs").querySelector(".active")?.textContent;
  el("tabs").replaceChildren();
  el("fields").replaceChildren();
  const tabs = [];
  for (const group of ["services", "contact", "opening_hours"]) {
    const keys = Object.keys(data.values).filter(key => key.startsWith(group + "."));
    if (!keys.length) continue;
    const tab = node("button", labels[group], el("tabs"));
    const panel = node("div", "", el("fields"));
    tabs.push({tab, panel});
    tab.onclick = () => tabs.forEach(item => {
      item.tab.classList.toggle("active", item.tab === tab);
      item.panel.hidden = item.tab !== tab;
    });
    const cards = new Map();
    for (const key of keys) {
      const [, id, field] = key.split(".");
      const cardId = group === "services" ? id : group;
      if (!cards.has(cardId)) {
        const card = node("div", "", panel);
        card.className = "card " + group;
        cards.set(cardId, card);
        if (group === "services" && !keys.includes(group + "." + id + ".name")) node("strong", id, card);
      }
      const label = node("label", labels[group === "services" ? field : id], cards.get(cardId));
      label.className = field || id;
      const input = node("input", "", label);
      input.name = key;
      input.value = data.values[key] ?? "";
      input.oninput = sync;
    }
  }
  (tabs.find(item => item.tab.textContent === previous) || tabs[0])?.tab.click();
  sync();
}
function chart() {
  el("chart").replaceChildren();
  const max = Math.max(1, ...Object.values(data.views));
  el("total").textContent = Object.values(data.views).reduce((a,b) => a+b, 0);
  for (let i=6; i>=0; i--) {
    const day = new Date(Date.now() - i*86400000).toISOString().slice(0,10);
    const count = data.views[day] || 0;
    const col = node("div", "", el("chart"));
    node("strong", count, col);
    const bar = node("progress", "", col);
    bar.max = max;
    bar.value = count;
    node("span", day.slice(5).split("-").reverse().join("/"), col);
  }
}
async function refresh() {
  data = await api("sites/" + site);
  el("name").textContent = data.name;
  el("status").textContent = data.live === data.revision ? "Publicado" : "Borrador";
  el("new-reservation").hidden = !data.reservations_enabled;
  editor();
  chart();
  el("versions").textContent = data.releases.length ? "" : "Todavía no hay versiones publicadas.";
  for (const item of data.releases) {
    const row = node("div", "", el("versions"));
    row.className = "card row";
    node("strong", "Versión " + item.revision, row);
    node("span", item.stamp + " UTC", row);
    const restore = node("button", "Recuperar borrador", row);
    restore.onclick = () => confirmChange("¿Sustituir el borrador por esta versión?", "restore", {version:String(item.revision)});
  }
}
async function change(action, values) {
  await api("sites/" + site + "/" + action, {revision:data.revision, values});
  await refresh();
  view("edit");
  notify(action === "publish" ? "Versión publicada" : "Borrador guardado");
}
function confirmChange(text, action, values = {}) {
  const dialog = el("content-confirmation");
  el("question").textContent = text;
  dialog.returnValue = "";
  dialog.onclose = guard(async () => {
    if (dialog.returnValue === "ok") await change(action, values);
  });
  dialog.showModal();
}
async function start() {
  const profile = await api("sites");
  el("account").textContent = profile.email;
  el("sites").replaceChildren();
  for (const item of profile.sites) el("sites").add(new Option(item.name, item.id));
  if (!profile.sites.some(item => item.id === site)) site = profile.sites[0]?.id;
  el("notice").hidden = true;
  el("login").hidden = true;
  el("workspace").hidden = false;
  document.querySelector("main").hidden = !site;
  document.querySelector("nav").hidden = !site;
  if (!site) return notify("Tu cuenta aún no tiene sitios asignados.");
  el("sites").value = site;
  history.replaceState(null, "", "/" + site);
  await refresh();
  view("edit");
}
el("credentials").onsubmit = guard(async () => {
  await api("login", Object.fromEntries(new FormData(el("credentials"))));
  el("credentials").reset();
  await start();
});
el("logout").onclick = guard(async () => {
  await api("logout", {});
  dirty = false;
  location.replace("/");
});
el("sites").onchange = () => location.assign("/" + el("sites").value);
el("editor").onsubmit = guard(() => change("save", Object.fromEntries(new FormData(el("editor")))));
el("publish").onclick = () => confirmChange("¿Publicar el borrador guardado en la web?", "publish");
document.querySelectorAll("nav button").forEach(button => button.onclick = guard(async () => {
  if (button.dataset.view === "calendar") await loadCalendar();
  if (button.dataset.view === "analytics") {
    data.views = (await api("sites/" + site)).views;
    chart();
  }
  view(button.dataset.view);
}));
window.onbeforeunload = event => { if (dirty) event.preventDefault(); };
guard(start)();
