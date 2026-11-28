# Binance Square 15m Spot Automation Hub

Automated Binance Square crypto research, 15-minute candlestick chart generator, and interactive web dashboard.

## Key Features
- **15-Minute Cadence (96 posts/day)**: Runs safely under Binance Square's 100 posts/day and 400 media uploads/day limits.
- **80/20 Content Mix**: 80% **Spot-Only** Buy Range, Target 1/2/3, and Stop-Loss setups (`$COIN` cashtag + 15m chart PNG) and 20% Market Insights & User/Internet Ideas.
- **Strict Spot-Only Guard**: Verifies pairs against Binance Spot `exchangeInfo?permissions=SPOT` and rejects futures, options, or leverage content.
- **Multi-Source + Multi-AI Research**:
  - Live data from **Binance Spot API**, **TradingView 15m Scanner**, **CoinMarketCap**, **Moneycontrol Crypto**, **Binance Square Trends**, and **Cointelegraph/CoinDesk RSS**.
  - Optional Multi-AI Consensus using **Google Gemini**, **OpenAI**, **Anthropic Claude**, **DeepSeek**, **Groq**, and **OpenRouter** (built-in Quantitative 15m Engine works with zero external AI keys).
- **Dashboard (`http://127.0.0.1:5055`)**:
  - Start / Stop Automation controls & live countdown timer
  - Daily remaining posts (`out of 100` & `out of 96`) and 80/20 ratio gauges
  - Posted feed with live Binance price tracking (`TP1/TP2/TP3/SL Hit`) and full-size 15m chart lightbox
  - Ideas Hub to queue custom user ideas or fetch trending internet topics

## Run Locally
```bat
start_dashboard.bat
```
Or:
```bash
python app.py
```
Then open `http://127.0.0.1:5055`.
