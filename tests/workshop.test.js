const assert = require("node:assert/strict");
const {readFileSync} = require("node:fs");
const {join} = require("node:path");
const test = require("node:test");
const vm = require("node:vm");
const html = readFileSync(join(__dirname, "..", "q1q3", "static", "index.html"), "utf8");
const elementIds = new Set([...html.matchAll(/\bid="([^"]+)"/g)].map((match) => match[1]));

class Element {
  constructor() {
    this.textContent = "";
    this.children = [];
    this.hidden = false;
    this.scrollHeight = this.scrollTop = this.clientHeight = 0;
  }
  set value(value) { this._value = value; this.hasValue = true; }
  get value() { return this._value; }
  removeAttribute(name) { if (name === "value") this.hasValue = false; }
  setAttribute(name, value) { this[name] = value; }
  replaceChildren(...children) { this.children = children; }
  append(...children) { this.children.push(...children); }
  addEventListener() {}
}

function harness() {
  const elements = new Map();
  const uploads = [];
  const pending = new Map();
  const timers = [];
  class XHR {
    constructor() { this.upload = {}; uploads.push(this); }
    open() {}
    send() {}
  }
  const context = vm.createContext({
    document: {
      getElementById(id) {
        if (!elementIds.has(id)) return null;
        if (!elements.has(id)) elements.set(id, new Element());
        return elements.get(id);
      },
      createElement: () => new Element(),
    },
    fetch: async (url) => {
      if (pending.get(url) instanceof Error) throw pending.get(url);
      if (pending.has(url)) return pending.get(url);
      return {status: 200, text: async () => JSON.stringify(url === "/api/jobs" ? [] : {})};
    },
    XMLHttpRequest: XHR,
    setTimeout: (callback, delay) => { timers.push({callback, delay}); return timers.length; },
    clearTimeout() {},
    setInterval() {},
    Date,
  });
  vm.runInContext(readFileSync(join(__dirname, "..", "q1q3", "static", "workshop.js"), "utf8"), context);
  return {context, elements, uploads, pending, timers};
}

function job(id = "one") {
  return {
    id, source: id + ".map", status: "running", elapsed_seconds: 12, phase_elapsed_seconds: 4,
    progress: {
      phase: "vis", message: "Calculating visibility", completed: null, total: null,
      steps: [
        {id: "qbsp", label: "Compile BSP29", status: "completed"},
        {id: "vis", label: "Visibility", status: "running"},
        {id: "light", label: "Lighting", status: "pending"},
      ],
    },
  };
}

test("native stages show indeterminate activity, not invented percentages", () => {
  const {context, elements} = harness();
  context.renderJob(job());
  assert.equal(elements.get("overall-progress").value, 1);
  assert.equal(elements.get("overall-progress").max, 3);
  assert.equal(elements.get("stage-progress").hasValue, false);
  assert.match(elements.get("phase-detail").textContent, /no reliable percentage/);
  assert.match(elements.get("job-elapsed").textContent, /12s/);
  assert.equal(elements.get("steps").children[1].className, "stage-running");
});

test("measured stages display actual counters and failed jobs keep partial completion", () => {
  const {context, elements} = harness();
  const state = job();
  state.progress.completed = 3;
  state.progress.total = 10;
  context.renderJob(state);
  assert.equal(elements.get("stage-progress").value, 3);
  assert.equal(elements.get("stage-progress").max, 10);
  assert.match(elements.get("phase-detail").textContent, /3 \/ 10/);
  state.status = "failed";
  state.error = "Tool timed out";
  state.progress.steps[1].status = "failed";
  context.renderJob(state);
  assert.equal(elements.get("overall-progress").value, 1);
  assert.equal(elements.get("stage-progress").hidden, true);
  assert.match(elements.get("job-status").textContent, /Tool timed out/);
});

test("queued jobs show waiting time without implying active processing", () => {
  const {context, elements} = harness();
  const state = job();
  state.status = "queued";
  state.progress.message = "Waiting for the conversion worker";
  state.progress.steps.forEach((step) => { step.status = "pending"; });
  context.renderJob(state);
  assert.equal(elements.get("stage-progress").hidden, true);
  assert.equal(elements.get("overall-progress").value, 0);
  assert.match(elements.get("job-elapsed").textContent, /Waiting/);
  assert.match(elements.get("job-stage").textContent, /Waiting for/);
});

test("upload progress measures bytes and explains server-side validation", async () => {
  const {context, elements, uploads} = harness();
  const result = context.upload({});
  const xhr = uploads[0];
  xhr.upload.onprogress({lengthComputable: true, loaded: 50, total: 100});
  assert.equal(elements.get("upload-progress").value, 50);
  assert.match(elements.get("upload-label").textContent, /50%/);
  xhr.upload.onload();
  assert.match(elements.get("upload-label").textContent, /server is validating/);
  xhr.status = 202;
  xhr.responseText = '{"id":"new-job"}';
  xhr.onload();
  assert.equal((await result).id, "new-job");
});

test("rejected uploads surface the server error", async () => {
  const {context, uploads} = harness();
  const result = context.upload({});
  uploads[0].status = 429;
  uploads[0].responseText = '{"detail":"Conversion queue is full"}';
  uploads[0].onload();
  await assert.rejects(result, /queue is full/);
});

test("late responses cannot replace a newly selected job", async () => {
  const {context, elements, pending} = harness();
  let releaseFirst;
  let releaseSecond;
  pending.set("/api/jobs/first", new Promise((resolve) => { releaseFirst = resolve; }));
  pending.set("/api/jobs/second", new Promise((resolve) => { releaseSecond = resolve; }));
  const first = context.watch("first");
  const second = context.watch("second");
  releaseSecond({status: 200, text: async () => JSON.stringify(job("second"))});
  await second;
  releaseFirst({status: 200, text: async () => JSON.stringify(job("first"))});
  await first;
  assert.equal(elements.get("job-title").textContent, "second.map");
});

test("polling failures are visible and schedule a retry", async () => {
  const {context, elements, pending, timers} = harness();
  pending.set("/api/jobs/offline", new Error("Connection lost"));
  await context.watch("offline");
  assert.match(elements.get("connection").textContent, /Connection lost.*Retrying/);
  assert.equal(timers.at(-1).delay, 3000);
});
