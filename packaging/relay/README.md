# APEX Secure WSS Relay Server Deployment

Vercel and static/serverless hosts cannot maintain persistent outbound WebSocket tunnels from user laptops.
For off-LAN remote pairing and connectivity (phone on cellular / different Wi-Fi), deploy `remote/relay_server.py` on any persistent container or VM host (Fly.io, Railway, Render, DigitalOcean, AWS, or your own VPS behind Caddy/Nginx TLS).

## Quick Docker Run

```bash
docker build -f packaging/relay/Dockerfile -t apex-relay .
docker run -d --name apex-relay -p 8770:8770 apex-relay
```

Put a TLS reverse proxy (Caddy / Nginx / Cloudflare Tunnel / Fly proxy) in front so clients connect via `wss://relay.yourdomain.com`.

## Health Check

`GET /healthz` returns JSON health status on the same port as the WebSocket server.

## Laptop Configuration

Set `APEX_RELAY_URL=wss://relay.yourdomain.com` in `~/.config/apex/secrets.env` or `.env`.
Every laptop registers with its own ECDSA P-256 identity signature (`--require-signed`), and all RPC/WebSocket payloads are end-to-end encrypted between the laptop and paired Android device using ECDH P-256 + HKDF-SHA256 + AES-256-GCM.
