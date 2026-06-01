#!/usr/bin/env python3
import json
import os
import platform
import shutil
import socket
import atexit
import sys
import time
import datetime
import subprocess
from pathlib import Path
import urllib.error
import urllib.parse
import urllib.request
import win32gui
import win32process
import psutil


AGENT_VERSION = "0.1.0"
HEARTBEAT_INTERVAL_SECONDS = 30
MIN_USAGE_LOG_INTERVAL_SECONDS = 60
USAGE_LOG_INTERVAL_SECONDS = max(
    int(os.environ.get("FOCUSFLOW_USAGE_INTERVAL_SECONDS", "60")),
    MIN_USAGE_LOG_INTERVAL_SECONDS,
)
STARTUP_GRACE_SECONDS = max(
    int(os.environ.get("FOCUSFLOW_STARTUP_GRACE_SECONDS", "120")),
    0,
)
RULES_SYNC_INTERVAL_SECONDS = int(os.environ.get("FOCUSFLOW_RULES_SYNC_SECONDS", "60"))

HOSTS_BLOCK_START = "# FocusFlow Block Start"
HOSTS_BLOCK_END = "# FocusFlow Block End"
AUTOSTART_MODE_ARG = "--autostart-mode"
AUTOSTART_LABEL = "com.focusflow.agent"
AGENT_STATE_DIR = Path.home() / ".focusflow"
AGENT_CONFIG_PATH = AGENT_STATE_DIR / "agent_config.json"
AGENT_LOCK_PATH = AGENT_STATE_DIR / "agent.lock"
DEFAULT_IGNORED_APPS = {
    "com.apple.terminal",
    "terminal",
    "com.googlecode.iterm2",
    "iterm2",
    "windowsterminal.exe",
    "powershell.exe",
    "cmd.exe",
}

def get_active_app():
    try:
        hwnd = win32gui.GetForegroundWindow()
        _, pid = win32process.GetWindowThreadProcessId(hwnd)
        process = psutil.Process(pid)
        name = process.name().lower()

        if name == "applicationframehost.exe":
            title = win32gui.GetWindowText(hwnd).strip()
            return title.lower() or name, title or name
        
        return name, name
    except Exception as e:
        print("Error getting active app:", e)
        return None, None



def extract_token(raw_value):
    parsed = urllib.parse.urlparse(raw_value.strip())
    if parsed.scheme and parsed.netloc:
        query = urllib.parse.parse_qs(parsed.query)
        return query.get("token", [""])[0], f"{parsed.scheme}://{parsed.netloc}"
    return raw_value.strip(), "http://127.0.0.1:5000"


def post_json(url, payload):
    request = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=15) as response:
        return json.loads(response.read().decode("utf-8"))


def ensure_state_dir():
    AGENT_STATE_DIR.mkdir(parents=True, exist_ok=True)


_lock_handle = None


def release_instance_lock():
    global _lock_handle
    if _lock_handle is None:
        return
    try:
        if os.name == "nt":
            import msvcrt

            _lock_handle.seek(0)
            msvcrt.locking(_lock_handle.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl

            fcntl.flock(_lock_handle.fileno(), fcntl.LOCK_UN)
    except Exception:
        pass
    try:
        _lock_handle.close()
    except Exception:
        pass
    _lock_handle = None


def acquire_instance_lock():
    global _lock_handle
    ensure_state_dir()
    handle = open(AGENT_LOCK_PATH, "a+", encoding="utf-8")
    try:
        if os.name == "nt":
            import msvcrt

            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except Exception:
        handle.close()
        return False
    _lock_handle = handle
    atexit.register(release_instance_lock)
    return True


def save_agent_config(base_url, device_id, agent_key, device_name=None):
    ensure_state_dir()
    payload = {
        "base_url": (base_url or "").strip(),
        "device_id": int(device_id),
        "agent_key": (agent_key or "").strip(),
        "device_name": (device_name or "").strip(),
        "saved_at": datetime.datetime.utcnow().isoformat() + "Z",
    }
    AGENT_CONFIG_PATH.write_text(json.dumps(payload, indent=2), encoding="utf-8")


def load_agent_config():
    if not AGENT_CONFIG_PATH.exists():
        return None
    try:
        data = json.loads(AGENT_CONFIG_PATH.read_text(encoding="utf-8"))
        device_id = int(data.get("device_id"))
        agent_key = (data.get("agent_key") or "").strip()
        base_url = (data.get("base_url") or "").strip()
        if not device_id or not agent_key or not base_url:
            return None
        return {
            "device_id": device_id,
            "agent_key": agent_key,
            "base_url": base_url,
            "device_name": (data.get("device_name") or "").strip() or f"Device {device_id}",
        }
    except Exception:
        return None


def is_packaged_binary():
    return bool(getattr(sys, "frozen", False))


def install_macos_autostart(executable_path):
    ensure_state_dir()
    launch_agents_dir = Path.home() / "Library" / "LaunchAgents"
    launch_agents_dir.mkdir(parents=True, exist_ok=True)
    plist_path = launch_agents_dir / f"{AUTOSTART_LABEL}.plist"
    stdout_log = AGENT_STATE_DIR / "agent.out.log"
    stderr_log = AGENT_STATE_DIR / "agent.err.log"
    plist_text = f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
  <dict>
    <key>Label</key><string>{AUTOSTART_LABEL}</string>
    <key>ProgramArguments</key>
    <array>
      <string>{executable_path}</string>
      <string>{AUTOSTART_MODE_ARG}</string>
    </array>
    <key>RunAtLoad</key><true/>
    <key>KeepAlive</key><true/>
    <key>StandardOutPath</key><string>{stdout_log}</string>
    <key>StandardErrorPath</key><string>{stderr_log}</string>
  </dict>
</plist>
"""
    current = plist_path.read_text(encoding="utf-8") if plist_path.exists() else ""
    if current != plist_text:
        plist_path.write_text(plist_text, encoding="utf-8")

    uid = str(os.getuid())
    subprocess.run(["launchctl", "bootout", f"gui/{uid}/{AUTOSTART_LABEL}"], capture_output=True)
    subprocess.run(
        ["launchctl", "bootstrap", f"gui/{uid}", str(plist_path)],
        check=False,
        capture_output=True,
        text=True,
    )
    subprocess.run(
        ["launchctl", "enable", f"gui/{uid}/{AUTOSTART_LABEL}"],
        check=False,
        capture_output=True,
    )


def prepare_macos_autostart_executable(executable_path):
    ensure_state_dir()
    target_path = AGENT_STATE_DIR / "FocusFlowAgent-macos"
    source_path = Path(executable_path)
    if (not target_path.exists()) or (
        source_path.stat().st_size != target_path.stat().st_size
    ):
        shutil.copy2(source_path, target_path)
        os.chmod(target_path, 0o755)
    return str(target_path)


def install_windows_autostart(executable_path):
    task_name = "FocusFlowAgent"
    task_command = f'"{executable_path}" {AUTOSTART_MODE_ARG}'
    subprocess.run(
        [
            "schtasks",
            "/Create",
            "/TN",
            task_name,
            "/SC",
            "ONLOGON",
            "/TR",
            task_command,
            "/RL",
            "LIMITED",
            "/F",
        ],
        check=False,
        capture_output=True,
    )


def ensure_autostart_installed():
    if os.environ.get("FOCUSFLOW_DISABLE_AUTOSTART", "").strip() == "1":
        return
    if not is_packaged_binary():
        return
    executable_path = os.path.abspath(sys.executable)
    system_name = platform.system().lower()
    try:
        if system_name == "darwin":
            stable_executable_path = prepare_macos_autostart_executable(executable_path)
            install_macos_autostart(stable_executable_path)
            print("Autostart installed (launchd).")
        elif system_name == "windows":
            install_windows_autostart(executable_path)
            print("Autostart installed (Task Scheduler).")
    except Exception as exc:
        print(f"Autostart setup skipped: {exc}")


def utc_iso(dt_value):
    return dt_value.replace(microsecond=0).isoformat() + "Z"


def get_timezone_offset_minutes():
    local_now = datetime.datetime.now()
    utc_now = datetime.datetime.utcnow()
    offset_seconds = (local_now - utc_now).total_seconds()
    minutes = int(round(offset_seconds / 60))
    if minutes < -720 or minutes > 840:
        return 0
    return minutes


def get_frontmost_app():
    system_name = platform.system().lower()
    if system_name == "darwin":
        try:
            name_result = subprocess.run(
                [
                    "osascript",
                    "-e",
                    'tell application "System Events" to get name of first application process whose frontmost is true',
                ],
                capture_output=True,
                text=True,
                check=True,
                timeout=5,
            )
            name = name_result.stdout.strip() or None
        except Exception:
            name = None

        try:
            bundle_result = subprocess.run(
                [
                    "osascript",
                    "-e",
                    'tell application "System Events" to get bundle identifier of first application process whose frontmost is true',
                ],
                capture_output=True,
                text=True,
                check=True,
                timeout=5,
            )
            bundle_id = bundle_result.stdout.strip() or None
        except Exception:
            bundle_id = None

        return bundle_id or name, name or bundle_id

    if system_name == "windows":
        try:
            result = subprocess.run(
                [
                    "powershell",
                    "-NoProfile",
                    "-Command",
                    "(Get-Process | Where-Object {$_.MainWindowHandle -ne 0} | Select-Object -First 1).ProcessName",
                ],
                capture_output=True,
                text=True,
                check=True,
                timeout=5,
            )
            name = result.stdout.strip()
            return name or None, name or None
        except Exception:
            return None, None
    return None, None


def log_active_app(base_url, device_id, agent_key, app_identifier, app_name, duration_seconds):
    now = datetime.datetime.utcnow()
    start_time = now - datetime.timedelta(seconds=duration_seconds)
    payload = {
        "deviceId": device_id,
        "agentKey": agent_key,
        "timezoneOffsetMinutes": get_timezone_offset_minutes(),
        "appUsage": [
            {
                "appIdentifier": app_identifier,
                "appName": app_name or app_identifier,
                "startTime": utc_iso(start_time),
                "endTime": utc_iso(now),
                "durationSeconds": duration_seconds,
            }
        ],
    }
    response = post_json(f"{base_url}/api/usage/log", payload)
    print("USAGE RESPONSE:", response)
    return response


def format_app_label(app_identifier, app_name):
    if app_identifier and app_name and app_identifier != app_name:
        return f"{app_name} ({app_identifier})"
    return app_identifier or app_name or "Unknown app"


def is_ignored_app(app_identifier, app_name):
    ignored = set(DEFAULT_IGNORED_APPS)
    raw_extra = os.environ.get("FOCUSFLOW_IGNORED_APPS", "")
    for item in raw_extra.split(","):
        value = item.strip().lower()
        if value:
            ignored.add(value)
    identifier_value = (app_identifier or "").strip().lower()
    name_value = (app_name or "").strip().lower()
    return identifier_value in ignored or name_value in ignored


def fetch_block_rules(base_url, device_id, agent_key):
    response = post_json(
        f"{base_url}/api/agent/rules",
        {
            "deviceId": device_id,
            "agentKey": agent_key,
            "timezoneOffsetMinutes": get_timezone_offset_minutes(),
        },
    )
    return response.get("blockedDomains", [])


def get_hosts_path():
    system_name = platform.system().lower()
    if system_name == "windows":
        return r"C:\\Windows\\System32\\drivers\\etc\\hosts"
    return "/etc/hosts"


def build_hosts_block_section(domains):
    lines = [HOSTS_BLOCK_START]
    for domain in sorted({d.strip() for d in domains if d and d.strip()}):
        lines.append(f"0.0.0.0 {domain}")
        if not domain.startswith("www."):
            lines.append(f"0.0.0.0 www.{domain}")
    lines.append(HOSTS_BLOCK_END)
    return "\n".join(lines)


def update_hosts_blocklist(domains):
    hosts_path = get_hosts_path()
    try:
        with open(hosts_path, "r", encoding="utf-8") as handle:
            content = handle.read()
    except FileNotFoundError:
        print(f"Hosts file not found: {hosts_path}")
        return False
    except PermissionError:
        print("Permission denied while reading hosts file. Run the agent as admin.")
        return False

    block_section = build_hosts_block_section(domains)
    if HOSTS_BLOCK_START in content and HOSTS_BLOCK_END in content:
        pre, rest = content.split(HOSTS_BLOCK_START, 1)
        _, post = rest.split(HOSTS_BLOCK_END, 1)
        updated = f"{pre}{block_section}{post}"
    else:
        updated = content.rstrip() + "\n\n" + block_section + "\n"

    if updated == content:
        return True

    try:
        with open(hosts_path, "w", encoding="utf-8") as handle:
            handle.write(updated)
        return True
    except PermissionError:
        print("Permission denied while writing hosts file. Run the agent as admin.")
        return False


def run_agent(raw_invite_value, autostart_mode=False):
    base_url = os.environ.get("FOCUSFLOW_BASE_URL", "http://127.0.0.1:5000").strip()
    direct_device_id = os.environ.get("FOCUSFLOW_DEVICE_ID", "").strip()
    direct_agent_key = os.environ.get("FOCUSFLOW_AGENT_KEY", "").strip()

    if direct_device_id and direct_agent_key:
        try:
            device_id = int(direct_device_id)
        except ValueError:
            print("Invalid FOCUSFLOW_DEVICE_ID; expected an integer.")
            raise SystemExit(1)
        device = {"id": device_id, "name": f"Device {device_id}"}
        agent_key = direct_agent_key
        print(f"Using direct credentials for device id={device_id}")
    else:
        invite_value = (raw_invite_value or "").strip()
        if invite_value:
            token, parsed_base_url = extract_token(invite_value)
            base_url = parsed_base_url or base_url
            if not token:
                print("Missing invite token.")
                raise SystemExit(1)

            registration = post_json(
                f"{base_url}/api/device-invite/complete",
                {
                    "token": token,
                    "hostname": socket.gethostname(),
                    "platform": platform.platform(),
                    "agentVersion": AGENT_VERSION,
                },
            )

            device = registration["device"]
            agent_key = registration["agentKey"]
        else:
            saved = load_agent_config()
            if not saved:
                print(
                    "No invite link provided and no saved credentials found.\n"
                    "Run once with an invite link (or env credentials) to initialize."
                )
                raise SystemExit(1)
            base_url = saved["base_url"]
            device = {"id": saved["device_id"], "name": saved.get("device_name") or f"Device {saved['device_id']}"}
            agent_key = saved["agent_key"]
            if autostart_mode:
                print("Starting from saved credentials (autostart mode).")
            else:
                print("Using saved credentials from previous registration.")

    save_agent_config(base_url, device["id"], agent_key, device.get("name"))
    if not autostart_mode:
        ensure_autostart_installed()
    print(f"Registered device: {device['name']} (id={device['id']})")
    print(f"Agent key: {agent_key}")
    print(
        f"Sending heartbeat every {HEARTBEAT_INTERVAL_SECONDS}s; "
        f"usage logs every {USAGE_LOG_INTERVAL_SECONDS}s. Press Ctrl+C to stop."
    )
    last_usage_sent_at = time.time()
    last_rules_sync_at = 0.0
    #current_app_identifier, current_app_name = get_active_app()
    current_app_identifier, current_app_name = get_active_app()
    if is_ignored_app(current_app_identifier, current_app_name):
        current_app_identifier, current_app_name = None, None
    agent_started_at = time.time()
    print(
        "Startup complete. Waiting for startup grace period "
        f"({STARTUP_GRACE_SECONDS}s) before usage logging begins."
    )

    try:
        try:
            blocked_domains = fetch_block_rules(base_url, device["id"], agent_key)
            if update_hosts_blocklist(blocked_domains):
                last_rules_sync_at = time.time()
        except urllib.error.HTTPError as exc:
            print(
                "Rule sync failed:",
                exc.read().decode("utf-8", errors="ignore"),
            )
        except urllib.error.URLError as exc:
            print(f"Rule sync network error: {exc}")
        except Exception as exc:
            print(f"Rule sync unexpected error: {exc}")

        while True:
            heartbeat_ok = False
            try:
                heartbeat = post_json(
                    f"{base_url}/api/agent/heartbeat",
                    {
                        "deviceId": device["id"],
                        "agentKey": agent_key,
                        "timezoneOffsetMinutes": get_timezone_offset_minutes(),
                    },
                )
                print(heartbeat["message"])
                heartbeat_ok = True
            except urllib.error.HTTPError as exc:
                print(
                    "Heartbeat failed:",
                    exc.read().decode("utf-8", errors="ignore"),
                )
            except urllib.error.URLError as exc:
                print(f"Heartbeat network error: {exc}")
            except Exception as exc:
                print(f"Heartbeat unexpected error: {exc}")
            now_ts = time.time()
            if now_ts - last_rules_sync_at >= RULES_SYNC_INTERVAL_SECONDS:
                try:
                    blocked_domains = fetch_block_rules(base_url, device["id"], agent_key)
                    if update_hosts_blocklist(blocked_domains):
                        last_rules_sync_at = now_ts
                except urllib.error.HTTPError as exc:
                    print(
                        "Rule sync failed:",
                        exc.read().decode("utf-8", errors="ignore"),
                    )
                except urllib.error.URLError as exc:
                    print(f"Rule sync network error: {exc}")
                except Exception as exc:
                    print(f"Rule sync unexpected error: {exc}")
            #app_identifier, app_name = get_frontmost_app()
            app_identifier, app_name = get_active_app()
            print("DEBUG → detected app:", app_identifier)
            if is_ignored_app(app_identifier, app_name):
                app_identifier, app_name = None, None
            if app_identifier != current_app_identifier:
                current_app_identifier = app_identifier
                current_app_name = app_name
                last_usage_sent_at = now_ts

            if (
                current_app_identifier
                and now_ts - agent_started_at >= STARTUP_GRACE_SECONDS
                and now_ts - last_usage_sent_at >= USAGE_LOG_INTERVAL_SECONDS
            ):
                duration_seconds = int(now_ts - last_usage_sent_at)
                try:
                    response = log_active_app(
                        base_url,
                        device["id"],
                        agent_key,
                        current_app_identifier,
                        current_app_name,
                        duration_seconds,
                    )
                    print(
                        f"{response.get('message', 'Usage logged')} "
                        f"(apps={response.get('appInserted', 0)}, sites={response.get('siteInserted', 0)}, "
                        f"apps_skipped_not_in_catalog={response.get('appSkippedNotInCatalog', 0)}, "
                        f"sites_skipped_not_in_catalog={response.get('siteSkippedNotInCatalog', 0)}, "
                        f"active_app={format_app_label(current_app_identifier, current_app_name)}, "
                        f"duration_seconds={duration_seconds})"
                    )
                except urllib.error.HTTPError as exc:
                    print(
                        "Usage log failed:",
                        exc.read().decode("utf-8", errors="ignore"),
                    )
                except urllib.error.URLError as exc:
                    print(f"Usage log network error: {exc}")
                except Exception as exc:
                    print(f"Usage log unexpected error: {exc}")
                last_usage_sent_at = now_ts
            if not heartbeat_ok:
                print("Agent loop continuing; will retry on next tick.")
            time.sleep(HEARTBEAT_INTERVAL_SECONDS)
    except KeyboardInterrupt:
        print("\nAgent stopped.")
    except Exception as exc:
        print(f"Agent stopped due to unexpected error: {exc}")
        raise SystemExit(1)


def parse_cli():
    args = list(sys.argv[1:])
    autostart_mode = AUTOSTART_MODE_ARG in args
    args = [arg for arg in args if arg != AUTOSTART_MODE_ARG]

    if os.environ.get("FOCUSFLOW_DEVICE_ID") and os.environ.get("FOCUSFLOW_AGENT_KEY"):
        return "", autostart_mode
    if args:
        return args[0], autostart_mode
    if os.environ.get("FOCUSFLOW_INVITE_LINK"):
        return os.environ["FOCUSFLOW_INVITE_LINK"], autostart_mode
    # No args/env invite is allowed if saved credentials are present.
    return "", autostart_mode


def main():
    if not acquire_instance_lock():
        print("Another FocusFlow agent instance is already running. Exiting.")
        raise SystemExit(0)
    invite_value, autostart_mode = parse_cli()
    run_agent(invite_value, autostart_mode=autostart_mode)


if __name__ == "__main__":
    main()
