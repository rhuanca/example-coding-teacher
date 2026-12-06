// The only script in the app. Two small jobs, nothing else.

// 1. Kid: check for new messages every 30 seconds and show "1 new message".
//    On the Today page, reload when a new message arrives, so the cards
//    never disagree with the badge.
(function () {
  const badge = document.getElementById("badge");
  if (!badge) return;
  let last = null;
  async function refresh() {
    try {
      const r = await fetch("/kid/badge", { redirect: "manual" });
      if (!r.ok) return;
      const text = await r.text();
      const onToday = location.pathname === "/kid";
      if (onToday && last !== null && text !== "" && text !== last) {
        location.reload();
        return;
      }
      last = text;
      badge.textContent = text;
    } catch (e) {
      // No network for a moment: try again next time.
    }
  }
  refresh();
  setInterval(refresh, 30000);
})();

// 2. Forms marked data-sending: after the first press, the button says
//    "Sending…" and cannot be pressed again.
document.addEventListener("submit", function (event) {
  const form = event.target;
  const button = form.querySelector("button[data-sending]");
  if (!button) return;
  if (button.disabled) {
    event.preventDefault();
    return;
  }
  button.disabled = true;
  button.textContent = button.dataset.sending;
});
