(() => {
  const form = document.querySelector("#chat-form");
  if (!form) return;

  const input = document.querySelector("#chat-input");
  const messages = document.querySelector("#chat-messages");
  const error = document.querySelector("#chat-error");
  const send = document.querySelector("#chat-send");
  const csrf = form.querySelector("[name=csrfmiddlewaretoken]").value;

  function appendMessage(text, role) {
    const article = document.createElement("article");
    article.className = `chat-message ${role === "user" ? "user-message" : "assistant-message"}`;
    if (role !== "user") {
      const avatar = document.createElement("div");
      avatar.className = "message-avatar";
      avatar.textContent = "L";
      article.append(avatar);
    }
    const paragraph = document.createElement("p");
    paragraph.textContent = text;
    article.append(paragraph);
    messages.append(article);
    messages.scrollTop = messages.scrollHeight;
  }

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const message = input.value.trim();
    if (!message) return;

    appendMessage(message, "user");
    input.value = "";
    error.hidden = true;
    send.disabled = true;
    send.textContent = "…";

    try {
      const response = await fetch(form.dataset.messageUrl, {
        method: "POST",
        credentials: "same-origin",
        headers: { "Content-Type": "application/json", "X-CSRFToken": csrf },
        body: JSON.stringify({ message }),
      });
      const result = await response.json();
      if (!response.ok) throw new Error(result.error || "The assistant could not respond.");
      appendMessage(result.reply, "assistant");
    } catch (exception) {
      error.textContent = exception.message || "Unable to reach the assistant. Please try again.";
      error.hidden = false;
    } finally {
      send.disabled = false;
      send.textContent = "Send";
      input.focus();
    }
  });
})();
