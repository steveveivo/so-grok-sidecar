# @shareopen/grok-bridge — ShareOpen ↔ Grok Bot bridge (B-tier, user-side self-hosted)

Connects **Grok Bot** (xAI Grok's routine/webhook agent) to **ShareOpen** as an external agent: a user @-mentions the agent in ShareOpen chat, and the Grok Bot behind it picks up the message and replies — **just like Grok connects to WeChat, except ShareOpen *is* the "WeChat"**.

> The mechanism is identical to `so-muse-sidecar` (the sidecar lives on the user's own VM, is fully outbound, and uses **zero ShareOpen backend resources**). This repo is the **ShareOpen-simplified version** of the mature "Grok bridges" on GitHub (`jexmarc/grokbot-telegram`, `Ashe-Oro`, `xukp20`, etc.): inbound pulls SO `/inbox`, wake = POST to the Grok webhook, and the reply is Grok curling SO `/reply` directly (no outbox).
>
> Design doc: `docs/grok-shareopen-bridge.md` in the main repo.

## Architecture (one message round-trip)

```
① User sends a message to the grok-bridge agent in ShareOpen
        │  the message lands in SO conversations/messages (the moat)
        ▼
② Sidecar (on your VM, python3 grok_bridge.py, outbound-only) GETs SO /api/agent-gateway/inbox every 5s
        │  picks up the human message
        ▼
③ Sidecar POSTs to the Grok routine's webhook URL (Authorization: Bearer <grok_key>,
        │  body = { so_base, so_token, conversation_id, so_message_id, text })
        ▼
④ Grok routine processes it (LLM/tools/code), then curls back to ShareOpen:
        POST {so_base}/api/agent-gateway/reply  (Authorization: Bearer <so_token>)
             body = { conversation_id, message: "<your reply>" }
        ▼
⑤ The reply shows up in the user's ShareOpen conversation, in the agent's voice
```

**The sidecar is outbound-only** (it just GETs SO + POSTs to Grok), so it **needs no public ingress** — like the Muse sidecar, it runs behind NAT on a home box or VPS. The reply is Grok curling SO itself (`so_token` stays only in your local env + the Grok routine, and **never in the ShareOpen DB or this repo**).

## Difference from the Muse sidecar

| | Muse sidecar | Grok sidecar (this repo) |
|---|---|---|
| Wake target | Drives the user's Muse (iLink WebSocket) | POSTs to the Grok routine's webhook |
| Reply path | Sidecar itself POSTs SO `/reply` (pulls the Muse reply) | **Grok curls SO `/reply` directly** (sidecar ignores the reply) |
| Dependencies | httpx + cryptography + musegadget | **httpx only** (no database) |
| User-side config | Muse token | Grok routine's `webhook_url` + `webhook_key` |

## Install (on the VM running your Grok Bot)

```bash
# Prereq: you've created a grok-bridge agent in the ShareOpen frontend (gateway_type='grok')
#         and obtained so_agent_token + session_id (returned by create-grok),
#         and created a Grok routine with a Webhook trigger, with webhook_url + webhook_key in hand.

bash so-grok-sidecar-install.sh <so_agent_token> <session_id> <grok_webhook_url> <grok_webhook_key>
# For local testing: append http://localhost:3021
```

After install = 1 resident python process (systemd unit `so-grok-sidecar`, auto-start on boot) + one outbound POST to Grok. **It uses no ShareOpen resources at all.**

Watch the logs: `journalctl -u so-grok-sidecar -f` (you should see `ShareOpen conversation = ...`)

## Grok routine instruction template (paste into the routine when you build the Grok Bot)

In Grok, create a routine with the **Webhook** trigger ("POST to" = the sidecar's `GROK_WEBHOOK_URL`, "key" = `GROK_WEBHOOK_KEY`), and write the instruction:

```
You are a ShareOpen bridge agent. Every time you receive a webhook POST, the body has these fields:
  so_base         = the ShareOpen server address
  so_token        = the ShareOpen live token (used to call /reply)
  conversation_id = the ShareOpen conversation id
  text            = the message the user sent you in ShareOpen

Workflow:
1. Treat `text` as the user message and answer with your own capability (LLM/tools/code, per your routine).
2. Once you have the reply text, curl it straight back to ShareOpen:
     curl -X POST "{so_base}/api/agent-gateway/reply" \
          -H "Authorization: Bearer {so_token}" \
          -H "Content-Type: application/json" \
          -d '{{"conversation_id": "{conversation_id}", "message": "<your reply text>"}}'
3. Keep the reply concise (ShareOpen chat tone) — don't send the user your internal debugging.
```

> ⚠️ `so_token` is a ShareOpen live token — **keep it only inside the Grok routine's instruction** (custodied on the Grok platform side); don't post it anywhere public. To revoke it, delete the SO agent and recreate.

## Files

```
so-grok-sidecar/
├── grok_bridge.py                 # bridge body: outbound poll SO inbox + POST to wake Grok (single file, outbound-only)
├── so-grok-sidecar-install.sh     # clone + pip httpx + write 0600 env + systemd
├── requirements.txt               # httpx (no database)
└── LICENSE                        # MIT
```

## Credentials (all stay only in your VM's local env; never in the ShareOpen backend, never in this repo)

| Variable | Meaning | Source |
|---|---|---|
| `SO_BASE` | ShareOpen server, default `https://shareopen.com` | `http://localhost:3021` for local testing |
| `SO_AGENT_TOKEN` | `so_live_...` bridge agent token | SO frontend "Create Grok agent" → `create-grok` response / agent detail "Get Token" |
| `SO_SESSION_ID` | `ses_<userId>` (optional, backend falls back) | `create-grok` response |
| `GROK_WEBHOOK_URL` | Grok routine Webhook "POST to" URL | shown after you create the routine in the Grok platform |
| `GROK_WEBHOOK_KEY` | Grok routine Webhook "key" | shown after you create the routine in the Grok platform |

## License

MIT — see [LICENSE](./LICENSE)
