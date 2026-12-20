const scope = "https://www.googleapis.com/auth/tasks";
const endpoint = "https://tasks.googleapis.com/tasks/v1/lists/@default/tasks";
let clientId = "";
let loading;
let busy = false;

export function configureGoogleTasks(value) {
  if (typeof value !== "string" || !/^[\w-]+\.apps\.googleusercontent\.com$/u.test(value)) return;
  clientId = value;
  if (loading || globalThis.google?.accounts?.oauth2) return;
  const script = document.createElement("script");
  script.src = "https://accounts.google.com/gsi/client";
  script.async = true;
  script.addEventListener("load", () => { loading = false; }, { once: true });
  script.addEventListener("error", () => { loading = false; script.remove(); }, { once: true });
  loading = true;
  document.head.append(script);
}

export const googleTasksEnabled = () => Boolean(clientId);

function requestToken(oauth) {
  return new Promise((resolve, reject) => {
    const client = oauth.initTokenClient({
      client_id: clientId,
      scope,
      include_granted_scopes: false,
      callback(response) {
        if (!response?.access_token || !oauth.hasGrantedAllScopes(response, scope)) {
          reject(new Error("Google Tasks permission was not granted."));
        } else {
          resolve(response.access_token);
        }
      },
      error_callback() {
        reject(new Error("Google sign-in was closed or blocked. Open this page in Chrome or Safari and try again."));
      },
    });
    client.requestAccessToken({ prompt: "select_account" });
  });
}

export async function addSharedGoogleTask(item) {
  if (busy) throw new Error("Finish the other Google Tasks request first.");
  const oauth = globalThis.google?.accounts?.oauth2;
  if (!oauth) {
    configureGoogleTasks(clientId);
    throw new Error(loading ? "Google sign-in is loading. Try again in a moment." : "Google sign-in is unavailable.");
  }
  busy = true;
  try {
    const token = await requestToken(oauth);
    const body = { title: item.text.trim().slice(0, 1024) };
    if (item.day) body.due = item.day + "T00:00:00.000Z";
    const response = await fetch(endpoint, {
      method: "POST", credentials: "omit", redirect: "error", referrerPolicy: "no-referrer",
      headers: { Authorization: "Bearer " + token, "Content-Type": "application/json" },
      body: JSON.stringify(body), signal: AbortSignal.timeout(12000),
    });
    if (!response.ok || !(await response.json()).id) throw new Error("Google Tasks could not confirm the save.");
  } finally {
    busy = false;
  }
}
