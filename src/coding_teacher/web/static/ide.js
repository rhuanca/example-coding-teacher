// The kid's Run console. Needs, in the page: the editor (editor.js, window.kidEditor)
// and a section.ide with button.run, button.stop, p.ide-status, pre.console and
// div.console-input (input + button). The section may sit inside the form that
// sends his code: its buttons are type="button", and Enter in the answer box sends
// the answer to his program, never the form. Without JS the section stays hidden.
(function () {
  "use strict";
  const editor = window.kidEditor;
  const ide = document.querySelector("section.ide");
  if (!editor || !ide || !window.syncMessage || !("serviceWorker" in navigator)) {
    return;
  }
  const MAX_LINES = 2000;
  const runButton = ide.querySelector("button.run");
  const stopButton = ide.querySelector("button.stop");
  const status = ide.querySelector(".ide-status");
  const output = ide.querySelector("pre.console");
  const askForm = ide.querySelector(".console-input");
  const askBox = askForm.querySelector("input");
  const askButton = askForm.querySelector("button");

  let worker = null;
  let channel = null;
  let ready = false;
  let running = false;
  let waitingId = null;
  let lines = 0;
  let marked = null;

  function say(text) { status.textContent = text; }

  function show(text, cls) {
    if (lines >= MAX_LINES) return;
    lines += (text.match(/\n/g) || []).length;
    const span = document.createElement("span");
    if (cls) span.className = cls;
    span.textContent = lines >= MAX_LINES ? text + "\n(Only the first 2000 lines are shown.)\n" : text;
    output.appendChild(span);
    output.scrollTop = output.scrollHeight;
  }

  function buttons() {
    runButton.disabled = !ready || running;
    stopButton.disabled = !running;
    askForm.hidden = waitingId === null;
  }

  function startWorker() {
    ready = false;
    worker = new Worker("/static/runner-worker.js");
    worker.postMessage({ channel });
    worker.onmessage = (event) => {
      const data = event.data;
      if (data.type === "ready") {
        ready = true;
        if (!running) say("Python is ready. Press Run.");
      } else if (data.type === "failed") {
        say("Python could not start. Reload the page to try again.");
      } else if (data.type === "out") {
        show(data.text);
      } else if (data.type === "input") {
        waitingId = data.id;
        say("Your program is waiting for you to type an answer.");
        buttons();
        askBox.focus();
        return;
      } else if (data.type === "done") {
        running = false;
        if (data.error) showError(data.error);
        else say("Your program finished.");
      }
      buttons();
    };
  }

  function showError(error) {
    const where = error.line ? `Python stopped at line ${error.line}.` : "Python stopped.";
    show(`\n${where}\n${error.error}\n`, "console-error");
    if (error.hint) show(error.hint + "\n", "console-hint");
    say(where);
    if (error.line) {
      marked = editor.addLineClass(error.line - 1, "background", "line-stopped");
    }
  }

  runButton.addEventListener("click", () => {
    if (!ready || running) return;
    if (marked !== null) { editor.removeLineClass(marked, "background", "line-stopped"); marked = null; }
    output.textContent = "";
    lines = 0;
    running = true;
    say("Your program is running.");
    buttons();
    worker.postMessage({ type: "run", code: editor.getValue() });
  });

  stopButton.addEventListener("click", () => {
    if (!running) return;
    worker.terminate();
    running = false;
    waitingId = null;
    show("\nYou pressed Stop.\n", "console-hint");
    say("Python is getting ready again…");
    buttons();
    startWorker();
  });

  function sendAnswer() {
    if (waitingId === null) return;
    const answer = askBox.value;
    show(answer, "console-answer");  // his answer alone, so the page can frame it
    show("\n");
    window.syncMessage.writeMessage(channel, answer, waitingId);
    waitingId = null;
    askBox.value = "";
    say("Your program is running.");
    buttons();
    editor.focus();
  }
  askButton.addEventListener("click", sendAnswer);
  askBox.addEventListener("keydown", (event) => {
    if (event.key !== "Enter") return;
    event.preventDefault();  // not the form around it: that would send his code
    sendAnswer();
  });

  // input() needs the service worker to control this page before the Python worker starts.
  async function boot() {
    say("Python is getting ready…");
    buttons();
    const registration = await navigator.serviceWorker.register("/sw.js");
    await navigator.serviceWorker.ready;
    if (!navigator.serviceWorker.controller) {
      await new Promise((resolve) => {
        navigator.serviceWorker.addEventListener("controllerchange", resolve, { once: true });
      });
    }
    channel = window.syncMessage.makeServiceWorkerChannel({ scope: registration.scope, timeout: 1000 });
    startWorker();
  }
  ide.hidden = false;
  boot().catch(() => say("Python could not start. Reload the page to try again."));
})();
