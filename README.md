# FocusFlow
FocusFlow is a local productivity tracker with:
- a Flask backend
- a desktop agent for app usage logging
- a Chrome extension for site usage logging and site blocking
- a frontend dashboard and analytics UI

# Features
- Secure user authentication and login system
- Device connection and management
- Focus mode to block distracting applications
- Application usage timer and screen time limits
- Website blocking functionality
- Usage tracking and monitoring
- Reports and analytics dashboard

# Tech Stack
# Frontend
- React.js
- HTML
- CSS
- JavaScript

# Backend
- Python
- Flask

# Database
- MySQL


## What Is Already Included
This repository already contains:
- backend source
- frontend source
- Chrome extension source in `chrome_extension/`
- packaged Chrome extension zip in `chrome_extension.zip`
- macOS agent binary in `agent/dist/FocusFlowAgent-macos`
- database schema in `backend/database/schema.sql`

## Local Setup

### 1. Start the backend

From the project root:

```bash
python3 backend/app.py
```

The app runs locally at:

```text
http://127.0.0.1:5000
```

### 2. Use the web app

Open:

```text
http://127.0.0.1:5000
```

Create an account, then add a device to generate an invite link.

### 3. Run the macOS/windows agent

Use the packaged binary with the invite link:

```bash
./agent/dist/FocusFlowAgent-macos "FULL_INVITE_LINK"
```

What it does:

- logs app usage only after `60s` or more
- ignores terminal-style apps by default
- only logs cataloged apps

### 4. Install the Chrome extension

Load the unpacked extension from:

```text
chrome_extension/
```

or use:

```text
chrome_extension.zip
```

What it does:

- logs website usage only after `60s` or more
- syncs block rules from the backend
- applies site blocking through Chrome extension rules

## Important Notes

- The current setup is designed for local development using `http://127.0.0.1:5000`.
- If the backend stops, the extension and local agent cannot send logs.
- Site logging and site blocking depend on the backend being available.
- The macOS binary is included in the repo.
- A Windows binary is not included unless it is built on Windows.

## Main Paths

- backend: `backend/`
- frontend: `frontend/`
- agent source: `agent/focusflow_agent.py`
- macOS agent binary: `agent/dist/FocusFlowAgent-macos`
- Chrome extension: `chrome_extension/`

