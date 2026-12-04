const el = id => document.getElementById(id);
function node(tag, text, classes) {
  const item = document.createElement(tag);
  if (text !== undefined) item.textContent = text;
  if (classes) item.className = classes;
  return item;
}
const label = text => text.toLowerCase().replaceAll("_", " ");
const pill = status => node("span", label(status), "pill " + status);
async function fetchJSON(path, options) {
  const response = await fetch(path, options);
  if (!response.ok) throw new Error(response.status === 404 ? "Call ID not found." : "Request failed (" + response.status + ").");
  return response.json();
}
let callId = "";
let runId = "";
let cursor = 0;
let updating = false;
const alertList = [];
function show(id, scroll, run = "") {
  callId = id;
  runId = run;
  el("call-id").value = id;
  el("detail").hidden = false;
  el("detail-status").textContent = "Loading " + id;
  el("events").replaceChildren();
  el("findings").replaceChildren();
  el("history").hidden = true;
  detail(id, run);
  if (scroll) el("detail").scrollIntoView({block:"nearest"});
}
function callLink(id, run) {
  const button = node("button", id, "link");
  button.type = "button";
  button.addEventListener("click", () => show(id, true, run));
  return button;
}
function findingRow(f, link = false) {
  const item = node("li");
  item.append(node("strong", f.policy_id + " · " + f.severity), node("p", f.explanation));
  if (link) item.append(callLink(f.call_id), node("small", " · " + f.evaluation_status
    + " · " + f.evidence_event_ids.join(", ")));
  else {
    item.append(node("small", f.evaluator_type + " · " + f.evaluation_status + " · " + f.evidence_event_ids.join(", ")));
    if (f.evidence_excerpt) item.append(node("p", f.evidence_excerpt));
  }
  return item;
}
async function detail(id, run) {
  try {
    const path = run ? "/v1/runs/" + encodeURIComponent(run) : "/v1/calls/" + encodeURIComponent(id);
    const {audit, events} = await fetchJSON(path);
    if (callId !== id || runId !== run) return;
    el("detail-status").replaceChildren(node("strong", id + " "), pill(audit.decision), node("span",
      " · " + audit.lifecycle + " · Identity " + (audit.identity_verified ? "verified" : "unverified")
      + " · Consent " + (audit.consent_scopes.join(", ") || "none")
      + " · Hosted review " + label(audit.evaluation_status)));
    if (run) el("detail-status").append(node("small", " · Audit run " + run));
    el("events").replaceChildren(...events.map(event => {
      const item = node("li");
      item.append(node("strong", event.sequence_number + " · " + label(event.event_type)));
      if (event.text || event.tool_name) item.append(node("p", event.text || event.tool_name));
      item.append(node("small", event.actor + " · " + event.timestamp));
      return item;
    }));
    const findings = audit.findings;
    el("findings-heading").textContent = audit.finalized ? "Final findings" : "Current findings";
    el("findings").replaceChildren(...(findings.length ? findings.map(f => findingRow(f)) : [node("li", "No findings yet.")]));
    el("history-findings").replaceChildren(...audit.provisional_history.map(f => findingRow(f)));
    el("history").hidden = audit.provisional_history.length === 0;
  } catch (error) {
    if (callId === id && runId === run) el("detail-status").textContent = error.message;
  }
}
function renderCalls(calls) {
  if (!calls.length) {
    const row = node("tr");
    const cell = node("td", "No matching audits. Run a simulation to populate the timeline.");
    cell.colSpan = 4;
    row.append(cell);
    el("call-rows").replaceChildren(row);
    return;
  }
  el("call-rows").replaceChildren(...calls.map(call => {
    const row = node("tr");
    for (const value of [callLink(call.call_id, call.run_id), pill(call.decision), call.events, call.finding_count]) {
      const td = node("td");
      td.append(value instanceof Node ? value : String(value));
      row.append(td);
    }
    return row;
  }));
}
async function update() {
  if (updating || document.hidden) return;
  updating = true;
  const decision = el("status").value;
  try {
    const [metrics, calls, alerts] = await Promise.all([
      fetchJSON("/v1/metrics"), fetchJSON("/v1/calls?limit=20" + (decision ? "&decision=" + decision : "")),
      fetchJSON("/v1/alerts?after=" + cursor + "&limit=100")
    ]);
    el("connection").textContent = "Local engine online";
    el("summary").replaceChildren(...[
      ["Audit runs",metrics.audit_runs],["Active calls",metrics.active],["Finalized",metrics.finalized],
      ["Pass",metrics.decisions.PASS ?? 0],["Violations",metrics.decisions.VIOLATION ?? 0],
      ["Review required",metrics.decisions.REVIEW_REQUIRED ?? 0],["Critical findings",metrics.critical_findings]
    ].map(([name, value]) => {
      const tile = node("div",undefined,"stat");
      tile.append(node("small",name),node("strong",value.toLocaleString()));
      return tile;
    }));
    if (decision === el("status").value) renderCalls(calls);
    for (const alert of alerts) {
      cursor = alert.cursor;
      alertList.unshift(alert.finding);
    }
    alertList.splice(30);
    el("feed").replaceChildren(...(alertList.length ? alertList.map(f => findingRow(f, true)) : [node("li","No alerts recorded.")]));
    if (callId) await detail(callId, runId);
  } catch {
    el("connection").textContent = "Local engine unavailable";
  } finally {
    updating = false;
  }
}
el("status").addEventListener("change", update);
el("lookup").addEventListener("submit", event => { event.preventDefault(); show(el("call-id").value.trim(), true); });
el("close-detail").addEventListener("click", () => { callId = ""; el("detail").hidden = true; el("call-id").focus(); });
el("demo").addEventListener("submit", async event => {
  event.preventDefault();
  const button = event.currentTarget.querySelector("button");
  button.disabled = true;
  try {
    const data = await fetchJSON("/v1/demo", {method:"POST", headers:{"Content-Type":"application/json"},
      body: JSON.stringify({family:el("family").value, calls:Number(el("count").value)})});
    el("demo-message").textContent = "Scheduled " + data.call_ids.length + (data.call_ids.length === 1 ? " call." : " calls.");
    show(data.call_ids[0], false);
  } catch (error) {
    el("demo-message").textContent = error.message;
  } finally {
    button.disabled = false;
  }
  update();
});
fetchJSON("/v1/policies").then(catalogue => {
  el("policy-list").replaceChildren(node("p", "Version " + catalogue.version), ...catalogue.policies.map(policy => {
    const row = node("div");
    row.append(node("strong", policy.policy_id + " · " + policy.name), node("p", policy.description),
      node("small", policy.severity + " · " + policy.evaluator));
    return row;
  }));
}).catch(() => el("policy-list").replaceChildren(node("p", "Policy catalogue unavailable.")));

function reportTable(headers, rows) {
  const table = node("table");
  const head = node("thead");
  const top = node("tr");
  top.append(...headers.map(text => node("th", text)));
  head.append(top);
  const body = node("tbody");
  body.append(...rows.map(values => {
    const row = node("tr");
    row.append(...values.map(value => node("td", value)));
    return row;
  }));
  table.append(head, body);
  return table;
}
const percent = value => value == null ? "—" : (100 * value).toFixed(1) + "%";
fetchJSON("/v1/reports/experiments").then(({evaluation, retrospective, performance}) => {
  const summary = el("evaluation");
  const headers = ["Detector", "Examples", "Recall", "False-positive rate", "F1"];
  const scores = ([name, row]) => [name, row.n, percent(row.recall), percent(row.fpr), percent(row.f1)];
  summary.replaceChildren();
  if (retrospective) summary.append(
    node("h3", "Phase 6 retrospective synthetic comparison"),
    reportTable(headers, [["Established offline", retrospective.baseline],
      ["Contextual offline (optional)", retrospective.contextual]].map(scores)),
    node("p", "Strict flags on AI-assisted cases. " + retrospective.ambiguous
      + " ambiguous cases are outside the binary metrics. Independent human-authored evaluation was deferred.")
  );
  if (evaluation) {
    summary.append(
      node("h3", "Historical held-out evaluation"),
      reportTable(headers, [["Keywords", evaluation.keyword], ["Historical local model", evaluation.local]].map(scores)),
      node("p", evaluation.deferred + " held-out cases deferred for review.")
    );
    const missed = node("ul");
    missed.append(...evaluation.misses.map(example => {
      const row = node("li");
      row.append(node("strong", label(example.category) + " · " + example.outcome), node("p", example.agent));
      return row;
    }));
    summary.append(missed);
  }
  if (!retrospective && !evaluation) summary.append(node("p", "No bundled evaluation reports found. Start the server from the repository root."));
  el("performance").replaceChildren(performance.length ?
    reportTable(["Run", "Calls", "Events/s", "p95 end-to-end (ms)", "Peak RSS (MiB)"], performance.map(row =>
      [label(row.name.replaceAll("-", "_")), row.calls.toLocaleString(), Math.round(row.events_per_second).toLocaleString(),
      row.p95_ms.toFixed(2), row.peak_rss_mib.toFixed(1)])) : node("p", "No benchmark reports found."));
}).catch(() => {
  el("evaluation").replaceChildren(node("p", "Evaluation report unavailable."));
  el("performance").replaceChildren(node("p", "Performance reports unavailable."));
});
update();
setInterval(update, 1000);

