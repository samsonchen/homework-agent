# 請假 Agent 系統規格

本文件補充 [requirements.md](./requirements.md)，記錄實作前已確定的細節與決策。評分與准駁的判斷標準另見 [scoring.md](./scoring.md)。

## 1. 範圍與優先順序

活動是 2026-12-16，開發時間只有一天，依下列順序實作：

1. 必要：LINE 收發、Agent 判斷、理由不重複、同帳號只准一次、大螢幕即時畫面、自動啟動 Cloudflare Named Tunnel、資料重設、三份文件。
2. 次要：結束時產生 PDF 報告。
3. 有時間才做：排行榜、畫面美化。

## 2. 系統架構

本機只跑一個 Python 程式（FastAPI），負責：

- 接收 LINE webhook
- 提供大螢幕 dashboard（SSE 即時推送）
- 提供 Agent 用的 MCP 工具（同一個 process 內的 HTTP endpoint）
- 啟動與關閉 `cloudflared`
- 每收到一則請假訊息，啟動一個 `claude -p` 子程序當 Agent

```
LINE 使用者 → LINE Platform → Cloudflare Named Tunnel → 本機 FastAPI
                                                          ├─ claude -p（每則訊息一個）
                                                          │    └─ 呼叫 MCP 工具 → 同一個 FastAPI
                                                          ├─ dashboard（SSE）→ 投影
                                                          └─ LINE reply / push
```

決策：

- Agent 用本機的 `claude -p`，不用 Anthropic SDK。這是示範用的 Agent，不是後端服務。實測最小呼叫（Sonnet 5.5、隔離設定）約 2.5 秒，用 Claude 訂閱登入，不需要 API key。
- 考慮過 `--bare`（啟動更快），沒選，因為它只吃 `ANTHROPIC_API_KEY`，不讀訂閱登入。
- MCP 工具放在同一個 FastAPI process，不另外安裝或啟動第二個程式。工具和 webhook 共用記憶體狀態與鎖，處理理由重複比較簡單。

## 3. 啟動方式與設定

### 3.1 指令

```
uv run homework-agent --tunnel-config ~/.cloudflared/<name>.yml [--reset] [--simulator]
```

| 參數 | 說明 |
|---|---|
| `--tunnel-config` | 必填。Cloudflare Named Tunnel 的 YML 設定檔 |
| `--reset` | 啟動時刪除 `data/state.json` 與 `data/events.jsonl` |
| `--simulator` | 在 dashboard 開啟模擬輸入框，不經 LINE 直接送訊息給 Agent |

### 3.2 `.env`

`.env` 不進 git（已在 `.gitignore`）。repo 內提供 `.env.example`。

| 變數 | 預設 | 說明 |
|---|---|---|
| `LINE_CHANNEL_SECRET` | 無，必填 | 驗證 webhook 簽章 |
| `LINE_CHANNEL_ACCESS_TOKEN` | 無，必填 | 呼叫 reply、push、profile API |
| `CLAUDE_MODEL` | `claude-sonnet-5-5` | 可改成 `claude-opus-5-5` |
| `MAX_CONCURRENCY` | `10` | 同時執行的 `claude -p` 上限 |
| `REPLY_DEADLINE_SECONDS` | `50` | 超過就改用 push |
| `AGENT_TIMEOUT_SECONDS` | `120` | 超過就強制結束 Agent |
| `OA_QR_IMAGE` | 無 | OA 加好友 QR code 圖檔路徑，顯示在大螢幕。本 OA 的圖檔在 `assets/oa-qr.png` |
| `OA_ID` | 無 | OA 的 ID，顯示在大螢幕。本 OA 為 `@289imqry` |

### 3.3 啟動檢查

任一項失敗就印出原因並結束：

- `.env` 必填變數存在
- `claude` 與 `cloudflared` 在 PATH 上
- Tunnel YML 可解析，且 `ingress` 中有指向本機的 `service`（例如 `http://localhost:8000`）

本機 port 取自 YML 的 `ingress` service。程式以 `cloudflared tunnel --config <yml> run` 啟動 tunnel，結束時一併關閉。啟動後印出 webhook URL（`https://<ingress hostname>/webhook`），方便貼到 LINE Developers Console。

## 4. 訊息處理流程

### 4.1 收到 webhook

1. 驗證 `X-Line-Signature`，不符就回 400。
2. 立刻回 200 給 LINE，之後的處理都是非同步。
3. 以 `webhookEventId` 去重，避免 LINE 重送造成重複處理。
4. 依事件類型處理：

| 事件 | 處理 |
|---|---|
| 文字訊息 | 進入 4.2 |
| 貼圖、圖片等非文字訊息 | 回一則固定文字「請用文字送出請假信」，不啟動 Agent |
| follow（加好友） | 不回覆。規則放在 OA Manager 的加入好友歡迎訊息 |
| 其他 | 忽略 |

### 4.2 文字訊息

1. 用 profile API 取得 LINE 顯示名稱。
2. 如果這個使用者已有一則訊息在處理中，新的訊息不回覆，只在 dashboard 標示「已忽略」。
3. 建立一筆 submission，記錄收到時間、reply token、使用者 ID、顯示名稱、原文，開始計時。
4. 排入佇列，最多 `MAX_CONCURRENCY` 個 Agent 同時執行，其餘依到達順序等待。
5. Agent 結束後送出唯一一則訊息（見 4.3）。

已准假的使用者再送訊息，一樣交給 Agent 處理。Agent 透過 `get_user_status` 發現已准假後駁回。考慮過由程式直接擋掉、不經 Agent，沒選，因為 requirements 寫的是由 Agent 回覆拒絕，而且這也是展示 Agent 使用工具的機會。

被駁回的使用者可以無限次重新送出，每次送出各回一則。

### 4.3 回覆規則

每則請假訊息只送出一則訊息：

- 從收到訊息起算 `REPLY_DEADLINE_SECONDS` 內 Agent 完成：用 reply API 回覆。
- 超過期限：Agent 繼續執行，完成後用 push API 送一次。push 失敗就記錄並顯示在 dashboard，不重試。
- Agent 超過 `AGENT_TIMEOUT_SECONDS`、程式錯誤，或結束時沒有呼叫 `approve_leave` 或 `reject_leave`：送一則固定道歉訊息請使用者再送一次（一樣依期限選 reply 或 push），本次不算准假。

OA 為輕用量方案（@289imqry）：每月免費訊息 200 則，不能加購。依 LINE Messaging API 官方定價說明，reply 不計入則數，push 計入。reply token 約在一分鐘內有效。現場約 30 人，最壞情況全部走 push 也在額度內；超過 200 則後 push 會失敗，依規則記錄為 `message_failed`。

### 4.4 回覆訊息格式

由程式組合，Agent 只提供內文：

```
{顯示名稱}，{准假｜駁回}

{Agent 撰寫的內文}

（准假時附上）
合理性 {n}/10｜說服力 {n}/10｜創新性 {n}/10
總分 {n}/30
總評：{總評}
```

- 第一行一定有顯示名稱。
- Agent 內文控制在約 300 字以內，程式在 1000 字截斷。
- Agent 扮演嚴格但有幽默感的人資長。

## 5. Agent

### 5.1 `claude -p` 呼叫方式

```
claude -p "<submission 內容>" \
  --model "$CLAUDE_MODEL" \
  --system-prompt-file prompts/system.md \
  --mcp-config <本次執行的 mcp 設定檔> --strict-mcp-config \
  --setting-sources "" \
  --tools "" \
  --allowedTools "mcp__leave__*" \
  --no-session-persistence \
  --output-format stream-json --verbose
```

- 隔離設定：不讀 repo 的 CLAUDE.md、使用者的 plugins 與 hooks，關掉所有內建工具，只允許本系統的 MCP 工具。
- 每次執行產生一個暫時的 MCP 設定檔，HTTP header 帶 `X-Run-Id`。工具依 run ID 找到對應的 submission 與使用者，Agent 無法替別人准假。
- System prompt 由人資長角色設定加上 [scoring.md](./scoring.md) 的內容組成。
- `stream-json` 輸出的每個工具呼叫即時轉送到 dashboard。

### 5.2 MCP 工具

| 工具 | 輸入 | 回傳 |
|---|---|---|
| `get_user_status` | 無 | 顯示名稱、是否已准假、已准假的理由、本次之前的送出次數 |
| `list_approved_reasons` | 無 | 所有已准假理由（類別、細節、准假者顯示名稱）。同時記下本次執行看到的版本 |
| `approve_leave` | 請假時間、時長、理由類別、理由細節、三項分數、評分理由、總評、回覆內文、`days`（行事曆上的星期，見 5.4）、`rechecked_against`（選填） | `ok`、`conflict`（附上新增的理由）、`already_approved` |
| `reject_leave` | 駁回類型、駁回原因、回覆內文 | `ok` |

駁回類型：`missing_info`、`too_vague`、`not_logical`、`not_funny`、`duplicate`、`already_approved`。

Agent 必須以 `approve_leave`（回傳 `ok`）或 `reject_leave` 結束，兩者只能成功一次。

### 5.3 理由不重複的處理

多則訊息平行判斷，准假時才鎖定寫入：

1. Agent 先呼叫 `list_approved_reasons`，系統記下當時的版本。
2. Agent 呼叫 `approve_leave` 時，系統在鎖內檢查：從步驟 1 之後是否有新的准假理由。
3. 沒有：寫入，回 `ok`。
4. 有：不寫入，回 `conflict` 並列出新理由。Agent 判斷是否重複，重複就改呼叫 `reject_leave`（類型 `duplicate`），不重複就帶 `rechecked_against` 再呼叫一次 `approve_leave`。
5. 同一次執行最多呼叫 `approve_leave` 六次，第六次仍 `conflict` 就由系統駁回。原本定為三次，模擬測試時四人同時送出就有人因為一直撞到別人剛准的理由而被駁回，所以放寬到六次；每次 `conflict` 只回傳上次檢查之後新增的理由，重新比對很快。

dashboard 會顯示 conflict，觀眾可以看到 Agent 重新檢查。

考慮過一次只跑一個 Agent，沒選，因為 30 人同時送出時後面的人一定超過一分鐘，全部變成 push。

### 5.4 一週行事曆的排法

大螢幕有一張星期一到星期日的行事曆，標出每個准假的人。請假時間多半是自由文字，甚至是虛構的，所以由 Agent 決定排在哪幾天：

- `approve_leave` 必填 `days`，值為 `mon` `tue` `wed` `thu` `fri` `sat` `sun` 中的一個或多個。空的或不在清單內就回 `error`。系統去掉重複，依星期一到星期日排序後存入。
- 使用者訊息會附上收到時是星期幾，讓 Agent 換算「明天」「後天」。
- 指定星期幾就用那天；指定日期就換算成星期幾；請多天就從開始那天連續排，過了星期日接回星期一，最多七天；虛構時間有提到星期幾就用它，沒有就由 Agent 挑最貼近或最好笑的一天。
- 行事曆只用來顯示，不影響准駁。考慮過「某天請假人數太多就駁回」，沒選，因為會多一條判斷規則，改變活動前已定案的評分標準。
- 舊的 `state.json` 沒有 `days` 欄位時視為空清單，不會出錯。

## 6. 資料

| 檔案 | 內容 | 用途 |
|---|---|---|
| `data/state.json` | 已准假使用者、已准假理由清單、版本號 | 判斷重複與已准假。刪除此檔即重設 |
| `data/events.jsonl` | 每筆 submission、工具呼叫、結果、送出方式（reply 或 push） | dashboard 重新整理時重播，產生 PDF |

`data/` 不進 git。寫入 `state.json` 時先寫暫存檔再更名，避免程式中斷時檔案損毀。

## 7. 大螢幕 Dashboard

- 網址：`http://localhost:<port>/`，以 SSE 接收即時事件，Agent 執行中自動更新。
- 版面以 1920×1080 投影為準，深色背景、大字。
- 固定區（常駐）：
  - 如何參加：OA QR code 與 ID、請假信必須包含的三項（什麼時候、請多久、原因）、要好笑且合邏輯、每人只能准一次
  - 統計：送出數、准假數、駁回數、push 數
  - 排行榜：准假者依總分排序
- 一週行事曆：在動態區上方，星期一到星期日七欄。每欄列出當天請假的人的顯示名稱，最多顯示 6 個，其餘顯示「還有 N 人」；欄位標題顯示當天請假人數。今天那一欄加上標示。新准假的名字出現時有一個短暫的進場動畫。
- 動態區：每則 submission 一張卡片，依時間排序，顯示
  - 顯示名稱、原文、收到時間
  - Agent 的工具呼叫步驟（即時出現）
  - 准假或駁回、駁回原因
  - 三項分數、總分、評分理由、總評
  - 送出方式（reply 或 push）與耗時
- 公開顯示所有內容，不做過濾或遮蔽。
- `--simulator` 開啟時，畫面角落有輸入框（顯示名稱、請假信），送出後走同一套 Agent 流程，結果只顯示在 dashboard。模擬使用者 ID 為 `sim-<顯示名稱>`。

## 8. 結束與 PDF 報告

按 Ctrl+C 後：

1. 不再受理新的請假信（webhook 仍回 200，但新訊息不處理）。
2. 等待執行中與排隊中的 Agent 結束，最多 `AGENT_TIMEOUT_SECONDS`，逾時強制結束。這段期間 web server 與 MCP 端點繼續運作，dashboard 也繼續更新。
3. 關閉 web server。
4. 如果有任何 submission，產生 `reports/請假報告-YYYYMMDD-HHMM.pdf`。產生失敗只記錄錯誤，不影響後續步驟。
5. 關閉 `cloudflared`。

細節：

- `claude -p` 與 `cloudflared` 在獨立的 process session 中執行，終端機的 Ctrl+C 不會直接把它們關掉，由程式在上述步驟中處理。
- 停止期間再按 Ctrl+C 只會顯示「Still stopping, please wait...」，不會中斷報告產生。
- PDF 表格每格最多 300 字，超過以「…」截斷，避免超長請假信讓排版失敗。

PDF 使用系統字型 STHeiti，內容：

- 統計：送出數、准假數、駁回數、push 數
- 排行榜
- 每則准假：顯示名稱、原文、請假時間、時長、行事曆上的星期、理由、三項分數、總分、評分理由、總評
- 每則駁回：顯示名稱、原文、駁回原因

`reports/` 不進 git。

## 9. 文件

以繁體中文撰寫：

| 檔案 | 內容 |
|---|---|
| `docs/line-oa-setup.md` | 新開 LINE OA、設定加入好友歡迎訊息（請假規則）、關閉自動回應 |
| `docs/line-integration.md` | 開啟 Messaging API、取得 channel secret 與 access token、設定 webhook URL、關閉 webhook 重送 |
| `docs/operation.md` | 安裝、`.env` 設定、啟動、資料重設、活動前演練清單 |

## 10. 本次活動的 Tunnel

- Tunnel 名稱 `homework-agent`，hostname `leave.ars-voting.site`，本機 port 8010。
- 設定檔 `~/.cloudflared/homework-agent.yml`，credentials 也在 `~/.cloudflared/`。兩者都不放進 repo，`.gitignore` 也擋掉常見的 tunnel 設定檔名。
- LINE webhook URL：`https://leave.ars-voting.site/webhook`。
