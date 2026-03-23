# 6RUB_ADS_MANAGER

Telegram bot for handling ad requests on YouTube and TikTok with:
- one free request per user
- Telegram Stars payments
- card payments via provider token
- manual crypto payment instructions
- admin panel commands
- Render webhook deployment

## Setup

1. Install dependencies:

```bash
npm install
```

2. Copy `.env.example` to `.env` and fill values.

3. Run locally:

```bash
node bot.js
```

## Render environment variables

- `TOKEN` — Telegram bot token from BotFather
- `ADMIN_IDS` — comma-separated Telegram user IDs of admins
- `RENDER_EXTERNAL_URL` — your Render service URL, like `https://your-service.onrender.com`
- `STAR_PRICE` — price in Telegram Stars for paid requests, default `15`
- `CARD_PRICE_RUB` — card price in rubles, default `199`
- `PAYMENT_PROVIDER_TOKEN` — optional provider token for card payments
- `CRYPTO_TEXT` — manual crypto payment instructions

## Notes

- Telegram Stars payments use currency `XTR` and require an empty provider token.
- Card payments need a valid provider token. If none is set, the card option is hidden.
- Crypto is manual in this version; the bot sends instructions and the admin confirms payment manually.
