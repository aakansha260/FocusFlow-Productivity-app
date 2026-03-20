const TOKEN_STORAGE_KEY = "focusflow_token";
const DEVICE_STORAGE_KEY = "focusflow_device_id";

const BASE_URL =
  window.location.protocol === "file:"
    ? "http://127.0.0.1:5000"
    : window.location.origin;

const DASHBOARD_ENDPOINT = `${BASE_URL}/api/dashboard`;
const LOCAL_SIGNUP_PAGE = "pages/signup.html";
const LOCAL_ADD_DEVICE_PAGE = "pages/add-device.html";
const PERIOD_DAYS = {
  today: 1,
  week: 7,
  month: 30,
};

let currentPeriod = "today";
let currentDeviceId = null;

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

function getStoredDeviceId() {
  const raw = localStorage.getItem(DEVICE_STORAGE_KEY);
  const parsed = Number(raw);
  return Number.isFinite(parsed) ? parsed : null;
}

function setStoredDeviceId(deviceId) {
  if (deviceId) {
    localStorage.setItem(DEVICE_STORAGE_KEY, String(deviceId));
  } else {
    localStorage.removeItem(DEVICE_STORAGE_KEY);
  }
}

function formatMinutes(totalMinutes) {
  const minutes = Math.max(0, Math.floor(Number(totalMinutes) || 0));
  const hours = Math.floor(minutes / 60);
  const remainder = minutes % 60;

  if (hours > 0) {
    return remainder > 0 ? `${hours}h ${remainder}m` : `${hours}h`;
  }

  return `${remainder}m`;
}

function setText(element, value) {
  if (element) {
    element.textContent = value;
  }
}

function updateLastUpdated() {
  const label = document.querySelector("[data-last-updated]");
  if (!label) {
    return;
  }
  const now = new Date();
  const time = now.toLocaleTimeString([], {
    hour: "2-digit",
    minute: "2-digit",
  });
  label.textContent = `Last updated ${time}`;
}

function setSummaryValue(key, value) {
  const el = document.querySelector(`[data-summary="${key}"]`);
  setText(el, value);
}

function updateBars(items) {
  const bars = Array.from(document.querySelectorAll(".bar-chart .bar"));
  const labels = Array.from(document.querySelectorAll("[data-bar-label]"));
  if (!bars.length || !labels.length) {
    return;
  }

  const normalized = items.slice(0, bars.length);
  const maxValue = Math.max(1, ...normalized.map((item) => item.time || 0));

  bars.forEach((bar, index) => {
    const item = normalized[index];
    if (!item) {
      bar.style.height = "0%";
      bar.setAttribute("data-value", "0m");
      return;
    }
    const percentage = Math.round(((item.time || 0) / maxValue) * 100);
    bar.style.height = `${percentage}%`;
    bar.setAttribute("data-value", formatMinutes(item.time || 0));
  });

  labels.forEach((label, index) => {
    const item = normalized[index];
    setText(label, item ? item.name : `App ${index + 1}`);
  });
}

function updateDonut(focusPercent) {
  const donut = document.querySelector(".donut-svg circle:last-of-type");
  if (!donut) {
    return;
  }
  const radius = Number(donut.getAttribute("r")) || 40;
  const circumference = 2 * Math.PI * radius;
  donut.setAttribute("stroke-dasharray", circumference.toFixed(2));
  const offset = circumference * (1 - focusPercent / 100);
  donut.setAttribute("stroke-dashoffset", offset.toFixed(2));
}

function updateSessionStats(data, periodDays) {
  const stats = Array.from(
    document.querySelectorAll("[data-session-stats] [data-stat-value]")
  );
  if (stats.length < 4) {
    return;
  }

  const totalFocusTime = Number(data.total_focus_time) || 0;
  const focusSessions = Number(data.focus_sessions) || 0;
  const avgSessionsPerDay = periodDays > 0 ? focusSessions / periodDays : 0;
  const avgSession = focusSessions > 0 ? totalFocusTime / focusSessions : 0;
  const longestFocus =
    data.top_apps && data.top_apps.length
      ? Math.max(...data.top_apps.map((item) => item.time || 0))
      : 0;

  const avgSessionsDisplay = Number.isInteger(avgSessionsPerDay)
    ? String(avgSessionsPerDay)
    : avgSessionsPerDay.toFixed(1);
  setText(stats[0], avgSessionsDisplay);
  setText(stats[1], formatMinutes(avgSession));
  setText(stats[2], formatMinutes(longestFocus));
  const bestPeriod = data.best_focus_time?.period || "--:--";
  setText(stats[3], bestPeriod);
}

function updateTopWebsites(items) {
  const card = document.querySelector("[data-category-progress]");
  if (!card) {
    return;
  }

  const rows = Array.from(card.querySelectorAll(".space-y-4 > div"));
  if (!rows.length) {
    return;
  }

  const maxValue = Math.max(1, ...items.map((item) => item.time || 0));

  rows.forEach((row, index) => {
    const item = items[index];
    const label = row.querySelector(".progress-label");
    const value = row.querySelector(".progress-value");
    const fill = row.querySelector(".progress-fill");

    setText(label, item ? item.name : `Website ${index + 1}`);
    setText(value, item ? formatMinutes(item.time) : "0m");
    if (fill) {
      const percentage = item ? Math.round(((item.time || 0) / maxValue) * 100) : 0;
      fill.style.width = `${percentage}%`;
    }
  });
}

function updateHeatmap(items) {
  const cells = Array.from(document.querySelectorAll(".heatmap-cell"));
  if (!cells.length) {
    return;
  }

  const data = Array.isArray(items) ? items : [];
  const padded = [];
  const padCount = Math.max(0, cells.length - data.length);
  for (let i = 0; i < padCount; i += 1) {
    padded.push({ date: "", minutes: 0 });
  }
  padded.push(...data.slice(-cells.length));

  const maxMinutes = Math.max(1, ...padded.map((item) => item.minutes || 0));

  cells.forEach((cell, index) => {
    const item = padded[index] || { minutes: 0, date: "" };
    const minutes = Number(item.minutes) || 0;
    const intensity = minutes / maxMinutes;

    cell.className = "heatmap-cell";
    cell.classList.add("has-tooltip");
    let colorClass = "emerald-100";
    if (minutes > 0 && intensity < 0.25) {
      colorClass = "emerald-200";
    } else if (minutes > 0 && intensity < 0.5) {
      colorClass = "emerald-300";
    } else if (minutes > 0 && intensity < 0.75) {
      colorClass = "emerald-400";
    } else if (minutes > 0) {
      colorClass = "emerald-500";
    }
    cell.classList.add(colorClass);

    const label = item.date ? `${item.date}: ${formatMinutes(minutes)}` : "No data";
    cell.setAttribute("data-tooltip", label);
  });
}

function setupDeviceSelect(devices, selectedId) {
  const select = document.getElementById("deviceSelect");
  if (!select) {
    return;
  }

  const deviceList = Array.isArray(devices) ? devices : [];
  select.innerHTML = deviceList.length
    ? deviceList
        .map(
          (device) =>
            `<option value="${device.id}">${device.name || `Device ${device.id}`}</option>`
        )
        .join("")
    : "<option value=\"\">No devices</option>";

  if (selectedId) {
    select.value = String(selectedId);
    setStoredDeviceId(selectedId);
    currentDeviceId = selectedId;
  }

  if (!select.dataset.bound) {
    select.addEventListener("change", () => {
      const nextId = Number(select.value);
      if (!Number.isFinite(nextId)) {
        return;
      }
      setStoredDeviceId(nextId);
      currentDeviceId = nextId;
      loadAnalytics(currentPeriod, nextId);
    });
    select.dataset.bound = "true";
  }
}

function updateAnalytics(data) {
  if (!data) {
    return;
  }

  const totalFocusTime = Number(data.total_focus_time) || 0;
  const focusSessions = Number(data.focus_sessions) || 0;
  const streak = Number(data.streak) || 0;
  const productive = Number(data.productive_time) || 0;
  const distraction = Number(data.distraction_time) || 0;
  const totalUsage = productive + distraction;
  const focusPercent = totalUsage > 0 ? Math.round((productive / totalUsage) * 100) : 0;
  const avgSession = focusSessions > 0 ? totalFocusTime / focusSessions : 0;

  setSummaryValue("streak", `${streak} day${streak === 1 ? "" : "s"}`);
  setSummaryValue("screen-time", formatMinutes(totalUsage));
  setSummaryValue("total-focus", formatMinutes(totalFocusTime));
  setSummaryValue("sessions", String(focusSessions));
  setSummaryValue("avg-session", formatMinutes(avgSession));

  setText(document.querySelector("[data-current-streak]"), `${streak} days`);
  setText(document.querySelector("[data-longest-streak]"), `${streak} days`);
  setText(document.querySelector(".donut-text"), `${focusPercent}%`);
  setText(document.querySelector("[data-productive-time]"), formatMinutes(productive));
  setText(document.querySelector("[data-distraction-time]"), formatMinutes(distraction));

  const periodDays = PERIOD_DAYS[currentPeriod] || 1;

  updateDonut(focusPercent);
  updateSessionStats(data, periodDays);
  updateTopWebsites(data.top_sites || data.top_distractions || []);
  updateBars(data.top_apps || data.top_distractions || []);
  updateHeatmap(data.heatmap || []);
  updateLastUpdated();
}

function setupFilters() {
  const buttons = Array.from(document.querySelectorAll(".filter-btn"));
  if (!buttons.length) {
    return;
  }
  buttons.forEach((button) => {
    button.addEventListener("click", () => {
      buttons.forEach((btn) => btn.classList.remove("active"));
      button.classList.add("active");
      const period = button.dataset.period || "today";
      loadAnalytics(period);
    });
  });
}

async function loadAnalytics(period = "today", deviceId = null) {
  currentPeriod = period in PERIOD_DAYS ? period : "today";
  if (deviceId === null) {
    deviceId = getStoredDeviceId();
  }
  currentDeviceId = deviceId;
  const token = getToken();
  if (!token) {
    window.location.href = window.location.protocol === "file:" ? LOCAL_SIGNUP_PAGE : "/";
    return;
  }

  try {
    const params = new URLSearchParams({ period: currentPeriod, ts: String(Date.now()) });
    if (deviceId) {
      params.set("deviceId", String(deviceId));
    }
    const url = `${DASHBOARD_ENDPOINT}?${params.toString()}`;
    const response = await fetch(url, {
      method: "GET",
      cache: "no-store",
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

    setupDeviceSelect(data.devices, data.selectedDeviceId || data.activeDevice?.id);
    updateAnalytics(data);
  } catch (error) {
    clearSession();
    window.location.href = window.location.protocol === "file:" ? LOCAL_SIGNUP_PAGE : "/";
  }
}

const logoutButton = document.getElementById("logoutButton");
if (logoutButton) {
  logoutButton.addEventListener("click", () => {
    clearSession();
    window.location.href = window.location.protocol === "file:" ? LOCAL_SIGNUP_PAGE : "/";
  });
}

setupFilters();
loadAnalytics("today");
