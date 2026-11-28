# Hosting on GitHub Actions + GitHub Pages

This project is ready to run on **GitHub Actions** every **15 minutes** (`96` posts/day) with a static control dashboard hosted on **GitHub Pages** (`docs/index.html`).

---

## Important Things to Know Before Pushing
1. **Never put API keys in code or `.env` on GitHub.** Add them in **Settings → Secrets and variables → Actions**.
2. **Public vs Private Repository Minutes:**
   - **Private repos** on GitHub Free get **2,000 Linux minutes/month**. Running `96/day` (~2,880 runs/month) will use roughly ~2,000–2,800 minutes/month and can hit the limit before month-end.
   - **Public repos** get free unlimited standard GitHub Actions minutes (still keep all keys strictly in **GitHub Secrets**!).
3. **Binance Square `HTTP 451` (US Datacenter IP Block) Caveat:**
   - Public market data automatically falls back to `https://data-api.binance.vision`, which works globally.
   - However, posting to `https://www.binance.com/bapi/.../openApi/content/add` from a GitHub-hosted US Azure runner can return **`HTTP 451`**. If that happens in your Action logs, either:
     - Add a non-US proxy URL as a Secret named **`BINANCE_PROXY_URL`** (e.g., `http://user:pass@proxy-host:port`), **OR**
     - Connect a free non-US self-hosted runner (e.g., Oracle Cloud Mumbai/Singapore VM) and change `runs-on: ubuntu-latest` to `runs-on: self-hosted` in `.github/workflows/post_every_15m.yml`.
4. **Cron Timing:** GitHub `*/15 * * * *` schedules run on a best-effort queue and may vary by a few minutes during peak load.

---

## Step-by-Step Setup

### 1. Push Code to GitHub
Create a repository on GitHub (use branch `main`), then run in `C:\Users\Deep\.gemini\antigravity\scratch\binance-square-bot`:
```powershell
git init
git add .
git commit -m "Initial Binance Square 15m Spot Automation"
git branch -M main
git remote add origin https://github.com/<YOUR-USERNAME>/<YOUR-REPO>.git
git push -u origin main
```
*(Because `.gitignore` excludes `.env` and `data/settings.json`, your local keys will NOT be uploaded.)*

### 2. Add Repository Secrets
In GitHub → **Settings → Secrets and variables → Actions → New repository secret**:
- **`BINANCE_SQUARE_OPENAPI_KEY`** *(Required)*: `27299baff5334b25b9c4aac893468546`
- **`BINANCE_PROXY_URL`** *(Optional — needed only if GitHub's runner IP gets HTTP 451 from Binance Square)*
- Optional AI Keys: `GEMINI_API_KEY`, `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, `DEEPSEEK_API_KEY`, `GROQ_API_KEY`, `OPENROUTER_API_KEY`

### 3. Enable Workflow Commit Permissions
In GitHub → **Settings → Actions → General → Workflow permissions**:
- Select **Read and write permissions** → **Save** *(needed so the action updates `data/square_bot.db` and `docs/data.json`)*.

### 4. Enable GitHub Pages Dashboard (Optional UI)
In GitHub → **Settings → Pages**:
- **Source:** Deploy from a branch
- **Branch:** `main` → Folder: **`/docs`** → **Save**
- Your mobile/desktop dashboard will live at `https://<YOUR-USERNAME>.github.io/<YOUR-REPO>/`.

### 5. Test Immediately
Go to **Actions → Binance Square 15m Spot Automation → Run workflow**:
- Choose `action = dry-run` first to verify logs and dashboard update, then `action = run` (or let the `*/15 * * * *` cron run automatically).
- Use `action = stop` / `start` / `add-idea` anytime from **Actions** or your **GitHub Pages** dashboard!
