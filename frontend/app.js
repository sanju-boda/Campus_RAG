const $ = (id) => document.getElementById(id);
let authMode = "login";

const esc = (s) => s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
const inlineMd = (s) =>
  esc(s)
    .replace(/`([^`]+)`/g, "<code>$1</code>")
    .replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>")
    .replace(/(?<!\*)\*(?!\s)([^*]+?)(?<!\s)\*(?!\*)/g, "<em>$1</em>");

const isTableRow = (line) => /^\|.*\|$/.test(line);
const isTableSeparator = (line) => /^\|(\s*:?-+:?\s*\|)+\s*$/.test(line);
const splitTableCells = (line) => line.slice(1, -1).split("|").map((c) => c.trim());

function renderMarkdown(md) {
  const blocks = [];
  const clean = (md || "").replace(/```[\w-]*\n?([\s\S]*?)```/g, (_, code) => {
    blocks.push(`<pre><code>${esc(code.trimEnd())}</code></pre>`);
    return `\n@@CODE_${blocks.length - 1}@@\n`;
  });
  const lines = clean.split(/\r?\n/);
  const out = [];
  let listTag = "";
  const closeList = () => { if (listTag) { out.push(`</${listTag}>`); listTag = ""; } };

  for (let i = 0; i < lines.length; i++) {
    const line = lines[i].trim();
    if (!line) { closeList(); continue; }
    const codeMatch = line.match(/^@@CODE_(\d+)@@$/);
    if (codeMatch) { closeList(); out.push(blocks[Number(codeMatch[1])]); continue; }
    if (isTableRow(line) && i + 1 < lines.length && isTableSeparator(lines[i + 1].trim())) {
      closeList();
      const headers = splitTableCells(line);
      i += 2;
      const rows = [];
      while (i < lines.length && isTableRow(lines[i].trim())) {
        rows.push(splitTableCells(lines[i].trim()));
        i++;
      }
      i--;
      const thead = `<thead><tr>${headers.map((h) => `<th>${inlineMd(h)}</th>`).join("")}</tr></thead>`;
      const tbody = rows.length
        ? `<tbody>${rows.map((r) => `<tr>${headers.map((_, idx) => `<td>${inlineMd(r[idx] || "")}</td>`).join("")}</tr>`).join("")}</tbody>`
        : "";
      out.push(`<div class="table-wrap"><table>${thead}${tbody}</table></div>`);
      continue;
    }
    if (/^---+$/.test(line)) { closeList(); out.push("<hr>"); continue; }
    const h = line.match(/^(#{1,6})\s+(.+)$/);
    if (h) { closeList(); out.push(`<h${Math.min(h[1].length + 2, 6)}>${inlineMd(h[2])}</h${Math.min(h[1].length + 2, 6)}>`); continue; }
    const ul = line.match(/^[-*]\s+(.+)$/);
    if (ul) {
      if (listTag !== "ul") { closeList(); listTag = "ul"; out.push("<ul>"); }
      out.push(`<li>${inlineMd(ul[1])}</li>`);
      continue;
    }
    const ol = line.match(/^\d+\.\s+(.+)$/);
    if (ol) {
      if (listTag !== "ol") { closeList(); listTag = "ol"; out.push("<ol>"); }
      out.push(`<li>${inlineMd(ol[1])}</li>`);
      continue;
    }
    closeList();
    out.push(`<p>${inlineMd(line)}</p>`);
  }
  closeList();
  return out.join("");
}

const setErr = (id, msg = "") => {
  $(id).textContent = msg;
  $(id).classList.toggle("hidden", !msg);
};

const updateTopK = () => {
  const k = Number($("topKSlider").value);
  $("topKValue").textContent = k >= 1 ? k : "0 (select 1–20)";
  $("topKValue").classList.toggle("unset", k < 1);
};

function setAuthUI(user, err = "") {
  const ok = Boolean(user);
  document.body.classList.toggle("auth-screen", !ok);
  $("authSection").classList.toggle("hidden", ok);
  $("appSection").classList.toggle("hidden", !ok);
  $("userBar").classList.toggle("hidden", !ok);
  $("userName").textContent = ok ? user.username : "";
  setErr("authError", err);
  if (!ok) {
    $("uploadCourseId").value = $("uploadStatus").textContent = $("questionInput").value = "";
    $("topKSlider").value = "0";
    $("responseContainer").classList.add("hidden");
    $("queryCourseSelect").innerHTML = '<option value="">-- Select a course --</option>';
    loadMaterials("");
    updateTopK();
    setErr("queryError");
  } else {
    $("authPassword").value = "";
    loadCourses().then(() => loadMaterials($("queryCourseSelect").value.trim()));
  }
}

async function api(url, opts = {}) {
  const res = await fetch(url, { credentials: "same-origin", ...opts });
  if (res.status === 401 && !url.startsWith("/auth/")) {
    setAuthUI(null, "Session expired. Please log in.");
    throw new Error("Authentication required.");
  }
  return res;
}

async function loadCourses(selected = "") {
  const sel = $("queryCourseSelect");
  const cur = selected || sel.value;
  try {
    const res = await api("/courses");
    const { courses = [] } = res.ok ? await res.json() : {};
    sel.innerHTML = '<option value="">-- Select a course --</option>';
    courses.forEach((c) => sel.appendChild(new Option(c, c)));
    if (courses.includes(cur)) sel.value = cur;
  } catch {}
}

async function loadMaterials(courseId) {
  const list = $("materialsList");
  if (!courseId) {
    $("docCount").textContent = "0 documents";
    list.innerHTML = '<li class="empty">Select a course to view materials.</li>';
    return;
  }
  try {
    const { sources = [] } = await (await api(`/documents/${encodeURIComponent(courseId)}`)).json();
    $("docCount").textContent = `${sources.length} document${sources.length === 1 ? "" : "s"} (${courseId})`;
    list.innerHTML = sources.length ? "" : '<li class="empty">No materials uploaded yet.</li>';
    sources.forEach((s) => list.appendChild(Object.assign(document.createElement("li"), { textContent: `📄 ${s}` })));
  } catch {
    list.innerHTML = '<li class="empty">Failed to load materials.</li>';
  }
}

$("tabLogin").onclick = () => {
  authMode = "login";
  $("tabLogin").classList.add("active");
  $("tabRegister").classList.remove("active");
  $("authTitle").textContent = "Student Login";
  $("authSubmitBtn").textContent = "Login";
  $("confirmPasswordGroup").classList.add("hidden");
  $("authPassword").autocomplete = "current-password";
  $("confirmPassword").value = "";
  setErr("authError");
};

$("tabRegister").onclick = () => {
  authMode = "register";
  $("tabRegister").classList.add("active");
  $("tabLogin").classList.remove("active");
  $("authTitle").textContent = "Create Student Account";
  $("authSubmitBtn").textContent = "Create Account";
  $("confirmPasswordGroup").classList.remove("hidden");
  $("authPassword").autocomplete = "new-password";
  $("confirmPassword").value = "";
  setErr("authError");
};

$("authForm").onsubmit = async (e) => {
  e.preventDefault();
  const username = $("authUsername").value.trim();
  const password = $("authPassword").value;
  const confirmPassword = $("confirmPassword").value;
  if (username.length < 3 || password.length < 6)
    return setErr("authError", "Error: Username (min 3) and password (min 6) required.");
  if (authMode === "register" && password !== confirmPassword)
    return setErr("authError", "Error: Passwords do not match.");
  $("authSubmitBtn").disabled = true;
  try {
    const res = await fetch(`/auth/${authMode}`, {
      method: "POST",
      credentials: "same-origin",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        username,
        password,
        ...(authMode === "register" ? { confirm_password: confirmPassword } : {}),
      }),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "Authentication failed");
    setAuthUI(data);
  } catch (err) {
    setErr("authError", `Error: ${err.message}`);
  } finally {
    $("authSubmitBtn").disabled = false;
  }
};

$("logoutBtn").onclick = async () => {
  await fetch("/auth/logout", { method: "POST", credentials: "same-origin" });
  setAuthUI(null);
};

$("uploadForm").onsubmit = async (e) => {
  e.preventDefault();
  const courseId = $("uploadCourseId").value.trim(), file = $("fileInput").files[0], st = $("uploadStatus");
  if (!courseId || !file) {
    st.textContent = !courseId ? "Error: Enter a Course ID." : "Error: Choose a file.";
    st.className = "status-msg error";
    return;
  }
  const body = new FormData();
  body.append("file", file);
  body.append("course_id", courseId);
  $("uploadBtn").disabled = true;
  st.textContent = "Extracting & indexing... please wait.";
  st.className = "status-msg loading";
  try {
    const res = await api("/ingest", { method: "POST", body });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "Upload failed");
    st.textContent = `Indexed ${data.chunks_indexed} chunks for ${courseId}!`;
    st.className = "status-msg success";
    $("fileInput").value = "";
    await loadCourses(courseId);
    await loadMaterials($("queryCourseSelect").value || courseId);
  } catch (err) {
    st.textContent = `Error: ${err.message}`;
    st.className = "status-msg error";
  } finally {
    $("uploadBtn").disabled = false;
  }
};

$("queryForm").onsubmit = async (e) => {
  e.preventDefault();
  setErr("queryError");
  const courseId = $("queryCourseSelect").value.trim(), k = Number($("topKSlider").value), query = $("questionInput").value.trim();
  const missing = [!courseId && "select a course", (!k || k < 1 || k > 20) && "set Top-K (1–20)", !query && "enter a question"].filter(Boolean);
  if (missing.length) return setErr("queryError", `Error: Please ${missing.join(", ")}.`);

  $("askBtn").disabled = true;
  $("askBtn").textContent = "Thinking...";
  $("responseContainer").classList.remove("hidden");
  $("answerText").textContent = "Searching materials and generating answer...";
  $("imagesSection").classList.add("hidden");
  $("citationsSection").classList.add("hidden");

  try {
    await loadMaterials(courseId);
    const res = await api("/query", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ course_id: courseId, query, k }),
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || "Query failed");
    const answerText = $("answerText");
    answerText.innerHTML = renderMarkdown(data.answer);
    setErr("mathRenderError");
    const hasMath = data.answer.includes("\\(") || data.answer.includes("\\[") || data.answer.includes("$$");
    if (hasMath) {
      if (typeof window.MathJax?.typesetPromise !== "function") {
        setErr("mathRenderError", "Mathematical notation could not be formatted; formulas are shown as text.");
      } else {
        window.MathJax.typesetPromise([answerText]).catch((err) => {
          console.error("Failed to render mathematical notation.", err);
          setErr("mathRenderError", "Mathematical notation could not be formatted; formulas are shown as text.");
        });
      }
    }

    $("imagesList").innerHTML = "";
    (data.referenced_images || []).forEach((url) => {
      const img = Object.assign(document.createElement("img"), { src: url, alt: "Diagram" });
      img.onclick = () => window.open(url, "_blank");
      $("imagesList").appendChild(img);
    });
    $("imagesSection").classList.toggle("hidden", !(data.referenced_images || []).length);

    $("citationsList").innerHTML = "";
    (data.citations || []).forEach((c) =>
      $("citationsList").appendChild(Object.assign(document.createElement("span"), { className: "citation-pill", textContent: `${c.source} (p. ${c.page_number})` }))
    );
    $("citationsSection").classList.toggle("hidden", !(data.citations || []).length);
  } catch (err) {
    setErr("queryError", `Error: ${err.message}`);
    $("responseContainer").classList.add("hidden");
  } finally {
    $("askBtn").disabled = false;
    $("askBtn").textContent = "Ask Question";
  }
};

$("clearDocsBtn").onclick = async () => {
  const courseId = $("queryCourseSelect").value.trim() || $("uploadCourseId").value.trim();
  if (!courseId) return alert("Please select a course first.");
  if (!confirm(`Delete all indexed materials for ${courseId}?`)) return;
  try {
    const res = await api(`/documents/${encodeURIComponent(courseId)}`, { method: "DELETE" });
    if (!res.ok) return alert("Failed to clear course documents.");
    await loadCourses();
    loadMaterials($("queryCourseSelect").value.trim());
  } catch {}
};

$("queryCourseSelect").onchange = () => { setErr("queryError"); loadMaterials($("queryCourseSelect").value.trim()); };
$("topKSlider").oninput = () => { updateTopK(); setErr("queryError"); };
$("questionInput").oninput = () => setErr("queryError");

updateTopK();
fetch("/health").then((r) => {
  $("statusBadge").textContent = r.ok ? "Online" : "Offline";
  $("statusBadge").className = `status-badge ${r.ok ? "online" : "offline"}`;
}).catch(() => {
  $("statusBadge").textContent = "Offline";
  $("statusBadge").className = "status-badge offline";
});
fetch("/auth/me", { credentials: "same-origin" }).then((r) => (r.ok ? r.json() : null)).then(setAuthUI).catch(() => setAuthUI(null));
