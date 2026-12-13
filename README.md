# Edo Services Bot

Python + aiogram 3 Telegram service-order bot.

## Features
- Armenian customer menu and service catalogue
- Customer order descriptions
- Telegram Stars invoices (`XTR`) for digital services
- SQLite order/payment storage
- Admin panel: view orders, update order status, edit prices, add services, view statistics
- `/terms`, `/paysupport`, `/admin`

## Important payment note
Telegram requires digital goods and services sold inside bots/mini apps to be paid exclusively with Telegram Stars (`XTR`). The AMD amount is shown as a reference price; the Stars amount is the actual Telegram checkout price. Set both amounts manually in the admin panel. Do not add a bank-card checkout link for these digital services inside the bot.

Official docs:
https://core.telegram.org/bots/payments-stars

## Local run
1. Install Python 3.10+.
2. `python -m venv .venv`
3. Activate the virtual environment.
4. `pip install -r requirements.txt`
5. Set environment variables:
   - `BOT_TOKEN` = token from @BotFather
   - `ADMIN_ID` = `8198455481`
   - `SUPPORT_USERNAME` = `Edo_Hakobyan`
6. `python bot.py`

## Railway
Create a new Railway project from this folder/repository.
Set Variables:
- `BOT_TOKEN`
- `ADMIN_ID=8198455481`
- `SUPPORT_USERNAME=Edo_Hakobyan`

Start command: `python bot.py`

For production, attach a persistent volume and set `DB_PATH` to a file path on that volume (for example `/data/edo_services.sqlite3`) so SQLite data survives redeployments. Run only one polling replica.

## Admin usage
- `/admin` opens the admin panel.
- Prices screen: select a service and send `AMD STAR`, for example `5000 100`.
- Add service: send `Name | Description`.
- New services start with no price; set both prices before accepting orders.

## Manual bank-transfer balance top-ups
Set these Railway Variables privately:
- `CARD_BANK=Ameriabank`
- `CARD_NUMBER` = receiving card number
- `CARD_HOLDER` = full cardholder name as shown by the bank

Customers choose a top-up amount, see the transfer details, then send a receipt screenshot.
The bot forwards the screenshot to the admin. The admin must verify the incoming transfer
in the bank app before approving. Only then is the customer's internal AMD balance credited.

Never put card PIN, CVV, online banking password, or SMS/OTP codes in bot settings or chats.
