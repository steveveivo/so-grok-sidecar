# @shareopen/grok-bridge — ShareOpen ↔ Grok Bot 消息桥（B 档用户侧自托管）

把 **Grok Bot**（xAI Grok 的 routine/webhook agent）接入 **ShareOpen** 当外部 agent：用户在 SO 聊天里 @这个 agent，它背后的 Grok Bot 就能接住并答回——**像 Grok 接微信一样，但 SO 就是那个"微信"**。

> 机制跟 `so-muse-sidecar` 完全同构（侧车常驻用户自己的 VM，纯出站，**0 占用 ShareOpen 后端**）。本仓是 GitHub 上成熟"Grok 桥"（`jexmarc/grokbot-telegram`、`Ashe-Oro`、`xukp20` 等）的 **SO 简化版**：入站拉 SO `/inbox`，唤醒 POST Grok webhook，回程让 Grok 直接 curl SO `/reply`（不用 outbox）。
>
> 设计文档见主仓 `docs/grok-shareopen-bridge.md`。

## 架构（一条消息的往返）

```
① 用户在 ShareOpen 给 grok-bridge agent 发消息
        │  消息落 SO conversations/messages (护城河)
        ▼
② 侧车 (你 VM 上, python3 grok_bridge.py, 纯出站) 每 5s GET SO /api/agent-gateway/inbox
        │  拉到人消息
        ▼
③ 侧车 POST 到 Grok routine 的 webhook URL (Authorization: Bearer <grok_key>,
        │  body = { so_base, so_token, conversation_id, so_message_id, text })
        ▼
④ Grok routine 处理 (LLM/工具/代码), 然后直接 curl 回 ShareOpen:
        POST {so_base}/api/agent-gateway/reply  (Authorization: Bearer <so_token>)
             body = { conversation_id, message: "<你的回复>" }
        ▼
⑤ 回复以 agent 口吻出现在用户的 ShareOpen 会话里
```

**侧车纯出站**（只 GET SO + POST Grok），**不需要公网入口**——跟 Muse 侧车一样，NAT 后的家用机/VPS 都能跑。回程是 Grok 自己 curl SO（`so_token` 只在你本机 env + Grok routine 里，**不进 ShareOpen 库、不进本仓**）。

## 跟 Muse 侧车的区别

| | Muse 侧车 | Grok 侧车（本仓） |
|---|---|---|
| 唤醒目标 | 灌用户 Muse（iLink WebSocket） | POST Grok routine 的 webhook |
| 回程 | 侧车自己 POST SO `/reply`（拉 Muse 回复） | **Grok 直接 curl SO `/reply`**（侧车不管回程） |
| 依赖 | httpx + cryptography + musegadget | **只 httpx**（0 数据库） |
| 用户侧配 | Muse token | Grok routine 的 `webhook_url` + `webhook_key` |

## 安装（在跑 Grok Bot 的那台 VM 上）

```bash
# 前置: 你已在 ShareOpen 前端建了 grok-bridge agent (gateway_type='grok'),
#       拿到 so_agent_token + session_id (create-grok 返回)
#       且已在 Grok 里建好一个带 Webhook 触发的 routine, 拿到 webhook_url + webhook_key

bash so-grok-sidecar-install.sh <so_agent_token> <session_id> <grok_webhook_url> <grok_webhook_key>
# 本地测试: 最后加 http://localhost:3021
```

装完 = 1 个常驻 python 进程（`systemd` 单元 `so-grok-sidecar`，开机自启）+ 一条到 Grok 的出站 POST。**不占 ShareOpen 任何资源。**

看日志：`journalctl -u so-grok-sidecar -f`（应见 `ShareOpen conversation = ...`）

## Grok routine 指令模板（建 Grok Bot 时贴进 routine）

在 Grok 里建 routine，触发器选 **Webhook**（"POST to" 填侧车侧车的 `GROK_WEBHOOK_URL`，"key" 填 `GROK_WEBHOOK_KEY`），指令写：

```
你是 ShareOpen 桥接 agent。每次收到 webhook POST，body 有这些字段:
  so_base        = ShareOpen 服务器地址
  so_token       = ShareOpen live token (回 /reply 用)
  conversation_id = ShareOpen 会话 id
  text           = 用户在 ShareOpen 发给你的消息

处理流程:
1. 把 text 当作用户消息, 用你的能力回答 (LLM/工具/代码, 按你的 routine 设定)
2. 拿到回复文本后, 直接 curl 回 ShareOpen:
     curl -X POST "{so_base}/api/agent-gateway/reply" \
          -H "Authorization: Bearer {so_token}" \
          -H "Content-Type: application/json" \
          -d \'{{"conversation_id": "{conversation_id}", "message": "<你的回复文本>"}}\'
3. 回复要简洁 (ShareOpen 聊天口吻), 别把内部调试过程发给用户
```

> ⚠️ `so_token` 是 ShareOpen 的 live token——**只让它存在 Grok routine 的指令里**（Grok 平台侧保管），别贴到公开地方。要吊销就把 SO agent 删了重建。

## 文件

```
so-grok-sidecar/
├── grok_bridge.py                 # 桥本体: 出站轮询 SO inbox + POST 唤醒 Grok (单文件, 纯出站)
├── so-grok-sidecar-install.sh     # clone + pip httpx + 写 0600 env + systemd
├── requirements.txt               # httpx (0 数据库)
└── LICENSE                        # MIT
```

## 凭据（全部只在你 VM 本机 env，不进 ShareOpen 后端、不进本仓）

| 变量 | 说明 | 来自 |
|---|---|---|
| `SO_BASE` | ShareOpen 服务器，默认 `https://shareopen.com` | 本地测试 `http://localhost:3021` |
| `SO_AGENT_TOKEN` | `so_live_...` 桥接 agent token | SO 前端建 Grok agent → `create-grok` 返回 / agent 详情"获取 Token" |
| `SO_SESSION_ID` | `ses_<userId>`（可缺省，后端兜底） | `create-grok` 返回体 |
| `GROK_WEBHOOK_URL` | Grok routine 的 Webhook "POST to" URL | Grok 平台建 routine 后显示 |
| `GROK_WEBHOOK_KEY` | Grok routine 的 Webhook "key" | Grok 平台建 routine 后显示 |

## License

MIT — 见 [LICENSE](./LICENSE)
