# FocusFlow Agent

This folder contains the desktop agent used to register a real device with the Flask backend.

## Build

Install packaging dependency:

```bash
pip install -r agent/requirements.txt
```

Build on the target OS:

```bash
python3 agent/build_agent.py
```

Important:

- Build on macOS to get the macOS binary
- Build on Windows to get the Windows `.exe`
- PyInstaller does not cross-build macOS and Windows binaries from one machine

Output:

- macOS: `agent/dist/FocusFlowAgent-macos`
- Windows: `agent/dist/FocusFlowAgent-win.exe`

## Run

```bash
./agent/dist/FocusFlowAgent-macos "FULL_INVITE_LINK"
```

or on Windows:

```powershell
.\agent\dist\FocusFlowAgent-win.exe "FULL_INVITE_LINK"
```

The agent registers the device, then sends heartbeat requests to the backend every 30 seconds.

## Autostart (Packaged Agent)

When running the packaged binary (`agent/dist/...`) and registration succeeds once, the agent now:

- saves credentials locally in `~/.focusflow/agent_config.json`
- auto-installs background autostart:
  - macOS: LaunchAgent (`com.focusflow.agent`)
  - Windows: Task Scheduler task (`FocusFlowAgent`)

So after first successful run, users can close terminal and the agent will start automatically on login.
