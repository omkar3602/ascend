// Sends the connection requests content.js saw to LeadPursuit on this Mac (#167), and keeps
// them while Ascend isn't running, so none is lost: they go once it answers again (checked
// every minute). The two switches live here too, in chrome.storage:
//   live     Live tracking: off, nothing is tracked at all
//   addNew   Add new leads: someone who isn't a lead yet is added (only while live is on)
const ASCEND = "http://127.0.0.1:8000";
const KEEP_LOG = 20;

const today = () => new Date().toLocaleDateString("en-CA");
const get = (defaults) => new Promise((resolve) => chrome.storage.local.get(defaults, resolve));
const set = (values) => new Promise((resolve) => chrome.storage.local.set(values, resolve));

async function badge() {
  const { queue } = await get({ queue: [] });
  chrome.action.setBadgeText({ text: queue.length ? String(queue.length) : "" });
  chrome.action.setBadgeBackgroundColor({ color: "#B4480E" });
}

async function send(item) {
  const resp = await fetch(ASCEND + "/leadpursuit/clip/connection", {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ ...item.person, add_new: item.add_new, sent_at: item.sent_at }),
  });
  if (resp.status === 404 || resp.status >= 500) throw new Error(`Ascend answered ${resp.status}`);
  return resp.json().catch(() => ({ status: "invalid", message: `Ascend answered ${resp.status}.` }));
}

let flushing = false;
async function flush() {
  if (flushing) return;
  flushing = true;
  try {
    for (;;) {
      const { queue } = await get({ queue: [] });
      if (!queue.length) break;
      let reply;
      try { reply = await send(queue[0]); } catch { break; }       // Ascend off: keep it for the next try
      const state = await get({ queue: [], log: [], counts: {} });
      const item = state.queue.shift();
      const day = today();
      if (["logged", "added"].includes(reply.status)) state.counts = { [day]: (state.counts[day] || 0) + 1 };
      state.log = [{ at: item.sent_at, name: item.person.name, status: reply.status, message: reply.message || "", lead: reply.lead || null }, ...state.log].slice(0, KEEP_LOG);
      await set(state);
    }
  } finally {
    flushing = false;
    badge();
  }
}

chrome.runtime.onMessage.addListener((message, sender, reply) => {
  if (!message || message.type !== "connection-sent" || !sender.tab) return;
  (async () => {
    const { live, addNew, queue } = await get({ live: false, addNew: false, queue: [] });
    if (!live) return;                                           // off: nothing at all
    queue.push({ person: message.person, sent_at: message.sent_at, add_new: Boolean(addNew) });
    await set({ queue });
    await flush();
  })();
});

chrome.runtime.onInstalled.addListener(() => chrome.alarms.create("retry", { periodInMinutes: 1 }));
chrome.runtime.onStartup.addListener(() => chrome.alarms.create("retry", { periodInMinutes: 1 }));
chrome.alarms.onAlarm.addListener((alarm) => { if (alarm.name === "retry") flush(); });
