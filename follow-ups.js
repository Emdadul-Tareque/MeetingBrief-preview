const months = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const banglaMonths = ["জানু", "ফেব্রু", "মার্চ", "এপ্রি", "মে", "জুন", "জুল", "আগ", "সেপ্টে", "অক্টো", "নভে", "ডিসে"];
const digits = (text) => String(text).replace(/[০-৯]/gu, (digit) => String(digit.charCodeAt(0) - 2534));

function dateOf(text) {
  const value = digits(text);
  const iso = value.match(/\b\d{4}-\d{2}-\d{2}\b/u)?.[0];
  const written = value.match(/(\d{1,2})\s+([^\s,]+)\s+(\d{4})/u);
  let day = iso;
  if (!day && written) {
    const [, number, month, year] = written;
    const english = months.findIndex((name) => month.toLowerCase().startsWith(name.toLowerCase()));
    const index = english >= 0 ? english : banglaMonths.findIndex((name) => month.startsWith(name));
    if (index >= 0) day = `${year}-${String(index + 1).padStart(2, "0")}-${number.padStart(2, "0")}`;
  }
  if (!day) return "";
  const date = new Date(day + "T00:00:00Z");
  return Number.isFinite(date.getTime()) && date.toISOString().slice(0, 10) === day ? day : "";
}

export function classifyFollowUp(text, deadline = "", fromNotes = false) {
  const raw = text.match(/https:\/\/meet\.google\.com\/[a-z]{3}-[a-z]{4}-[a-z]{3}(?![\w/.-])/iu)?.[0];
  const join = raw || "";
  const day = dateOf(digits(text).replace(/https?:\/\/\S+/gu, "")) || dateOf(deadline);
  const planningTask = /^(?:please\s+)?(?:schedule|arrange|set up|organize|send|share|book|confirm|prepare)\b/iu.test(text);
  const retrospective = /\b(?:was held|took place|was completed|already happened|was cancelled|was canceled)\b|হয়েছিল|বাতিল হয়েছে/iu.test(text);
  const event = !planningTask && !retrospective && /\b(?:meeting|call|webinar|workshop|session|review)\b|মিটিং|কল|সেশন|বৈঠক/u.test(text.toLowerCase()) &&
    Boolean(join || day && /\b(?:scheduled|starts?|will meet|will take place|at\s+\d|\d\s*(?:am|pm)\b)|টায়|নির্ধারিত|হবে/iu.test(digits(text)));
  if (fromNotes && !event) return null;
  return { text, day, join: event ? join : "", kind: event ? "event" : "task" };
}

export function calendarDraft(item) {
  if (!item.day) return "";
  const start = new Date(item.day + "T00:00:00Z");
  const match = digits(item.text).match(/\b(\d{1,2})(?::([0-5]\d))?\s*(am|pm)\b/iu);
  let dates;
  if (match && +match[1] >= 1 && +match[1] <= 12) {
    const hour = +match[1] % 12 + (match[3].toLowerCase() === "pm" ? 12 : 0);
    start.setUTCHours(hour, +(match[2] || 0));
    const end = new Date(start.getTime() + 30 * 60_000);
    const stamp = (date) => date.toISOString().slice(0, 19).replace(/[-:]/g, "");
    dates = stamp(start) + "/" + stamp(end);
  } else {
    const end = new Date(start.getTime() + 86_400_000);
    dates = (item.day + "/" + end.toISOString().slice(0, 10)).replaceAll("-", "");
  }
  const options = new URLSearchParams({ action: "TEMPLATE", text: item.text.replace(/https?:\/\/\S+/gu, "").trim(), dates });
  if (item.join) options.set("details", item.join);
  return "https://calendar.google.com/calendar/render?" + options;
}

function actionIcon(kind) {
  const ns = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(ns, "svg");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("width", "16");
  svg.setAttribute("height", "16");
  svg.setAttribute("aria-hidden", "true");
  svg.setAttribute("focusable", "false");
  svg.setAttribute("fill", "none");
  svg.setAttribute("stroke-linecap", "round");
  svg.setAttribute("stroke-linejoin", "round");
  const paths = kind === "tasks"
    ? [["M20 11.8a8 8 0 1 1-5-7.4", "#4285f4", 3], ["m8.7 11.5 3.1 3.1 8-9", "#8ab4f8", 3]]
    : [["M8 6V4a1 1 0 0 0-1-1H4a1 1 0 0 0-1 1v12a1 1 0 0 0 1 1h2m3-9h11a1 1 0 0 1 1 1v11a1 1 0 0 1-1 1H9a1 1 0 0 1-1-1V9a1 1 0 0 1 1-1Z", "currentColor", 1.6]];
  for (const [d, color, width] of paths) {
    const path = document.createElementNS(ns, "path");
    path.setAttribute("d", d);
    path.setAttribute("stroke", color);
    path.setAttribute("stroke-width", String(width));
    svg.append(path);
  }
  return svg;
}

export function followUpControls(item, translate = (text) => text, addTask) {
  const box = document.createElement("div");
  box.className = "follow-up-controls";
  const tag = document.createElement("span");
  tag.className = "follow-up-kind";
  tag.textContent = translate(item.kind === "event" ? "Calendar event" : "Task");
  box.append(tag);
  function link(label, href) {
    const anchor = document.createElement("a");
    anchor.className = "button ghost small follow-up-link";
    anchor.textContent = translate(label);
    anchor.href = href;
    anchor.target = "_blank";
    anchor.rel = "noopener noreferrer";
    box.append(anchor);
  }
  if (item.kind === "event") {
    const draft = calendarDraft(item);
    if (draft) link("Add to Google Calendar", draft);
    if (item.join) link("Join meeting", item.join);
    return box;
  }
  const copy = document.createElement("button");
  copy.type = "button";
  copy.className = "button ghost small follow-up-link follow-up-copy";
  copy.append(actionIcon("copy"), translate("Copy task"));
  const feedback = document.createElement("small");
  feedback.setAttribute("role", "status");
  copy.addEventListener("click", async () => {
    try {
      await navigator.clipboard.writeText(item.text + (item.day ? "\n" + translate("Deadline") + ": " + item.day : ""));
      feedback.textContent = translate("Task copied. Paste it in Google Tasks.");
    } catch {
      feedback.textContent = translate("Clipboard unavailable. Select and copy the task text.");
    }
  });
  if (addTask) {
    const add = document.createElement("button");
    add.type = "button";
    add.className = "follow-up-link follow-up-google-tasks";
    add.append(actionIcon("tasks"), translate("Add to Google Tasks"));
    add.addEventListener("click", async () => {
      add.disabled = true;
      feedback.textContent = translate("Adding to Google Tasks…");
      try {
        await addTask(item);
        feedback.textContent = translate("Added to Google Tasks.");
        add.hidden = true;
      } catch (error) {
        feedback.textContent = translate(error.message);
        add.disabled = false;
      }
    });
    box.append(add, copy);
  } else {
    box.append(copy);
    link("Open Google Tasks", "https://tasks.google.com/");
  }
  box.append(feedback);
  return box;
}
