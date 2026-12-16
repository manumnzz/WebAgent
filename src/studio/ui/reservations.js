const reservationDialog = el("reservation-dialog");
const reservationForm = el("reservation-form");
const cancellationForm = el("reservation-cancellation");
const bookingFields = reservationForm.elements;
const reservationsPath = () => "sites/" + site + "/reservations";
let reservationOptions;
let currentReservation;

function reservationError(error) {
  el("reservation-error").textContent = error?.message || "";
  el("reservation-error").hidden = !error;
}

async function reservationSlots(selected = "") {
  const serviceId = bookingFields.service_id.value;
  const mode = reservationOptions.find(option => option.id === serviceId)?.mode;
  const inquiry = mode === "inquiry";
  el("reservation-slot").hidden = inquiry;
  bookingFields.booking_date.required = !inquiry;
  bookingFields.booking_time.required = !inquiry;
  bookingFields.notes.required = mode !== "confirmed";
  bookingFields.booking_time.replaceChildren(new Option("Selecciona una hora", ""));
  if (inquiry || !bookingFields.booking_date.value) return;
  const params = new URLSearchParams({service_id: serviceId, booking_date: bookingFields.booking_date.value});
  if (currentReservation) params.set("booking_id", currentReservation.id);
  const {available_slots} = await api(reservationsPath() + "/availability?" + params);
  if (selected && !available_slots.includes(selected)) available_slots.unshift(selected);
  for (const time of available_slots) bookingFields.booking_time.add(new Option(time, time));
  bookingFields.booking_time.value = selected;
}

async function openReservation(id) {
  [reservationOptions, currentReservation] = await Promise.all([
    api(reservationsPath() + "/options"),
    id ? api(reservationsPath() + "/" + id) : null,
  ]);
  reservationForm.reset();
  bookingFields.service_id.replaceChildren(...reservationOptions.map(option => new Option(option.name, option.id)));
  if (currentReservation) {
    for (const name of ["service_id", "first_name", "last_name", "email", "phone", "notes"]) {
      bookingFields[name].value = currentReservation[name] ?? "";
    }
  }
  bookingFields.booking_date.value = currentReservation?.booking_date || selectedDay;
  el("reservation-heading").textContent = id ? "Editar reserva" : "Nueva reserva";
  el("cancel-reservation").hidden = !id;
  showCancellation(false);
  reservationError();
  await reservationSlots(currentReservation?.start_time || "");
  reservationDialog.showModal();
}

const refreshReservationSlots = guard(async () => reservationSlots());
bookingFields.service_id.onchange = refreshReservationSlots;
bookingFields.booking_date.onchange = refreshReservationSlots;
el("new-reservation").onclick = guard(() => openReservation());
el("close-reservation").onclick = () => { if (!busy) reservationDialog.close(); };
reservationDialog.oncancel = event => { if (busy) event.preventDefault(); };
reservationForm.onsubmit = guard(async () => {
  const payload = Object.fromEntries(new FormData(reservationForm));
  if (el("reservation-slot").hidden) {
    delete payload.booking_date;
    delete payload.booking_time;
  }
  if (currentReservation) payload.revision = currentReservation.revision;
  reservationError();
  let saved;
  try {
    saved = currentReservation
      ? await api(reservationsPath() + "/" + currentReservation.id, payload, "PUT")
      : await api(reservationsPath(), payload);
  } catch (error) {
    reservationError(error);
    return;
  }
  reservationDialog.close();
  await loadCalendar(saved.starts_on);
  focusSelectedDay();
  notify("Reserva guardada");
});

function showCancellation(show) {
  reservationForm.hidden = show;
  cancellationForm.hidden = !show;
  reservationDialog.setAttribute("aria-labelledby", show ? "cancellation-heading" : "reservation-heading");
  if (show) {
    cancellationForm.reset();
    el("cancellation-error").hidden = true;
    el("cancellation-recipient").textContent = currentReservation.email
      ? "El motivo se enviará a " + currentReservation.email + "."
      : "La reserva se guardó sin correo electrónico. Puedes avisar al cliente por teléfono.";
    cancellationForm.elements.reason.focus();
  }
}

el("cancel-reservation").onclick = () => { if (!busy) showCancellation(true); };
el("keep-reservation").onclick = () => {
  showCancellation(false);
  el("cancel-reservation").focus();
};
cancellationForm.onsubmit = guard(async () => {
  const reason = cancellationForm.elements.reason.value.trim();
  const errorOutput = el("cancellation-error");
  try {
    if (!reason) throw Error("Indica el motivo de la cancelación.");
    await api(reservationsPath() + "/" + currentReservation.id, {
      revision: currentReservation.revision, reason
    }, "DELETE");
  } catch (error) {
    errorOutput.textContent = error.message;
    errorOutput.hidden = false;
    return;
  }
  reservationDialog.close();
  await loadCalendar();
  focusSelectedDay();
  notify(currentReservation.email ? "Reserva cancelada. Correo pendiente de envío." : "Reserva cancelada");
});
