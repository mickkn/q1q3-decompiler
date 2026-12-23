const byId = (id) => document.getElementById(id);
let timer;
let selection = 0;
let currentJob = null;
let observedAt = 0;

function parseResponse(text, status) {
  let body;
  try {
    body = JSON.parse(text);
  } catch {
    const error = new Error(`Unreadable server response (HTTP ${status}). Check the Docker logs.`);
    error.status = status;
    throw error;
  }
  if (status < 200 || status >= 300) {
    const error = new Error(typeof body.detail === "string" ? body.detail : JSON.stringify(body.detail));
    error.status = status;
    throw error;
  }
  return body;
}

async function request(url, options) {
  const response = await fetch(url, options);
  return parseResponse(await response.text(), response.status);
}

function showError(error) {
  byId("error").textContent = error.message;
}

function active(job) {
  return job.status === "queued" || job.status === "running";
}

function formatDuration(seconds) {
  if (seconds === null || seconds === undefined) return "";
  const value = Math.max(0, Math.floor(seconds));
  const hours = Math.floor(value / 3600);
  const minutes = Math.floor((value % 3600) / 60);
  return `${hours ? hours + "h " : ""}${minutes || hours ? minutes + "m " : ""}${value % 60}s`;
}

function formatBytes(bytes) {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KiB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MiB`;
}

function updateClocks() {
  if (!currentJob) return;
  const extra = active(currentJob) ? (Date.now() - observedAt) / 1000 : 0;
  const elapsed = currentJob.elapsed_seconds;
  byId("job-elapsed").textContent = elapsed === null || elapsed === undefined ? "" :
    `${currentJob.status === "queued" ? "Waiting" : "Elapsed"} ${formatDuration(elapsed + extra)}`;
  const phaseElapsed = currentJob.phase_elapsed_seconds;
  byId("phase-time").textContent = currentJob.status === "running" && phaseElapsed !== null && phaseElapsed !== undefined ?
    `Time in this stage: ${formatDuration(phaseElapsed + extra)}.` : "";
  byId("log-age").textContent = currentJob.log && active(currentJob) ?
    `(log updated ${formatDuration(currentJob.log.age_seconds + extra)} ago)` : "";
}

function renderProgress(job) {
  const progress = job.progress;
  const steps = progress ? progress.steps : [];
  byId("job-progress").hidden = !progress;
  if (!progress) return;
  const completed = steps.filter((step) => step.status === "completed").length;
  byId("overall-label").textContent = `${completed} of ${steps.length} stages completed`;
  byId("overall-progress").max = steps.length;
  byId("overall-progress").value = completed;
  byId("job-stage").textContent = progress.message;
  const measured = Number.isInteger(progress.completed) && Number.isInteger(progress.total) && progress.total > 0;
  const bar = byId("stage-progress");
  bar.hidden = job.status !== "running";
  if (measured) {
    bar.max = progress.total;
    bar.value = progress.completed;
    byId("phase-detail").textContent = `${progress.completed.toLocaleString()} / ${progress.total.toLocaleString()} items processed.`;
  } else {
    bar.removeAttribute("value");
    byId("phase-detail").textContent = job.status === "running" ?
      "Working on this stage; no reliable percentage is available." : "";
  }
  byId("steps").replaceChildren();
  for (const step of steps) {
    const item = document.createElement("li");
    item.className = `stage-${step.status}`;
    item.textContent = `${step.label} - ${step.status}`;
    if (step.status === "running") item.setAttribute("aria-current", "step");
    byId("steps").append(item);
  }
}

async function listJobs() {
  const jobs = await request("/api/jobs");
  byId("jobs").replaceChildren();
  for (const job of jobs) {
    const button = document.createElement("button");
    button.className = "job";
    const stage = job.progress && job.progress.steps.find((step) => step.id === job.progress.phase);
    button.textContent = `${job.source} · ${job.status}${stage && active(job) ? " / " + stage.label : ""} · ${job.id.slice(0, 8)}`;
    button.onclick = () => watch(job.id);
    byId("jobs").append(button);
  }
  if (!selection) {
    const running = jobs.find(active);
    if (running) await watch(running.id);
  }
}

function renderJob(job) {
  currentJob = job;
  observedAt = Date.now();
  byId("current").hidden = false;
  byId("job-title").textContent = job.source;
  byId("job-status").textContent = `${job.status}${job.error ? ": " + job.error : ""}`;
  renderProgress(job);
  updateClocks();
  byId("live-output").hidden = !job.log;
  if (job.log) {
    const log = byId("live-log");
    const atBottom = log.scrollHeight - log.scrollTop - log.clientHeight < 30;
    byId("log-name").textContent = job.log.name;
    log.textContent = job.log.tail || "Waiting for native tool output...";
    if (atBottom) log.scrollTop = log.scrollHeight;
  }
  byId("download").hidden = !job.download;
  if (job.download) byId("download").href = job.download;
  byId("metrics").textContent = job.report ? JSON.stringify(job.report.metrics, null, 2) : "";
  byId("issues").replaceChildren();
  if (job.report) {
    for (const [code, issue] of Object.entries(job.report.issues)) {
      const details = document.createElement("details");
      const summary = document.createElement("summary");
      summary.textContent = `${code} (${issue.count}): ${issue.message}`;
      const examples = document.createElement("pre");
      examples.textContent = issue.examples.join("\n");
      details.append(summary, examples);
      byId("issues").append(details);
    }
  }
}

async function pollJob(id, version) {
  try {
    const job = await request(`/api/jobs/${id}`);
    if (version !== selection) return;
    byId("connection").textContent = "";
    renderJob(job);
    if (active(job)) {
      timer = setTimeout(() => pollJob(id, version), 1500);
    } else {
      await listJobs();
    }
  } catch (error) {
    if (version !== selection) return;
    byId("connection").textContent = `Unable to refresh job status: ${error.message}`;
    if (error.status !== 404) {
      byId("connection").textContent += " Retrying...";
      timer = setTimeout(() => pollJob(id, version), 3000);
    }
  }
}

async function watch(id) {
  clearTimeout(timer);
  const version = ++selection;
  currentJob = null;
  byId("current").hidden = false;
  byId("job-title").textContent = "Loading conversion...";
  byId("job-status").textContent = "";
  byId("job-progress").hidden = true;
  byId("download").hidden = true;
  byId("live-output").hidden = true;
  byId("metrics").textContent = "";
  byId("issues").replaceChildren();
  await pollJob(id, version);
}

function upload(data) {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("POST", "/api/jobs");
    xhr.upload.onprogress = (event) => {
      const bar = byId("upload-progress");
      if (event.lengthComputable && event.total > 0) {
        bar.value = event.loaded / event.total * 100;
        byId("upload-label").textContent = `Uploading ${formatBytes(event.loaded)} of ${formatBytes(event.total)} (${Math.floor(bar.value)}%)`;
      } else {
        bar.removeAttribute("value");
        byId("upload-label").textContent = `Uploading ${formatBytes(event.loaded)}...`;
      }
    };
    xhr.upload.onload = () => {
      byId("upload-label").textContent = "Upload sent. The server is validating files and reserving a job slot...";
    };
    xhr.onload = () => {
      try {
        resolve(parseResponse(xhr.responseText, xhr.status));
      } catch (error) {
        reject(error);
      }
    };
    xhr.onerror = () => reject(new Error("Upload failed. Check your connection and Docker logs."));
    xhr.onabort = () => reject(new Error("Upload was interrupted."));
    xhr.send(data);
  });
}

byId("convert").addEventListener("submit", async (event) => {
  event.preventDefault();
  byId("error").textContent = "";
  byId("submit").disabled = true;
  byId("upload-status").hidden = false;
  byId("upload-label").textContent = "Preparing upload...";
  byId("upload-progress").value = 0;
  try {
    const data = new FormData(event.target);
    for (const name of ["compile_bsp", "full_vis", "skip_patches"]) {
      data.set(name, event.target.elements[name].checked ? "true" : "false");
    }
    if (!event.target.elements.mapping.files.length) data.delete("mapping");
    if (!event.target.elements.asset_files.files.length) data.delete("asset_files");
    const job = await upload(data);
    byId("upload-status").hidden = true;
    await watch(job.id);
    await listJobs();
  } catch (error) {
    byId("upload-label").textContent = "Upload was not accepted.";
    showError(error);
  } finally {
    byId("submit").disabled = false;
  }
});

setInterval(updateClocks, 1000);
request("/api/tools").then((tools) => {
  byId("tools").textContent = Object.entries(tools)
    .map(([name, tool]) => `${name}: ${tool.available ? "ready" : "missing"}`).join(" · ");
}).catch(showError);
listJobs().catch(showError);
