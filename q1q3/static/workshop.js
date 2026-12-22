const byId = (id) => document.getElementById(id);
let timer;

async function request(url, options) {
  const response = await fetch(url, options);
  if (!response.ok) {
    const body = await response.json();
    throw new Error(typeof body.detail === "string" ? body.detail : JSON.stringify(body.detail));
  }
  return response.json();
}

function showError(error) {
  byId("error").textContent = error.message;
}

async function listJobs() {
  const jobs = await request("/api/jobs");
  byId("jobs").replaceChildren();
  for (const job of jobs) {
    const button = document.createElement("button");
    button.className = "job";
    button.textContent = `${job.source} · ${job.status} · ${job.id.slice(0, 8)}`;
    button.onclick = () => watch(job.id).catch(showError);
    byId("jobs").append(button);
  }
}

async function watch(id) {
  clearTimeout(timer);
  const job = await request(`/api/jobs/${id}`);
  byId("current").hidden = false;
  byId("job-title").textContent = job.source;
  byId("job-status").textContent = `${job.status}${job.error ? ": " + job.error : ""}`;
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
  if (job.status === "queued" || job.status === "running") {
    timer = setTimeout(() => watch(id).catch(showError), 1500);
  } else {
    await listJobs();
  }
}

byId("convert").addEventListener("submit", async (event) => {
  event.preventDefault();
  byId("error").textContent = "";
  byId("submit").disabled = true;
  try {
    const data = new FormData(event.target);
    for (const name of ["compile_bsp", "full_vis"]) {
      data.set(name, event.target.elements[name].checked ? "true" : "false");
    }
    if (!event.target.elements.mapping.files.length) data.delete("mapping");
    if (!event.target.elements.asset_files.files.length) data.delete("asset_files");
    const job = await request("/api/jobs", {method: "POST", body: data});
    await watch(job.id);
    await listJobs();
  } catch (error) {
    showError(error);
  } finally {
    byId("submit").disabled = false;
  }
});

request("/api/tools").then((tools) => {
  byId("tools").textContent = Object.entries(tools)
    .map(([name, tool]) => `${name}: ${tool.available ? "ready" : "missing"}`).join(" · ");
}).catch(showError);
listJobs().catch(showError);
