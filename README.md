# homework-agent

claude.formosa AI meetup（2026-12-16）的現場 demo：「天天請假人資長」。

現場的人透過 LINE 官方帳號送請假信，本機的 `claude -p` agent 審核後回覆一則 LINE 訊息，大螢幕即時顯示審核過程、結果、排行榜和本週請假行事曆。結束時產生 PDF 報告。

## 快速開始

```
uv sync
cp .env.example .env    # 填入 LINE_CHANNEL_SECRET、LINE_CHANNEL_ACCESS_TOKEN
uv run homework-agent --tunnel-config ~/.cloudflared/homework-agent.yml --reset
```

啟動後終端機會顯示：

```
Dashboard:   http://localhost:8010/
Remote view: https://leave.ars-voting.site/
Webhook URL: https://leave.ars-voting.site/webhook
```

- Agent 會自己啟動 Cloudflare tunnel，按 Ctrl+C 結束時一起關掉。
- 投影用本機的 Dashboard 網址，或在另一台電腦開 Remote view 網址。
- 按 Ctrl+C：等審核中的請假信處理完，寫出 PDF 報告到 `reports/`，關閉 tunnel。

| 參數 | 作用 |
|---|---|
| `--tunnel-config` | Cloudflare tunnel 的 YAML 設定檔路徑（必填） |
| `--reset` | 啟動前清掉所有紀錄 |
| `--simulator` | 畫面上出現模擬輸入框，不用手機也能送請假信。從 Remote view 網址也能用，對外投影時不要加 |

## 資料與重設

不加 `--reset` 時，重新啟動會保留所有紀錄：

- 已准假的理由仍算被用過，別人不能再用。
- 已准假的人仍不能再請。
- 畫面會載入全部歷史紀錄。
- 每次 Ctrl+C 產生的 PDF 都包含上次重設以來的全部紀錄，最後一份最完整。

活動開始前用 `--reset` 啟動一次。活動中需要重開時不要加 `--reset`。

## 改變 Agent 的行為

Agent 的行為只由兩份文件決定：

| 文件 | 內容 |
|---|---|
| `prompts/system.md` | 角色、審核步驟、行事曆標記規則、回覆的語氣和長度 |
| `docs/scoring.md` | 准駁的判斷順序、各項標準、評分方式、評分理由與總評 |

修改後按 Ctrl+C 停止，再重新啟動（不加 `--reset`）。下一封請假信就會照新的內容審核。兩份文件在啟動時讀取一次，執行中修改不會生效。

以下要改程式，改文件沒有用：

- 三項分數、每項 1 到 10 分（`src/homework_agent/tools.py`）
- 六種駁回類型的名稱（`src/homework_agent/tools.py`）
- 每個帳號只能准假一次（`src/homework_agent/tools.py`）
- 回覆第一行「{名}，准假／駁回」、分數區塊、貼圖或圖片的回覆、審核失敗的道歉訊息（`src/homework_agent/messages.py`）

其他 `.md` 文件 agent 都不會讀。

### 現場示範：換掉人資長的口吻

例如把人資長換成小屁孩，要改三個地方：

| 文件 | 位置 | 改成 |
|---|---|---|
| `prompts/system.md` | 第 3 行「你是「天天請假人資長」，嚴格但有幽默感。」 | 你是「天天請假小屁孩」…… |
| `prompts/system.md` | 第 30 行「用人資長的口吻」 | 用小屁孩的口吻 |
| `docs/scoring.md` | 3.4 節「以人資長的口吻對這封請假信下結論」 | 以小屁孩的口吻…… |

只改第 30 行的話，總評可能還是人資長的語氣。

步驟：

1. 改好三個地方，存檔。
2. 請現場的人先暫停送信。
3. 在 agent 的終端機按 Ctrl+C，等出現 `Stopped.`。
4. 重新啟動，不加 `--reset`。
5. 終端機出現 Dashboard 網址後，請大家繼續送信。

重新啟動約需 5 秒。這段時間送出的請假信會遺失，不會補送。畫面會自動重連，已經在畫面上的卡片維持原本的語氣，新的請假信會用新的語氣回覆。

示範結束後把三個地方改回來，再重新啟動一次。活動前先演練一次。

## 文件

| 文件 | 內容 |
|---|---|
| [docs/operation.md](docs/operation.md) | 操作手冊：啟動、重設、畫面說明、出問題時、演練清單 |
| [docs/line-oa-setup.md](docs/line-oa-setup.md) | 建立 LINE 官方帳號 |
| [docs/line-integration.md](docs/line-integration.md) | 串接 LINE 官方帳號與 agent |
| [docs/requirements.md](docs/requirements.md) | 原始需求 |
| [docs/specifications.md](docs/specifications.md) | 系統規格 |
| [docs/scoring.md](docs/scoring.md) | 評分標準（agent 會讀） |

## 開發

```
uv run pytest -q
```

LINE channel secret、access token 和 Cloudflare tunnel 憑證不能 commit，放在 `.env`（已列入 `.gitignore`）或 repo 以外的地方。
