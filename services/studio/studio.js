"use strict";
const form = document.querySelector("#composer");
const filter = document.querySelector("#filter");
const feedback = document.querySelector("#feedback");
const connection = document.querySelector("#connection");
const submitButton = form.querySelector("button");
let records = [];
let revision = 0;

async function request(url, payload) {
  const options = payload === undefined ? {} : {
    method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(payload)
  };
  const response = await fetch(url, options);
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || "Request failed");
  return data;
}

function element(tag, text, className) {
  const node = document.createElement(tag);
  node.textContent = text;
  if (className) node.className = className;
  return node;
}

function jobCard(job) {
  const base = "/api/jobs/" + job.id;
  const card = document.createElement("article");
  const heading = element("div", "", "job-head");
  heading.append(element("h3", job.prompt), element("span", job.status, "badge " + job.status));
  card.append(heading, element("p", [job.mode, job.frames + " frames", "Seed " + job.seed,
    job.id.slice(0, 8)].join(" · "), "meta"));
  if (job.status === "failed") card.append(element("p", job.detail, "error"));
  const actions = element("div", "", "actions");
  if (job.status === "queued") {
    const cancel = element("button", "Cancel job");
    cancel.onclick = async () => {
      cancel.disabled = true;
      try {
        await request(base + "/cancel", {});
      } catch (error) {
        feedback.textContent = error.message;
      } finally {
        cancel.disabled = false;
        await refresh();
      }
    };
    actions.append(cancel);
  }
  if (["running", "planned", "completed", "failed"].includes(job.status)) {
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
  card.append(actions);
  return card;
}

function drawJobs() {
  const visible = records.filter(job => {
    const active = ["queued", "running"].includes(job.status);
    return filter.value === "all" || (filter.value === "active" ? active : !active);
  });
  const jobs = document.querySelector("#jobs");
  jobs.replaceChildren(...visible.map(jobCard));
  if (!visible.length) jobs.append(element("p", records.length ? "No jobs match this filter." :
    "Your queue is empty. Submit a scene to create your first job.", "empty"));
}

async function refresh() {
  const current = ++revision;
  try {
    const next = await request("/api/jobs");
    if (current !== revision) return;
    connection.textContent = "";
    if (JSON.stringify(next) !== JSON.stringify(records) || !document.querySelector("#jobs").childElementCount) {
      records = next;
      drawJobs();
    }
  } catch (error) {
    if (current === revision) connection.textContent = "Queue unavailable. Reconnecting…";
  }
}

function updateProfile() {
  const render = form.elements.mode.value === "render";
  submitButton.textContent = render ? "Queue render" : "Queue plan";
  document.querySelector("#hint").textContent = render
    ? (form.elements.frames.value === "39" ? "Verified laptop profile · 640 × 384 · 24 fps." :
      "Longer renders are unverified on the 4 GiB laptop GPU.")
    : "The plan worker prepares engine arguments without rendering a video.";
}
form.onchange = updateProfile;
filter.onchange = drawJobs;
form.onsubmit = async event => {
  event.preventDefault();
  submitButton.disabled = true;
  try {
    const fields = form.elements;
    const job = await request("/api/jobs", {prompt: fields.prompt.value, mode: fields.mode.value,
      seed: Number(fields.seed.value), frames: Number(fields.frames.value)});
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
updateProfile();
refresh();
setInterval(() => { if (!document.hidden) refresh(); }, 3000);
