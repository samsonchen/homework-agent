# LINE OA 與 Agent 串接步驟

開始前請先完成 [line-oa-setup.md](./line-oa-setup.md)。

完成本文件後，使用者傳給 OA 的訊息會經由 Cloudflare Named Tunnel 送到本機的 Agent，Agent 的結果會回覆給使用者。

LINE 的後台畫面會改版，按鈕名稱可能和下面不完全一樣，找意思相近的即可。

## 1. 啟用 Messaging API

1. 開啟 LINE Official Account Manager：<https://manager.line.biz/>，進入你的 OA。
2. 點右上角「設定」→ 左側「Messaging API」。
3. 點「啟用 Messaging API」。
4. 選擇或建立一個「Provider」（服務提供者），名稱隨意，例如自己的名字或公司名。建立後無法改名，也無法把 channel 移到別的 provider。
5. 隱私權政策與服務條款網址可以留白，按確定。

啟用後會顯示 Channel ID 與 Channel secret。

## 2. 取得 Channel secret

1. 開啟 LINE Developers Console：<https://developers.line.biz/console/>，用同一個 LINE 帳號登入。
2. 點第 1 步選的 Provider，再點你的 OA 對應的 channel（類型是 Messaging API）。
3. 在「Basic settings」分頁往下找「Channel secret」，複製。

## 3. 取得 Channel access token

1. 同一個 channel，切到「Messaging API」分頁。
2. 拉到最下面「Channel access token (long-lived)」，按「Issue」。
3. 複製產生的 token。

## 4. 填入 `.env`

在專案根目錄建立 `.env`（可以從 `.env.example` 複製），填入：

```
LINE_CHANNEL_SECRET=<第 2 步的 Channel secret>
LINE_CHANNEL_ACCESS_TOKEN=<第 3 步的 Channel access token>
```

這兩個值等同密碼，`.env` 不會進 git。不要貼到聊天室、簡報或螢幕上。如果外流，回到 Developers Console 重新產生。

## 5. 啟動 Agent，取得 webhook URL

1. 依 [operation.md](./operation.md) 啟動 Agent：

```
uv run homework-agent --tunnel-config ~/.cloudflared/homework-agent.yml
```

2. 啟動後終端機會印出 webhook URL：`https://leave.ars-voting.site/webhook`。

## 6. 設定 webhook

1. 回到 LINE Developers Console → 你的 channel →「Messaging API」分頁。
2. 找到「Webhook settings」：
   - Webhook URL：貼上第 5 步的 URL，按「Update」
   - 按「Verify」，出現「Success」表示 LINE 連得到 Agent
   - 「Use webhook」：開啟
   - 「Webhook redelivery」：關閉
3. 同一頁的「LINE Official Account features」區塊：
   - 「Auto-reply messages」：Disabled
   - 「Greeting messages」：Enabled

Verify 失敗時檢查：

- Agent 是否正在執行，終端機有沒有錯誤
- Tunnel YML 的 hostname 是否和 webhook URL 一致
- URL 結尾是不是 `/webhook`

## 7. 測試

1. 用手機傳一封請假信給 OA。
2. 大螢幕畫面（`http://localhost:<port>/`）會出現一張卡片，顯示 Agent 的處理步驟。
3. 手機會收到一則回覆，第一行是你的 LINE 顯示名稱和准假或駁回。

測完要清掉測試資料，見 [operation.md](./operation.md) 的「資料重設」。
