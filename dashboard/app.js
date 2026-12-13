const apiBaseInput = document.getElementById("apiBaseInput");
const healthPill = document.getElementById("healthPill");

function getBaseUrl() {
  return apiBaseInput.value.trim().replace(/\/+$/, "");
}

async function apiRequest(path, options = {}) {
  const url = `${getBaseUrl()}${path}`;
  const response = await fetch(url, {
    headers: { "Content-Type": "application/json", ...(options.headers || {}) },
    ...options,
  });
  if (!response.ok) {
    const text = await response.text();
    throw new Error(`HTTP ${response.status}: ${text}`);
  }
  return response.json();
}

function renderBars(containerId, countsMap) {
  const container = document.getElementById(containerId);
  const entries = Object.entries(countsMap || {}).sort((a, b) => b[1] - a[1]);
  if (!entries.length) {
    container.innerHTML = `<div class="muted">No items available.</div>`;
    return;
  }
  const maxVal = Math.max(...entries.map(([, v]) => Number(v) || 0), 1);
  container.innerHTML = entries
    .map(([label, count]) => {
      const pct = Math.round((Number(count) / maxVal) * 100);
      return `
        <div class="bar-row">
          <div class="bar-head"><span>${escapeHtml(label)}</span><span>${count}</span></div>
          <div class="bar-track"><div class="bar-fill" style="width: ${pct}%;"></div></div>
        </div>
      `;
    })
    .join("");
}

function escapeHtml(str) {
  return String(str ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

async function checkHealth() {
  try {
    await apiRequest("/health");
    healthPill.textContent = "API Online";
    healthPill.classList.remove("offline");
  } catch {
    healthPill.textContent = "API Offline";
    healthPill.classList.add("offline");
  }
}

async function loadAnalytics(question = "Summary overview") {
  try {
    const data = await apiRequest("/analytics/ask", {
      method: "POST",
      body: JSON.stringify({ question }),
    });
    const m = data.metrics || {};
    document.getElementById("kpiUnique").textContent = m.unique_feedback_records ?? 0;
    document.getElementById("kpiDupes").textContent = m.merged_duplicate_reports ?? 0;
    document.getElementById("kpiTickets").textContent = m.total_bug_tickets ?? 0;
    document.getElementById("kpiLlm").textContent = data.used_llm ? "LLM Active" : "Fallback Summary";

    renderBars("severityBars", m.by_severity);
    renderBars("categoryBars", m.by_category);

    document.getElementById("analyticsResult").textContent =
      `Answer (used_llm=${data.used_llm}):\n${data.answer}`;
  } catch (err) {
    document.getElementById("analyticsResult").textContent = `Error: ${err.message}`;
  }
}

async function loadFeedbacks() {
  const tbody = document.getElementById("feedbacksTableBody");
  try {
    const rows = await apiRequest("/feedbacks?limit=15");
    if (!rows.length) {
      tbody.innerHTML = `<tr><td colspan="6" class="muted">No feedbacks found.</td></tr>`;
      return;
    }
    tbody.innerHTML = rows
      .map(
        (fb) => `
        <tr>
          <td>#${fb.id}</td>
          <td><span class="badge">${escapeHtml(fb.category || "-")}</span></td>
          <td><span class="badge">${escapeHtml(fb.severity || "-")}</span></td>
          <td>${fb.duplicate_count ?? 1}</td>
          <td>${escapeHtml(fb.cleaned_text || fb.raw_text || "")}</td>
          <td>
            <button onclick="analyzeFeedback(${fb.id})" style="padding: 6px 10px; font-size: 0.8rem;">
              Analyze & Notify
            </button>
          </td>
        </tr>
      `
      )
      .join("");
  } catch (err) {
    tbody.innerHTML = `<tr><td colspan="6" class="muted">Error: ${escapeHtml(err.message)}</td></tr>`;
  }
}

async function loadTickets() {
  const tbody = document.getElementById("ticketsTableBody");
  const notifiedVal = document.getElementById("ticketNotifiedFilter").value;
  const query = notifiedVal ? `?notified=${notifiedVal}&limit=25` : "?limit=25";
  try {
    const rows = await apiRequest(`/tickets${query}`);
    if (!rows.length) {
      tbody.innerHTML = `<tr><td colspan="5" class="muted">No tickets found.</td></tr>`;
      return;
    }
    tbody.innerHTML = rows
      .map(
        (t) => `
        <tr>
          <td>#${t.id}</td>
          <td>#${t.feedback_id}</td>
          <td><strong>${escapeHtml(t.title || "")}</strong></td>
          <td>
            <span class="badge ${t.notified ? "ok" : "warn"}">${t.notified ? "true" : "false"}</span>
          </td>
          <td>${escapeHtml(t.external_ref || "-")}</td>
        </tr>
      `
      )
      .join("");
  } catch (err) {
    tbody.innerHTML = `<tr><td colspan="5" class="muted">Error: ${escapeHtml(err.message)}</td></tr>`;
  }
}

window.analyzeFeedback = async function (feedbackId) {
  const box = document.getElementById("analyzeResult");
  box.style.display = "block";
  box.textContent = `Analyzing feedback #${feedbackId}...`;
  try {
    const res = await apiRequest(`/feedbacks/${feedbackId}/analyze?notify=true`, {
      method: "POST",
    });
    box.textContent =
      `Ticket #${res.ticket_id} created/updated | notified=${res.notification_sent} (${res.notification_channel})\n` +
      `Title: ${res.title}\nRoot Cause: ${res.root_cause}`;
    await Promise.all([loadTickets(), loadAnalytics()]);
  } catch (err) {
    box.textContent = `Analyze error: ${err.message}`;
  }
};

document.getElementById("feedbackForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const box = document.getElementById("feedbackResult");
  box.style.display = "block";
  box.textContent = "Submitting feedback...";

  const payload = {
    text: document.getElementById("fbText").value.trim(),
    source: document.getElementById("fbSource").value.trim() || "dashboard",
    rating: Number(document.getElementById("fbRating").value) || null,
  };

  try {
    const res = await apiRequest("/feedbacks", {
      method: "POST",
      body: JSON.stringify(payload),
    });
    box.textContent =
      `is_duplicate=${res.is_duplicate} | feedback_id=${res.feedback.id} | ` +
      `severity=${res.feedback.severity} | category=${res.feedback.category} | duplicate_count=${res.feedback.duplicate_count}`;
    document.getElementById("fbText").value = "";
    await Promise.all([loadFeedbacks(), loadAnalytics()]);
  } catch (err) {
    box.textContent = `Submit error: ${err.message}`;
  }
});

document.getElementById("analyticsForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const q = document.getElementById("qaQuestion").value.trim();
  await loadAnalytics(q);
});

document.getElementById("refreshAllBtn").addEventListener("click", refreshAll);
document.getElementById("reloadFeedbacksBtn").addEventListener("click", loadFeedbacks);
document.getElementById("reloadTicketsBtn").addEventListener("click", loadTickets);
document.getElementById("ticketNotifiedFilter").addEventListener("change", loadTickets);

async function refreshAll() {
  await checkHealth();
  await Promise.all([loadAnalytics(), loadFeedbacks(), loadTickets()]);
}

refreshAll();