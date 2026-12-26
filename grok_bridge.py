#!/usr/bin/env python3
"""
@shareopen/grok-bridge — ShareOpen ↔ Grok Bot 消息桥（"翻译层"，B 档用户侧自托管）

设计: docs/grok-shareopen-bridge.md
  机制 = GitHub 成熟模式 (jexmarc/grokbot-telegram, Ashe-Oro 等) 的 SO 简化版:
    - 入站: SO GET /api/agent-gateway/inbox 长轮询 (复用 Muse 侧车骨架)
    - 唤醒: POST 到 Grok Bot 的 webhook routine (Authorization: Bearer <grok_key> + JSON body)
    - 回程: Grok Bot 处理完直接 curl SO POST /reply (带 so_live_token) — 不用 outbox, 侧车纯出站

运行 (用户 VM 上, NAT 后能跑, 0 公网入口):
  pip install httpx
  export SO_BASE=https://shareopen.com
  export SO_AGENT_TOKEN=***
  export SO_SESSION_ID=ses_<userId>          # 可缺省, 后端兜底
  export GROK_WEBHOOK_URL=https://...        # Grok routine 的 Webhook 段 "POST to"
  export GROK_WEBHOOK_KEY=***               # Grok routine 的 Webhook 段 "key"
  python3 grok_bridge.py

凭据全部只在本机 env (0600), 不进 ShareOpen 后端、不进仓库。
"""
import asyncio
import json
import logging
import os
import sys
import time
from typing import Any, Dict, List, Optional

import httpx

# ── 配置 (全从 env, 跟 Muse 侧车同构) ──────────────────────────────
SO_BASE = os.environ.get("SO_BASE", "https://shareopen.com")
SO_TOKEN = os.getenv("SO_AGENT_TOKEN")          # so_live_...
SO_SESSION = os.environ.get("SO_SESSION_ID")    # ses_<userId> (可缺省, 后端兜底)
GROK_WEBHOOK_URL = os.environ.get("GROK_WEBHOOK_URL")   # Grok routine webhook "POST to"
GROK_WEBHOOK_KEY = os.environ.get("GROK_WEBHOOK_KEY")    # Grok routine webhook "key"

INBOX_LIMIT = 20
POLL_INTERVAL_S = 5.0
# 幂等: 已唤醒过的 ShareOpen 消息 id (防重复唤醒 Grok)
SEEN = set()

log = logging.getLogger("so-grok-bridge")


def so_headers() -> Dict[str, str]:
    return {"Authorization": f"Bearer {SO_TOKEN}", "Content-Type": "application/json"}


async def so_get_inbox(client: httpx.AsyncClient, conversation_id: str) -> List[Dict[str, Any]]:
    """出站拉 SO inbox (复用 Muse 侧车 shareopen_muse_bridge.py L63-71 骨架)."""
    r = await client.get(
        f"{SO_BASE}/api/agent-gateway/inbox",
        params={"conversation_id": conversation_id, "limit": INBOX_LIMIT},
        headers=so_headers(),
        timeout=30,
    )
    r.raise_for_status()
    return r.json().get("messages", [])


async def grok_wake(client: httpx.AsyncClient, conversation_id: str, so_msg_id: str, text: str,
                    webhook_url: Optional[str] = None) -> None:
    """唤醒 Grok routine: POST Grok webhook, body 带 SO 凭据 + 会话 + 人消息.

    Grok 收到后按 routine 指令处理, 回复时 curl SO /reply (带 so_live_token), 不走 outbox。
    """
    url = webhook_url or GROK_WEBHOOK_URL
    if not url:
        log.error("GROK_WEBHOOK_URL 未设 — 不能唤醒 Grok")
        return
    payload = {
        # Grok routine 拿这些字段回 SO (见 README 的 routine 指令模板)
        "so_base": SO_BASE,
        "so_token": SO_TOKEN,             # Grok 回 SO /reply 用 (只在本机 env + Grok routine, 不进 SO 库)
        "conversation_id": conversation_id,
        "so_message_id": so_msg_id,       # Grok 回 /reply 时可带上做幂等关联 (可选)
        "text": text,                     # 用户在 SO 发的消息
    }
    r = await client.post(
        url,
        json=payload,
        headers={
            "Authorization": f"Bearer {GROK_WEBHOOK_KEY}",
            "Content-Type": "application/json",
        },
        timeout=30,
    )
    # 200 = Grok 接受并开跑 (不代表回完, 回程是 Grok 自己 curl SO /reply)
    if r.status_code == 200:
        log.info("Grok woke (so_msg=%s) — 等 Grok 回 SO /reply", so_msg_id)
    else:
        log.warning("Grok webhook %s: %s", r.status_code, r.text[:200])


async def main() -> None:
    missing = [k for k, v in {
        "SO_AGENT_TOKEN": SO_TOKEN,
        "GROK_WEBHOOK_URL": GROK_WEBHOOK_URL,
        "GROK_WEBHOOK_KEY": GROK_WEBHOOK_KEY,
    }.items() if not v]
    if missing:
        log.error("missing env: %s", ", ".join(missing))
        sys.exit(1)

    # 找 ShareOpen 会话 (grok-bridge agent 的会话, 复用 Muse 侧车 L104-114 逻辑)
    conv = os.environ.get("SO_CONVERSATION_ID")
    if not conv:
        r = httpx.get(f"{SO_BASE}/api/agent-gateway/conversations",
                      headers=so_headers(), timeout=30)
        convs = r.json().get("conversations", [])
        if not convs:
            log.error("no conversation for this grok-bridge agent yet — send it a msg first")
            sys.exit(1)
        conv = convs[0]["id"]
    log.info("ShareOpen conversation = %s", conv)

    async with httpx.AsyncClient() as client:
        while True:
            try:
                msgs = await so_get_inbox(client, conv)
                for m in msgs:
                    mid = m.get("id")
                    if not mid or mid in SEEN:
                        continue
                    SEEN.add(mid)
                    text = m.get("content") or ""
                    if not text.strip():
                        continue
                    log.info("ShareOpen→Grok msg %s: %s", mid, text[:60])
                    await grok_wake(client, conv, mid, text)
            except httpx.HTTPError as e:
                log.warning("ShareOpen HTTP err: %s", e)
            except Exception as e:  # noqa: BLE001
                log.warning("poll err: %s", e)
            await asyncio.sleep(POLL_INTERVAL_S)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
