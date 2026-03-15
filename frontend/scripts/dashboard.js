const TOKEN_STORAGE_KEY = "focusflow_token";

const BASE_URL =
  window.location.protocol === "file:"
    ? "http://127.0.0.1:5000"
    : window.location.origin;

const DASHBOARD_ENDPOINT = `${BASE_URL}/api/dashboard`;
const LOCAL_SIGNUP_PAGE = "pages/signup.html";
const LOCAL_ADD_DEVICE_PAGE = "pages/add-device.html";
const DONUT_CIRCUMFERENCE = 2 * Math.PI * 80;

function getToken() {
  return (
    localStorage.getItem(TOKEN_STORAGE_KEY) ||
    sessionStorage.getItem(TOKEN_STORAGE_KEY) ||
    ""
  );
}

function clearSession() {
  localStorage.removeItem(TOKEN_STORAGE_KEY);
  sessionStorage.removeItem(TOKEN_STORAGE_KEY);
}

function getElement(id) {
  return document.getElementById(id);
}

function setText(id, value) {
  const el = getElement(id);
  if (el) {
    el.textContent = value;
  }
}

function formatMinutes(totalMinutes) {
  const minutes = Math.max(0, Math.round(Number(totalMinutes) || 0));
  const hours = Math.floor(minutes / 60);
  const remainder = minutes % 60;

  if (hours > 0) {
    return remainder > 0 ? `${hours}h ${remainder}m` : `${hours}h`;
  }

  return `${remainder}m`;
}

function buildLinePath(values) {
  if (!values.length) {
    return {
      line: "M0,180 L600,180",
      area: "M0,180 L600,180 L600,200 L0,200 Z",
    };
  }

  const maxValue = Math.max(1, ...values);
  const step = values.length > 1 ? 600 / (values.length - 1) : 0;
  const points = values.map((value, index) => {
    const x = step * index;
    const y = 180 - (value / maxValue) * 120;
    return `${x},${y}`;
  });

  const line = `M${points.join(" L")}`;
  const area = `${line} L600,200 L0,200 Z`;
  return { line, area };
}

function updateFocusTrend(trend) {
  if (!Array.isArray(trend) || trend.length === 0) {
    return;
  }

  const labels = getElement("focusTrendLabels");
  if (labels) {
    labels.innerHTML = trend
      .map((item) => {
        const day = (item.day || "").toString().slice(0, 3).toUpperCase() || "---";
        return `<span class="text-[11px] font-bold text-slate-400">${day}</span>`;
      })
      .join("");
  }

  const values = trend.map((item) => Number(item.time) || 0);
  const paths = buildLinePath(values);
  const area = getElement("focusTrendArea");
  const line = getElement("focusTrendLine");

  if (area) {
    area.setAttribute("d", paths.area);
  }
  if (line) {
    line.setAttribute("d", paths.line);
  }
}

function updateTopDistractions(items) {
  const list = getElement("topDistractionsList");
  if (!list) {
    return;
  }

  if (!Array.isArray(items) || items.length === 0) {
    list.innerHTML = `
      <div class="flex items-center justify-between">
        <div class="flex items-center gap-3">
          <div class="size-8 rounded-lg bg-slate-100 flex items-center justify-center text-slate-500">
            <span class="material-symbols-outlined text-xl">check_circle</span>
          </div>
          <div>
            <p class="text-sm font-bold">No distractions yet</p>
            <p class="text-[11px] text-slate-500">Keep it up!</p>
          </div>
        </div>
        <span class="text-sm font-bold">0m</span>
      </div>
    `;
    return;
  }

  list.innerHTML = items
    .slice(0, 5)
    .map((item) => {
      const name = item.name || "Unknown";
      const time = formatMinutes(item.time);
      return `
        <div class="flex items-center justify-between">
          <div class="flex items-center gap-3">
            <div class="size-8 rounded-lg bg-pink-100 flex items-center justify-center text-pink-600">
              <span class="material-symbols-outlined text-xl">block</span>
            </div>
            <div>
              <p class="text-sm font-bold">${name}</p>
              <p class="text-[11px] text-slate-500">Unproductive</p>
            </div>
          </div>
          <span class="text-sm font-bold">${time}</span>
        </div>
      `;
    })
    .join("");
}

function updateAnalytics(data) {
  if (!data) {
    return;
  }

  const totalFocusTime = Number(data.total_focus_time) || 0;
  const focusSessions = Number(data.focus_sessions) || 0;
  const streak = Number(data.streak) || 0;
  const efficiency = Number(data.efficiency) || 0;
  const productive = Number(data.productive_time) || 0;
  const distraction = Number(data.distraction_time) || 0;
  const totalUsage = productive + distraction;
  const focusPercent = totalUsage > 0 ? Math.round((productive / totalUsage) * 100) : 0;

  setText("totalFocusTime", formatMinutes(totalFocusTime));
  setText("focusSessions", String(focusSessions));
  setText("currentStreak", `${streak} Day${streak === 1 ? "" : "s"}`);
  setText("efficiencyScore", `${Math.round(efficiency)}%`);
  setText("productiveTimeValue", formatMinutes(productive));
  setText("distractionTimeValue", formatMinutes(distraction));
  setText("focusVsDistractionPercent", `${focusPercent}%`);

  const donut = getElement("focusDonutProgress");
  if (donut) {
    const offset = DONUT_CIRCUMFERENCE * (1 - focusPercent / 100);
    donut.setAttribute("stroke-dashoffset", offset.toFixed(2));
  }

  updateTopDistractions(data.top_distractions);
  updateFocusTrend(data.focus_trend);

  if (data.best_focus_time) {
    setText("bestFocusPeriod", data.best_focus_time.period || "Unknown");
    setText("bestFocusRange", data.best_focus_time.range || "--:-- - --:--");
  }
}

async function loadProfile() {
  const token = getToken();
  if (!token) {
    window.location.href = window.location.protocol === "file:" ? LOCAL_SIGNUP_PAGE : "/";
    return;
  }

  try {
    const response = await fetch(DASHBOARD_ENDPOINT, {
      method: "GET",
      headers: {
        Authorization: `Bearer ${token}`,
      },
    });

    const data = await response.json().catch(() => ({}));
    if (!response.ok) {
      throw new Error(data.message || "Session expired");
    }

    if (data.requiresDeviceSetup) {
      window.location.href =
        window.location.protocol === "file:" ? LOCAL_ADD_DEVICE_PAGE : "/add-device";
      return;
    }

    setText("welcomeHeading", `Welcome back${data.user.name ? `, ${data.user.name}` : ""}`);
    setText("welcomeText", data.devices?.length
      ? `You have ${data.devices.length} connected device${data.devices.length === 1 ? "" : "s"} in your workspace.`
      : data.message || "");
    setText("userName", data.user.name || "Not set");
    setText("userEmail", data.user.email || "");
    setText("userProvider", data.user.google_id ? "google" : "email/password");
    setText("deviceCount", String(data.devices?.length || 0));
    updateAnalytics(data);
  } catch (error) {
    clearSession();
    window.location.href = window.location.protocol === "file:" ? LOCAL_SIGNUP_PAGE : "/";
  }
}

const logoutButton = getElement("logoutButton");
if (logoutButton) {
  logoutButton.addEventListener("click", () => {
    clearSession();
    window.location.href = window.location.protocol === "file:" ? LOCAL_SIGNUP_PAGE : "/";
  });
}

loadProfile();
