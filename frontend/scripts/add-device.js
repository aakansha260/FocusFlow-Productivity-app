const TOKEN_STORAGE_KEY = "focusflow_token";
const BASE_URL =
  window.location.protocol === "file:"
    ? "http://127.0.0.1:5000"
    : window.location.origin;

const DASHBOARD_ENDPOINT = `${BASE_URL}/api/dashboard`;
const DEVICE_INVITE_ENDPOINT = `${BASE_URL}/api/devices/invite`;
const LOCAL_SIGNUP_PAGE = "pages/signup.html";
const LOCAL_DASHBOARD_PAGE = "pages/dashboard.html";
const DASHBOARD_POLL_INTERVAL_MS = 1000;

const form = document.getElementById("addDeviceForm");
const formMessage = document.getElementById("formMessage");
const welcomeText = document.getElementById("welcomeText");
const registeredEmailInline = document.getElementById("registeredEmailInline");
const successArea = document.getElementById("successArea");
const successText = document.getElementById("successText");
const timerText = document.getElementById("timerText");
const inviteNote = document.getElementById("inviteNote");
const inviteLinkBox = document.getElementById("inviteLinkBox");
const inviteLink = document.getElementById("inviteLink");
const downloadBox = document.getElementById("downloadBox");
const downloadMac = document.getElementById("downloadMac");
const downloadWindows = document.getElementById("downloadWindows");
const deviceCard = document.getElementById("deviceCard");
const logoutButton = document.getElementById("logoutButton");

let countdown;
let timeLeft = 0;
let dashboardPollHandle = null;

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

function redirectToDashboard() {
  window.location.href =
    window.location.protocol === "file:" ? LOCAL_DASHBOARD_PAGE : "/dashboard";
}

function setMessage(text = "", type = "") {
  formMessage.textContent = text;
  formMessage.className = "form-message";
  if (type) {
    formMessage.classList.add(type);
  }
}

function formatMaskedEmail(email) {
  const [localPart, domain = ""] = (email || "").split("@");
  if (!localPart || !domain) {
    return email || "your registered email";
  }
  return `${localPart.slice(0, 2)}${"*".repeat(Math.max(localPart.length - 2, 2))}@${domain}`;
}

function startTimer(durationSeconds) {
  clearInterval(countdown);
  timeLeft = durationSeconds;
  timerText.style.display = "block";
  inviteNote.style.display = "block";
  deviceCard.classList.add("expanded");
  downloadBox.classList.add("hidden");

  const tick = () => {
    const minutes = Math.floor(timeLeft / 60);
    const seconds = String(timeLeft % 60).padStart(2, "0");
    timerText.textContent = `${minutes}:${seconds}`;

    if (timeLeft <= 0) {
      clearInterval(countdown);
      timerText.style.display = "none";
      successArea.style.display = "none";
      inviteNote.style.display = "none";
      deviceCard.classList.remove("expanded");
      downloadBox.classList.add("hidden");
      document.getElementById("btnText").textContent = "Resend Invite";
      return;
    }

    timeLeft -= 1;
  };

  tick();
  countdown = window.setInterval(tick, 1000);
}

function getTokenFromInviteLink(link) {
  try {
    const parsed = new URL(link);
    return parsed.searchParams.get("token") || "";
  } catch {
    return "";
  }
}

function setDownloadLinks(inviteLinkValue) {
  const token = getTokenFromInviteLink(inviteLinkValue);
  if (!token) {
    downloadBox.classList.add("hidden");
    return;
  }
  downloadMac.href = `${BASE_URL}/downloads/focusflow-agent/macos?token=${encodeURIComponent(token)}`;
  downloadWindows.href = `${BASE_URL}/downloads/focusflow-agent/windows?token=${encodeURIComponent(token)}`;
  downloadBox.classList.remove("hidden");
}

async function fetchDashboard() {
  const token = getToken();
  if (!token) {
    window.location.href = window.location.protocol === "file:" ? LOCAL_SIGNUP_PAGE : "/";
    return;
  }

  const response = await fetch(DASHBOARD_ENDPOINT, {
    headers: {
      Authorization: `Bearer ${token}`,
    },
  });

  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new Error(data.message || "Session expired");
  }

  if (!data.requiresDeviceSetup) {
    redirectToDashboard();
    return;
  }

  welcomeText.textContent = `Welcome, ${data.user.name || "there"} \uD83D\uDC4B`;
  registeredEmailInline.textContent = formatMaskedEmail(data.user.email);
}

function startDashboardPolling() {
  if (dashboardPollHandle) {
    return;
  }

  dashboardPollHandle = window.setInterval(async () => {
    try {
      await fetchDashboard();
    } catch (error) {
      // Ignore transient polling failures and keep the page usable.
    }
  }, DASHBOARD_POLL_INTERVAL_MS);
}

function triggerDashboardRefresh() {
  fetchDashboard().catch(() => {
    // Ignore one-off refresh errors and let polling continue.
  });
}

async function sendInvite(deviceName) {
  const token = getToken();
  const response = await fetch(DEVICE_INVITE_ENDPOINT, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      Authorization: `Bearer ${token}`,
    },
    body: JSON.stringify({ deviceName }),
  });

  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new Error(data.message || "Unable to send invite");
  }

  return data;
}

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  inviteLinkBox.classList.add("hidden");
  setMessage();

  const deviceName = form.deviceName.value.trim();
  if (!deviceName) {
    setMessage("Please enter a name for the device you want to add.");
    return;
  }

// ✅ Length validation
if (deviceName.length < 6) {
  setMessage("Device name must be at least 6 characters.");
  return;
}

if (deviceName.length > 20) {
  setMessage("Device name cannot exceed 20 characters.");
  return;
}

  const submitButton = document.getElementById("inviteBtn");
  submitButton.disabled = true;
  document.getElementById("btnText").textContent = "Sending...";

  try {
    const data = await sendInvite(deviceName);
    setMessage(
      data.debugMessage
        ? `${data.debugMessage} Invite prepared for ${formatMaskedEmail(data.inviteSentTo)}.`
        : `Invite sent to ${formatMaskedEmail(data.inviteSentTo)}.`,
      "success"
    );
    document.getElementById("btnText").textContent = "Sent";
    successText.textContent = `Invite sent successfully to ${formatMaskedEmail(data.inviteSentTo)}.`;
    successArea.style.display = "block";
    startTimer(data.expiresInSeconds || 60);

    if (data.inviteLink) {
      inviteLink.href = data.inviteLink;
      inviteLink.textContent = data.inviteLink;
      inviteLinkBox.classList.remove("hidden");
      setDownloadLinks(data.inviteLink);
    }

    triggerDashboardRefresh();
    startDashboardPolling();
  } catch (error) {
    setMessage(error.message || "Unable to send invite right now.");
  } finally {
    submitButton.disabled = false;
    if (!successArea.style.display || successArea.style.display === "none") {
      document.getElementById("btnText").textContent = "Send Invite Link";
    }
  }
});

logoutButton.addEventListener("click", () => {
  clearSession();
  window.location.href = window.location.protocol === "file:" ? LOCAL_SIGNUP_PAGE : "/";
});

window.addEventListener("load", async () => {
  lucide.createIcons();
  window.addEventListener("focus", triggerDashboardRefresh);
  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "visible") {
      triggerDashboardRefresh();
    }
  });

  try {
    await fetchDashboard();
    startDashboardPolling();
  } catch (error) {
    clearSession();
    window.location.href = window.location.protocol === "file:" ? LOCAL_SIGNUP_PAGE : "/";
  }
});
