# Hosting 24/7 for Free on Oracle Cloud (Always Free VM)

Follow these steps once to run the bot 24/7 even when your PC and phone are completely turned off.

---

## Step 1 — Create Your Oracle Cloud Always Free Account
1. Go to [cloud.oracle.com](https://cloud.oracle.com) and sign up for Free Tier.
2. **Important — Choose a non-US Home Region** (for example **India West (Mumbai)**, **India South (Hyderabad)**, **Singapore**, or **Germany Central (Frankfurt)**).
   - *Why?* `api.binance.com` blocks US server IPs (`HTTP 451`). Picking India, Singapore, or EU avoids this completely.
3. Complete card verification (Oracle verifies identity with a temporary hold and does not charge Always Free usage).

---

## Step 2 — Launch an Always Free Ubuntu VM
1. In Oracle Cloud Console, go to **Compute → Instances → Create Instance**.
2. **Image:** Choose **Canonical Ubuntu 22.04** or **24.04**.
3. **Shape:** Pick an **Always Free-eligible** shape:
   - **Recommended for reliability:** `VM.Standard.E2.1.Micro` (AMD, 1 GB RAM — Always Free, never reclaimed for low CPU usage; our setup script adds a 2 GB swapfile automatically).
   - *Alternative:* `VM.Standard.A1.Flex` (Ampere Arm, 1–2 OCPUs / 6–12 GB RAM).
4. **Add SSH Keys:** Click **Save Private Key** (download the `.key` file so you can log into your VM).
5. Click **Create** and copy the VM's **Public IPv4 Address** once it turns green (`Running`).

---

## Step 3 — Open Port `5055` in Oracle VCN Firewall
1. On your VM's details page, click the **Subnet** link → **Default Security List**.
2. Click **Add Ingress Rules**:
   - **Source CIDR:** `0.0.0.0/0`
   - **IP Protocol:** `TCP`
   - **Destination Port Range:** `5055`
3. Click **Add Ingress Rules**.

---

## Step 4 — Upload Project & Run 1-Command Installer
From your Windows PowerShell (in `C:\Users\Deep\.gemini\antigravity\scratch`):

```powershell
# 1. Upload the project folder to your Oracle VM (replace path to your .key and VM IP)
scp -i "C:\path\to\ssh-key.key" -r .\binance-square-bot ubuntu@<YOUR-VM-IP>:~/

# 2. SSH into your Oracle VM
ssh -i "C:\path\to\ssh-key.key" ubuntu@<YOUR-VM-IP>
```

Inside the Oracle VM terminal:
```bash
cd ~/binance-square-bot
chmod +x deploy/oracle_setup.sh
bash deploy/oracle_setup.sh
```
The script will ask for your **Binance Square OpenAPI Key** and a **Dashboard Password**, install everything, enable 24/7 auto-restart on boot, and display your URL:
```text
http://<YOUR-VM-IP>:5055
```

---

## Step 5 — Control from Your Phone Anytime
1. Open `http://<YOUR-VM-IP>:5055` in Chrome/Safari on your phone.
2. Enter the Dashboard Password you chose.
3. Click **Start Automation** — you can now turn off your PC and lock/turn off your phone, and the Oracle VM will post every 15 minutes 24/7!

### Useful Server Commands (SSH)
- Check live status: `sudo systemctl status binance-square-bot`
- View live logs: `sudo journalctl -u binance-square-bot -f`
- Restart service: `sudo systemctl restart binance-square-bot`
