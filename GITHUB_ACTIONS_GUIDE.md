# 1-Click Website Hosting on GitHub Pages + GitHub Actions (Free)

Run the bot **only when you click a button** on your GitHub Pages website—using **0 idle minutes**, working from your phone or PC browser even when your laptop is off!

---

## Step 1 — Push Code to GitHub
Create a repository on GitHub (for example `binance-square-bot` under `Deepkavar`), then push:
```powershell
cd C:\Users\Deep\.gemini\antigravity\scratch\binance-square-bot
git remote add origin https://github.com/Deepkavar/binance-square-bot.git
git push -u origin main
```

## Step 2 — Add Repository Secrets
In GitHub → **Settings → Secrets and variables → Actions → New repository secret**:
- **`BINANCE_SQUARE_OPENAPI_KEY`** *(Required)*: `27299baff5334b25b9c4aac893468546`
- **`BINANCE_PROXY_URL`** *(Optional — only needed if GitHub's cloud IP gets `HTTP 451` from `binance.com`)*
- Optional AI Keys: `GEMINI_API_KEY`, `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, `DEEPSEEK_API_KEY`, `GROQ_API_KEY`, `OPENROUTER_API_KEY`

## Step 3 — Enable Actions Write Permissions & GitHub Pages
1. **Settings → Actions → General → Workflow permissions** → choose **Read and write permissions** → **Save**.
2. **Settings → Pages** → Source: **Deploy from a branch** → Branch: **`main`**, Folder: **`/docs`** → **Save**.
3. Open your live website at:
   `https://deepkavar.github.io/binance-square-bot/`

## Step 4 — Connect Your Website Once (Phone or PC)
1. Create a GitHub Personal Access Token (`https://github.com/settings/tokens/new`) with **`repo`** and **`workflow`** checked.
2. Paste your repo (`Deepkavar/binance-square-bot`) and token into **GitHub Connection** on the website (saved only in your browser).
3. Tap **⚡ Research & Post Live Now** (or **🧪 Research & Preview**)! The website triggers GitHub Actions, shows live progress (~25–35s), and displays the newly published post, 15m chart, and Binance Square link automatically.

> [!NOTE]
> - **Free Minutes:** Because it only runs when you click (~25–35s per click), even a **Private** repo (`2,000` free mins/month) supports thousands of clicks/month for `$0`.
> - **Binance Square IP Note:** Public market data automatically uses `data-api.binance.vision`, which works globally. If publishing to `binance.com` returns `HTTP 451` from GitHub's US runner IP, add a non-US proxy URL in `BINANCE_PROXY_URL` secret (or connect a non-US self-hosted runner).
