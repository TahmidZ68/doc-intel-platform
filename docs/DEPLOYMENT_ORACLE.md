# Oracle Cloud Always Free (Ampere A1 ARM64) + DuckDNS + Let's Encrypt Deployment Guide

This guide deploys the existing Docker Compose stack (`postgres`, `redis`, `backend`, `worker`, `frontend`, plus `caddy` for HTTPS and HTTP Basic Auth) on a single **Oracle Cloud Ampere A1 Always Free** Ubuntu VM at **\$0/month**.

> **Note:** Local verification was performed on `x86_64` Docker Desktop. Verify `docker compose build` cleanly on `linux/arm64` (`aarch64`) on first run.

---

## 1. Provision VM & DuckDNS Subdomain

1. **DuckDNS:** Sign in at DuckDNS, create `<your-name>.duckdns.org`, and note your DuckDNS token.
2. **Oracle Cloud Compute (Ubuntu 22.04 / 24.04 ARM64):**
   - Shape: `VM.Standard.A1.Flex` (`2` OCPUs, `12 GB` RAM, `50–100 GB` boot volume — well inside the `4` OCPU / `24 GB` / `200 GB` Always Free total allowance).
   - Assign a reserved public IPv4 address and point `<your-name>.duckdns.org` to that IP.
3. **Open Ports `80` and `443` (Two Places in OCI):**
   - **OCI VCN Security List (Ingress Rules):** Allow TCP `80` and TCP `443` from `0.0.0.0/0` (keep SSH `22` restricted to your own IP).
   - **Inside Ubuntu OS Firewall (`iptables`):** Oracle Ubuntu images block `80`/`443` by default even when VCN rules are open:
     ```bash
     sudo iptables -I INPUT 6 -m state --state NEW -p tcp --dport 80 -j ACCEPT
     sudo iptables -I INPUT 6 -m state --state NEW -p tcp --dport 443 -j ACCEPT
     sudo netfilter-persistent save
     ```

---

## 2. Install Docker & Clone Repository

```bash
curl -fsSL https://get.docker.com | sh
sudo usermod -aG docker $USER
newgrp docker

git clone <your-github-repo-url> doc-intel-platform
cd doc-intel-platform
```

*(Optional) Keep DuckDNS updated via cron (`crontab -e`, every 15 minutes):*
```cron
*/15 * * * * curl -fsS "https://www.duckdns.org/update?domains=<your-name>&token=<DUCKDNS_TOKEN>&ip=" >/dev/null 2>&1
```

---

## 3. Configure `.env` Safely

1. Generate a Caddy password hash (escape any `$` characters inside `.env` or wrap the hash in single quotes inside `.env` — verify Docker Compose handles `$$` if `$` triggers variable interpolation; even safer, in `.env` double each `$` as `$$` or pass via `.env.prod`):
   ```bash
   docker run --rm caddy:2-alpine caddy hash-password --plaintext 'REPLACE_WITH_STRONG_PASSWORD'
   ```
   *(Important: inside Docker Compose `.env`, replace every `$` in the bcrypt hash with `$$` so Compose passes literal `$2a$...` to Caddy.)*

2. Create `.env` from `.env.example` and set:
   ```env
   # Strong database credentials (do not reuse local defaults)
   POSTGRES_USER=docintel_prod
   POSTGRES_PASSWORD=REPLACE_WITH_LONG_RANDOM_PASSWORD
   POSTGRES_DB=docintel

   # Reverse proxy / TLS / Basic Auth
   DOMAIN=<your-name>.duckdns.org
   ACME_EMAIL=<you@example.com>
   BASIC_AUTH_USER=admin
   BASIC_AUTH_HASH=$$2a$$14$$...

   # Must match HTTPS domain BEFORE building frontend (baked into Next.js bundle)
   NEXT_PUBLIC_API_URL=https://<your-name>.duckdns.org
   CORS_ORIGINS=https://<your-name>.duckdns.org

   # Rotated Groq key (leave blank for deterministic offline fallback)
   LLM_PROVIDER=groq
   LLM_BASE_URL=https://api.groq.com/openai/v1
   LLM_MODEL=openai/gpt-oss-20b
   LLM_API_KEY=REPLACE_WITH_ROTATED_GROQ_KEY
   ```

---

## 4. Build, Migrate & Start (`caddy` HTTPS + Auth)

`docker-compose.prod.yml` keeps PostgreSQL, Redis, FastAPI, and Next.js bound strictly to `127.0.0.1` and exposes only Caddy on ports `80`/`443`:

```bash
docker compose -f docker-compose.yml -f docker-compose.prod.yml up -d --build
```

Verify containers and database schema:

```bash
docker compose -f docker-compose.yml -f docker-compose.prod.yml ps
docker compose exec -T backend id
docker compose exec -T backend alembic current
curl -u admin:YOUR_PASSWORD https://<your-name>.duckdns.org/api/v1/ready
```

Open `https://<your-name>.duckdns.org` in your browser and sign in with your Basic Auth credentials.

---

## 5. Rate Limiting & Operational Notes

- **Rate Limiting:** Base `caddy:2-alpine` enforces authentication (`basic_auth`) and `100MB` body limits, but does **not** include an HTTP rate-limiter plugin by default. Add `fail2ban` on Caddy access logs, front the DuckDNS domain with Cloudflare Free proxy, or compile Caddy with `caddy-ratelimit` (`xcaddy`) if unauthenticated abuse/scraping becomes a risk.
- **Groq Quota:** Respect Groq free-tier RPM/TPM limits when uploading large batches; spreadsheets bypass LLM extraction (`0` tokens).
- **Backups:** Back up named Docker volumes (`pgdata` and `doc_storage`) regularly via `pg_dump` and tar snapshots within your Always Free storage budget.
