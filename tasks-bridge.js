const query = new URLSearchParams(location.search);
const target = query.get("return");
const storageKey = "meetingbrief.pending-task:" + target;
const intentKey = storageKey + ":confirmed";
const status = document.getElementById("task-status");
const confirm = document.getElementById("task-confirm");
const disconnect = document.getElementById("task-disconnect");

function readTask() {
  const fields = new URLSearchParams(location.hash.slice(1));
  if (fields.has("title")) {
    const task = { title: fields.get("title") ?? "", day: fields.get("day") ?? "" };
    try {
      sessionStorage.setItem(storageKey, JSON.stringify(task));
      sessionStorage.removeItem(intentKey);
    } catch { /* Task remains available on this page. */ }
    history.replaceState(null, "", location.pathname + location.search);
    return task;
  }
  try { return JSON.parse(sessionStorage.getItem(storageKey)); }
  catch { return null; }
}

const task = readTask();
const valid = typeof task?.title === "string" && task.title.trim() && task.title.length <= 1024
  && (!task.day || /^\d{4}-\d{2}-\d{2}$/u.test(task.day));
const endpoint = (action) => "/google-tasks/" + action + "?" + new URLSearchParams({ return: target });
const messages = {
  connected: "Google Tasks connected. Confirm to save this task.",
  cancelled: "Google Tasks connection was cancelled.",
  denied: "Google Tasks permission was not granted.",
  unavailable: "Google Tasks could not connect. Try again.",
};

if (valid) {
  document.getElementById("task-title").textContent = task.title;
  document.getElementById("task-deadline").textContent = task.day ? "Deadline · " + task.day : "";
  confirm.hidden = false;
  const result = query.get("google-tasks");
  if (Object.hasOwn(messages, result)) status.textContent = messages[result];
} else {
  status.textContent = "Open the task again from the shared notes.";
}

async function showConnection() {
  try {
    const response = await fetch(endpoint("session"), { credentials: "same-origin" });
    disconnect.hidden = !(response.ok && (await response.json()).connected);
  } catch { /* The save can still try the connection. */ }
}

async function saveTask() {
  if (!valid || confirm.disabled) return;
  confirm.disabled = true;
  status.textContent = "Saving to Google Tasks…";
  try {
    const response = await fetch(endpoint("add"), {
      method: "POST", credentials: "same-origin", headers: { "Content-Type": "application/json" },
      body: JSON.stringify(task),
    });
    if (response.status === 401) {
      try { sessionStorage.setItem(intentKey, "yes"); } catch { /* A new confirmation may be needed after sign-in. */ }
      location.assign(endpoint("connect") + "&bridge=1");
      return;
    }
    if (!response.ok || !(await response.json()).saved) throw new Error();
    confirm.hidden = true;
    try { sessionStorage.removeItem(storageKey); } catch { /* Already saved. */ }
    status.textContent = "Added to Google Tasks.";
    void showConnection();
  } catch {
    status.textContent = "Google Tasks could not confirm the save. Check your Tasks list before retrying.";
  } finally {
    confirm.disabled = false;
  }
}

confirm.addEventListener("click", saveTask);
try {
  const confirmed = sessionStorage.getItem(intentKey) === "yes";
  sessionStorage.removeItem(intentKey);
  if (valid && confirmed && query.get("google-tasks") === "connected") void saveTask();
} catch { /* Confirmation remains available. */ }

disconnect.addEventListener("click", async () => {
  disconnect.disabled = true;
  try {
    const response = await fetch(endpoint("disconnect"), { method: "POST", credentials: "same-origin" });
    if (!response.ok) throw new Error();
    disconnect.hidden = true;
    status.textContent = "Google Tasks disconnected.";
  } catch {
    status.textContent = "Could not disconnect Google Tasks. Try again.";
  } finally {
    disconnect.disabled = false;
  }
});
void showConnection();
