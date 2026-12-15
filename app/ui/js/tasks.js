// A task for the agent. A new agent tab gets it once the agent has started (its output went quiet), so the
// text is not lost while it loads. The Enter goes separately: an agent reads the text as typed, not as a paste.
// tasks for the agent, in the ledger's language: [task, the command in a shell without an agent, version name before]

import { app } from "./app.svelte.js";
import { t, tAgent } from "./i18n.js";
import Message from "./Message.svelte";
import { active, tabs } from "./state.js";
import { addTab, agentNote, asksTrust, defaultProfile, send, showTab } from "./terminal.js";
import { toast } from "./toast.js";
import { rpc } from "./util.js";

export const ACTIONS = {
  setup: () => [tAgent("setup") + tAgent("save"), "kingsmint import", tAgent("beforeSetup")],
  import: () => [tAgent("import") + tAgent("save"), "kingsmint import", tAgent("beforeImport")],
  fix: () => [tAgent("fix") + tAgent("save"), "kingsmint check", tAgent("beforeFix")],
  upgrade: () => [tAgent("upgrade"), "kingsmint upgrade", tAgent("beforeUpgrade")],
  close: () => {
    const month = lastMonth(app.ledgerLang);
    return [tAgent("close", { month }) + tAgent("save"), "kingsmint coverage", tAgent("beforeClose", { month })];
  },
};
// the last full calendar month, as "October 2026"
export const lastMonth = (l) =>
  new Intl.DateTimeFormat(l, { month: "long", year: "numeric" }).format(
    new Date(new Date().getFullYear(), new Date().getMonth(), 0),
  );
export const ask = (act) => tell(...ACTIONS[act]());
// Sends a whole message to an agent tab (or `command` to a shell when no agent is installed). The app writes the
// message, so a click is one complete message; before it, a version to return to. One task at a time, each after the
// Enter of the one before: two clicked at once (Import, then Close) both waited for the new tab and reached the agent
// as one message.
let last = Promise.resolve();
const queue = (job) => (last = last.catch(() => {}).then(job));
export const tell = (task, command, before) => queue(() => write(task, command, before));
// The tasks that wait until the user answers whether their tab's agent may trust the folder: { tab, task }. They are out
// of the queue, so a task for another agent goes on.
let held = [];
// the tab's program started and wrote nothing for `ms`, or 20 s passed
async function quiet(tab, ms) {
  for (let i = 0; i < 100 && (!tab.last || Date.now() - tab.last < ms); i++)
    await new Promise((r) => setTimeout(r, 200));
}
async function write(task, command, before) {
  await rpc("versions_save", { message: before }).catch(() => {}); // a point to return to
  // the agent tab in view, else one of the profile for this ledger, else a new one of it
  const profile = defaultProfile();
  let tab = active?.agent ? active : tabs.find((t) => t.agent && t.profile === profile);
  if (!tab && profile) tab = addTab({ profile });
  tab ??= tabs.find((t) => t.agent) ?? active ?? addTab({ agent: "" }); // no agent: the command in a shell
  await showTab(tab);
  await quiet(tab, 1000);
  if (!tab.session || (!tab.agent && !command)) return;
  held = held.filter((h) => h.task !== task); // clicked again: once, where the last click sent it
  if (!asksTrust(tab)) return submit(tab, tab.agent ? task : command);
  agentNote();
  held.push({ tab, task });
  release(tab);
}
// Sends the tab's held tasks once the user trusted the folder. "No" ends the agent, and a closed tab (another ledger
// opened) leaves `tabs`: the tasks are dropped. An agent draws its screen again, so the question can be gone for a
// moment: it is looked for again right before each task, as the task's Enter would answer it.
async function release(tab) {
  const alive = () => tab.session && tabs.includes(tab);
  while (alive() && asksTrust(tab)) await new Promise((r) => setTimeout(r, 200));
  const answered = Date.now();
  if (alive()) await quiet(tab, 2000); // the agent loads after the answer, silent for about 1 s
  queue(async () => {
    const mine = held.filter((h) => h.tab === tab);
    for (const h of mine) {
      if (h !== mine[0]) {
        await new Promise((r) => setTimeout(r, 500)); // the agent takes the task before, then each its own message
        await quiet(tab, 1000);
      }
      if (alive() && asksTrust(tab)) return release(tab);
      held = held.filter((x) => x !== h);
      if (!alive()) continue;
      // the user writes to the agent already: the task would join that text
      if (tab.typed > answered) toast(Message, { text: t("taskNotSent") }, { duration: 0 });
      else await submit(tab, h.task);
    }
  });
}
async function submit(tab, text) {
  await send(tab, text);
  await new Promise((r) => setTimeout(r, 150));
  await send(tab, "\r");
  tab.term.focus();
}
