# Lizard Drop

Send full-quality photos, videos and documents from my iPhone to my Windows PC in one tap, straight from the Share sheet. It works like AirDrop, but between an iPhone and Windows, and nothing ever leaves my home Wi-Fi.

## Demo

[Watch the demo (8 seconds)](docs/lizard-drop-demo.mp4): pick a photo, tap **Share**, tap **LizardDrop**, done. The white circles show each tap; contacts in the share sheet are blurred.

## The problem

Sometimes I need a way to get an image from my iPhone to my PC. After experiencing the seamlessness of AirDrop, I felt bitter pangs of frustration every time I attached whatever image or file I needed to an email draft or ran out of space on Google Drive, or found that my desired photo had been compressed to the point of looking like it had been taken by a one-half megapixel potato. I designed Lizard Drop to bring that nice "AirDrop" feeling to a Windows/iPhone ecosystem. Context switching is the enemy of the neurodivergent individual. Now I can pick a photo, tap share, tap LizardDrop, and the file I need is right on my computer where I can use it to do something like put my dog in space in Photoshop.

## What it does

- **One tap from the iPhone Share sheet** (an Apple Shortcut), no app to install on the phone
- **Several files at once:** select as many as you like; each one is sent and saved separately, with one notification for the batch
- **Full quality:** full resolution, no compression step; a 24.5-megapixel photo arrived with its camera info (EXIF) intact (see [Limitations](#limitations) for HEIC)
- **Sorted like AirDrop:** photos and videos go to `Pictures\Phone Media`, documents and audio to `Downloads\Phone Files`
- **Windows notification** about 5 seconds after the last file arrives; clicking it opens the folder (a mix of photos and documents gets one per folder)
- **"Hi Lizard Drop" / "Bye Lizard Drop"** in the Start menu (or a launcher such as Flow Launcher) open and close the receiver, so it only listens while I'm using it
- **Or double-click to start** (`start-lizard-drop.cmd`), close the window to stop

## How it works

```
iPhone Share sheet                         Windows PC (same Wi-Fi)
┌───────────────────┐   HTTP POST /upload   ┌──────────────────────────────┐
│ Shortcut          │ ────────────────────> │ FastAPI receiver (port 8765) │
│ - the file        │   header: X-API-Key   │ 1. check the key, before the │
│ - the secret key  │                       │    upload is read      → 401 │
└───────────────────┘ <──────────────────── │ 2. check the file type → 415 │
                         201 + saved name   │ 3. save it safely      → 413 │
                                            │ 4. log it, notify me         │
                                            └──────────────────────────────┘
```

The receiver is a small web API written in Python with **FastAPI**. The phone side is the built-in **Shortcuts** app: a "Get Contents of URL" action that POSTs the shared file as a form upload. (A native iOS app would need a Mac and a paid Apple developer account; Shortcuts needs neither.)

## Security and privacy

Anyone on the same Wi-Fi can reach the PC, so the receiver treats every upload as untrusted:

| Risk | What stops it |
|---|---|
| Someone else on the Wi-Fi sends files | A secret key in the `X-API-Key` header, compared with `secrets.compare_digest` (same speed whether the first or last character is wrong, so the key can't be guessed by timing). The key is checked in a middleware **before the upload is read**, so a stranger can't make the PC store anything, even temporarily |
| The key is missing from the settings | **Fails closed:** with no key configured, every request except the status page is refused |
| A strange key (e.g. with `é`) crashes the server | Keys are compared as bytes, so any wrong key is a plain 401 |
| A file name like `..\..\Desktop\evil.jpg` escapes the folder (path traversal) | Only the last part of the name is kept; the stem keeps letters (any language), digits, `-` and `_`, and everything else (including invisible right-to-left characters that disguise `.exe` names) becomes `_` |
| Runnable files (`.exe`, `.bat`, `.ps1`) | An allowlist of photo, video, audio and document types; everything else gets 415 |
| A document carries a macro or a zipped program | Documents are tagged with Windows' **Mark of the Web** (like a browser download), so Office opens them in Protected View and Windows warns before running anything unpacked from them |
| A huge upload fills the disk | Refused up front if the declared size is over 4 GB; otherwise copied 1 MB at a time and stopped at 4 GB |
| A failed upload leaves a broken file | Any failure while saving (too large, disk full, crash) deletes the half-written file |
| Same name sent twice overwrites the first | Files are created with `open(path, "xb")` (fails if the name exists), then `-1`, `-2`... Checking and creating in one step avoids a race between two uploads |
| A click on the notification runs a received file | Clicking opens the **folder**, never the file |
| Nobody notices an attack | Every save and every refusal is logged with the sender's IP address, in the window and in `lizard-drop.log` |
| The API describes itself to the whole network | FastAPI's `/docs` pages are turned off, and replies don't reveal folder paths on the PC |
| The PC is reachable from outside | A Windows Firewall rule allows port 8765 only on the **Private** network profile and only from the **local subnet** |

Photos never go to a cloud service: phone and PC talk directly over the home network. The key lives in `.env`, which git ignores.

## Run it from a fresh clone (Windows)

You need [uv](https://docs.astral.sh/uv/) (`winget install astral-sh.uv`). `uv sync` installs Python 3.13 if needed and the exact package versions in `uv.lock`.

```powershell
git clone https://github.com/daliz4rd/lizard-drop.git
cd lizard-drop
uv sync
copy .env.example .env
```

Put a long random key in `.env` (replace `<YOUR_SECRET_KEY>`). One way to make one:

```powershell
uv run python -c "import secrets; print(secrets.token_urlsafe(32))"
```

**Let the phone reach the PC** (once, in PowerShell as administrator). In Windows Settings, set your home Wi-Fi to **Private**, then:

```powershell
New-NetFirewallRule -DisplayName "Lizard Drop" -Direction Inbound -Protocol TCP -LocalPort 8765 -Profile Private -RemoteAddress LocalSubnet -Action Allow
```

**Start the receiver:** double-click `start-lizard-drop.cmd`. Find the PC's name with `hostname` in PowerShell. Opening `http://<PC_NAME>.local:8765/` in Safari on the phone should show `{"status":"ready"}`.

The phone finds the PC by name (mDNS, the `.local` names devices answer to on a home network), so it keeps working when the router hands the PC a new IP address. If the name doesn't work on your network, use the PC's IPv4 address from `ipconfig` instead (e.g. `192.168.1.20`) and reserve it in your router so it doesn't change.

### Hi and bye (optional)

Run this once in PowerShell, from the project folder, to add two Start menu shortcuts:

```powershell
powershell -ExecutionPolicy Bypass -File .\add-shortcuts.ps1
```

**Hi Lizard Drop** opens the receiver, minimised on the taskbar. **Bye Lizard Drop** stops it: it presses Ctrl+C for you, and only forces it if it freezes. A notification confirms each one. If you move the project folder, run the command again.

### The iPhone Shortcut

In the Shortcuts app, make a new shortcut called **LizardDrop**:

1. Set it to receive **Images, Media, PDFs and Files** from the **Share Sheet** (built and tested on iOS 27.2).
2. Add **Repeat with Each**, and set its items to **Shortcut Input**. This sends every file you select, one upload per file.
3. Add **Get Contents of URL** and drag it between **Repeat with Each** and **End Repeat**:
   - URL: `http://<PC_NAME>.local:8765/upload` (`http`, not `https`, and ending in `/upload`)
   - Method: **POST**
   - Headers: `X-API-Key` = your key from `.env`
   - Request Body: **Form**, one **File** field named `file`, set to **Repeat Item** (the row may look empty after you pick it; the value is still there)

Replace `<PC_NAME>` with your PC's name. Now share one or more photos, videos or PDFs to **LizardDrop**.

## Tests

```powershell
uv run pytest -q
uv run ruff check
```

The tests cover the key check (missing, wrong, not configured, unusual characters, and that a wrong key is refused before the upload is read), file types and where they're saved, Mark of the Web, the size limit and cleanup after any failure, path traversal, name cleaning, no overwrites, logging, and the notification (one per batch and folder, and a failed notification doesn't fail the upload). Tests save into temporary folders and never pop up real notifications. GitHub Actions runs them on Windows for every push.

## Limitations

Honest trade-offs, chosen for a single-user tool on a home network:

- **Plain HTTP, not HTTPS.** The key and the files cross the Wi-Fi unencrypted. On a WPA2 home network, anyone who knows the Wi-Fi password could in principle capture them. HTTPS would need a self-signed certificate trusted on the iPhone, which is fiddly with Shortcuts. Don't use it on shared or public Wi-Fi.
- **One reusable key.** Whoever has the key can send files until it's changed in `.env` and in the Shortcut.
- **The PC's name is typed into the Shortcut.** Renaming the PC breaks the Shortcut until it's updated. (It used to hold the IP address, which broke two days in when the router gave the PC a new address; the name survives that.)
- **HEIC may arrive as JPEG.** iOS can convert photos when the Shortcut receives them; whether the original HEIC is ever sent hasn't been verified yet.
- **A slow upload can split a batch.** If one file (a long video) takes more than 5 seconds to arrive, the batch can get two notifications. Every file is still saved.
- **Windows only.** It saves to Windows folders and uses Windows notifications.

## What I learned

- **Debouncing:** wait until activity goes quiet, then act once. Each new file restarts a countdown, so 18 photos make one notification instead of 18.
- **Networking basics:** IP addresses, ports, why a server must listen on `0.0.0.0` to be reachable from the Wi-Fi, and how Windows Firewall profiles (Private vs Public) and a local-subnet rule limit who can connect.
- **Building an API:** FastAPI endpoints, file uploads, headers, and HTTP status codes (401, 413, 415, 422).
- **Thinking like an attacker:** the sender controls the file name, so a name is input to validate, not trust. Fail closed. Do a check and an action in one step to avoid race conditions.
- **Designing for the failure case:** a side feature (the notification) failing must never break the main job (saving the file).
- **Testing with pytest:** fixtures, `monkeypatch` and temporary folders, so the tests never touch my real Pictures folder.
- **Building for real daily use:** the tool isn't done until I can use it on my own: start it with a double-click, get told when something arrives, open files from pinned folders.

## Ideas for later

Sending links and text to the PC clipboard, PC to phone, and starting with Windows.
