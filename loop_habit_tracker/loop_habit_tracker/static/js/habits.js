document.addEventListener("DOMContentLoaded", () => {
  const csrfToken = (element) => {
    const input = element?.closest("form")?.querySelector('input[name="csrfmiddlewaretoken"]')
      || element?.closest("[data-habit-row]")?.querySelector('input[name="csrfmiddlewaretoken"]')
      || element?.querySelector('input[name="csrfmiddlewaretoken"]');
    if (input) return input.value;
    return document.cookie.match(/(?:^|; )csrftoken=([^;]+)/)?.[1] || "";
  };

  const request = async (url, method, element, body) => {
    const headers = {
      Accept: "application/json",
      "X-CSRFToken": decodeURIComponent(csrfToken(element)),
    };
    const options = { method, headers, credentials: "same-origin" };
    if (body !== undefined) {
      headers["Content-Type"] = "application/json";
      options.body = JSON.stringify(body);
    }
    const response = await fetch(url, options);
    const data = response.status === 204 ? {} : await response.json().catch(() => ({}));
    if (!response.ok) {
      const detail = data.detail || Object.values(data).flat().join(" ") || "Request failed. Please try again.";
      throw new Error(detail);
    }
    return data;
  };

  const showStatus = (element, message, isError = false) => {
    const status = element?.closest(".form-shell, .habits-list")?.querySelector(".api-status")
      || document.querySelector(".api-status");
    if (!status) return;
    status.textContent = message;
    status.classList.toggle("is-error", isError);
  };

  const updateActiveCount = () => {
    const count = document.querySelectorAll(".switch-control[aria-pressed='true']").length;
    const label = document.getElementById("active-habits-count");
    if (label) label.textContent = `${count} active ${count === 1 ? "habit" : "habits"}`;
  };

  // Set or clear today's check-in through the REST API.
  document.querySelectorAll("form[data-ajax-checkin]").forEach((form) => {
    form.addEventListener("submit", async (e) => {
      e.preventDefault();
      const btn = form.querySelector(".check-box");
      if (!btn || form.dataset.pending === "true") return;
      form.dataset.pending = "true";
      btn.disabled = true;
      try {
        const method = btn.classList.contains("is-checked") ? "DELETE" : "POST";
        const data = await request(form.dataset.apiUrl, method, form, method === "POST" ? {} : undefined);
        btn.classList.toggle("is-checked", data.completed);
        btn.textContent = data.completed ? "✓" : "";
        const counter = document.getElementById("today-counter");
        if (counter && data.done_count !== undefined) {
          counter.textContent = `${data.done_count} of ${data.total_count} done`;
        }
      } catch (error) {
        showStatus(form, error.message, true);
      } finally {
        form.dataset.pending = "false";
        btn.disabled = false;
      }
    });
  });

  // Update habit active state through the REST API.
  document.querySelectorAll("form[data-ajax-toggle]").forEach((form) => {
    form.addEventListener("submit", async (e) => {
      e.preventDefault();
      const btn = form.querySelector(".switch-control");
      if (!btn || form.dataset.pending === "true") return;
      form.dataset.pending = "true";
      btn.disabled = true;
      const nextState = btn.getAttribute("aria-pressed") !== "true";
      try {
        const data = await request(form.dataset.apiUrl, "PATCH", form, { is_active: nextState });
        const track = form.querySelector(".switch-track");
        const label = form.querySelector(".switch-label");
        if (track) track.classList.toggle("is-on", data.is_active);
        if (label) label.textContent = data.is_active ? "Active" : "Paused";
        btn.setAttribute("aria-pressed", String(data.is_active));
        updateActiveCount();
      } catch (error) {
        showStatus(form, error.message, true);
      } finally {
        form.dataset.pending = "false";
        btn.disabled = false;
      }
    });
  });

  // Create and edit forms use JSON APIs while retaining normal POST fallbacks.
  document.querySelectorAll("form[data-api-form]").forEach((form) => {
    form.addEventListener("submit", async (event) => {
      event.preventDefault();
      if (form.dataset.pending === "true") return;
      form.dataset.pending = "true";
      form.setAttribute("aria-busy", "true");
      const submit = form.querySelector('button[type="submit"]');
      if (submit) submit.disabled = true;
      const payload = Object.fromEntries(new FormData(form).entries());
      delete payload.csrfmiddlewaretoken;
      ["mon", "tue", "wed", "thu", "fri", "sat", "sun", "reminder_enabled"].forEach((key) => {
        const field = form.elements.namedItem(key);
        if (field) payload[key] = field.checked;
      });
      payload.goal_amount = Number(payload.goal_amount);
      payload.reminder_time = payload.reminder_time || null;
      try {
        await request(form.dataset.apiUrl, form.dataset.httpMethod || "POST", form, payload);
        window.location.assign(form.dataset.successUrl);
      } catch (error) {
        showStatus(form, error.message, true);
      } finally {
        form.dataset.pending = "false";
        form.removeAttribute("aria-busy");
        if (submit) submit.disabled = false;
      }
    });
  });

  // Delete a habit only after explicit confirmation.
  document.querySelectorAll("[data-api-delete]").forEach((button) => {
    button.addEventListener("click", async () => {
      if (!window.confirm("Delete this habit and its check-in history?")) return;
      button.disabled = true;
      try {
        await request(button.dataset.apiDelete, "DELETE", button);
        button.closest("[data-habit-row]")?.remove();
        updateActiveCount();
        showStatus(document.querySelector(".habits-list"), "Habit deleted.");
      } catch (error) {
        showStatus(button, error.message, true);
        button.disabled = false;
      }
    });
  });
});
