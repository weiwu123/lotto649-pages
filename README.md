# 台灣大樂透六號單注研究室（GitHub Pages 版）

透過自架 NAS 定期擷取台灣彩券官方大樂透開獎資料、執行六號單注（每注 50 元）逐期回測與六種選號策略比較，並於每次更新完成後，由 NAS 自動將靜態網頁推送至本倉庫的 `docs/`，供手機免 VPN 直接以瀏覽器查看。

> **免責說明**：本專案為統計與回測研究工具。台灣大樂透開獎為獨立均勻隨機事件，歷史統計不代表未來表現，亦不保證提高單注中獎率。

## 目錄結構

- `docs/`：GitHub Pages 靜態網站發布目錄（`index.html`、`report.txt`、`status.json`）
- `app/lotto649.py`：台灣彩券官方 API 擷取、六號單注六策略選號與統計檢定（純 Python 標準函式庫）
- `app/dashboard.py`：同時支援 NAS 即時頁面與 GitHub Pages 靜態頁面渲染
- `app/github_publish.py`：純 Python 標準庫實作之 GitHub Git Data API 單次原子 commit 推送器（容器不需安裝 `git`）
- `app/nas_service.py`：NAS 排程與自動同步主服務
- `data/`：公開歷史開獎資料（`history.csv`）與六號單注事前快照（`forward_v2_w100.json`）

## 首次啟用步驟

### 1. 建立 Public GitHub Repo 並推送
1. 在 GitHub 建立一個新的 **Public** 空倉庫（例如 `lotto649-pages`，不要勾選初始化 README）。
2. 在本專案目錄執行：
   ```bash
   git remote add origin https://github.com/<你的帳號>/lotto649-pages.git
   git push -u origin main
   ```

### 2. 開啟 GitHub Pages
1. 進入倉庫的 **Settings → Pages**。
2. **Build and deployment → Source** 選 `Deploy from a branch`。
3. **Branch** 選 `main`，資料夾選 `/docs`，按 **Save**。
4. 約 1 分鐘後即可用手機開啟：`https://<你的帳號>.github.io/lotto649-pages/`（可加入手機主畫面）。

### 3. 設定 NAS 自動同步（免安裝 git）
1. 到 GitHub **Settings → Developer settings → Personal access tokens → Fine-grained tokens → Generate new token**：
   - **Repository access**：選 `Only select repositories` → 只勾選 `lotto649-pages`
   - **Repository permissions**：只開 `Contents: Read and write`
2. 在 NAS 的 `/volume1/docker/lotto-nas/data/` 建立 `github_publish.json`：
   ```json
   {
     "enabled": true,
     "repo": "<你的帳號>/lotto649-pages",
     "branch": "main",
     "token": "github_pat_貼上你的Token"
   }
   ```
3. 重啟 NAS 上的 `lotto-nas` 容器，之後每逢週二／五 21:00、21:30、22:00 及週三／六 09:00（台灣時間）更新完畢就會自動推送到 GitHub Pages。
