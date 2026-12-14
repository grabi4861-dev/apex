# APEX — Autonomous Personal Executive

**Tagline:** BEYOND COMMAND. BEYOND LIMITS.  
**Developer:** LinuxSujith  
**Platform:** Ubuntu 24.04 / Kali Linux / Debian-based Linux (Python 3.12+)

APEX is a modular, Linux-exclusive autonomous AI desktop agent combining a friendly female-voiced AI companion with a capable, security-gated Linux system operator and a futuristic PySide6 cockpit.

---

## Development Progress (Phase by Phase)

### Phase 1 — Core Foundation, Gemini Integration, SQLite & Cockpit (Completed)
- **Environment & Assets:** Verified Ubuntu 24.04.5 LTS, Python 3.12.3, Wayland session, and integrated the official APEX logo (`assets/apex_logo.jpg`).
- **Secure Configuration:** Pydantic settings (`app/config.py`) loading credentials from `~/.config/apex/secrets.env` / `.env` (`chmod 600`, gitignored) with `SecretRedactingFilter` preventing API key exposure in logs.
- **APEX CORE (`core/`):**
  - Abstract `AIProvider` interface + `GeminiProvider` via official `google-genai` SDK with automatic fallback.
  - `ApexBrain` multi-step reasoning & tool-calling loop with error recovery and cancellation support.
  - `ToolRouter` with schema validation, 3-tier permission checks, emergency stop, and SQLite audit logging.
  - `analyze_intent` for automatic Companion/Operator mode & English/Kannada detection.
- **Personality (`personality/`):** Feminine companion & technical operator directives with English + Kannada support and honest AI boundaries.
- **SQLite Storage (`memory/`):** Separate daily conversation tables (`conversations`, `messages`, `attachments`) and persistent `personal_memory` table.
- **PySide6 Cockpit (`ui/`):** Dark charcoal/metallic silver/red neon interface with Home Dashboard (live `psutil` CPU/RAM/disk metrics + animated waveform), AI Conversation (async worker, mode switcher, stop button), Conversation History (search, rename, pin, archive, export, delete), and Settings & Security (cleanup toggle, emergency stop).

### Phase 2 — Two-Way Voice System (Completed)
- **Voice Modules (`voice/`):**
  - `MicrophoneStream` (`sounddevice` with automatic PipeWire `pw-record` / ALSA `arecord` streaming fallback when `libportaudio2` is absent), RMS amplitude metering, energy VAD segmentation, mute control, and explicit microphone permission gating.
  - `WakeWordDetector` (`openWakeWord` local engine with custom `models/wakeword/apex.onnx` support or hybrid local speech verification for `"APEX"` / `"ಅಪೆಕ್ಸ್"`).
  - `SpeechToTextEngine` (lazy-loaded `faster-whisper` `tiny` `int8` CPU-optimized for Intel Core i3-1115G4, auto-detecting English and Kannada).
  - `TextToSpeechEngine` (local female Piper voice `en_US-amy-medium` with adjustable speed/volume, `pw-play`/`aplay`/`sounddevice` output, and instant `VoiceInterruptController` barge-in).
  - `VoiceAssistantService` orchestrating Wake Word -> STT -> APEX Brain -> TTS, wired into `ui/voice_view.py` and `ui/chat.py`.
- **Optional System Audio Packages:** `sudo apt install libportaudio2 espeak-ng` enables direct PortAudio device selection and Kannada eSpeak fallback; PipeWire/ALSA CLI streaming works out of the box on Ubuntu 24.04.

### Phase 3 — Linux Application Control, Monitoring & Validated Terminal (Completed)
- **Terminal Intelligence (`terminal/`):** `validate_command` allowlisting with shell-metacharacter/privilege-escalation blocking, `TerminalExecutor` (`shell=False`), and `LinuxDiagnostics` (`journalctl`, `systemctl --failed`).
- **System Monitoring (`system/`):** Live CPU, RAM, swap, disk, battery, network interfaces, listening sockets, process anomaly flags, systemd services, and free Open-Meteo weather lookup.
- **Application Control (`desktop/apps.py`):** XDG `.desktop` discovery, launching, and user-owned graceful termination.
- **Cockpit Screens:** Added `SystemMonitorScreen` and `TerminalAssistantScreen` with "Ask APEX to Explain" integration.

### Phase 4 — Desktop Control, Browser Automation & File Management (Completed)
- **Desktop Automation (`desktop/`):** AT-SPI2 + D-Bus inspection (`accessibility.py`), window listing/focus (`windows.py`), PyAutoGUI mouse/keyboard (`mouse.py`, `keyboard.py`), and Wayland-aware screenshot capture tracked in SQLite `attachments`.
- **Browser Automation (`browser/`):** Thread-affine Playwright `BrowserController` using installed Chrome/Firefox without accessing saved passwords or auth cookies; safe URL validation, multi-tab management, Level-2 gated form/download actions, and `[UNTRUSTED_WEBPAGE_CONTENT]` framing (`page_reader.py`).
- **File Management (`system/files.py`):** Folder creation, glob search, rename, copy, move, `xdg-open`, and Level-3 Protected deletion with system/home root safeguards.
- **Cockpit Screen:** Added `BrowserControlScreen` with URL navigation, web search, tab list, and "Summarize with APEX".

### Phase 5 — Conversation History, Personal Memory & Midnight Cleanup (Completed)
- **Midnight Auto-Deletion (`memory/cleanup.py`):** `DailyCleanupService` and `MidnightCleanupScheduler` delete previous days' conversation rows, messages, voice transcripts, summaries, attachment rows, and temporary files in `temp/` at **12:00 AM `Asia/Kolkata`**, plus `run_overdue_on_startup()` in `AppLifecycle` so overdue cleanup runs on next boot before loading old chats.
- **Preservation Guarantees:** Never deletes `personal_memory`, `app_state`, APEX configuration, `assets/apex_logo.jpg`, `models/`, application code, or unrelated user documents.
- **Context Retrieval (`memory/retrieval.py`):** Cross-search across active conversations and personal memory plus AI-assisted conversation summarization.
- **Cockpit Screen:** Added `MemoryManagementScreen` for viewing/editing persistent personal memory, toggling auto-cleanup, and verifying cleanup counts.

### Phase 6 — Security, Cybersecurity, Notifications & News/Weather (Completed)
- **Security & Auditing (`security/`):** 3-tier permission model (`permissions.py`), SQLite `AuditLogStore` (`audit.py`), local security posture audit & validated Nmap scanner (`cyber_tools.py`).
- **News & Research (`news/`):** RSS/Atom news collector (`collector.py`) covering India, International, Technology, and Cybersecurity feeds with credibility tags and source links, plus AI briefing (`summarizer.py`) and Open-Meteo weather.
- **Notifications (`notifications/listener.py`):** D-Bus desktop notification reader with explicit enable toggle and body redaction privacy control.
- **Full 12-Screen Cockpit (`ui/`):** Added `CybersecurityScreen`, `NewsResearchScreen`, and `SecurityPermissionsScreen` alongside the 9 existing screens.

### Phase 7 — Autostart, System Tray & Integration Verification (Completed)
- **Background Service & Autostart (`services/`):**
  - `autostart.py`: Generates, enables, and disables `~/.config/systemd/user/apex-agent.service` (`Restart=on-failure`, `WantedBy=graphical-session.target`, launches `main.py --background`).
  - `background.py`: `ApexTrayManager` using official APEX logo (`assets/apex_logo.jpg`) with Open/Hide Cockpit, Mute Microphone, and clean Quit controls.
- **12-Screen PySide6 Cockpit:** Home Dashboard, AI Conversation, Conversation History, System Monitor, Terminal Assistant, Browser Control, Cybersecurity Tools, News & Research, Memory Management, Voice Settings, Security & Permissions, and General Settings.

---

## Architecture Overview

```
APEX/
├── main.py                  # Entrypoint (--check, --cli, --background, GUI)
├── app/                     # Settings (Pydantic + SecretRedactingFilter) & Lifecycle
├── core/                    # AIProvider, GeminiProvider, ApexBrain, Planner, Intent, ToolRouter
├── personality/             # Companion & Operator feminine persona (English + Kannada)
├── voice/                   # Microphone + VAD, openWakeWord, faster-whisper, Piper TTS, Interrupt
├── terminal/                # Command validator, safe non-shell executor, Linux diagnostics
├── desktop/                 # .desktop launcher, AT-SPI2/D-Bus, windows, PyAutoGUI, screenshots
├── browser/                 # Playwright controller, safe navigation, untrusted page reader
├── system/                  # psutil monitor, network/Open-Meteo weather, processes, file safety
├── memory/                  # SQLite conversations, personal memory, retrieval, midnight cleanup
├── security/                # 3-tier permissions, audit log store, authorized cyber tools
├── news/                    # RSS/Atom collector + AI briefing summarizer
├── notifications/           # D-Bus notification reader with privacy redaction
├── services/                # systemd --user autostart & system tray background manager
├── ui/                      # 12-screen dark charcoal / silver / red neon PySide6 Cockpit
└── tests/                   # Phase 1–7 pytest suite
```

---

## Setup, Desktop Launcher & Systemd Service

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

# Configure Gemini API key securely (never commit .env)
cp .env.example .env
chmod 600 .env

# Install Ubuntu .desktop launcher, official logo icon, and enable/start systemd background service
./scripts/install_apex.sh
# Optional: also create a ~/Desktop/APEX.desktop shortcut
./scripts/install_apex.sh --shortcut

# Run environment & live Gemini probe
python main.py --check

# Launch or focus single-instance PySide6 Desktop Cockpit
python main.py

# Check background service & IPC status
python main.py --status

# Run full test suite
pytest -v
```

### Pinning APEX to the Ubuntu Dock
1. Press the **Super** key (or click **Show Apps** in the Ubuntu dock).
2. Search for **APEX** (it uses the official APEX logo).
3. Right-click **APEX** -> **Pin to Dash** / **Pin to Dock** (or right-click the running APEX icon on the dock -> **Pin to Dock**).
4. Launching APEX while its background service is already active brings the existing cockpit to the foreground without spawning duplicate processes.

### Systemd User Background Service Controls
- Enable & start on login: `systemctl --user enable --now apex-agent.service`
- Start / Stop / Restart: `systemctl --user start|stop|restart apex-agent.service`
- Check status & logs: `systemctl --user status apex-agent.service` and `journalctl --user -u apex-agent.service -n 50`
- CLI IPC controls: `python main.py --show`, `python main.py --hide`, `python main.py --restart`, `python main.py --quit`
- You can also manage autostart, start/stop/restart, and desktop launcher/shortcut directly inside **General Settings** in the APEX Cockpit.

### Voice Lifecycle Commands
| Voice Command | Behavior |
|---|---|
| `"APEX"` | Activates APEX and opens a follow-up listening window |
| `"APEX, wake up"` | Activates APEX and brings up the cockpit |
| `"APEX, open dashboard"` / `"APEX, show yourself"` | Opens/shows the APEX cockpit |
| `"APEX, close"` / `"APEX, hide yourself"` / `"APEX, go to background"` | Hides the cockpit while keeping the background service & wake-word active |
| `"APEX, stop listening"` / `"APEX, start listening"` | Mutes/unmutes microphone listening |
| `"APEX, shut down completely"` | Asks for confirmation, then cleanly stops the app & background service |
| `"APEX, restart yourself"` | Asks for confirmation, then restarts APEX safely |

### Troubleshooting
- **Wake word not listening on startup:** Open **Voice Settings** (or use the system tray menu -> **Voice listening ON/OFF**) and grant microphone access permission once; it persists in SQLite (`data/apex.db`).
- **Wayland vs X11 window positioning:** On Ubuntu 24.04 Wayland, GNOME restricts arbitrary cross-app window `(x, y)` coordinates, so APEX uses AT-SPI2 semantic inspection, `gtk-launch`, and GNOME shortcuts (`Super+H`, `Super+Up`, `Super+D`) first, falling back to `wmctrl`/PyAutoGUI where supported.
- **Audio packages (optional):** `sudo apt install libportaudio2 espeak-ng` enables PortAudio device selection and standalone eSpeak-NG; out of the box, PipeWire (`pw-record`/`pw-play`) and `spd-say` handle capture and Kannada/English fallback.
- **Nmap (optional):** `sudo apt install nmap` enables authorized Nmap scans in Cybersecurity Tools.

### Complete Removal (Desktop Integration & Service)
```bash
./scripts/uninstall_apex.sh
```
This stops and disables `apex-agent.service` and removes the `.desktop` launcher, icon, and optional desktop shortcut while preserving your project directory.
