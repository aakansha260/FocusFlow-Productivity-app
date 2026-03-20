const DEFAULT_INTERVAL_SECONDS = 60;
const RULES_SYNC_INTERVAL_SECONDS = 10;

let lastTick = Date.now();

function normalizeDomain(urlValue) {
  try {
    const parsed = new URL(urlValue);
    return parsed.hostname.replace(/^www\./, "");
  } catch {
    return null;
  }
}

async function autoBootstrap(baseUrl) {
  try {
    const response = await fetch(`${baseUrl}/api/extension/bootstrap`);
    if (!response.ok) {
      return null;
    }
    const data = await response.json().catch(() => null);
    if (!data || !data.device) {
      return null;
    }
    const deviceId = data.device.id ? String(data.device.id) : "";
    const agentKey = data.device.agentKey || "";
    if (!deviceId || !agentKey) {
      return null;
    }
    await chrome.storage.sync.set({ deviceId, agentKey, baseUrl });
    return { deviceId, agentKey, baseUrl };
  } catch {
    return null;
  }
}

async function ensureCredentials() {
  const settings = await getSettings();
  if (settings.deviceId && settings.agentKey) {
    return settings;
  }
  const bootstrapped = await autoBootstrap(settings.baseUrl);
  if (bootstrapped) {
    return {
      ...settings,
      deviceId: bootstrapped.deviceId,
      agentKey: bootstrapped.agentKey
    };
  }
  return settings;
}

function getSettings() {
  return new Promise((resolve) => {
    chrome.storage.sync.get(
      {
        baseUrl: "http://127.0.0.1:5000",
        deviceId: "",
        agentKey: "",
        intervalSeconds: DEFAULT_INTERVAL_SECONDS
      },
      (settings) =>
        resolve({
          ...settings,
          intervalSeconds: Math.max(
            Number(settings.intervalSeconds) || DEFAULT_INTERVAL_SECONDS,
            DEFAULT_INTERVAL_SECONDS
          )
        })
    );
  });
}

async function logActiveSite() {
  const settings = await ensureCredentials();
  const intervalSeconds = Math.max(
    Number(settings.intervalSeconds) || DEFAULT_INTERVAL_SECONDS,
    DEFAULT_INTERVAL_SECONDS
  );
  if (!settings.deviceId || !settings.agentKey) {
    return;
  }

  const [tab] = await chrome.tabs.query({ active: true, lastFocusedWindow: true });
  if (!tab || !tab.url) {
    return;
  }

  const domain = normalizeDomain(tab.url);
  if (!domain) {
    return;
  }

  const now = Date.now();
  const elapsedSeconds = Math.max(1, Math.round((now - lastTick) / 1000));
  const startTime = new Date(now - elapsedSeconds * 1000).toISOString();
  const endTime = new Date(now).toISOString();
  lastTick = now;

  await sendUsage(settings, domain, elapsedSeconds, startTime, endTime);
}

async function sendUsage(settings, domain, durationSeconds, startTime, endTime) {
  const timezoneOffsetMinutes = -new Date().getTimezoneOffset();
  const payload = {
    deviceId: settings.deviceId,
    agentKey: settings.agentKey,
    timezoneOffsetMinutes,
    siteUsage: [
      {
        domain,
        siteName: domain,
        durationSeconds,
        startTime,
        endTime
      }
    ]
  };

  try {
    await fetch(`${settings.baseUrl}/api/usage/log`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json"
      },
      body: JSON.stringify(payload)
    });
  } catch {
    // ignore
  }
}

function escapeRegex(text) {
  return text.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

function buildBlockRule(domain, id) {
  return {
    id,
    priority: 1,
    action: { type: "block" },
    condition: {
      regexFilter: `^https?://([^/]*\\.)?${escapeRegex(domain)}/`,
      resourceTypes: ["main_frame"]
    }
  };
}

async function syncBlockRules() {
  const settings = await ensureCredentials();
  if (!settings.deviceId || !settings.agentKey) {
    return;
  }

  const payload = {
    deviceId: settings.deviceId,
    agentKey: settings.agentKey,
    timezoneOffsetMinutes: -new Date().getTimezoneOffset()
  };

  try {
    const response = await fetch(`${settings.baseUrl}/api/agent/rules`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json"
      },
      body: JSON.stringify(payload)
    });
    if (!response.ok) {
      return;
    }
    const data = await response.json().catch(() => ({}));
    const blockedDomains = Array.isArray(data.blockedDomains) ? data.blockedDomains : [];
    const rules = blockedDomains
      .filter((domain) => domain && typeof domain === "string")
      .map((domain, index) => buildBlockRule(domain, index + 1));

    const existing = await chrome.declarativeNetRequest.getDynamicRules();
    const removeRuleIds = existing.map((rule) => rule.id);
    await chrome.declarativeNetRequest.updateDynamicRules({
      removeRuleIds,
      addRules: rules
    });
  } catch {
    // ignore sync errors
  }
}

chrome.runtime.onInstalled.addListener(() => {
  chrome.alarms.create("focusflow-tick", {
    periodInMinutes: DEFAULT_INTERVAL_SECONDS / 60
  });
  chrome.alarms.create("focusflow-rules", {
    periodInMinutes: RULES_SYNC_INTERVAL_SECONDS / 60
  });
  ensureCredentials();
});

chrome.alarms.onAlarm.addListener((alarm) => {
  if (alarm.name === "focusflow-tick") {
    logActiveSite();
  }
  if (alarm.name === "focusflow-rules") {
    syncBlockRules();
  }
});

chrome.storage.onChanged.addListener((changes) => {
  if (changes.intervalSeconds) {
    const nextValue = Math.max(
      Number(changes.intervalSeconds.newValue) || DEFAULT_INTERVAL_SECONDS,
      DEFAULT_INTERVAL_SECONDS
    );
    chrome.alarms.create("focusflow-tick", {
      periodInMinutes: nextValue / 60
    });
  }
  if (changes.deviceId || changes.agentKey || changes.baseUrl) {
    syncBlockRules();
  }
});

chrome.runtime.onMessage.addListener((message, sender, sendResponse) => {
  if (message && message.type === "FOCUSFLOW_SYNC_RULES") {
    syncBlockRules()
      .then(() => sendResponse({ ok: true }))
      .catch(() => sendResponse({ ok: false }));
    return true;
  }
  return undefined;
});

ensureCredentials().then(() => syncBlockRules());
