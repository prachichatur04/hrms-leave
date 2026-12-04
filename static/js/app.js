// Small progressive enhancements; every rule is also enforced on the server.
document.addEventListener("submit", (event) => {
  const form = event.target;
  const confirmText = form.getAttribute("data-confirm");
  if (confirmText && !window.confirm(confirmText)) {
    event.preventDefault();
    return;
  }
  // Prevent double submission (PRG + server-side locks handle the rest).
  form.querySelectorAll("button[type=submit][data-once], button[type=submit]").forEach((btn) => {
    setTimeout(() => { btn.disabled = true; }, 0);
  });
});

// Live working-day preview on the apply form.
(function () {
  const form = document.getElementById("apply-form");
  if (!form) return;
  const start = form.querySelector("[name=start_date]");
  const end = form.querySelector("[name=end_date]");
  const out = document.getElementById("duration-preview");
  const url = form.getAttribute("data-preview-url");
  async function update() {
    if (!start.value || !end.value) { out.textContent = ""; return; }
    try {
      const resp = await fetch(`${url}?start=${encodeURIComponent(start.value)}&end=${encodeURIComponent(end.value)}`, { headers: { "Accept": "application/json" } });
      const data = await resp.json();
      if (!resp.ok) { out.className = "form-text text-danger"; out.textContent = data.error || ""; return; }
      out.className = "form-text text-brand fw-semibold";
      let text = `${data.working_days} working day(s)`;
      if (data.holidays.length) text += ` · excludes holidays: ${data.holidays.join(", ")}`;
      out.textContent = text;
    } catch (e) { out.textContent = ""; }
  }
  start.addEventListener("change", () => { if (!end.value || end.value < start.value) end.value = start.value; update(); });
  end.addEventListener("change", update);
  update();
})();
