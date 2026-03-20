const TOKEN_STORAGE_KEY = "focusflow_token";

const BASE_URL =
  window.location.protocol === "file:"
    ? "http://127.0.0.1:5000"
    : window.location.origin;

const FOCUS_ACTIVE_ENDPOINT = `${BASE_URL}/api/focus-sessions/active`;
const FOCUS_START_ENDPOINT = `${BASE_URL}/api/focus-sessions/start`;
const FOCUS_STOP_ENDPOINT = `${BASE_URL}/api/focus-sessions/stop`;
const DASHBOARD_ENDPOINT = `${BASE_URL}/api/dashboard`;
const LOCAL_SIGNUP_PAGE = "pages/signup.html";
const LOCAL_ADD_DEVICE_PAGE = "pages/add-device.html";

let activeSession = null;
let timerInterval = null;
let refreshInterval = null;
let refreshInFlight = false;

function getToken() {
  return (
    localStorage.getItem(TOKEN_STORAGE_KEY) ||
    sessionStorage.getItem(TOKEN_STORAGE_KEY) ||
    ""
  );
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

function formatElapsed(seconds) {
  const totalMinutes = Math.max(0, Math.floor(seconds / 60));
  const hours = Math.floor(totalMinutes / 60);
  const minutes = totalMinutes % 60;
  if (hours > 0) {
    return `${hours}h ${String(minutes).padStart(2, "0")}m`;
  }
  return `${minutes}m`;
}

function formatMinutes(minutes) {
  const total = Math.max(0, Math.round(Number(minutes) || 0));
  return `${total} mins`;
}

function formatMinutesSummary(minutes) {
  const total = Math.max(0, Number(minutes) || 0);
  if (total >= 60) {
    const hours = total / 60;
    return `${hours.toFixed(1)} hrs`;
  }
  return `${Math.round(total)} mins`;
}

function formatTimeOfDay(isoString) {
  if (!isoString) {
    return "--:--";
  }
  const date = parseTimestamp(isoString);
  if (Number.isNaN(date.getTime())) {
    return "--:--";
  }
  return date.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
}

function parseTimestamp(value) {
  if (!value) {
    return new Date("");
  }
  const trimmed = String(value).trim();
  if (!trimmed) {
    return new Date("");
  }
  const hasTimezone = /[zZ]$/.test(trimmed) || /[+-]\d{2}:?\d{2}$/.test(trimmed);
  return new Date(hasTimezone ? trimmed : `${trimmed}Z`);
}

async function fetchJSON(url, options = {}) {
  const token = getToken();
  if (!token) {
    window.location.href = window.location.protocol === "file:" ? LOCAL_SIGNUP_PAGE : "/";
    return null;
  }

  const response = await fetch(url, {
    ...options,
    headers: {
      ...(options.headers || {}),
      Authorization: `Bearer ${token}`,
    },
  });

  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    const message = data.message || "Something went wrong";
    throw new Error(message);
  }
  return data;
}

function updateTodayFocus(minutes) {
  setText("todayFocusMinutesHeader", formatMinutes(minutes));
  setText("todayFocusMinutesCard", formatMinutes(minutes));
}

function setButtonState(isActive) {
  const button = getElement("focusToggleButton");
  const icon = getElement("focusToggleIcon");
  if (!button || !icon) {
    return;
  }

  if (isActive) {
    icon.textContent = "stop_circle";
    button.lastChild.textContent = " Stop Focus Session";
  } else {
    icon.textContent = "play_circle";
    button.lastChild.textContent = " Start Focus Session";
  }
}

function clearTimer() {
  if (timerInterval) {
    clearInterval(timerInterval);
    timerInterval = null;
  }
}

function clearRefreshInterval() {
  if (refreshInterval) {
    clearInterval(refreshInterval);
    refreshInterval = null;
  }
}

function scheduleRefresh(isActive) {
  clearRefreshInterval();
  if (isActive) {
    refreshInterval = setInterval(() => {
      refreshState();
    }, 30000);
  }
}

function startTimer(startTime) {
  clearTimer();
  const startMs = parseTimestamp(startTime).getTime();
  if (Number.isNaN(startMs)) {
    setText("focusTimer", "0m");
    return;
  }

  const tick = () => {
    const elapsedSeconds = (Date.now() - startMs) / 1000;
    setText("focusTimer", formatElapsed(elapsedSeconds));
  };

  tick();
  timerInterval = setInterval(tick, 10000);
}

async function refreshState() {
  if (refreshInFlight) {
    return;
  }
  refreshInFlight = true;
  try {
    const data = await fetchJSON(FOCUS_ACTIVE_ENDPOINT, { method: "GET" });
    if (!data) {
      return;
    }

    updateTodayFocus(Number(data.today_minutes) || 0);

    if (data.active && data.session) {
      activeSession = data.session;
      setButtonState(true);
      setText("focusStartTime", formatTimeOfDay(activeSession.start_time));
      startTimer(activeSession.start_time);
      scheduleRefresh(true);
    } else {
      activeSession = null;
      setButtonState(false);
      setText("focusStartTime", "--:--");
      setText("focusTimer", "0m");
      clearTimer();
      scheduleRefresh(false);
    }

    const dashboard = await fetchJSON(DASHBOARD_ENDPOINT, { method: "GET" });
    if (dashboard) {
      const weeklyTotal = Array.isArray(dashboard.focus_trend)
        ? dashboard.focus_trend.reduce((sum, day) => sum + (Number(day.time) || 0), 0)
        : 0;
      const averageDaily = weeklyTotal / 7;
      setText("weeklyTotalMinutes", formatMinutesSummary(weeklyTotal));
      setText("averageDailyMinutes", formatMinutesSummary(averageDaily));
    }
  } catch (error) {
    const message = (error?.message || "Unable to load focus session").toLowerCase();
    updateTodayFocus(0);
    setText("focusStartTime", "--:--");
    setText("focusTimer", "0m");
    setText("weeklyTotalMinutes", "0 mins");
    setText("averageDailyMinutes", "0 mins");
    setButtonState(false);
    clearTimer();
    scheduleRefresh(false);

    if (message.includes("device")) {
      window.location.href =
        window.location.protocol === "file:" ? LOCAL_ADD_DEVICE_PAGE : "/add-device";
      return;
    }
    if (message.includes("token") || message.includes("unauthorized")) {
      window.location.href = window.location.protocol === "file:" ? LOCAL_SIGNUP_PAGE : "/";
    }
  } finally {
    refreshInFlight = false;
  }
}

async function toggleFocus() {
  try {
    if (activeSession) {
      await fetchJSON(FOCUS_STOP_ENDPOINT, { method: "POST" });
    } else {
      await fetchJSON(FOCUS_START_ENDPOINT, { method: "POST" });
    }
    await refreshState();
  } catch (error) {
    const message = error?.message || "Unable to update focus session";
    if (message.toLowerCase().includes("device")) {
      window.location.href =
        window.location.protocol === "file:" ? LOCAL_ADD_DEVICE_PAGE : "/add-device";
      return;
    }
    alert(message);
  }
}

const toggleButton = getElement("focusToggleButton");
if (toggleButton) {
  toggleButton.addEventListener("click", toggleFocus);
}

const historyBody = getElement("focusHistoryBody");
if (historyBody) {
  historyBody.innerHTML = `
    <tr>
      <td class="px-6 py-4 text-sm text-text-light dark:text-slate-400" colspan="4">
        No focus sessions yet.
      </td>
    </tr>
  `;
}

refreshState();
