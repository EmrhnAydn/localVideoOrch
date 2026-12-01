"use strict";
const form = document.querySelector("#composer");
const filter = document.querySelector("#filter");
const feedback = document.querySelector("#feedback");
const connection = document.querySelector("#connection");
const submitButton = form.querySelector("[type=submit]");
const prompt = form.elements.prompt;
const options = form.querySelector(".composer-options");
const queue = document.querySelector("#queue");
const videoFps = 24;
const durationFormat = new Intl.NumberFormat("en", {maximumFractionDigits: 2});
let records = [];
let revision = 0;
let workerSnapshot = "";
let pendingJobAnchor = location.hash.slice(1);
const cards = new Map();
let chatId = "";
let historySignature = "";
let shareJob = "";
let searchRevision = 0;
const picker = document.querySelector("#picker");
const query = document.querySelector("#query");
const mobile = matchMedia("(max-width: 760px)");
const account = document.querySelector("#account");
const accountStatus = document.querySelector("#account-status");
const welcomeMessage = document.querySelector("#welcome-message");
const workspaceAction = document.querySelector("#workspace-action");
const reconnect = document.querySelector("#reconnect");
let session = null;
let sessionRevision = 0;
let pollTimer;
let pendingSubmission;

function canOpenWorkspace() {
  return session?.mode === "local" || Boolean(session?.user);
}

function sidebar(open) {
  open = open && canOpenWorkspace();
  document.body.classList.toggle("sidebar-open", open);
  document.querySelector("#sidebar").inert = !open;
  document.querySelector("#shade").hidden = !mobile.matches || !open;
  document.querySelector("#open-sidebar").setAttribute("aria-expanded", String(open));
}
sidebar(!mobile.matches && localStorage.getItem("studio-sidebar") !== "closed");
function toggleSidebar(open) {
  sidebar(open);
  if (!mobile.matches) localStorage.setItem("studio-sidebar", open ? "open" : "closed");
  document.querySelector(open ? "#close-sidebar" : "#open-sidebar").focus();
}
document.querySelector("#close-sidebar").onclick = () => toggleSidebar(false);
document.querySelector("#shade").onclick = () => toggleSidebar(false);
document.querySelector("#open-sidebar").onclick = () => toggleSidebar(true);
mobile.addEventListener("change", () => sidebar(!mobile.matches && localStorage.getItem("studio-sidebar") !== "closed"));
document.addEventListener("keydown", event => {
  if (event.key === "Escape" && picker.open) {
    event.preventDefault();
    picker.close();
    return;
  }
  if (event.key === "Escape" && mobile.matches && !picker.open && document.body.classList.contains("sidebar-open")) toggleSidebar(false);
});
document.querySelector("#sidebar").addEventListener("click", event => {
  if (mobile.matches && event.target.closest("a")) sidebar(false);
});
function drawHistory(chats) {
  const signature = JSON.stringify([chatId, chats]);
  if (signature === historySignature) return;
  historySignature = signature;
  const links = chats.map(chat => {
    const link = element("a", "", "history-link");
    link.append(element("span", chat.title), element("small", chatSummary(chat)));
    link.href = "#chat-" + chat.id;
    link.title = chat.title;
    if (chat.id === chatId) link.setAttribute("aria-current", "page");
    return link;
  });
  document.querySelector("#chat-list").replaceChildren(...(links.length ? links : [element("p", "No saved chats yet.")]));
}
function chatSummary(chat) {
  return chat.count > 1 ? chat.count + " scenes" :
    (chat.mode === "render" ? "Video render" : "Plan") + " · " + frameLabel(chat.frames);
}
function frameLabel(frames) {
  return frames + " frames · ≈" + durationFormat.format(frames / videoFps) + " s";
}
async function searchChats() {
  const current = ++searchRevision;
  const results = document.querySelector("#matches");
  const message = document.querySelector("#picker-message");
  try {
    const chats = await request("/api/chats?q=" + encodeURIComponent(query.value));
    if (current !== searchRevision || !picker.open) return;
    const choices = chats.filter(chat => !shareJob || chat.id !== chatId);
    if (shareJob) choices.unshift({id: null, title: "Share to a new chat"});
    results.replaceChildren(...choices.map(chat => {
      const button = element("button", chat.title, "result");
      if (chat.id) button.append(element("small", chatSummary(chat)));
      button.onclick = async () => {
        button.disabled = true;
        try {
          const target = shareJob ? await request("/api/jobs/" + shareJob + "/chat", {chat_id: chat.id}) : chat;
          picker.close();
          location.hash = "chat-" + target.id;
          if (mobile.matches) sidebar(false);
        } catch (error) { message.textContent = error.message; }
        finally { button.disabled = false; }
      };
      return button;
    }));
    message.textContent = choices.length ? "" : "No matching chats.";
  } catch (error) { if (current === searchRevision) message.textContent = error.message; }
}
function openPicker(jobId = "") {
  shareJob = jobId;
  document.querySelector("#picker-title").textContent = jobId ? "Share video to a chat" : "Search chats";
  query.value = "";
  document.querySelector("#matches").replaceChildren();
  picker.showModal();
  query.focus();
  searchChats();
}
document.querySelector("#search-chats").onclick = () => openPicker();
document.querySelector("#dismiss").onclick = () => picker.close();
query.oninput = searchChats;

async function request(url, payload, headers = {}) {
  const generation = sessionRevision;
  if (url !== "/api/session" && !canOpenWorkspace()) throw new Error("Sign in to continue.");
  const options = payload === undefined ? {} : {
    method: "POST", headers: {"Content-Type": "application/json", ...headers}, body: JSON.stringify(payload)
  };
  if (options.headers && session?.mode === "product") options.headers["X-CSRF-Token"] = session.csrf;
  const response = await fetch(url, {...options, cache: "no-store", credentials: "same-origin"});
  const data = response.status === 204 ? null : await response.json().catch(() => ({}));
  if (generation !== sessionRevision) throw new Error("Your session changed.");
  if (response.status === 401 && session?.mode === "product") {
    lockWorkspace("Sign in again to continue. Your session has ended.", "signin");
    throw new Error("Your session has ended.");
  }
  if (!response.ok) {
    const error = new Error(data?.error || "Request failed");
    error.status = response.status;
    throw error;
  }
  return data;
}

function clearCredential() {
  document.querySelector("#cli-token").value = "";
  document.querySelector("#cli-credential").hidden = true;
  document.querySelector("#create-token").hidden = false;
  document.querySelector("#invite-form").reset();
  document.querySelector("#invite-url").value = "";
  document.querySelector("#invite-result").hidden = true;
}

function lockWorkspace(message, next, preserveRoute = false) {
  ++sessionRevision;
  ++revision;
  ++searchRevision;
  clearInterval(pollTimer);
  session = null;
  pendingSubmission = null;
  sidebar(false);
  account.close();
  picker.close();
  clearCredential();
  for (const video of document.querySelectorAll(".job-preview")) {
    video.pause();
    video.removeAttribute("src");
    video.load();
  }
  form.reset();
  prompt.value = query.value = "";
  options.open = false;
  filter.value = "all";
  cards.clear();
  records = [];
  historySignature = workerSnapshot = shareJob = chatId = pendingJobAnchor = "";
  for (const id of ["chat-list", "jobs", "matches", "workers", "page-title", "feedback", "connection",
                    "worker-feedback", "picker-message", "session-list", "storage-usage", "account-name", "account-status"]) {
    document.getElementById(id).replaceChildren();
  }
  for (const id of ["sidebar", "open-sidebar", "account-open", "conversation"]) document.getElementById(id).hidden = true;
  if (!preserveRoute && location.hash) history.replaceState(null, "", location.pathname + location.search);
  document.querySelector("#page-title").textContent = "Welcome";
  document.querySelector("#overview").hidden = false;
  welcomeMessage.textContent = message;
  workspaceAction.hidden = next !== "signin";
  workspaceAction.textContent = "Sign in";
  workspaceAction.href = "/auth/login";
  reconnect.hidden = next !== "retry";
}

async function openWorkspace() {
  const current = ++sessionRevision;
  reconnect.disabled = true;
  try {
    const identity = await request("/api/session");
    if (current !== sessionRevision) return;
    if (!identity || !["product", "local"].includes(identity.mode)) throw new Error("Unavailable");
    if (identity.mode === "product" && !identity.user) {
      const failed = new URLSearchParams(location.search).get("signin") === "failed";
      lockWorkspace(failed ? "Sign-in could not be completed. Use the invited account or ask your administrator for help." :
        "Sign in with your invited account to create videos and open your private chats.", "signin");
      return;
    }
    session = identity;
    const product = identity.mode === "product";
    const planOnly = product && identity.render_enabled === false;
    form.elements.mode.querySelector('[value="render"]').disabled = planOnly;
    if (planOnly) form.elements.mode.value = "plan";
    updateProfile();
    document.querySelector("#account-open").hidden = !product;
    document.querySelector("#workers").hidden = product && identity.user.role !== "admin";
    document.querySelector("#sidebar").hidden = document.querySelector("#open-sidebar").hidden = false;
    sidebar(!mobile.matches && localStorage.getItem("studio-sidebar") !== "closed");
    welcomeMessage.textContent = planOnly ? "Compose a scene and save its plan to your private workspace." :
      product ? "Compose a scene and save the video to your private workspace." :
      "Compose a scene and turn it into video on your local GPU.";
    workspaceAction.textContent = "Start a new chat";
    workspaceAction.href = "#new";
    workspaceAction.hidden = false;
    reconnect.hidden = true;
    await route();
    if (current === sessionRevision) pollTimer = setInterval(() => { if (!document.hidden) refresh(); }, 3000);
  } catch {
    if (current === sessionRevision) lockWorkspace("We couldn’t reach the Studio. Check your connection and try again.", "retry", true);
  } finally { reconnect.disabled = false; }
}

reconnect.onclick = openWorkspace;
const logoutSignal = "studio-signed-out";
window.addEventListener("storage", event => {
  if (event.key === logoutSignal && session?.mode === "product") lockWorkspace("You signed out in another tab.", "signin");
});
window.addEventListener("focus", async () => {
  if (session?.mode !== "product") return;
  const current = sessionRevision;
  try {
    const identity = await request("/api/session");
    if (current !== sessionRevision) return;
    if (!identity.user) lockWorkspace("Sign in again to continue. Your session has ended.", "signin");
    else if (identity.csrf !== session.csrf) {
      lockWorkspace("Opening your workspace…", "");
      openWorkspace();
    }
  } catch {
    if (current === sessionRevision) lockWorkspace("Reconnect to open your private workspace.", "retry", true);
  }
});
window.addEventListener("pagehide", () => {
  if (session?.mode === "product") lockWorkspace("Opening Frame Studio…", "", true);
});
window.addEventListener("pageshow", event => {
  if (event.persisted && !session) openWorkspace();
});

async function signOut(everywhere) {
  if (everywhere && !window.confirm("Sign out all sessions, including this one?")) return;
  try {
    if (everywhere) await request("/api/sessions/revoke", {all: true});
    else await request("/auth/logout", {});
    lockWorkspace("You’re signed out. Queued renders will continue.", "signin");
    localStorage.setItem(logoutSignal, crypto.randomUUID());
    workspaceAction.focus();
  } catch {
    if (account.open) accountStatus.textContent = "Sign-out could not be confirmed. Check your connection and try again.";
  }
}

async function loadSessions() {
  const list = document.querySelector("#session-list");
  list.replaceChildren(element("li", "Loading sessions…"));
  try {
    const sessions = await request("/api/sessions");
    if (!account.open) return;
    list.replaceChildren(...sessions.map(item => {
      const row = document.createElement("li");
      const info = element("div", "");
      const lastActive = new Date(item.last_active * 1000);
      info.append(element("strong", item.current ? "This browser" : item.kind === "cli" ? "Command-line credential" : "Other browser"),
        element("small", "Last active " + lastActive.toLocaleString()));
      row.append(info);
      if (!item.current) {
        const revoke = element("button", "Sign out");
        revoke.onclick = async () => {
          revoke.disabled = true;
          try {
            await request("/api/sessions/revoke", {id: item.id});
            await loadSessions();
            accountStatus.textContent = "Session signed out.";
          } catch (error) { accountStatus.textContent = error.message; }
          finally { revoke.disabled = false; }
        };
        row.append(revoke);
      }
      return row;
    }));
  } catch { if (account.open) list.replaceChildren(element("li", "Couldn’t load sessions. Reopen Account to try again.")); }
}

document.querySelector("#account-open").onclick = () => {
  if (!session?.user) return;
  document.querySelector("#account-name").textContent = session.user.name;
  document.querySelector("#invitations").hidden = session.user.role !== "admin";
  document.querySelector("#remove-account").hidden = session.user.role !== "member";
  accountStatus.textContent = "";
  account.showModal();
  loadSessions();
  loadStorage();
};

async function loadStorage() {
  const usage = document.querySelector("#storage-usage");
  usage.textContent = "";
  try {
    const data = await request("/api/storage");
    if (!account.open || !Number.isSafeInteger(data.bytes) || !Number.isSafeInteger(data.jobs)) return;
    const unit = data.bytes >= 1048576 ? "MiB" : "KiB";
    const size = durationFormat.format(data.bytes / (unit === "MiB" ? 1048576 : 1024));
    usage.textContent = size + " " + unit + " across " + data.jobs + (data.jobs === 1 ? " job." : " jobs.");
  } catch { if (account.open) usage.textContent = "Storage usage is temporarily unavailable."; }
}
document.querySelector("#confirm-delete-account").onclick = async event => {
  if (session?.user?.role !== "member" || !window.confirm("Permanently delete your Frame Studio account, chats and videos? This cannot be undone.")) return;
  const button = event.currentTarget;
  button.disabled = true;
  try {
    await request("/api/account/delete", {confirm: true});
    lockWorkspace("Your account has been closed and your workspace is scheduled for deletion.", "signin");
    localStorage.setItem(logoutSignal, crypto.randomUUID());
    workspaceAction.focus();
  } catch (error) {
    if (account.open) accountStatus.textContent = error.status === 403 ?
      "For your security, sign out and sign back in with MFA, then try deleting your account again." : error.message;
  } finally { button.disabled = false; }
};
document.querySelector("#account-close").onclick = () => account.close();
account.addEventListener("close", clearCredential);
document.querySelector("#signout").onclick = () => signOut(false);
document.querySelector("#signout-all").onclick = () => signOut(true);
document.querySelector("#invite-form").onsubmit = async event => {
  event.preventDefault();
  if (session?.user?.role !== "admin") return;
  const email = document.querySelector("#invite-email");
  const button = event.currentTarget.querySelector("button");
  const output = document.querySelector("#invite-url");
  button.disabled = true;
  output.value = "";
  document.querySelector("#invite-result").hidden = true;
  try {
    const data = await request("/api/invitations", {email: email.value.trim()});
    if (!account.open) return;
    output.value = data.url;
    document.querySelector("#invite-result").hidden = false;
    output.select();
    accountStatus.textContent = "Invitation created.";
  } catch (error) { accountStatus.textContent = error.message; }
  finally { button.disabled = false; }
};
document.querySelector("#create-token").onclick = async event => {
  const button = event.currentTarget;
  button.disabled = true;
  try {
    const data = await request("/api/cli-token", {});
    if (!account.open) return;
    document.querySelector("#cli-command").textContent = "python -m services.control --studio " + location.origin + " login";
    document.querySelector("#cli-token").value = data.token;
    document.querySelector("#cli-credential").hidden = false;
    button.hidden = true;
    document.querySelector("#cli-token").select();
  } catch (error) { accountStatus.textContent = error.message; }
  finally { button.disabled = false; }
};

function element(tag, text, className) {
  const node = document.createElement(tag);
  node.textContent = text;
  if (className) node.className = className;
  return node;
}

function jobProgress(job) {
  const render = job.mode === "render";
  const rejected = job.status === "failed" && job.has_preview;
  const activeStep = rejected ? 2 : job.status === "queued" || job.status === "cancelled" ? 0 :
    job.status === "running" || job.status === "failed" ? 1 : 2;
  const steps = ["Queued", render ? "Rendering" : "Planning", render ? "Video ready" : "Plan ready"];
  if (job.status === "cancelled") steps[0] = "Cancelled";
  if (rejected) steps[2] = "Rejected";
  else if (job.status === "failed") steps[1] = "Failed";
  const progress = element("ol", "", "job-progress");
  progress.setAttribute("aria-label", "Job progress");
  steps.forEach((label, index) => {
    const step = element("li", label, index <= activeStep ? "reached" : "");
    if (index === activeStep) step.setAttribute("aria-current", "step");
    progress.append(step);
  });
  return progress;
}

function jobCard(job) {
  const base = "/api/jobs/" + job.id;
  const card = document.createElement("article");
  card.id = "job-" + job.id;
  const heading = element("div", "", "job-head");
  const status = {planned: "Plan ready", completed: "Video ready"}[job.status] || job.status;
  heading.append(element("p", job.mode === "render" ? "Video render" : "Plan only", "job-mode"),
    element("span", status, "badge " + job.status));
  const meta = element("p", frameLabel(job.frames) + " · Seed " + job.seed + " · ", "meta");
  const permalink = element("a", job.id.slice(0, 8));
  permalink.href = "#" + card.id;
  permalink.setAttribute("aria-label", "Link to job " + job.id.slice(0, 8));
  meta.append(permalink);
  card.append(element("h3", job.prompt, "job-prompt"), heading, meta, jobProgress(job));
  if (job.status === "running" && job.activity) card.append(element("p", job.activity, "activity"));
  if (job.status === "planned" && session?.render_enabled !== false)
    card.append(element("p", "The plan is ready. Select Render video to generate a clip.", "activity"));
  const rejected = job.status === "failed" && job.has_preview;
  if (rejected) card.append(element("p", "Quality review · rejected render", "review-label"));
  if (job.status === "failed") card.append(element("p", job.activity || job.detail, "error"));
  if ((job.status === "completed" || rejected) && job.has_preview) {
    const preview = element("video", "", "job-preview");
    preview.controls = true;
    preview.playsInline = true;
    preview.preload = "metadata";
    preview.src = base + "/preview";
    preview.setAttribute("aria-label", (rejected ? "Rejected render for " : "Generated video for ") + job.prompt);
    const fallback = element("p", rejected ? "Review footage is unavailable in this browser." :
      "Preview unavailable in this browser. Download the AVI to play the clip.", "activity");
    fallback.hidden = true;
    preview.addEventListener("error", () => { fallback.hidden = false; });
    card.append(preview, fallback);
  } else if (job.status === "completed") {
    card.append(element("p", "Download the AVI to play this render.", "activity"));
  }
  const actions = element("div", "", "actions");
  if (job.status === "queued") {
    const cancel = element("button", "Cancel job");
    cancel.onclick = async () => {
      cancel.disabled = true;
      try {
        await request(base + "/cancel", {});
      } catch (error) {
        document.querySelector("#worker-feedback").textContent = error.message;
      } finally {
        cancel.disabled = false;
        await refresh();
      }
    };
    actions.append(cancel);
  }
  if (session?.mode === "local" && ["running", "planned", "completed", "failed"].includes(job.status)) {
    const log = element("a", "Open log");
    log.href = base + "/log";
    log.target = "_blank";
    log.rel = "noopener";
    actions.append(log);
  }
  if (job.status === "completed") {
    const download = element("a", "Download AVI");
    download.href = base + "/video";
    actions.append(download);
  }
  if (job.has_preview || job.status === "completed") {
    const share = element("button", "Share to chat");
    share.onclick = () => openPicker(job.id);
    actions.append(share);
  }
  if (session?.mode === "product" && job.status !== "running") {
    const remove = element("button", "Delete job");
    remove.onclick = async () => {
      if (!window.confirm("Delete this job, its prompt and its video from every chat? This cannot be undone.")) return;
      remove.disabled = true;
      try {
        await request(base + "/delete", {});
        if (records.length === 1) location.hash = "new";
        else await refresh();
      } catch (error) { document.querySelector("#worker-feedback").textContent = error.message; }
      finally { remove.disabled = false; }
    };
    actions.append(remove);
  }
  card.append(actions);
  return card;
}

function drawJobs() {
  const visible = records.filter(job => {
    const active = ["queued", "running"].includes(job.status);
    return filter.value === "all" || (filter.value === "active" ? active : !active);
  });
  const jobs = document.querySelector("#jobs");
  queue.hidden = records.length === 0;
  document.querySelector("#total").textContent = "(" + records.length + ")";
  const ids = new Set(visible.map(job => job.id));
  for (const [id, entry] of cards) {
    if (!ids.has(id)) {
      entry.card.remove();
      cards.delete(id);
    }
  }
  jobs.querySelector(".empty")?.remove();
  let previous = null;
  for (const job of visible) {
    const signature = JSON.stringify(job);
    let entry = cards.get(job.id);
    if (!entry || entry.signature !== signature) {
      const card = jobCard(job);
      if (entry) entry.card.replaceWith(card);
      entry = {card, signature};
      cards.set(job.id, entry);
    }
    const next = previous ? previous.nextElementSibling : jobs.firstElementChild;
    if (entry.card !== next) jobs.insertBefore(entry.card, next);
    previous = entry.card;
  }
  if (records.length && !visible.length) {
    const empty = element("div", "", "empty");
    empty.append(element("strong", "No matching jobs"),
      element("p", "Choose another filter to view this conversation."));
    jobs.append(empty);
  }
  if (pendingJobAnchor.startsWith("job-") && location.hash.slice(1) === pendingJobAnchor) {
    const target = document.getElementById(pendingJobAnchor);
    if (target) {
      target.scrollIntoView({behavior: "instant"});
      pendingJobAnchor = "";
    }
  }
}

function drawWorkers(workers) {
  const region = document.querySelector("#workers");
  const queued = ["plan", "render"].filter(mode => records.some(job => job.mode === mode && job.status === "queued"));
  const snapshot = JSON.stringify([workers, queued]);
  if (snapshot === workerSnapshot) return;
  workerSnapshot = snapshot;
  if (!workers) {
    region.replaceChildren(element("p", "Worker status unavailable."));
    return;
  }
  const rows = ["plan", "render"].map(mode => {
    const row = element("div", "", "worker-row");
    const title = mode === "plan" ? "Plan worker" : "Render worker";
    let state = "Offline";
    if (workers[mode]) state = "Running";
    else if (workers.managed) state = queued.includes(mode) ? "Starting" : "On demand";
    row.append(element("span", title), element("strong", state, workers[mode] ? "online" : ""));
    return row;
  });
  if (!workers.managed && queued.some(mode => !workers[mode])) {
    rows.push(element("p", "Start the matching worker in your deployment to process waiting jobs."));
  }
  region.replaceChildren(...rows);
}

async function refresh() {
  if (!canOpenWorkspace()) return;
  const current = ++revision;
  const showWorkers = !document.querySelector("#workers").hidden;
  const [jobs, workers, chats] = await Promise.allSettled([
    chatId ? request("/api/chats/" + chatId) : Promise.resolve([]),
    showWorkers ? request("/api/workers") : Promise.resolve(null), request("/api/chats")]);
  if (current !== revision) return;
  if (jobs.status === "fulfilled") {
    const next = jobs.value;
    connection.textContent = "";
    if (JSON.stringify(next) !== JSON.stringify(records) || !document.querySelector("#jobs").childElementCount) {
      records = next;
      drawJobs();
    }
  } else connection.textContent = jobs.reason.message;
  if (chats.status === "fulfilled") {
    drawHistory(chats.value);
    const selected = chats.value.find(chat => chat.id === chatId);
    if (selected) document.querySelector("#page-title").textContent = selected.title;
  } else connection.textContent = "Chat history unavailable. Reconnecting…";
  if (showWorkers) drawWorkers(workers.status === "fulfilled" ? workers.value : null);
}

function updateProfile() {
  const render = form.elements.mode.value === "render";
  const action = render ? "Queue render" : "Queue plan";
  submitButton.setAttribute("aria-label", action);
  submitButton.title = action;
  document.querySelector("#hint").textContent = render
    ? (form.elements.frames.value === "39" ? "640 × 384 · " + videoFps + " fps" :
      "Longer clips take more time to render.")
    : session?.render_enabled === false ? "This Studio accepts plans. Rendering is awaiting storage configuration."
    : "The plan worker prepares engine arguments without rendering a video.";
}
for (const option of form.elements.frames.options) option.textContent = frameLabel(option.value);
function resizePrompt() {
  if (!prompt.getClientRects().length) return;
  prompt.style.height = "auto";
  prompt.style.height = prompt.scrollHeight + "px";
}
let composerWidth;
new ResizeObserver(([entry]) => {
  const width = entry.contentRect.width;
  if (width === composerWidth) return;
  composerWidth = width;
  resizePrompt();
}).observe(form);
prompt.addEventListener("input", resizePrompt);
document.addEventListener("click", event => {
  if (!options.contains(event.target)) options.open = false;
});
options.addEventListener("keydown", event => {
  if (event.key !== "Escape") return;
  event.stopPropagation();
  options.open = false;
  options.querySelector("summary").focus();
});
form.elements.seed.addEventListener("invalid", () => { options.open = true; });
form.onchange = updateProfile;
document.querySelector(".sample-prompt").onclick = () => {
  options.open = false;
  prompt.value = "A sailboat crosses a calm lake.";
  resizePrompt();
  prompt.focus();
};
filter.onchange = drawJobs;
form.onsubmit = async event => {
  event.preventDefault();
  submitButton.disabled = true;
  try {
    const fields = form.elements;
    const origin = location.hash;
    const destination = chatId;
    const payload = {prompt: fields.prompt.value, mode: fields.mode.value, chat_id: destination || null,
      seed: Number(fields.seed.value), frames: Number(fields.frames.value)};
    const headers = {};
    if (session?.mode === "product") {
      const fingerprint = JSON.stringify(payload);
      if (pendingSubmission?.fingerprint !== fingerprint) pendingSubmission = {fingerprint, key: crypto.randomUUID()};
      headers["Idempotency-Key"] = pendingSubmission.key;
    }
    const job = await request("/api/jobs", payload, headers);
    pendingSubmission = null;
    if (origin !== location.hash) return;
    prompt.value = "";
    resizePrompt();
    if (!destination) location.hash = "chat-" + job.id;
    feedback.textContent = "Queued " + job.id.slice(0, 8) + " for the " + fields.mode.value + " worker.";
    filter.value = "all";
    drawJobs();
    await refresh();
  } catch (error) {
    feedback.textContent = error.message;
  } finally {
    submitButton.disabled = false;
  }
};
async function route() {
  if (!canOpenWorkspace()) return;
  const hash = location.hash.slice(1);
  ++revision;
  if (mobile.matches) sidebar(false);
  let target = /^chat-([a-f0-9]{32})$/.exec(hash)?.[1] || "";
  if (/^job-[a-f0-9]{32}$/.test(hash)) {
    try {
      const result = await request("/api/jobs/" + hash.slice(4) + "/chat");
      if (location.hash !== "#" + hash) return;
      target = result.id || "";
      pendingJobAnchor = hash;
    } catch (error) { connection.textContent = error.message; return; }
  }
  if (target !== chatId || !target) {
    records = [];
    prompt.value = "";
    options.open = false;
    feedback.textContent = "";
    filter.value = "all";
    drawJobs();
  }
  chatId = target;
  const active = Boolean(chatId) || hash === "new" || hash === "studio";
  document.querySelector("#overview").hidden = active;
  const conversation = document.querySelector("#conversation");
  conversation.hidden = !active;
  conversation.classList.toggle("new-chat", active && !chatId);
  document.querySelector("#new-chat-title").hidden = Boolean(chatId);
  resizePrompt();
  document.querySelector("#page-title").textContent = active ? (chatId ? "Conversation" : "New chat") : "Welcome";
  if (!pendingJobAnchor.startsWith("job-")) window.scrollTo(0, 0);
  await refresh();
}
window.addEventListener("hashchange", route);
updateProfile();
openWorkspace();

const video = document.querySelector("#sample");
const playback = document.querySelector("#playback");
const progress = document.querySelector(".track i");
const scrubber = document.querySelector("#scrubber");
const timecode = document.querySelector(".time");
const reducedMotion = matchMedia("(prefers-reduced-motion: reduce)");
let followVisibility = !reducedMotion.matches;
let visible = false;
let animation;

function paintProgress() {
  const frame = Math.min(39, Math.floor(video.currentTime * videoFps) + 1);
  scrubber.value = frame;
  scrubber.setAttribute("aria-valuetext", "Frame " + frame + " of 39");
  timecode.textContent = video.paused ? "F " + String(frame).padStart(2, "0") + " / 39" : "00:01.63";
  progress.style.transform = "scaleX(" + (frame - 1) / 38 + ")";
  if (!video.paused) animation = requestAnimationFrame(paintProgress);
}

function playSample() {
  video.play().catch(() => {});
}

function syncSample() {
  if (!visible || document.hidden) video.pause();
  else if (followVisibility) playSample();
}

for (const event of ["play", "pause"]) {
  video.addEventListener(event, () => {
    playback.classList.toggle("playing", !video.paused);
    playback.setAttribute("aria-label", video.paused ? "Play sample" : "Pause sample");
    cancelAnimationFrame(animation);
    paintProgress();
  });
}
playback.onclick = () => {
  followVisibility = video.paused;
  if (video.paused) playSample();
  else video.pause();
};
scrubber.oninput = () => {
  followVisibility = false;
  video.pause();
  video.currentTime = (Number(scrubber.value) - 0.5) / videoFps;
};
video.addEventListener("seeked", () => {
  if (video.paused) paintProgress();
});
new IntersectionObserver(entries => {
  visible = entries[0].isIntersecting;
  syncSample();
}).observe(video);
reducedMotion.addEventListener("change", () => {
  followVisibility = !reducedMotion.matches;
  if (!followVisibility) video.pause();
  else syncSample();
});
document.addEventListener("visibilitychange", syncSample);
