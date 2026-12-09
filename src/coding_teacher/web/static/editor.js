// The kid's code editor: CodeMirror 5 on textarea#code. Without JS the plain
// textarea works and the form sends it as before. CodeMirror copies its text back
// into the textarea when the form is sent.
//
// - 4 spaces for an indent; Tab and Shift+Tab indent and unindent the lines.
// - No brackets or quotes typed for him; the matching bracket is shown.
// - Esc, then Tab, leaves the editor (Tab alone indents).
// - Ctrl+Space (only then) offers words: the words he has been taught (from the
//   page, #taught-words, each with its "I can" line) and the names in his program.
//   No #taught-words on the page: the parent switched it off, Ctrl+Space does nothing.
// - A textarea marked readonly (Predict) gets a read-only editor: Run only.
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
  const taughtData = document.getElementById("taught-words");
  const taught = taughtData && window.CodeMirror.showHint ? JSON.parse(taughtData.textContent) : null;
  const NAME_TYPES = ["variable", "variable-2", "def", "property"];

  // The words that start with what he typed before the cursor.
  function words(cm) {
    const cursor = cm.getCursor();
    const line = cm.getLine(cursor.line);
    let start = cursor.ch;
    let end = cursor.ch;
    while (start > 0 && /\w/.test(line.charAt(start - 1))) start -= 1;
    while (end < line.length && /\w/.test(line.charAt(end))) end += 1;
    const typed = line.slice(start, cursor.ch).toLowerCase();
    const found = new Map(taught);
    cm.eachLine((handle) => {  // his names: not words in his text or comments
      const n = cm.getLineNumber(handle);
      for (const token of cm.getLineTokens(n)) {
        const here = n === cursor.line && token.start === start;  // the word he is typing
        if (!here && NAME_TYPES.includes(token.type) && !found.has(token.string)) {
          found.set(token.string, "");
        }
      }
    });
    const list = [...found].filter(([word]) => word.toLowerCase().startsWith(typed))
      .sort(([a], [b]) => a.localeCompare(b, "en", { sensitivity: "base" }))
      .map(([word, canDo]) => ({
        text: word,
        render(element) {
          const name = document.createElement("code");
          name.textContent = word;
          const about = document.createElement("span");
          about.className = "hint-about";
          about.textContent = canDo || "a name in your program";
          element.append(name, about);
        },
      }));
    if (list.length === 0) {
      const none = line.slice(start, cursor.ch);
      list.push({ text: none, displayText: `No word you know starts with "${none}".`,
                  className: "hint-none" });
    }
    return { list, from: window.CodeMirror.Pos(cursor.line, start),
             to: window.CodeMirror.Pos(cursor.line, end) };
  }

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
    readOnly: box.readOnly,
    screenReaderLabel: label ? label.textContent : "Your code",
    extraKeys: {
      Esc: () => { escaped = true; },
      Tab: (cm) => {
        if (escaped || cm.getOption("readOnly")) return leave(cm, 1);
        if (cm.somethingSelected()) cm.indentSelection("add");
        else cm.execCommand("insertSoftTab");
      },
      "Shift-Tab": (cm) => (escaped || cm.getOption("readOnly")
        ? leave(cm, -1) : cm.indentSelection("subtract")),
      "Ctrl-Space": (cm) => {
        if (taught) cm.showHint({ hint: words, completeSingle: false });
      },
    },
  });
  editor.on("keydown", (cm, event) => {
    if (!["Escape", "Tab", "Shift"].includes(event.key)) escaped = false;
  });
  editor.on("blur", () => { escaped = false; });
  if (hint) {
    hint.textContent = "Tab adds 4 spaces at the start of a line. To leave the box, press Esc, then Tab."
      + (taught ? " Ctrl+Space shows the Python words you know." : "");
  }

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
