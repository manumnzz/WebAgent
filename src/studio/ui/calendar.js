const monthFormat = new Intl.DateTimeFormat("es-ES", {
  month: "long", year: "numeric", timeZone: "UTC"
});
const dayFormat = new Intl.DateTimeFormat("es-ES", {dateStyle: "full", timeZone: "UTC"});
const today = () => new Intl.DateTimeFormat("sv-SE", {
  dateStyle: "short", timeZone: data.booking_timezone
}).format(new Date());
const dayKey = date => date.toISOString().split("T")[0];
const validDay = day => day >= "0001-01-01" && day <= "9999-12-31";
const calendarPath = () => "sites/" + site + "/calendar";
const eventDialog = el("event-dialog");
const eventForm = el("event-form");
const eventFields = eventForm.elements;
let selectedDay;
let monthDays = [];
let calendarEvents = [];
let editingEvent;

function daysFrom(day, offset) {
  const date = new Date(day);
  date.setUTCDate(date.getUTCDate() + offset);
  return dayKey(date);
}

function monthFrom(day, offset) {
  const date = new Date(day.slice(0, 7) + "-01");
  date.setUTCMonth(date.getUTCMonth() + offset);
  return dayKey(date);
}

function eventsOn(day) {
  return calendarEvents.filter(event => event.starts_on <= day &&
    (event.ends_on > day || (event.ends_on === day && event.end_time !== "00:00")));
}

async function loadCalendar(day = selectedDay || today()) {
  if (!validDay(day)) return;
  const first = day.slice(0, 7) + "-01";
  const offset = (new Date(first).getUTCDay() + 6) % 7;
  const days = Array.from({length: 42}, (_, index) => daysFrom(first, index - offset));
  const range = days.filter(validDay);
  const query = "?start=" + range[0] + "&end=" + range.at(-1);
  const includeCancelled = data.reservations_enabled && el("calendar-cancelled").checked;
  const [events, bookings] = await Promise.all([
    api(calendarPath() + query + (includeCancelled ? "&include_cancelled=true" : "")),
    data.booking_calendar ? api(calendarPath() + "/bookings" + query)
      .then(events => ({events})).catch(error => ({events: [], error: error.message}))
      : {events: []}
  ]);
  el("booking-calendar-error").textContent = bookings.error || "";
  el("booking-calendar-error").hidden = !bookings.error;
  selectedDay = day;
  monthDays = days;
  calendarEvents = [...events, ...bookings.events].sort((a, b) =>
    a.starts_on.localeCompare(b.starts_on) ||
    (a.start_time || "").localeCompare(b.start_time || "") ||
    a.title.localeCompare(b.title, "es"));
  renderCalendar();
}

function renderCalendar() {
  const now = today();
  el("calendar-cancelled-filter").hidden = !data.reservations_enabled;
  el("calendar-timezone").textContent = data.booking_timezone.replaceAll("_", " ");
  el("calendar-month").textContent = monthFormat.format(new Date(selectedDay));
  el("previous-month").disabled = !validDay(monthFrom(selectedDay, -1));
  el("next-month").disabled = !validDay(monthFrom(selectedDay, 1));
  el("calendar-days").replaceChildren();
  for (const day of monthDays) {
    if (!validDay(day)) {
      node("span", "", el("calendar-days"));
      continue;
    }
    const events = eventsOn(day);
    const cell = node("button", "", el("calendar-days"));
    cell.className = "calendar-day";
    cell.dataset.day = day;
    cell.classList.toggle("other-month", day.slice(0, 7) !== selectedDay.slice(0, 7));
    cell.setAttribute("aria-label", dayFormat.format(new Date(day)) +
      (events.length ? ", " + events.length + (events.length === 1 ? " evento" : " eventos") : ""));
    cell.setAttribute("aria-pressed", String(day === selectedDay));
    if (day === now) cell.setAttribute("aria-current", "date");
    cell.tabIndex = day === selectedDay ? 0 : -1;
    node("span", Number(day.slice(-2)), cell).className = "day-number";
    for (const event of events.slice(0, 2)) node("span", event.title, cell).className = "day-event";
    if (events.length > 2) node("span", "+" + (events.length - 2), cell).className = "day-more";
    if (events.length) node("span", events.length, cell).className = "day-count";
    cell.onclick = guard(() => selectDay(day));
    cell.onkeydown = event => {
      const offset = {ArrowLeft: -1, ArrowRight: 1, ArrowUp: -7, ArrowDown: 7}[event.key];
      if (offset) guard(() => selectDay(daysFrom(day, offset)))(event);
    };
  }
  renderAgenda();
}

function focusSelectedDay() {
  el("calendar-days").querySelector('[aria-pressed="true"]')?.focus();
}

async function selectDay(day) {
  if (!validDay(day)) return;
  if (day.slice(0, 7) !== selectedDay.slice(0, 7)) {
    await loadCalendar(day);
  } else {
    selectedDay = day;
    renderCalendar();
  }
  focusSelectedDay();
}

function eventTime(event) {
  if (event.start_time === null) return "Todo el día";
  if (event.starts_on === event.ends_on) return event.start_time + " – " + event.end_time;
  if (selectedDay === event.starts_on) return "Desde las " + event.start_time;
  if (selectedDay === event.ends_on) return "Hasta las " + event.end_time;
  return "Todo el día";
}

function renderAgenda() {
  const events = eventsOn(selectedDay);
  el("calendar-date").textContent = dayFormat.format(new Date(selectedDay));
  el("calendar-agenda").replaceChildren();
  el("calendar-empty").hidden = events.length > 0 || !el("booking-calendar-error").hidden;
  for (const event of events) {
    const row = node("li", "", el("calendar-agenda"));
    row.className = "card row";
    const details = node("div", "", row);
    node("small", eventTime(event), details);
    node("strong", event.title, details);
    if (event.description) node("p", event.description, details);
    if (event.source === "booking") {
      node("small", "Reserva web", row);
      continue;
    }
    if (event.source === "reservation") {
      if (event.status === "cancelled") {
        node("p", event.cancellation_reason ? "Cancelada · " + event.cancellation_reason : "Cancelada", details);
      }
      if (event.mail_status) {
        node("p", event.mail_status === "sent" ? "Correo enviado" : "Correo pendiente de envío", details);
      }
      if (event.status === "cancelled") continue;
      const edit = node("button", "Editar reserva", row);
      edit.onclick = guard(() => openReservation(event.id));
      continue;
    }
    const edit = node("button", "Editar", row);
    edit.setAttribute("aria-label", "Editar " + event.title);
    edit.onclick = guard(async () => openEvent(await api(calendarPath() + "/" + event.id)));
  }
}

el("calendar-cancelled").onchange = guard(() => loadCalendar());

function syncEventTimes() {
  const allDay = eventFields.all_day.checked;
  el("event-times").hidden = allDay;
  for (const field of [eventFields.start_time, eventFields.end_time]) {
    field.required = !allDay;
    field.disabled = allDay;
  }
}

function eventError(message = "") {
  el("event-error").textContent = message;
  el("event-error").hidden = !message;
}

function confirmDelete(confirming) {
  el("event-actions").hidden = confirming;
  el("delete-confirmation").hidden = !confirming;
  eventError();
  if (confirming) el("keep-event").focus();
}

function openEvent(event) {
  editingEvent = event;
  eventForm.reset();
  eventFields.title.value = event?.title ?? "";
  eventFields.description.value = event?.description ?? "";
  eventFields.starts_on.value = event?.starts_on ?? selectedDay;
  eventFields.ends_on.value = event?.ends_on ?? selectedDay;
  eventFields.start_time.value = event?.start_time ?? "09:00";
  eventFields.end_time.value = event?.end_time ?? "10:00";
  eventFields.all_day.checked = !event?.start_time;
  el("event-heading").textContent = event ? "Editar evento" : "Nuevo evento";
  el("ask-delete-event").hidden = !event;
  confirmDelete(false);
  syncEventTimes();
  eventDialog.showModal();
}

async function refreshAfterMutation(day, message) {
  eventDialog.close();
  await loadCalendar(day);
  focusSelectedDay();
  notify(message);
}

el("previous-month").onclick = guard(() => loadCalendar(monthFrom(selectedDay, -1)));
el("next-month").onclick = guard(() => loadCalendar(monthFrom(selectedDay, 1)));
el("today").onclick = guard(() => loadCalendar(today()));
el("new-event").onclick = () => { if (!busy) openEvent(); };
eventFields.all_day.onchange = syncEventTimes;
eventFields.starts_on.onchange = () => {
  if (eventFields.ends_on.value < eventFields.starts_on.value) {
    eventFields.ends_on.value = eventFields.starts_on.value;
  }
};
el("cancel-event").onclick = () => { if (!busy) eventDialog.close(); };
eventDialog.oncancel = event => { if (busy) event.preventDefault(); };
el("ask-delete-event").onclick = () => confirmDelete(true);
el("keep-event").onclick = () => {
  if (busy) return;
  confirmDelete(false);
  el("ask-delete-event").focus();
};

eventForm.onsubmit = guard(async () => {
  if (!el("delete-confirmation").hidden) return;
  const {title, description, starts_on, ends_on, start_time, end_time} =
    Object.fromEntries(new FormData(eventForm));
  if (!title.trim()) return eventError("Escribe un título.");
  if (ends_on < starts_on || (starts_on === ends_on && start_time && end_time <= start_time)) {
    return eventError("El evento debe terminar después de empezar.");
  }
  const payload = {title, description, starts_on, ends_on, start_time, end_time};
  eventError();
  let saved;
  try {
    if (editingEvent) {
      payload.revision = editingEvent.revision;
      saved = await api(calendarPath() + "/" + editingEvent.id, payload, "PUT");
    } else {
      saved = await api(calendarPath(), payload);
    }
  } catch (error) {
    eventError(error.message);
    return;
  }
  await refreshAfterMutation(saved.starts_on, editingEvent ? "Evento actualizado" : "Evento creado");
});

el("delete-event").onclick = guard(async () => {
  eventError();
  try {
    await api(calendarPath() + "/" + editingEvent.id, {revision: editingEvent.revision}, "DELETE");
  } catch (error) {
    eventError(error.message);
    return;
  }
  await refreshAfterMutation(selectedDay, "Evento eliminado");
});
