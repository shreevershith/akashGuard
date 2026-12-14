# Deploying AkashGuard

A small VM runs the agent. Cloudflare Tunnel is the only way in, so the VM opens no web ports.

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

Any small Ubuntu VM works. Production uses a DigitalOcean droplet with 1 vCPU and 512 MB ($4 a month).
Oracle Cloud Always Free is an option when it has capacity.

Allow inbound SSH only, with key authentication and password login disabled. Then:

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
- For a chatbot that replies, set `AKASHML_API_KEY` to a Groq key used by nothing else, with
  `AKASHML_BASE_URL=https://api.groq.com/openai/v1` and `AKASHML_MODEL=openai/gpt-oss-20b`.
  The hosting provider can read this key. Leave it empty if you do not need replies; the demo only needs `/health`.

## 4. Start

```bash
sudo docker compose up -d --build
sudo docker compose logs -f agent
```

With `DEMO_DSEQ` empty, the agent deploys the demo service itself after a few health checks.
Wait until the dashboard shows it as healthy.

### VMs with less than 1 GB of memory

The image cannot be built on a 512 MB VM. Add swap, install `docker.io` and `docker-compose-v2`,
build on your own machine and copy the image over:

```bash
docker compose build agent
docker save ghcr.io/shreevershith/akashguard-agent:local | gzip | ssh root@SERVER 'gunzip | docker load'
ssh root@SERVER 'cd akashGuard && docker compose up -d --no-build'
```

Do not leave a second copy of the stack running elsewhere: two agents would manage the same Akash account.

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
| Update (1 GB or more) | `git pull && sudo docker compose up -d --build` |
| Update (512 MB) | Build elsewhere and copy the image, as above |
| Change the demo SDL | Edit `secrets/demo-sdl.yaml`. The stored copy is only written on first registration, so update it in the database before the next redeploy |
| Back up the database | `sudo docker compose cp agent:/data ./backup` |
