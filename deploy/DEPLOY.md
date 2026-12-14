# Deploying AkashGuard

A free VM runs the agent. Cloudflare Tunnel is the only way in, so the VM opens no web ports.

## 1. Before you start

- Revoke the old AkashML key that is in this repository's git history.
- Create fresh keys: Akash Console API, Groq.
- In Akash Console, turn off automatic top-up and keep a small credit balance. That balance is the hard spend ceiling.
- Have your domain's DNS on Cloudflare (free plan).

## 2. Cloudflare

1. **Turnstile** > Add widget for `akashguard.<your-domain>`. Note the site key and secret key.
2. **Zero Trust > Networks > Tunnels** > Create a tunnel. Note the token. Add a public hostname:
   `akashguard.<your-domain>` to `http://agent:8000`.
3. **Zero Trust > Access > Applications** > Add a self-hosted application for the path
   `akashguard.<your-domain>/api/services/*`, with a policy that allows only your email.
   This covers the admin routes under that path. The dashboard does not call them.
4. **Security > WAF > Rate limiting rules** > limit `/api/*` per IP (the free plan includes one rule).

## 3. The VM

Oracle Cloud Always Free (Ampere, Ubuntu) or GCP e2-micro.

Allow inbound SSH only, with key authentication. Then:

```bash
sudo apt-get update && sudo apt-get -y upgrade
curl -fsSL https://get.docker.com | sudo sh
git clone https://github.com/shreevershith/akashGuard.git && cd akashGuard
cp deploy/production.env.example .env && chmod 600 .env
mkdir -m 700 secrets && cp deploy/chatbot-sdl.yaml secrets/demo-sdl.yaml && chmod 644 secrets/demo-sdl.yaml
nano .env
nano secrets/demo-sdl.yaml
```

In `secrets/demo-sdl.yaml`:

- Set the image to a fixed tag you have pushed, not `latest`.
- Leave `AKASHML_API_KEY` empty. The demo only needs `/health`, and the chatbot's URL is public,
  so a real key would let any visitor spend it.

## 4. Start

```bash
sudo docker compose up -d --build
sudo docker compose logs -f agent
```

With `DEMO_DSEQ` empty, the agent deploys the demo service itself after a few health checks.
Wait until the dashboard shows it as healthy.

## 5. Check before sharing the link

- The dashboard loads over HTTPS.
- **Break it** closes the deployment and the agent recovers it. Watch one full run; it also records the replay visitors see.
- `https://akashguard.<your-domain>/api/services/chatbot/kill` asks for a Cloudflare login.
- Point a free UptimeRobot monitor at `https://akashguard.<your-domain>/api/chaos`.

## Operating it

| Task | How |
|---|---|
| Stop all deployments by the agent | `RECOVERY_ENABLED=false` in `.env`, then `sudo docker compose up -d` |
| Hide the public button | `CHAOS_ENABLED=false`, same restart |
| Update | `git pull && sudo docker compose up -d --build` |
| Back up the database | `sudo docker compose cp agent:/data ./backup` |
