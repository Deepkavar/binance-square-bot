#!/usr/bin/env bash
set -euo pipefail

APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
APP_USER="${SUDO_USER:-$USER}"

echo "=== Binance Square Bot: Oracle Cloud Ubuntu Setup ==="
echo "App directory: $APP_DIR | User: $APP_USER"

# 1. Add 2GB swap if missing (recommended for 1GB RAM Always Free AMD Micro VMs)
if [ ! -f /swapfile ] && [ "$(free -m | awk '/Mem:/ {print $2}')" -lt 2500 ]; then
  echo "[1/6] Creating 2GB swapfile..."
  sudo fallocate -l 2G /swapfile || sudo dd if=/dev/zero of=/swapfile bs=1M count=2048
  sudo chmod 600 /swapfile
  sudo mkswap /swapfile
  sudo swapon /swapfile
  echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab >/dev/null
else
  echo "[1/6] Sufficient RAM or swap already active."
fi

# 2. Install Python & build deps
echo "[2/6] Installing Python & system dependencies..."
sudo apt-get update -y
sudo apt-get install -y python3 python3-venv python3-pip curl

# 3. Create venv & install requirements
echo "[3/6] Installing Python packages..."
cd "$APP_DIR"
python3 -m venv "$APP_DIR/venv"
"$APP_DIR/venv/bin/pip" install --upgrade pip
"$APP_DIR/venv/bin/pip" install -r "$APP_DIR/requirements.txt"
mkdir -p "$APP_DIR/data/charts"

# 4. Create .env if missing
if [ ! -f "$APP_DIR/.env" ]; then
  echo "[4/6] Configuring .env..."
  read -r -p "Enter your Binance Square OpenAPI Key: " SQ_KEY
  read -r -s -p "Choose a Dashboard Login Password: " DASH_PW
  echo ""
  SECRET_HEX=$(python3 -c "import secrets; print(secrets.token_hex(32))")
  cat > "$APP_DIR/.env" <<EOF
BINANCE_SQUARE_OPENAPI_KEY=$SQ_KEY
DASHBOARD_HOST=0.0.0.0
DASHBOARD_PORT=5055
DASHBOARD_PASSWORD=$DASH_PW
FLASK_SECRET_KEY=$SECRET_HEX
EOF
  chmod 600 "$APP_DIR/.env"
else
  echo "[4/6] Found existing .env — keeping it."
fi

# 5. Open port 5055 in Oracle Ubuntu firewall (iptables + ufw if active)
echo "[5/6] Opening port 5055 in host firewall..."
if command -v ufw >/dev/null 2>&1 && sudo ufw status | grep -q "Status: active"; then
  sudo ufw allow 5055/tcp || true
fi
if ! sudo iptables -C INPUT -p tcp --dport 5055 -j ACCEPT 2>/dev/null; then
  sudo iptables -I INPUT 6 -m state --state NEW -p tcp --dport 5055 -j ACCEPT || true
  if command -v netfilter-persistent >/dev/null 2>&1; then
    sudo netfilter-persistent save || true
  fi
fi

# 6. Install & start systemd service
echo "[6/6] Enabling 24/7 systemd service..."
SERVICE_SRC="$APP_DIR/deploy/binance-square-bot.service"
SERVICE_DST="/etc/systemd/system/binance-square-bot.service"
sed -e "s|__APP_DIR__|$APP_DIR|g" -e "s|__APP_USER__|$APP_USER|g" "$SERVICE_SRC" | sudo tee "$SERVICE_DST" >/dev/null

sudo systemctl daemon-reload
sudo systemctl enable binance-square-bot
sudo systemctl restart binance-square-bot

PUBLIC_IP=$(curl -s --max-time 4 https://api.ipify.org || echo "<YOUR-ORACLE-PUBLIC-IP>")
echo ""
echo "=== DONE! ==="
echo "Service status: sudo systemctl status binance-square-bot --no-pager"
echo "Open on your phone or PC: http://$PUBLIC_IP:5055"
echo "(Remember to also allow TCP port 5055 in Oracle Cloud VCN -> Security List -> Ingress Rules!)"
