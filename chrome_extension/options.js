const form = document.getElementById("optionsForm");
const baseUrlInput = document.getElementById("baseUrl");
const deviceIdInput = document.getElementById("deviceId");
const agentKeyInput = document.getElementById("agentKey");
const intervalInput = document.getElementById("intervalSeconds");
const statusEl = document.getElementById("status");
const copyBaseUrlBtn = document.getElementById("copyBaseUrl");
const copyDeviceIdBtn = document.getElementById("copyDeviceId");
const copyAgentKeyBtn = document.getElementById("copyAgentKey");
const copyIntervalBtn = document.getElementById("copyInterval");
const pasteBaseUrlBtn = document.getElementById("pasteBaseUrl");
const pasteDeviceIdBtn = document.getElementById("pasteDeviceId");
const pasteAgentKeyBtn = document.getElementById("pasteAgentKey");
const pasteIntervalBtn = document.getElementById("pasteInterval");
const syncNowBtn = document.getElementById("syncNow");
const MIN_INTERVAL_SECONDS = 60;

function setStatus(text) {
  statusEl.textContent = text || "";
}

function normalizeIntervalSeconds(value) {
  return Math.max(Number(value) || MIN_INTERVAL_SECONDS, MIN_INTERVAL_SECONDS);
}

function copyValue(value, inputEl) {
  if (!value) {
    setStatus("Nothing to copy.");
    return;
  }
  if (navigator.clipboard && navigator.clipboard.writeText) {
    navigator.clipboard.writeText(value).then(
      () => {
        setStatus("Copied.");
        setTimeout(() => setStatus(""), 1500);
      },
      () => {
        setStatus("Copy failed.");
      }
    );
    return;
  }
  if (inputEl) {
    inputEl.focus();
    inputEl.select();
    try {
      document.execCommand("copy");
      setStatus("Copied.");
      setTimeout(() => setStatus(""), 1500);
    } catch {
      setStatus("Copy failed.");
    }
  }
}

function pasteValueInto(inputEl) {
  if (!inputEl) {
    return;
  }
  if (navigator.clipboard && navigator.clipboard.readText) {
    navigator.clipboard.readText().then(
      (text) => {
        inputEl.value = text.trim();
        setStatus("Pasted.");
        setTimeout(() => setStatus(""), 1500);
      },
      () => {
        inputEl.focus();
        inputEl.select();
        setStatus("Paste manually.");
      }
    );
    return;
  }
  inputEl.focus();
  inputEl.select();
  setStatus("Paste manually.");
}

function loadOptions() {
  chrome.storage.sync.get(
    {
      baseUrl: "http://127.0.0.1:5000",
      deviceId: "",
      agentKey: "",
      intervalSeconds: MIN_INTERVAL_SECONDS
    },
    (items) => {
      baseUrlInput.value = items.baseUrl || "";
      deviceIdInput.value = items.deviceId || "";
      agentKeyInput.value = items.agentKey || "";
      intervalInput.value = normalizeIntervalSeconds(items.intervalSeconds);
      autoBootstrap(items.baseUrl || "http://127.0.0.1:5000");
    }
  );
}

function autoBootstrap(baseUrl) {
  fetch(`${baseUrl}/api/extension/bootstrap`)
    .then((response) => (response.ok ? response.json() : null))
    .then((data) => {
      if (!data || !data.device) {
        return;
      }
      if (data.device.id && !deviceIdInput.value) {
        deviceIdInput.value = String(data.device.id);
      }
      if (data.device.agentKey && !agentKeyInput.value) {
        agentKeyInput.value = data.device.agentKey;
      }
      chrome.storage.sync.set(
        {
          baseUrl,
          deviceId: deviceIdInput.value.trim(),
          agentKey: agentKeyInput.value.trim(),
          intervalSeconds: normalizeIntervalSeconds(intervalInput.value)
        },
        () => {
          intervalInput.value = normalizeIntervalSeconds(intervalInput.value);
          setStatus("Connected automatically.");
          setTimeout(() => setStatus(""), 2000);
        }
      );
    })
    .catch(() => {
      setStatus("Auto-connect unavailable.");
    });
}

form.addEventListener("submit", (event) => {
  event.preventDefault();
  const baseUrl = baseUrlInput.value.trim() || "http://127.0.0.1:5000";
  const deviceId = deviceIdInput.value.trim();
  const agentKey = agentKeyInput.value.trim();
  const intervalSeconds = normalizeIntervalSeconds(intervalInput.value);
  intervalInput.value = intervalSeconds;

  chrome.storage.sync.set(
    {
      baseUrl,
      deviceId,
      agentKey,
      intervalSeconds
    },
    () => {
      setStatus("Saved.");
      setTimeout(() => setStatus(""), 2000);
    }
  );
});

loadOptions();

copyBaseUrlBtn.addEventListener("click", () => copyValue(baseUrlInput.value.trim(), baseUrlInput));
copyDeviceIdBtn.addEventListener("click", () => copyValue(deviceIdInput.value.trim(), deviceIdInput));
copyAgentKeyBtn.addEventListener("click", () => copyValue(agentKeyInput.value.trim(), agentKeyInput));
copyIntervalBtn.addEventListener("click", () => copyValue(intervalInput.value.trim(), intervalInput));
pasteBaseUrlBtn.addEventListener("click", () => pasteValueInto(baseUrlInput));
pasteDeviceIdBtn.addEventListener("click", () => pasteValueInto(deviceIdInput));
pasteAgentKeyBtn.addEventListener("click", () => pasteValueInto(agentKeyInput));
pasteIntervalBtn.addEventListener("click", () => pasteValueInto(intervalInput));

syncNowBtn.addEventListener("click", async () => {
  setStatus("Syncing...");
  try {
    await chrome.runtime.sendMessage({ type: "FOCUSFLOW_SYNC_RULES" });
    setStatus("Synced.");
  } catch {
    setStatus("Sync failed.");
  }
  setTimeout(() => setStatus(""), 1500);
});
