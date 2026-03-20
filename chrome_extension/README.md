# FocusFlow Site Logger (Chrome Extension)

This extension logs the active tab domain to the FocusFlow backend.

## Install (Chrome)

1. Open `chrome://extensions`.
2. Enable "Developer mode".
3. Click "Load unpacked" and select the `chrome_extension` folder.
4. Click "Details" and open "Extension options".

## Configure

Set:

- `Base URL` (default `http://127.0.0.1:5000`)
- `Device ID`
- `Agent Key`
- `Interval Seconds`

The extension will post to `/api/usage/log` on the backend.
