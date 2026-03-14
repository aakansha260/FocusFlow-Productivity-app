const BASE_URL =
  window.location.protocol === "file:"
    ? "http://127.0.0.1:5000"
    : window.location.origin;

const STATUS_POLL_INTERVAL_MS = 1000;
const REDIRECT_DELAY_MS = 250;
const INVITE_DETAILS_ENDPOINT = `${BASE_URL}/api/device-invite`;
const INVITE_STATUS_ENDPOINT = `${BASE_URL}/api/device-invite/status`;
const initialToken = new URLSearchParams(window.location.search).get("token") || "";

const welcomeText = document.getElementById("welcomeText");
const helperText = document.getElementById("helperText");
const copyStatus = document.getElementById("copyStatus");
const downloadMacBtn = document.getElementById("downloadMacBtn");
const downloadWindowsBtn = document.getElementById("downloadWindowsBtn");

let statusPollHandle = null;
let redirectScheduled = false;

function updateDownloadLinks(token) {
  const query = token ? `?token=${encodeURIComponent(token)}` : "";
  downloadMacBtn.href = `/downloads/focusflow-agent/macos${query}`;
  downloadWindowsBtn.href = `/downloads/focusflow-agent/windows${query}`;
}

function setMessage(text = "", type = "") {
  copyStatus.textContent = text;
  copyStatus.className = "status";
  if (type) {
    copyStatus.classList.add(type);
  }
}

function redirectToDashboard() {
  window.location.href =
    window.location.protocol === "file:" ? "pages/dashboard.html" : "/dashboard";
}

async function loadInvite(token) {
  const response = await fetch(`${INVITE_DETAILS_ENDPOINT}?token=${encodeURIComponent(token)}`);
  const data = await response.json().catch(() => ({}));

  if (!response.ok) {
    throw new Error(data.message || "This invite link is invalid or has expired.");
  }

  welcomeText.textContent = `Welcome, ${data.userName || "there"} 👋`;
  helperText.textContent = `This invite is already loaded for ${data.deviceName}. Start the agent on this device and you will be redirected automatically.`;
  updateDownloadLinks(token);
  return data;
}

async function getInviteStatus(token) {
  const response = await fetch(`${INVITE_STATUS_ENDPOINT}?token=${encodeURIComponent(token)}`);
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new Error(data.message || "Unable to check device setup.");
  }
  return data;
}

function markConnected(deviceName) {
  if (statusPollHandle) {
    window.clearInterval(statusPollHandle);
    statusPollHandle = null;
  }

  setMessage(`${deviceName} is connected. Redirecting to dashboard...`, "success");

  if (!redirectScheduled) {
    redirectScheduled = true;
    window.setTimeout(redirectToDashboard, REDIRECT_DELAY_MS);
  }
}

function markWaiting() {
  setMessage("Connecting this device now...");
}

async function checkStatusNow(token) {
  try {
    const status = await getInviteStatus(token);
    if (status.connected && status.device) {
      markConnected(status.device.name);
      return true;
    }

    markWaiting();
    return false;
  } catch (error) {
    setMessage(error.message || "Unable to complete device setup.");
    return false;
  }
}

function startStatusPolling(token) {
  if (statusPollHandle) {
    window.clearInterval(statusPollHandle);
  }

  statusPollHandle = window.setInterval(() => {
    checkStatusNow(token);
  }, STATUS_POLL_INTERVAL_MS);
}

function attachFastCheckTriggers(token) {
  const triggerCheck = () => {
    checkStatusNow(token);
  };

  downloadMacBtn.addEventListener("click", triggerCheck);
  downloadWindowsBtn.addEventListener("click", triggerCheck);

  window.addEventListener("focus", triggerCheck);
  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "visible") {
      triggerCheck();
    }
  });
}

window.addEventListener("load", async () => {
  lucide.createIcons();
  updateDownloadLinks(initialToken);

  if (!initialToken) {
    setMessage("Open this page from the invite link sent to your email.", "error");
    return;
  }

  try {
    await loadInvite(initialToken);
    attachFastCheckTriggers(initialToken);
    const isConnected = await checkStatusNow(initialToken);
    if (!isConnected) {
      startStatusPolling(initialToken);
    }
  } catch (error) {
    setMessage(error.message || "This invite link is invalid or has expired.", "error");
  }
});

window.addEventListener("load", () => {
  const platform = navigator.platform.toLowerCase();
  if (platform.includes("mac")) {
    downloadMacBtn.textContent = "Download macOS Agent (Recommended)";
  } else if (platform.includes("win")) {
    downloadWindowsBtn.textContent = "Download Windows Agent (Recommended)";
  }
});
