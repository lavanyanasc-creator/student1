const homeworkList = document.querySelector("#homeworkList");
const homeworkFilter = document.querySelector("#homeworkFilter");
const dialog = document.querySelector("#homeworkDialog");
const form = document.querySelector("#homeworkForm");
const authForm = document.querySelector("#authForm");
const authScreen = document.querySelector("#authScreen");
const appShell = document.querySelector("#appShell");
const inviteDialog = document.querySelector("#inviteDialog");

let assignments = [];
let user = null;
let authMode = "login";
let refreshInProgress = false;

function backendSetupError() {
  if (window.location.protocol === "file:") {
    return new Error("You opened index.html directly, so the backend cannot run. Double-click start-homework-hub.bat in the Homework Hub folder, then open http://127.0.0.1:8000.");
  }
  return new Error("The Homework Hub backend is not responding. Start it with start-homework-hub.bat from the Homework Hub folder, then open http://127.0.0.1:8000.");
}

function dateOffset(days) {
  const date = new Date();
  date.setDate(date.getDate() + days);
  return localDateString(date);
}

function localDateString(date) {
  const year = date.getFullYear();
  const month = String(date.getMonth() + 1).padStart(2, "0");
  const day = String(date.getDate()).padStart(2, "0");
  return `${year}-${month}-${day}`;
}

async function request(path, options = {}) {
  const headers = new Headers(options.headers || {});
  if (options.body !== undefined) headers.set("Content-Type", "application/json");
  let response;
  try {
    response = await fetch(path, {
      ...options,
      headers,
      credentials: "same-origin",
    });
  } catch (error) {
    if (error instanceof TypeError) throw backendSetupError();
    throw error;
  }
  if (!response.headers.get("content-type")?.toLowerCase().includes("application/json")) {
    throw backendSetupError();
  }
  let result;
  try {
    result = await response.json();
  } catch {
    throw new Error("The backend returned an invalid response. Restart it with start-homework-hub.bat and try again.");
  }
  if (!response.ok) throw new Error(result.error || "The request could not be completed.");
  return result;
}

function setAuthMessage(message, success = false) {
  const element = document.querySelector("#authMessage");
  element.textContent = message;
  element.classList.toggle("success", success);
  element.hidden = !message;
}

function setAppMessage(message) {
  const element = document.querySelector("#appMessage");
  element.textContent = message;
  element.hidden = !message;
}

function showAuth(message = "") {
  user = null;
  assignments = [];
  appShell.classList.remove("is-authenticated");
  authScreen.hidden = false;
  setAuthMessage(message);
}

async function setAuthenticated(account) {
  user = account;
  authScreen.hidden = true;
  appShell.classList.add("is-authenticated");
  document.querySelector("#studentName").textContent = account.display_name;
  document.querySelector("#studentViewButton").hidden = account.role !== "student";
  document.querySelector("#parentViewButton").hidden = account.role !== "parent";
  document.querySelector("#inviteButton").hidden = account.role !== "parent";
  setAppMessage("");
  await refreshAssignments();
}

function escapeHtml(value) {
  return value.replace(/[&<>"']/g, character => ({
    "&": "&amp;",
    "<": "&lt;",
    ">": "&gt;",
    '"': "&quot;",
    "'": "&#39;",
  })[character]);
}

function formatDueDate(dateValue) {
  const due = new Date(`${dateValue}T00:00:00`);
  const today = new Date();
  today.setHours(0, 0, 0, 0);
  const difference = Math.round((due - today) / 86400000);
  if (difference === 0) return { text: "Due today", className: "today" };
  if (difference === 1) return { text: "Due tomorrow", className: "" };
  if (difference < 0) return { text: `${Math.abs(difference)} day${difference === -1 ? "" : "s"} overdue`, className: "overdue" };
  return { text: due.toLocaleDateString(undefined, { month: "short", day: "numeric" }), className: "" };
}

function render() {
  if (!user) return;
  const today = localDateString(new Date());
  const active = assignments.filter(item => !item.completed);
  const completed = assignments.filter(item => item.completed);
  const dueSoon = active.filter(item => item.due >= today && item.due <= dateOffset(2));
  const percentage = assignments.length ? Math.round((completed.length / assignments.length) * 100) : 0;

  document.querySelector("#todayLabel").textContent = new Date().toLocaleDateString(undefined, {
    weekday: "long", month: "long", day: "numeric",
  }).toUpperCase();
  document.querySelector("#todoCount").textContent = active.length;
  document.querySelector("#dueCount").textContent = dueSoon.length;
  document.querySelector("#doneCount").textContent = completed.length;
  document.querySelector("#progressPercent").textContent = `${percentage}%`;
  document.querySelector("#progressBar").style.width = `${percentage}%`;
  document.querySelector("#progressCaption").textContent = assignments.length
    ? `${completed.length} of ${assignments.length} assignments completed`
    : "Add your first assignment to get started";

  const isParent = user.role === "parent";
  document.querySelector("#pageTitle").textContent = isParent ? "A clear view of the week." : "Let’s get it done.";
  document.querySelector("#pageCopy").textContent = isParent
    ? "Here’s what’s coming up and how homework is progressing."
    : "Keep your assignments in one place and take them one step at a time.";
  document.querySelector("#listHeading").textContent = isParent ? "Family homework" : "Homework list";
  document.querySelector("#parentNote").hidden = isParent;
  document.querySelector("#addHomeworkButton").hidden = isParent;
  document.querySelector("#studentViewButton").classList.toggle("active", !isParent);
  document.querySelector("#parentViewButton").classList.toggle("active", isParent);
  document.querySelector("#studentViewButton").setAttribute("aria-pressed", String(!isParent));
  document.querySelector("#parentViewButton").setAttribute("aria-pressed", String(isParent));

  const filter = homeworkFilter.value;
  const visible = assignments
    .filter(item => filter === "all" || (filter === "active" ? !item.completed : item.completed))
    .sort((a, b) => Number(a.completed) - Number(b.completed) || a.due.localeCompare(b.due));

  if (visible.length === 0) {
    const message = filter === "completed" ? "No completed homework yet." : "Nothing on your list right now.";
    homeworkList.innerHTML = `<div class="empty-state"><span class="empty-icon" aria-hidden="true">✦</span><h3>${message}</h3><p>${isParent ? "New assignments will show up here." : "Add an assignment whenever you get homework."}</p></div>`;
    return;
  }

  homeworkList.innerHTML = visible.map(item => {
    const due = formatDueDate(item.due);
    const notes = item.notes ? `<p class="task-notes">${escapeHtml(item.notes)}</p>` : "";
    const student = isParent ? `<span class="student-tag">${escapeHtml(item.student_name)}</span>` : "";
    const controls = isParent ? "" : `<button class="task-check ${item.completed ? "is-complete" : ""}" type="button" data-action="toggle" data-id="${item.id}" aria-label="${item.completed ? "Mark incomplete" : "Mark complete"}" aria-pressed="${item.completed}">${item.completed ? "✓" : ""}</button>`;
    const remove = isParent ? "" : `<button class="delete-task" type="button" data-action="delete" data-id="${item.id}" aria-label="Delete ${escapeHtml(item.title)}">×</button>`;
    return `<article class="homework-item">
      ${controls}
      <div class="task-main"><p class="task-title">${escapeHtml(item.title)}</p>
        <div class="task-meta"><span class="subject-tag">${escapeHtml(item.subject)}</span>${student}</div>${notes}
      </div>
      <div class="due-date ${item.completed ? "" : due.className}">${item.completed ? "Completed" : escapeHtml(due.text)}</div>
      ${remove}
    </article>`;
  }).join("");
}

async function refreshAssignments() {
  if (!user || refreshInProgress) return;
  refreshInProgress = true;
  try {
    const result = await request("/api/assignments");
    assignments = result.assignments.map(item => ({ ...item, completed: Boolean(item.completed) }));
    setAppMessage("");
    render();
  } catch (error) {
    if (error.message === "Please sign in." || error.message.includes("session has expired")) {
      showAuth("Your session has expired. Please sign in again.");
    } else {
      setAppMessage(error.message);
    }
  } finally {
    refreshInProgress = false;
  }
}

function setAuthMode(mode) {
  authMode = mode;
  const isRegister = mode === "register";
  document.querySelector("#loginModeButton").classList.toggle("active", !isRegister);
  document.querySelector("#registerModeButton").classList.toggle("active", isRegister);
  document.querySelector("#loginModeButton").setAttribute("aria-pressed", String(!isRegister));
  document.querySelector("#registerModeButton").setAttribute("aria-pressed", String(isRegister));
  document.querySelector("#nameField").hidden = !isRegister;
  document.querySelector("#registrationFields").hidden = !isRegister;
  document.querySelector("#accountName").required = isRegister;
  document.querySelector("#familyCode").required = isRegister && document.querySelector("#accountRole").value === "student";
  document.querySelector("#authTitle").textContent = isRegister ? "Make it a family thing." : "Welcome back.";
  document.querySelector("#authCopy").textContent = isRegister
    ? "Create a parent or student account to keep homework together."
    : "Sign in to see your family’s homework and progress.";
  document.querySelector("#authSubmit").textContent = isRegister ? "Create account" : "Sign in";
  document.querySelector("#accountPassword").autocomplete = isRegister ? "new-password" : "current-password";
  updateRegistrationGuidance();
  setAuthMessage("");
}

function updateRegistrationGuidance() {
  const isParent = document.querySelector("#accountRole").value === "parent";
  const familyCode = document.querySelector("#familyCode");
  familyCode.required = authMode === "register" && !isParent;
  document.querySelector("#familyCodeLabel").innerHTML = isParent
    ? 'Family invite code <span class="optional">(optional; leave blank to start a family)</span>'
    : "Family invite code";
  document.querySelector("#familyCodeHint").textContent = isParent
    ? "First parent? Leave this blank to create your family and get an invite code. To join an existing family, enter its code."
    : "Ask a parent to create their account first, then enter the 10-character invite code they share with you.";
  familyCode.placeholder = isParent
    ? "Optional: enter an existing family code"
    : "Enter the 10-character code from a parent";
}

function showInitialInvite(code) {
  document.querySelector("#familyInviteCode").textContent = code;
  document.querySelector("#copyFamilyCodeButton").textContent = "Copy code";
  inviteDialog.showModal();
}

function openDialog() {
  form.reset();
  document.querySelector("#taskDue").value = dateOffset(1);
  dialog.showModal();
  document.querySelector("#taskTitle").focus();
}

document.querySelector("#loginModeButton").addEventListener("click", () => setAuthMode("login"));
document.querySelector("#registerModeButton").addEventListener("click", () => setAuthMode("register"));
document.querySelector("#accountRole").addEventListener("change", updateRegistrationGuidance);

authForm.addEventListener("submit", async event => {
  event.preventDefault();
  setAuthMessage("");
  const data = new FormData(authForm);
  const registering = authMode === "register";
  const payload = {
    email: String(data.get("email")).trim(),
    password: String(data.get("password")),
  };
  if (registering) {
    payload.display_name = String(data.get("display_name")).trim();
    payload.role = String(data.get("role"));
    payload.family_code = String(data.get("family_code")).trim();
    if (payload.role === "student" && !/^[23456789ABCDEFGHJKLMNPQRSTUVWXYZ]{10}$/i.test(payload.family_code)) {
      setAuthMessage("A student needs the 10-character family invite code from a parent. Ask a parent to create their account first and share the code.");
      return;
    }
  }
  try {
    const result = await request(registering ? "/api/register" : "/api/login", {
      method: "POST",
      body: JSON.stringify(payload),
    });
    authForm.reset();
    await setAuthenticated(result.user);
    if (result.invite_code) showInitialInvite(result.invite_code);
  } catch (error) {
    setAuthMessage(error.message);
  }
});

document.querySelector("#logoutButton").addEventListener("click", async () => {
  try {
    await request("/api/logout", { method: "POST", body: "{}" });
    showAuth();
    setAuthMode("login");
  } catch (error) {
    setAppMessage(error.message);
  }
});

document.querySelector("#inviteButton").addEventListener("click", async () => {
  try {
    const result = await request("/api/family/invite-code", { method: "POST", body: "{}" });
    document.querySelector("#familyInviteCode").textContent = result.invite_code;
    document.querySelector("#copyFamilyCodeButton").textContent = "Copy code";
    inviteDialog.showModal();
  } catch (error) {
    setAppMessage(error.message);
  }
});

document.querySelector("#closeInviteButton").addEventListener("click", () => inviteDialog.close());
inviteDialog.addEventListener("click", event => {
  if (event.target === inviteDialog) inviteDialog.close();
});

async function copyCode(code, button) {
  try {
    await navigator.clipboard.writeText(code);
    button.textContent = "Copied";
  } catch {
    button.textContent = "Select the code to copy";
  }
}

document.querySelector("#copyFamilyCodeButton").addEventListener("click", () => {
  copyCode(document.querySelector("#familyInviteCode").textContent, document.querySelector("#copyFamilyCodeButton"));
});

document.querySelector("#addHomeworkButton").addEventListener("click", openDialog);
document.querySelector("#closeDialogButton").addEventListener("click", () => dialog.close());
dialog.addEventListener("click", event => {
  if (event.target === dialog) dialog.close();
});
homeworkFilter.addEventListener("change", render);

form.addEventListener("submit", async event => {
  event.preventDefault();
  const data = new FormData(form);
  try {
    await request("/api/assignments", {
      method: "POST",
      body: JSON.stringify({
        title: String(data.get("title")).trim(),
        subject: String(data.get("subject")),
        due: String(data.get("due")),
        notes: String(data.get("notes")).trim(),
      }),
    });
    homeworkFilter.value = "all";
    dialog.close();
    await refreshAssignments();
  } catch (error) {
    setAppMessage(error.message);
  }
});

homeworkList.addEventListener("click", async event => {
  const button = event.target.closest("button[data-action]");
  if (!button || !user || user.role !== "student") return;
  const assignment = assignments.find(item => item.id === button.dataset.id);
  if (!assignment) return;
  try {
    if (button.dataset.action === "toggle") {
      await request(`/api/assignments/${encodeURIComponent(assignment.id)}`, {
        method: "PATCH",
        body: JSON.stringify({ completed: !assignment.completed }),
      });
    } else if (button.dataset.action === "delete") {
      await request(`/api/assignments/${encodeURIComponent(assignment.id)}`, { method: "DELETE" });
    }
    await refreshAssignments();
  } catch (error) {
    setAppMessage(error.message);
  }
});

window.addEventListener("focus", refreshAssignments);
window.setInterval(refreshAssignments, 15000);

async function start() {
  try {
    const result = await request("/api/me");
    if (result.user) {
      await setAuthenticated(result.user);
    } else {
      showAuth();
    }
  } catch {
    showAuth(backendSetupError().message);
  }
}

setAuthMode("login");
start();
