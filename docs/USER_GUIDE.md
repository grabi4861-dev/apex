# APEX User Guide

## First-Time Onboarding
1. Start APEX (`apex` or from your desktop launcher).
2. Enter what APEX should call you (e.g., `Sujith`). This name is stored strictly locally in SQLite (`app_state` & `personal_memory`) without any online registration.
3. On the **Connect Your Phone** screen, scan the displayed QR code with **APEX Remote** on Android.
   - Each QR contains a one-time pairing token valid for 180 seconds plus LAN TLS details (no passwords or API keys).
   - Approve the incoming pairing dialog on your laptop before remote control activates.
4. Existing users skip onboarding automatically and can manage or revoke paired phones in **Security & Settings** or **Remote Devices**.

## Desktop Cockpit & Voice Commands
- **Wake Phrase:** Say `"APEX"` followed by your command (`"APEX, open Chrome"`, `"APEX, check my laptop battery"`, `"APEX, look at my screen"`).
- **Local-First Fast Routing:** App launching, window actions, and system health checks run offline locally without waiting for Gemini.
- **Hybrid AI:** Complex multi-step analysis, news comparison, and screen Q&A route to Gemini only when needed.
- **Screen Vision:** Runs only when explicitly invoked; shows a visible capture banner with an instant **Stop** control.
- **Background Listening:** Closing the desktop window hides the cockpit while keeping the voice listener active in the background.

## Android Remote Features
- **Voice-to-Laptop:** Speak on your phone to trigger desktop commands and view verified execution results.
- **Biometric-Gated Controls:** Fingerprint/device credential via `BiometricPrompt` gates Remote Terminal, shutdown/restart, and security settings.
- **Quick-Macro Deck & Scanner:** One-tap desktop macros, multi-page document camera scans saved to the laptop, and consented webcam snapshots.
