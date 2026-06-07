# ⛏️ ATF Mining Bot

Auto mining & task bot for **ATF Airdrop** (AI Trading Forex).

## Features

- ⛏️ **Auto Mining Claim** — claim + solve math captcha + restart mining
- 🔄 **Auto Boost** — extend mining freeze hingga 24 jam
- ✅ **Auto Tasks** — 3 repeatable (4h) + 4 one-time tasks
- 💰 **Multi-Akun** — support banyak akun sekaligus
- 🔒 **Proxy Support** — per-account SOCKS5 proxy (opsional)
- 📢 **Telegram Notifications** — notif mining & tasks (opsional)
- 💾 **Persistent State** — resume dari terakhir setelah restart

## Quick Start

```bash
# 1. Clone repo
git clone https://github.com/YOUR_USERNAME/atf-mining-bot.git
cd atf-mining-bot

# 2. Install dependencies
pip install -r requirements.txt

# 3. Edit config
cp config/settings.yaml.example config/settings.yaml
# Edit config/settings.yaml — isi api_id dan api_hash dari https://my.telegram.org

# 4. Login akun Telegram
python3 bot.py --setup

# 5. Jalankan
python3 bot.py
```

## Cara Kerja

```
┌─────────────────────────────────────────┐
│  Cycle (tiap 1 jam)                     │
│                                         │
│  1. Login via Telegram WebView          │
│  2. Cek mining status                   │
│  3. Claim mining + solve captcha        │
│  4. Boost (extend freeze 24h)           │
│  5. Claim one-time tasks                │
│  6. Claim repeatable tasks              │
│  7. Sleep 1 jam                         │
│  8. Ulangi                              │
└─────────────────────────────────────────┘
```

## Config

Edit `config/settings.yaml`:

```yaml
telegram:
  api_id: 12345678          # dari https://my.telegram.org
  api_hash: "your_api_hash" # dari https://my.telegram.org

bot:
  username: "ATF_AIRDROP_bot"
  base_url: "https://atfminers.asloni.online/miner"

cycle:
  interval_seconds: 3600    # jeda antar cycle (1 jam)
  boost_target_hours: 24    # target freeze extension

proxy:                      # opsional
  enabled: true
  protocol: "socks5"
  host: "us.1024proxy.io"
  port: 3000
  base_user: "your_user"
  password: "your_pass"

notifier:                   # opsional
  enabled: true
  bot_token: "your_bot_token"
  chat_id: "your_chat_id"
```

## Commands

```bash
python3 bot.py              # Loop otomatis (default)
python3 bot.py --once       # Run sekali saja
python3 bot.py --setup      # Login akun baru
```

## Proxy (Opsional)

Bot support per-account SOCKS5 proxy untuk anti-detection. Setiap akun dapat IP berbeda via session ID unik.

Tanpa proxy, semua akun jalan dari IP yang sama (riskan untuk multi-akun).

## Telegram API

Dapatkan `api_id` dan `api_hash` GRATIS dari:
1. Buka https://my.telegram.org
2. Login dengan nomor HP
3. API Development Tools → buat app
4. Copy `api_id` dan `api_hash`

## Disclaimer

Bot ini untuk edukasi. Gunakan dengan risiko sendiri. Tidak ada jaminan profit atau airdrop.

## Referral

Daftar ATF: https://t.me/ATF_AIRDROP_bot?start=r_6700695201

## License

MIT
