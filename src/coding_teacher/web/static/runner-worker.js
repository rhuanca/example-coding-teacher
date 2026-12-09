// Runs the kid's program with Pyodide, away from the page. Messages:
//   in:  {channel}            the sync-message channel for input()
//        {type: "run", code}
//   out: {type: "ready"} | {type: "out", text} | {type: "input", id}
//        {type: "done", error}   error is null or {line, error, hint}
//        {type: "failed", text}  Python could not start
// Stop is worker.terminate() in the page; a new worker starts fresh.
"use strict";
const PYODIDE = "/static/vendor/pyodide-314.0.8/";
importScripts("/static/vendor/sync-message-0.0.12/index.js", PYODIDE + "pyodide.js");

let channel = null;
const decoder = new TextDecoder();

function readLine() {
  const id = self.syncMessage.uuidv4();
  postMessage({ type: "input", id });
  const answer = self.syncMessage.readMessage(channel, id);
  return answer === null ? undefined : answer + "\n";
}

const python = (async () => {
  const py = await loadPyodide({ indexURL: PYODIDE });
  const write = (buffer) => {
    postMessage({ type: "out", text: decoder.decode(buffer, { stream: true }) });
    return buffer.length;
  };
  py.setStdout({ write });
  py.setStderr({ write });
  py.setStdin({ stdin: readLine });
  const support = await (await fetch("/static/runner_support.py")).text();
  py.FS.writeFile("/home/pyodide/runner_support.py", support);
  py.runPython("import sys; sys.path.insert(0, '/home/pyodide'); import runner_support");
  return py;
})();

python.then(
  () => postMessage({ type: "ready" }),
  (error) => postMessage({ type: "failed", text: String(error) }),
);

self.onmessage = async (event) => {
  const data = event.data;
  if (data.channel) {
    channel = data.channel;
    return;
  }
  if (data.type !== "run") return;
  const py = await python;
  const run = py.pyimport("runner_support").run;
  const result = run(data.code);
  const error = result ? result.toJs({ dict_converter: Object.fromEntries }) : null;
  if (result) result.destroy();
  postMessage({ type: "done", error });
};
