const TOKEN_STORAGE_KEY = "focusflow_token";

const BASE_URL =
  window.location.protocol === "file:"
    ? "http://127.0.0.1:5000"
    : window.location.origin;

const DASHBOARD_ENDPOINT = `${BASE_URL}/api/dashboard`;
const LOCAL_SIGNUP_PAGE = "pages/signup.html";
const LOCAL_ADD_DEVICE_PAGE = "pages/add-device.html";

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

    document.getElementById("welcomeHeading").textContent = `Welcome back${data.user.name ? `, ${data.user.name}` : ""}`;
    document.getElementById("welcomeText").textContent = data.devices?.length
      ? `You have ${data.devices.length} connected device${data.devices.length === 1 ? "" : "s"} in your workspace.`
      : data.message;
    document.getElementById("userName").textContent = data.user.name || "Not set";
    document.getElementById("userEmail").textContent = data.user.email;
    document.getElementById("userProvider").textContent =
      data.user.google_id ? "google" : "email/password";
    document.getElementById("deviceCount").textContent = String(data.devices?.length || 0);
  } catch (error) {
    clearSession();
    window.location.href = window.location.protocol === "file:" ? LOCAL_SIGNUP_PAGE : "/";
  }
}

document.getElementById("logoutButton").addEventListener("click", () => {
  clearSession();
  window.location.href = window.location.protocol === "file:" ? LOCAL_SIGNUP_PAGE : "/";
});

loadProfile();
