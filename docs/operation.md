# 操作手冊：啟動、重設與演練

LINE 端的設定請先完成 [line-oa-setup.md](./line-oa-setup.md) 與 [line-integration.md](./line-integration.md)。

## 1. 安裝（只需做一次）

需要的程式：

- `uv`
- Claude Code（`claude` 指令），並已登入
- `cloudflared`，並已建立 tunnel 設定檔 `~/.cloudflared/homework-agent.yml`

在專案目錄執行：

```
uv sync
```

## 2. 設定 `.env`

```
cp .env.example .env
```

打開 `.env`，填入：

| 變數 | 填什麼 |
|---|---|
| `LINE_CHANNEL_SECRET` | LINE Developers Console 的 Channel secret |
| `LINE_CHANNEL_ACCESS_TOKEN` | LINE Developers Console 的 Channel access token |
| `CLAUDE_MODEL` | 預設 `claude-sonnet-5-5`，要換成 Opus 就改成 `claude-opus-5-5` |

其他變數保留預設即可。`.env` 不會進 git，不要投影到螢幕上。

## 3. 啟動

```
uv run homework-agent --tunnel-config ~/.cloudflared/homework-agent.yml
```

終端機會顯示：

```
Dashboard:   http://localhost:8010/
Remote view: https://leave.ars-voting.site/
Webhook URL: https://leave.ars-voting.site/webhook
Model:       claude-sonnet-5-5
Press Ctrl+C to stop and write the PDF report.
```

用瀏覽器開啟 Dashboard 網址，切成全螢幕（Chrome 按 `Ctrl+Cmd+F`），投影到大螢幕。畫面會自動更新，不用重新整理。

### 用另一台電腦投影

Agent 必須在有 Claude Code 的這台電腦上執行，但投影可以用另一台電腦。在投影的電腦上用瀏覽器開啟：

```
https://leave.ars-voting.site/
```

這是 webhook 同一個 tunnel，Agent 啟動後就能連，不用另外設定。斷線時頁面會自動重連並補回所有紀錄。

- 知道這個網址的人都看得到畫面（跟投影內容相同）。
- 加了 `--simulator` 時，模擬輸入框也會對外開放，任何人都能從這個網址送請假信。用另一台電腦投影時不要加 `--simulator`。

可加的參數：

| 參數 | 作用 |
|---|---|
| `--reset` | 啟動前清掉所有請假紀錄 |
| `--simulator` | 畫面左下角出現模擬輸入框，不用手機也能送請假信 |

## 4. 資料重設

活動正式開始前，或演練完要清掉測試資料時，二選一：

- 啟動時加 `--reset`：

```
uv run homework-agent --tunnel-config ~/.cloudflared/homework-agent.yml --reset
```

- 或在程式停止時刪除兩個檔案：

```
rm data/state.json data/events.jsonl
```

`data/state.json` 是已准假的理由和名單，`data/events.jsonl` 是畫面上所有卡片的紀錄。只刪 `state.json` 的話，畫面還會顯示舊卡片，但大家可以重新請假。

## 5. 結束與報告

在終端機按 `Ctrl+C`。程式會：

1. 停止接收新訊息
2. 等還在審核中的請假信處理完（最多 2 分鐘）
3. 如果有人送過請假信，產生 PDF 報告到 `reports/請假報告-YYYYMMDD-HHMM.pdf`
4. 關閉 tunnel

終端機顯示 `Stopped.` 就是結束了。再按一次 `Ctrl+C` 會強制結束，但可能不會產生報告。

## 6. 畫面說明

- 左側：加好友 QR code、請假信要寫的三項、統計、准假排行榜
- 右側：每封請假信一張卡片，最新的在最上面
  - 審核過程會一步一步出現
  - 印章「准」或「駁」表示結果
  - 右上角顯示「已回覆」或「push 送出」，以及花了幾秒
  - 「已忽略」：同一個人上一封還在審核時又送了一封，這封不處理
  - 「失敗」：人資長沒審完，對方會收到請他重送的訊息

## 7. 出問題時

| 狀況 | 處理 |
|---|---|
| 啟動時顯示 `Missing required settings in .env` | `.env` 沒有填 LINE 的兩個值 |
| 啟動時顯示 `claude` 或 `cloudflared` not found | 該程式沒有安裝，或不在 PATH 上 |
| 手機送了訊息，畫面沒有出現卡片 | 看 `data/cloudflared.log` 有沒有錯誤；到 LINE Developers Console 按 webhook 的「Verify」 |
| 卡片一直停在「審核中」 | Claude 可能變慢或用量到上限。超過 2 分鐘會自動結束並請對方重送 |
| 很多卡片顯示「push 送出」 | Claude 回應變慢，超過 50 秒才完成。可以把 `.env` 的 `CLAUDE_MODEL` 換回 Sonnet |
| LINE 完全沒反應 | 用 `--simulator` 重新啟動，改用畫面上的模擬輸入框繼續示範 |

## 8. 活動前演練清單

- [ ] `.env` 已填好，`uv run homework-agent --tunnel-config ~/.cloudflared/homework-agent.yml --simulator` 可以正常啟動
- [ ] LINE Developers Console 的 webhook「Verify」顯示 Success
- [ ] 用手機加入 OA，收到歡迎訊息
- [ ] 用手機送一封不完整的請假信，收到駁回並說明缺什麼
- [ ] 用手機送一封完整的請假信，收到准假和分數，第一行有自己的名字
- [ ] 再送一次，收到「已經准過假」的駁回
- [ ] 用模擬輸入框送一封，畫面正常顯示
- [ ] 按 `Ctrl+C`，`reports/` 出現 PDF，中文正常顯示
- [ ] 用 `--reset` 重新啟動，畫面是空的
- [ ] 投影機上的畫面字夠大、看得清楚
