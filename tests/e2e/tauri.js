// window.__TAURI__ for the app's page in a browser (tests/e2e/harness.py): the commands go to the harness, its events
// come back as server-sent events, and the native parts answer from window.e2e, which the test sets: `dialog`, the
// paths the next file dialogs return; `drop(paths)`, files dropped on the window; `window`, the window's calls;
// `invoked`, the commands the page invoked, for a test that fails.
(() => {
  if (window.top !== window) return; // Fava's frame has no Tauri, as in the app
  const listeners = {};
  new EventSource("/__events").onmessage = (m) => {
    const { event, payload } = JSON.parse(m.data);
    for (const f of listeners[event] ?? []) f({ event, payload });
  };
  const e2e = { dialog: [], window: [], invoked: [], drop: () => {} };
  window.e2e = e2e;
  const invoke = async (cmd, args = {}) => {
    e2e.invoked.push(cmd === "rpc" ? `rpc ${args.method}` : cmd);
    const r = await fetch("/__invoke", { method: "POST", body: JSON.stringify({ cmd, args }) });
    const answer = await r.json();
    if ("error" in answer) throw answer.error; // Tauri rejects with the command's error string
    return answer.ok;
  };
  const listen = async (event, f) => {
    (listeners[event] ??= []).push(f);
    return () => listeners[event].splice(listeners[event].indexOf(f), 1);
  };
  const win = new Proxy({}, { get: (_, name) => async (...args) => void e2e.window.push([name, ...args]) });
  // the app's dialog plugin makes confirm() async: a page that does not await it takes every answer as a yes
  const ask = window.confirm.bind(window);
  window.confirm = async (text) => ask(text);
  window.__TAURI__ = {
    core: { invoke },
    event: { listen },
    window: { getCurrentWindow: () => win },
    dialog: { open: async () => e2e.dialog.shift() ?? null },
    path: { homeDir: async () => "/home/e2e" },
    webview: {
      getCurrentWebview: () => ({
        onDragDropEvent: async (f) => {
          e2e.drop = (paths) => f({ payload: { type: "drop", paths } });
        },
      }),
    },
  };
})();
