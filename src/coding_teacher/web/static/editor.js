// The kid's code editor: CodeMirror 5 on textarea#code. Without JS the plain
// textarea works and the form sends it as before. CodeMirror copies its text back
// into the textarea when the form is sent.
//
// - 4 spaces for an indent; Tab and Shift+Tab indent and unindent the lines.
// - No brackets or quotes typed for him; the matching bracket is shown.
// - Esc, then Tab, leaves the editor (Tab alone indents).
// - What he types is kept in this browser (localStorage) until he sends it, so a
//   reload or a closed tab does not lose it. The key holds the exercise and round.
(function () {
  "use strict";
  const box = document.getElementById("code");
  if (!box || !window.CodeMirror) return;
  const label = document.querySelector('label[for="code"]');
  const hint = document.getElementById("code-hint");
  const draftKey = box.dataset.draft ? "draft-" + box.dataset.draft : null;

  let escaped = false;  // Esc was the last key: the next Tab leaves the editor

  function leave(cm, step) {
    const all = [...document.querySelectorAll(
      "a[href], button, input, select, textarea, [tabindex], [contenteditable=true]")]
      .filter((el) => !el.disabled && el.tabIndex >= 0 && el.offsetParent !== null);
    const here = all.indexOf(cm.getInputField());
    const next = here === -1 ? null : all[here + step];
    if (next) next.focus();
    else cm.getInputField().blur();
  }

  const editor = window.CodeMirror.fromTextArea(box, {
    mode: "python",
    lineNumbers: true,
    indentUnit: 4,
    tabSize: 4,
    indentWithTabs: false,
    matchBrackets: true,
    inputStyle: "contenteditable",
    spellcheck: false,
    autocorrect: false,
    autocapitalize: false,
    viewportMargin: Infinity,
    screenReaderLabel: label ? label.textContent : "Your code",
    extraKeys: {
      Esc: () => { escaped = true; },
      Tab: (cm) => {
        if (escaped) return leave(cm, 1);
        if (cm.somethingSelected()) cm.indentSelection("add");
        else cm.execCommand("insertSoftTab");
      },
      "Shift-Tab": (cm) => (escaped ? leave(cm, -1) : cm.indentSelection("subtract")),
    },
  });
  editor.on("keydown", (cm, event) => {
    if (!["Escape", "Tab", "Shift"].includes(event.key)) escaped = false;
  });
  editor.on("blur", () => { escaped = false; });
  if (hint) hint.textContent = "Tab adds 4 spaces at the start of a line. To leave the box, press Esc, then Tab.";

  function storage(action) {
    try { return action(window.localStorage); } catch (e) { return null; }  // storage off: no drafts
  }

  if (draftKey) {
    const prefix = draftKey.replace(/-\d+$/, "-");
    storage((s) => {  // drafts of the earlier rounds of this exercise were sent already
      Object.keys(s).filter((k) => k.startsWith(prefix) && k !== draftKey)
        .forEach((k) => s.removeItem(k));
    });
    const draft = storage((s) => s.getItem(draftKey));
    if (draft !== null && draft !== editor.getValue()) {
      editor.setValue(draft);
      editor.save();
      const note = document.createElement("p");
      note.className = "small draft-note";
      note.textContent = "Your code from before is back. It is not sent yet.";
      editor.getWrapperElement().before(note);
    }
    editor.on("change", () => storage((s) => s.setItem(draftKey, editor.getValue())));
    if (box.form) {
      box.form.addEventListener("submit", () => storage((s) => s.removeItem(draftKey)));
    }
  }
  editor.on("change", () => editor.save());
  window.kidEditor = editor;
})();
