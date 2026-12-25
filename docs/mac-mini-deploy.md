# Hosting TypeAndLearn on a Mac mini (Personal + Invite-Only v1)

This runbook deploys TypeAndLearn on an always-on Mac mini using Docker Compose (`docker-compose.prod.yml`), **Cloudflare Tunnel** (no open router ports), and **Cloudflare Access** (edge-level invite-only authentication).

## Optional low-memory configuration for personal use

The default production file runs a separate worker. For a single-user mini,
add `-f docker-compose.mini.yml` after `-f docker-compose.prod.yml` on every
Compose command, including updates. The override keeps PostgreSQL, the frontend,
Cloudflare Access and the tunnel. One API process runs the existing durable
worker thread. The API and job processor now share a failure and restart boundary.
Use separate processes if you need independent scaling or worker restarts.

Validate the combined configuration before launch.

```bash
docker compose -f docker-compose.prod.yml -f docker-compose.mini.yml --env-file .env.prod config --services
```

Expect `api`, `postgres`, `frontend` and `cloudflared`. The override requires
Compose support for `!reset`. When switching from a running split deployment,
let pending work drain and stop the standalone worker first. To switch back,
recreate the API with the production file alone, then start the separate worker.
Keep the same project name, database volume and environment file throughout.

See [memory measurements and reproduction](backend-memory.md) for the workload
and limits of the estimate.

## 1. Prepare the Mac mini

1. **Prevent sleep and enable auto-recovery after power loss:**
   ```bash
   sudo pmset -a sleep 0 displaysleep 10 disksleep 0 autorestart 1
   ```
2. **Disable automatic macOS update restarts:**
   In **System Settings → General → Software Update → Automatic Updates**, turn off *"Install macOS updates"* so the server doesn't reboot unexpectedly (apply OS updates manually).
3. **Install a Docker runtime with start-on-login enabled:**
   Use OrbStack (lightweight on Apple Silicon), Colima, or Docker Desktop, and enable *"Start at login"*.

## 2. Create the Cloudflare Tunnel and Access Application

In the **Cloudflare Zero Trust** dashboard:

1. **Create a Tunnel** (*Networks → Tunnels → Create a tunnel → Cloudflared*):
   - Name it `typeandlearn-mac-mini` and copy the **Tunnel Token** (`CLOUDFLARE_TUNNEL_TOKEN`).
   - Add a **Public Hostname** (for example, `typeandlearn.<your-domain>`), pointing to service:
     - **Type:** `HTTP`
     - **URL:** `frontend:3000` (resolved on the internal Docker network—no host ports need to be exposed publicly).
2. **Create a Self-Hosted Access Application** (*Access → Applications → Add an application → Self-hosted*):
   - Set the application domain to the exact hostname you configured above.
   - Add an **Allow** policy listing your email and the emails of anyone you want to invite (One-time PIN or Google login).
   - Copy two values for `.env.prod`:
     - **Team Domain** (`CF_ACCESS_TEAM_DOMAIN`, your Zero Trust team domain)
     - **Application Audience (AUD) Tag** (`CF_ACCESS_AUDIENCE`)

## 3. Configure `.env.prod`

Create an ignored `.env.prod` file in the repository root (never commit it):

```env
POSTGRES_PASSWORD=<generate-a-strong-password>
METRICS_AUTH_TOKEN=<generate-a-random-token>
CLOUDFLARE_TUNNEL_TOKEN=<paste-cloudflare-tunnel-token>

AUTH_MODE=cloudflare_access
CF_ACCESS_TEAM_DOMAIN=<your-team-domain>
CF_ACCESS_AUDIENCE=<paste-application-aud-tag>

# AI provider configuration (choose your preferred default)
MODEL_NAME=openrouter:nvidia/nemotron-3-ultra-550b-a55b:free
STRUCTURED_MODEL_NAME=openrouter:nvidia/nemotron-3-ultra-550b-a55b:free
OPENROUTER_API_KEY=<your-openrouter-key>
DAILY_TOKEN_LIMIT=50000
JEV_HINT_REVIEW_ENABLED=false
```

Generate strong secrets locally with:
```bash
openssl rand -hex 24
```

## 4. Launch and Verify

Validate the rendered Compose configuration before starting:
```bash
docker compose -f docker-compose.prod.yml --env-file .env.prod config -q
```

Build and start the stack:
```bash
docker compose -f docker-compose.prod.yml --env-file .env.prod up -d --build
```

Verify containers and health locally on the Mac mini:
```bash
docker compose -f docker-compose.prod.yml --env-file .env.prod ps
curl -fsS 127.0.0.1:3000/api/healthz
curl -fsS 127.0.0.1:3000/api/readyz
```

> **YouTube caption import:** The backend Docker image bundles `/usr/bin/yt-dlp` and sets `YTDLP_PATH=/usr/bin/yt-dlp` by default (subtitles only, no audio/video or cookies). If YouTube rate-limits requests from the container, you can still paste a transcript directly in the import dialog.

Then open your public hostname in a browser:
1. Cloudflare Access should prompt for your email OTP or login.
2. Once signed in, open **Account & Privacy** (top-right person icon) and confirm **Authentication** displays **Cloudflare Access** and **State** shows **Authenticated**.
3. Confirm that a second invited email sees a completely separate, empty library.

## 5. Automated Daily PostgreSQL Backups

Create a backup directory synced off-machine (for example, an external drive or cloud-synced folder) and run a daily `pg_dump`:

```bash
mkdir -p "$HOME/Backups/typeandlearn"
docker exec typeandlearn-prod-postgres \
  pg_dump -U typeandlearn -Fc typeandlearn \
  > "$HOME/Backups/typeandlearn/typeandlearn-$(date +%Y%m%d).dump"
```

Keep 30 days of dumps and prune older files:
```bash
find "$HOME/Backups/typeandlearn" -name 'typeandlearn-*.dump' -mtime +30 -delete
```

To verify a backup archive is readable:
```bash
docker exec -i typeandlearn-prod-postgres pg_restore -U typeandlearn -d typeandlearn --list < "$HOME/Backups/typeandlearn/typeandlearn-YYYYMMDD.dump" | head
```

## 6. Updating Safely

```bash
# 1. Take a fresh backup first
docker exec typeandlearn-prod-postgres \
  pg_dump -U typeandlearn -Fc typeandlearn \
  > "$HOME/Backups/typeandlearn/before-update-$(date +%Y%m%d-%H%M).dump"

# 2. Pull latest code and rebuild
git pull --ff-only
docker compose -f docker-compose.prod.yml --env-file .env.prod up -d --build
```
