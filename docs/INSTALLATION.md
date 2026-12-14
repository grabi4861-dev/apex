# APEX Installation Documentation

**Product:** APEX — Autonomous Personal Executive  
**Version:** 1.0.0  
**Developer:** LinuxSujith

---

## 1. Ubuntu 24.04 / Kali Linux / Debian-Based Linux (Tested & Packaged)

### Option A: Install from `.deb` package
```bash
sudo dpkg -i dist/apex-agent_1.0.0_amd64.deb || sudo apt-get install -f -y
python3 -m venv /opt/apex/.venv
/opt/apex/.venv/bin/pip install -r /opt/apex/requirements.txt
apex
```

### Option B: Run from source checkout
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python main.py
```

### Verify checksum
```bash
cd dist && sha256sum -c SHA256SUMS.txt
```

### Optional desktop autostart & background voice service
```bash
python main.py --background
# Or manage the systemd user unit:
systemctl --user status apex-agent.service
```

---

## 2. Android Remote (`APEX-Remote-Android.apk`)

1. Transfer `dist/APEX-Remote-Android.apk` (or download from the website Download Center) to your Android 8.0+ phone.
2. Enable **Install Unknown Apps** when prompted, or install via ADB:
   ```bash
   adb install -r dist/APEX-Remote-Android.apk
   ```
3. Launch **APEX Remote**, enter your display name, grant Camera permission when prompted, and scan the laptop's pairing QR code.
4. Approve the pairing request in the popup dialog on your laptop.

---

## 3. Windows 10 / 11 x64 (Build Script & Adapter Ready — Native Hardware NOT TESTED)

APEX includes `platform_adapters/windows_adapter.py`, `packaging/windows/build_windows.ps1`, and `packaging/windows/apex.iss`. Build natively on a Windows host:

```powershell
.\packaging\windows\build_windows.ps1
```

---

## 4. macOS Apple Silicon / Intel (Build Script & Adapter Ready — Native Hardware NOT TESTED)

APEX includes `platform_adapters/macos_adapter.py` and `packaging/macos/build_macos.sh`. Build natively on a macOS host:

```bash
bash packaging/macos/build_macos.sh
```

On first launch, grant Microphone, Accessibility, and Screen Recording permissions in **System Settings → Privacy & Security**.

---

## 5. Official Website (Vercel Deployment Steps)

The website source lives in `website/` (Next.js App Router + TypeScript + Three.js). Verify `.env` is never inside `website/` and run:

```bash
cd website
npm install
npm run build

# Deploy to Vercel once authenticated:
npx vercel login
npx vercel --prod
```
