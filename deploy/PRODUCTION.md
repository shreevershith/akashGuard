# Production record

How AkashGuard was taken from a hackathon project to a public demo, and what is running now.
State as of December 2026. For setup steps, see [DEPLOY.md](DEPLOY.md).

## What is running

| Part | Choice |
|---|---|
| Public address | https://akashguard.shreevershith.com |
| Host | DigitalOcean droplet, New York, 1 vCPU, 512 MB plus 1 GB swap, Ubuntu 24.04 |
| Containers | `agent` and `tunnel` (`cloudflared`), from `docker-compose.yml` |
| Demo service | The chatbot, deployed on Akash, image `darkdockerjoker/akashguard-chatbot:limited-1` |
| Diagnosis model | Groq `openai/gpt-oss-120b` |
| Chatbot model | Groq `openai/gpt-oss-20b`, with its own API key |
| Database | SQLite in the `akashguard-data` Docker volume |
| Alerts | Telegram, problems only |
| Cost | $4 a month for the droplet, about $1 a month of Akash credit for the chatbot |

## What was added

**Public demo**
- A **Break it** button that closes the real Akash deployment, with live recovery events.
- Cloudflare Turnstile, a 30 minute cooldown, one run per visitor per day and six per day in total.
- A replay of the last successful run.

**Safety**
- Daily redeploy caps (10 in total, 8 per service) and a kill switch.
- Admin routes need a token and sit behind Cloudflare Access.
- API docs and simulated failures are off by default, and the services API does not return the SDL.
- The container is read-only, runs unprivileged and publishes no port.
- The server accepts SSH with keys only.
- The public chatbot limits messages per minute, per day and by length.

**Dashboard**
- A one-line explanation and a source link, the pipeline inside the demo card, and a single stats row.

**Operations**
- Tests with pytest, and GitHub Actions for tests and the agent image.
- Telegram reports only failed or skipped recoveries and LLM errors, at most once an hour.

## Hosting decisions

| Option | Outcome |
|---|---|
| Vercel | Not suitable: the agent is a long-running process with a local database |
| Oracle Cloud Always Free | No capacity for the free ARM shape |
| Own PC with Cloudflare Tunnel | Worked, but the demo depended on the PC being on |
| DigitalOcean | In use |

## Problems found and fixed

| Problem | Fix |
|---|---|
| Every diagnosis failed with a 404 because Groq had retired `llama-3.3-70b-versatile` | Moved to `openai/gpt-oss-120b` with a larger token limit |
| The dashboard said "Cheapest Bid Selected", but the bid is chosen at random from the cheapest few | Label changed to "Bid Selected" |
| Telegram was silent when recovery failed, and noisy when it worked | Problem-only alerts |
| The chatbot could not reply without a model key | Separate key, with limits in the chatbot |

## Verified

- A public **Break it** run recovered on the production server.
- On first deployment, recovery took 34.5 seconds; a public run took about 53 seconds from the first failed check.
- The admin route asks for a Cloudflare login.

## Known limits

- Telegram alerts are sent by the server itself. If the server is down, nothing is sent. An outside uptime monitor would cover this.
- The problem alert has a unit test but has not been triggered by a real failure.
- The demo stops when the Akash credit runs out.
- The database is not backed up automatically.
- Uptime figures include the failed checks from the first setup.
- The optional screenshot check cannot start a browser in the agent image and falls back to fetching the page.
- Chatbot limits are held in memory and reset on redeploy. The hosting provider can read the chatbot's key.
