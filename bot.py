import asyncio
import logging
import os
from datetime import datetime
import aiohttp
import aiosqlite
from aiogram import Bot, Dispatcher, F, Router
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    Message,
    ReplyKeyboardMarkup,
)

logging.basicConfig(level=logging.INFO)

BOT_TOKEN = os.getenv("BOT_TOKEN", "9197861540:AAEGLODrq_BAle6vvrlW_kG2SwW2lviVu4g")
ADMIN_ID = int(os.getenv("ADMIN_ID", "8198455481"))
CRYPTO_PAY_TOKEN = os.getenv("CRYPTO_PAY_TOKEN", "697865:AACewT6F9YONf6LP67XxISinZ6g9oWYJuQX")
CRYPTO_PAY_API_URL = "https://pay.crypt.bot/api"
CRYPTO_ASSET = os.getenv("CRYPTO_ASSET", "USDT")
RATE_PER_ASSET = float(os.getenv("RATE_PER_ASSET", "1.0"))

COMMISSION_PERCENT = float(os.getenv("COMMISSION_PERCENT", "5.0"))
REFERRAL_PERCENT = float(os.getenv("REFERRAL_PERCENT", "5.0"))
REVIEWS_CHAT_URL = os.getenv("REVIEWS_CHAT_URL", "https://t.me/karrr444")
SUPPORT_URL = os.getenv("SUPPORT_URL", "https://t.me/karrr444")
START_DATE = datetime(2025, 12, 10)
DB_PATH = "garant_pro.db"

BTN_CREATE_DEAL = "🤝 Ստեղծել գործարք"
BTN_MY_DEALS = "📋 Իմ գործարքները"
BTN_CABINET = "💼 Կաբինետ"
BTN_REFERRALS = "🎁 Ռեֆերալներ"
BTN_ABOUT = "📊 Նախագծի մասին"
BTN_HELP = "❓ Օգնություն"

BTN_TOPUP = "➕ Համալրել"
BTN_WITHDRAW = "💸 Կանխիկացնել"

BTN_BUYER = "🛒 Գնորդ"
BTN_SELLER = "💼 Վաճառող"
BTN_CANCEL = "⬅️ Չեղարկել"


class CreateDealStates(StatesGroup):
    role = State()
    amount = State()
    details = State()
    counterparty_id = State()


class DeliveryStates(StatesGroup):
    waiting_data = State()


class WalletStates(StatesGroup):
    topup_amount = State()
    withdraw_amount = State()
    withdraw_requisites = State()


router = Router()


def main_menu_kb() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text=BTN_CREATE_DEAL), KeyboardButton(text=BTN_MY_DEALS)],
            [KeyboardButton(text=BTN_CABINET), KeyboardButton(text=BTN_REFERRALS)],
            [KeyboardButton(text=BTN_ABOUT), KeyboardButton(text=BTN_HELP)],
        ],
        resize_keyboard=True,
    )


def role_kb() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text=BTN_BUYER), KeyboardButton(text=BTN_SELLER)],
            [KeyboardButton(text=BTN_CANCEL)],
        ],
        resize_keyboard=True,
    )


def cancel_kb() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text=BTN_CANCEL)]],
        resize_keyboard=True,
    )


def cabinet_inline_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text=BTN_TOPUP, callback_data="wallet_topup"),
                InlineKeyboardButton(text=BTN_WITHDRAW, callback_data="wallet_withdraw"),
            ]
        ]
    )


async def init_db() -> None:
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("""
        CREATE TABLE IF NOT EXISTS users (
            user_id INTEGER PRIMARY KEY,
            username TEXT,
            full_name TEXT,
            balance REAL DEFAULT 0.0,
            referrer_id INTEGER,
            ref_earnings REAL DEFAULT 0.0,
            created_at TEXT
        )
        """)
        await db.execute("""
        CREATE TABLE IF NOT EXISTS deals (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            creator_id INTEGER NOT NULL,
            creator_role TEXT NOT NULL,
            buyer_id INTEGER,
            seller_id INTEGER,
            amount REAL NOT NULL,
            details TEXT NOT NULL,
            delivery_data TEXT,
            status TEXT NOT NULL DEFAULT 'open',
            created_at TEXT
        )
        """)
        await db.execute("""
        CREATE TABLE IF NOT EXISTS crypto_invoices (
            invoice_id INTEGER PRIMARY KEY,
            user_id INTEGER NOT NULL,
            asset TEXT NOT NULL,
            crypto_amount REAL NOT NULL,
            credited_amount REAL NOT NULL,
            status TEXT NOT NULL DEFAULT 'active',
            created_at TEXT
        )
        """)
        await db.commit()


async def create_cryptobot_invoice(amount: float, asset: str = CRYPTO_ASSET, description: str = "Բալանսի համալրում") -> dict:
    headers = {"Crypto-Pay-API-Token": CRYPTO_PAY_TOKEN}
    payload = {
        "asset": asset,
        "amount": f"{amount:.2f}",
        "description": description,
    }
    async with aiohttp.ClientSession(headers=headers) as session:
        async with session.post(f"{CRYPTO_PAY_API_URL}/createInvoice", json=payload, timeout=20) as resp:
            data = await resp.json()
            if not data.get("ok"):
                raise RuntimeError(f"CryptoBot API error: {data}")
            return data["result"]


async def get_cryptobot_invoice(invoice_id: int) -> dict | None:
    headers = {"Crypto-Pay-API-Token": CRYPTO_PAY_TOKEN}
    params = {"invoice_ids": str(invoice_id)}
    async with aiohttp.ClientSession(headers=headers) as session:
        async with session.get(f"{CRYPTO_PAY_API_URL}/getInvoices", params=params, timeout=20) as resp:
            data = await resp.json()
            if not data.get("ok"):
                return None
            items = data.get("result", {}).get("items", [])
            return items[0] if items else None


async def ensure_user(db: aiosqlite.Connection, message: Message, referrer_id: int | None = None) -> None:
    u = message.from_user
    cur = await db.execute("SELECT user_id, referrer_id FROM users WHERE user_id = ?", (u.id,))
    row = await cur.fetchone()
    now_str = datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S")
    if row is None:
        valid_ref = referrer_id if (referrer_id and referrer_id != u.id) else None
        await db.execute(
            """
            INSERT INTO users (user_id, username, full_name, balance, referrer_id, ref_earnings, created_at)
            VALUES (?, ?, ?, 0.0, ?, 0.0, ?)
            """,
            (u.id, u.username or "", u.full_name or "", valid_ref, now_str),
        )
        await db.commit()
    else:
        await db.execute(
            "UPDATE users SET username = ?, full_name = ? WHERE user_id = ?",
            (u.username or "", u.full_name or "", u.id),
        )
        await db.commit()


def deal_action_kb(deal_id: int, status: str, role: str) -> InlineKeyboardMarkup:
    buttons: list[list[InlineKeyboardButton]] = []
    if status == "open":
        buttons.append([
            InlineKeyboardButton(text="🤝 Միանալ գործարքին", callback_data=f"join_{deal_id}"),
            InlineKeyboardButton(text="❌ Չեղարկել", callback_data=f"cancel_{deal_id}"),
        ])
    elif status == "joined":
        if role == "buyer":
            buttons.append([
                InlineKeyboardButton(text="🔒 Վճարել բալանսից (Hold)", callback_data=f"hold_{deal_id}"),
                InlineKeyboardButton(text="💳 Նշել որ վճարել եմ", callback_data=f"markpaid_{deal_id}"),
            ])
        buttons.append([
            InlineKeyboardButton(text="❌ Չեղարկել", callback_data=f"cancel_{deal_id}"),
            InlineKeyboardButton(text="⚠️ Վեճ", callback_data=f"dispute_{deal_id}"),
        ])
    elif status == "funded":
        if role == "seller":
            buttons.append([
                InlineKeyboardButton(text="🔐 Ուղարկել տվյալները / ակաունտը", callback_data=f"deliver_{deal_id}"),
            ])
        buttons.append([
            InlineKeyboardButton(text="⚠️ Վեճ", callback_data=f"dispute_{deal_id}"),
        ])
    elif status == "delivered":
        if role == "buyer":
            buttons.append([
                InlineKeyboardButton(text="✅ Հաստատել ստացումը", callback_data=f"complete_{deal_id}"),
                InlineKeyboardButton(text="⚠️ Վեճ", callback_data=f"dispute_{deal_id}"),
            ])
        else:
            buttons.append([InlineKeyboardButton(text="⚠️ Վեճ", callback_data=f"dispute_{deal_id}")])

    return InlineKeyboardMarkup(inline_keyboard=buttons)


@router.message(CommandStart())
async def cmd_start(message: Message, command: CommandObject, state: FSMContext):
    await state.clear()
    ref_id = None
    if command.args and command.args.strip().isdigit():
        ref_id = int(command.args.strip())

    async with aiosqlite.connect(DB_PATH) as db:
        await ensure_user(db, message, ref_id)

    text = (
        "🎉 <b>Բարի գալուստ Գարանտ-Սերվիս։</b>\n\n"
        "🛡 <i>Անվտանգ գործարքներ՝ ձեր միջոցների պաշտպանությամբ</i>\n\n"
        "✅ <b>Ի՞նչ ենք առաջարկում.</b>\n"
        "• Գնորդի և վաճառողի պաշտպանություն\n"
        f"• Թափանցիկ միջնորդավճար՝ {COMMISSION_PERCENT:.0f}%\n"
        "• Աջակցություն 24/7\n"
        "• Վեճերի արագ լուծում\n\n"
        "📱 <b>Ընտրեք գործողությունը ստորև մենյուից.</b>"
    )
    await message.answer(text, reply_markup=main_menu_kb(), parse_mode="HTML")


@router.message(F.text == BTN_CANCEL)
async def cancel_flow(message: Message, state: FSMContext):
    await state.clear()
    await message.answer("↩️ Գործողությունը չեղարկվեց։", reply_markup=main_menu_kb())


@router.message(F.text == BTN_CREATE_DEAL)
async def create_deal_start(message: Message, state: FSMContext):
    async with aiosqlite.connect(DB_PATH) as db:
        await ensure_user(db, message)
    await state.set_state(CreateDealStates.role)
    await message.answer("Ո՞ր դերով եք հանդես գալիս այս գործարքում։", reply_markup=role_kb())


@router.message(CreateDealStates.role)
async def process_role(message: Message, state: FSMContext):
    txt = (message.text or "").strip()
    if txt not in (BTN_BUYER, BTN_SELLER):
        await message.answer("Խնդրում եմ ընտրել՝ «🛒 Գնորդ» կամ «💼 Վաճառող»։", reply_markup=role_kb())
        return
    role_key = "buyer" if txt == BTN_BUYER else "seller"
    await state.update_data(creator_role=role_key, creator_label=txt)
    await state.set_state(CreateDealStates.amount)
    await message.answer("Մուտքագրեք գործարքի գումարը (օրինակ՝ <code>5000</code> կամ <code>100.00</code>)՝", reply_markup=cancel_kb(), parse_mode="HTML")


@router.message(CreateDealStates.amount)
async def process_amount(message: Message, state: FSMContext):
    raw = (message.text or "").replace(",", ".").strip()
    try:
        amount = float(raw)
        if amount <= 0:
            raise ValueError()
    except ValueError:
        await message.answer("❗️ Գրեք ճիշտ դրական գումար (օրինակ՝ <code>2500</code>)՝", reply_markup=cancel_kb(), parse_mode="HTML")
        return

    await state.update_data(amount=round(amount, 2))
    await state.set_state(CreateDealStates.details)
    await message.answer(
        "Գրեք գործարքի մանրամասները (օրինակ՝ <i>Telegram ակաունտ, ալիք/խումբ, NFT կամ աստղեր</i>)՝",
        reply_markup=cancel_kb(),
        parse_mode="HTML",
    )


@router.message(CreateDealStates.details)
async def process_details(message: Message, state: FSMContext):
    details = (message.text or "").strip()
    if len(details) < 2:
        await message.answer("❗️ Խնդրում եմ գրել գործարքի նկարագրությունը։", reply_markup=cancel_kb())
        return

    await state.update_data(details=details)
    await state.set_state(CreateDealStates.counterparty_id)
    await message.answer(
        "Ուղարկեք երկրորդ մասնակցի Telegram ID-ն (թվերով) կամ գրեք <code>0</code>, եթե հղումով է միանալու՝",
        reply_markup=cancel_kb(),
        parse_mode="HTML",
    )


@router.message(CreateDealStates.counterparty_id)
async def process_counterparty(message: Message, bot: Bot, state: FSMContext):
    raw = (message.text or "").strip()
    if not raw.isdigit():
        await message.answer("❗️ Գրեք միայն թվային Telegram ID կամ <code>0</code>։", reply_markup=cancel_kb(), parse_mode="HTML")
        return

    other_id = int(raw)
    if other_id == message.from_user.id:
        await message.answer("❗️ Հնարավոր չէ նշել սեփական ID-ն։ Գրեք մյուս մասնակցի ID-ն կամ <code>0</code>։", reply_markup=cancel_kb(), parse_mode="HTML")
        return

    data = await state.get_data()
    role_key = data["creator_role"]
    amount = data["amount"]
    details = data["details"]
    creator_id = message.from_user.id
    buyer_id = creator_id if role_key == "buyer" else (other_id if other_id > 0 else None)
    seller_id = creator_id if role_key == "seller" else (other_id if other_id > 0 else None)
    now_str = datetime.utcnow().strftime("%Y-%m-%d %H:%M")

    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            """
            INSERT INTO deals (creator_id, creator_role, buyer_id, seller_id, amount, details, status, created_at)
            VALUES (?, ?, ?, ?, ?, ?, 'open', ?)
            """,
            (creator_id, role_key, buyer_id, seller_id, amount, details, now_str),
        )
        await db.commit()
        deal_id = cur.lastrowid

    await state.clear()
    role_icon = BTN_BUYER if role_key == "buyer" else BTN_SELLER
    fee = round(amount * COMMISSION_PERCENT / 100, 2)

    card_text = (
        f"🔗 <b>Գործարք #{deal_id}</b>\n"
        f"{role_icon} | <b>{amount:.2f}</b> (միջնորդավճար՝ {fee:.2f})\n"
        f"📝 {details}\n"
        f"📌 Կարգավիճակ՝ բաց է"
    )
    await message.answer(
        f"✅ Գործարք <b>#{deal_id}</b> ստեղծվեց։\n\n{card_text}",
        reply_markup=main_menu_kb(),
        parse_mode="HTML",
    )

    if other_id > 0:
        try:
            await bot.send_message(
                other_id,
                f"📩 Դուք հրավիրված եք Գարանտ գործարքի՝\n\n{card_text}",
                reply_markup=deal_action_kb(deal_id, "open", "seller" if role_key == "buyer" else "buyer"),
                parse_mode="HTML",
            )
        except Exception:
            await message.answer("⚠️ Չհաջողվեց ծանուցել մյուս մասնակցին (հնարավոր է դեռ չի սեղմել /start)։")


@router.message(F.text == BTN_MY_DEALS)
async def my_deals(message: Message):
    uid = message.from_user.id
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            """
            SELECT id, creator_role, buyer_id, seller_id, amount, details, status
            FROM deals
            WHERE creator_id = ? OR buyer_id = ? OR seller_id = ?
            ORDER BY id DESC LIMIT 10
            """,
            (uid, uid, uid),
        )
        rows = await cur.fetchall()

    if not rows:
        await message.answer("📋 <b>ՁԵՐ ԳՈՐԾԱՐՔՆԵՐԸ</b>\n\nԱռայժմ գործարքներ չկան։", reply_markup=main_menu_kb(), parse_mode="HTML")
        return

    lines = ["📋 <b>ՁԵՐ ԳՈՐԾԱՐՔՆԵՐԸ</b>", "════════════════════"]
    inline_rows: list[list[InlineKeyboardButton]] = []
    for deal_id, c_role, buyer_id, seller_id, amount, details, status in rows:
        icon = BTN_BUYER if (buyer_id == uid or (buyer_id is None and c_role == "buyer")) else BTN_SELLER
        lines.append(
            f"🔗 <b>Գործարք #{deal_id}</b> [{status}]\n"
            f"{icon} | <b>{amount:.2f}</b>\n"
            f"{details}"
        )
        if status not in ("completed", "cancelled"):
            role_for_user = "buyer" if buyer_id == uid else "seller"
            inline_rows.append([
                InlineKeyboardButton(text=f"⚙️ Կառավարել #{deal_id}", callback_data=f"manage_{deal_id}_{role_for_user}"),
                InlineKeyboardButton(text=f"❌ Չեղարկել #{deal_id}", callback_data=f"cancel_{deal_id}"),
            ])

    await message.answer(
        "\n\n".join(lines),
        reply_markup=InlineKeyboardMarkup(inline_keyboard=inline_rows) if inline_rows else main_menu_kb(),
        parse_mode="HTML",
    )


@router.callback_query(F.data.startswith("manage_"))
async def manage_deal_cb(callback: CallbackQuery):
    parts = callback.data.split("_")
    deal_id = int(parts[1])
    role = parts[2]
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute("SELECT amount, details, status, delivery_data FROM deals WHERE id = ?", (deal_id,))
        row = await cur.fetchone()
    if not row:
        await callback.answer("Գործարքը չի գտնվել", show_alert=True)
        return
    amount, details, status, deliv = row
    extra = f"\n🔐 Տվյալներ՝ <code>{deliv}</code>" if deliv else ""
    await callback.message.answer(
        f"⚙️ <b>Գործարք #{deal_id}</b>\n💰 Գումար՝ <b>{amount:.2f}</b>\n📝 {details}\n📌 Կարգավիճակ՝ <b>{status}</b>{extra}",
        reply_markup=deal_action_kb(deal_id, status, role),
        parse_mode="HTML",
    )
    await callback.answer()


@router.callback_query(F.data.startswith("join_"))
async def join_deal_cb(callback: CallbackQuery, bot: Bot):
    deal_id = int(callback.data.split("_")[1])
    uid = callback.from_user.id
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute("SELECT creator_id, creator_role, buyer_id, seller_id, status FROM deals WHERE id = ?", (deal_id,))
        row = await cur.fetchone()
        if not row or row[4] != "open":
            await callback.answer("Գործարքն արդեն փակ է կամ միացված", show_alert=True)
            return
        creator_id, c_role, buyer_id, seller_id, _ = row
        if uid == creator_id:
            await callback.answer("Դուք արդեն այս գործարքի մասնակից եք", show_alert=True)
            return
        if c_role == "buyer":
            seller_id = uid
        else:
            buyer_id = uid
        await db.execute(
            "UPDATE deals SET buyer_id = ?, seller_id = ?, status = 'joined' WHERE id = ?",
            (buyer_id, seller_id, deal_id),
        )
        await db.commit()

    await callback.message.edit_text(f"✅ Դուք միացաք <b>Գործարք #{deal_id}</b>-ին։", parse_mode="HTML")
    await bot.send_message(
        creator_id,
        f"🤝 Մասնակից <code>{uid}</code>-ը միացավ <b>Գործարք #{deal_id}</b>-ին։ Կարող եք անցնել վճարմանը։",
        reply_markup=deal_action_kb(deal_id, "joined", c_role),
        parse_mode="HTML",
    )
    await callback.answer()


@router.callback_query(F.data.startswith("hold_"))
async def hold_from_balance_cb(callback: CallbackQuery, bot: Bot):
    deal_id = int(callback.data.split("_")[1])
    uid = callback.from_user.id
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute("SELECT buyer_id, seller_id, amount, status FROM deals WHERE id = ?", (deal_id,))
        row = await cur.fetchone()
        if not row or row[3] not in ("open", "joined"):
            await callback.answer("Գործարքը հասանելի չէ Hold-ի համար", show_alert=True)
            return
        buyer_id, seller_id, amount, _ = row
        if uid != buyer_id:
            await callback.answer("Միայն գնորդը կարող է սառեցնել գումարը", show_alert=True)
            return
        b_cur = await db.execute("SELECT balance FROM users WHERE user_id = ?", (uid,))
        b_row = await b_cur.fetchone()
        bal = float(b_row[0]) if b_row else 0.0
        if bal < amount:
            await callback.answer(f"Բալանսում բավարար միջոց չկա ({bal:.2f} / {amount:.2f})", show_alert=True)
            return
        await db.execute("UPDATE users SET balance = balance - ? WHERE user_id = ?", (amount, uid))
        await db.execute("UPDATE deals SET status = 'funded' WHERE id = ?", (deal_id,))
        await db.commit()

    await callback.message.answer(f"🔒 <b>{amount:.2f}</b> սառեցվեց (Hold) <b>Գործարք #{deal_id}</b>-ի համար։", parse_mode="HTML")
    if seller_id:
        await bot.send_message(
            seller_id,
            f"🔒 Գնորդը բալանսից սառեցրեց <b>{amount:.2f}</b> <b>Գործարք #{deal_id}</b>-ի համար։ Ուղարկեք տվյալները/իրավունքները։",
            reply_markup=deal_action_kb(deal_id, "funded", "seller"),
            parse_mode="HTML",
        )
    await callback.answer()


@router.callback_query(F.data.startswith("markpaid_"))
async def mark_paid_cb(callback: CallbackQuery, bot: Bot):
    deal_id = int(callback.data.split("_")[1])
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute("SELECT seller_id, amount FROM deals WHERE id = ?", (deal_id,))
        row = await cur.fetchone()
        if not row:
            return
        seller_id, amount = row
        await db.execute("UPDATE deals SET status = 'funded' WHERE id = ?", (deal_id,))
        await db.commit()

    await callback.message.answer(f"💳 Վճարումը նշվեց <b>Գործարք #{deal_id}</b>-ի համար (<b>{amount:.2f}</b>)։", parse_mode="HTML")
    if seller_id:
        await bot.send_message(
            seller_id,
            f"💳 Գնորդը նշեց, որ կատարել է <b>{amount:.2f}</b> վճարումը <b>Գործարք #{deal_id}</b>-ի համար։ Փոխանցեք տվյալները։",
            reply_markup=deal_action_kb(deal_id, "funded", "seller"),
            parse_mode="HTML",
        )
    await callback.answer()


@router.callback_query(F.data.startswith("deliver_"))
async def ask_delivery_cb(callback: CallbackQuery, state: FSMContext):
    deal_id = int(callback.data.split("_")[1])
    await state.set_state(DeliveryStates.waiting_data)
    await state.update_data(deal_id=deal_id)
    await callback.message.answer(
        f"🔐 <b>Գործարք #{deal_id}</b> — ուղարկեք ակաունտի տվյալները (login/password/2FA) կամ ալիքի/խմբի փոխանցման մանրամասները՝",
        reply_markup=cancel_kb(),
        parse_mode="HTML",
    )
    await callback.answer()


@router.message(DeliveryStates.waiting_data)
async def send_delivery_data(message: Message, bot: Bot, state: FSMContext):
    data = await state.get_data()
    deal_id = data["deal_id"]
    payload = (message.text or "").strip()
    if not payload:
        await message.answer("❗️ Խնդրում եմ ուղարկել տեքստային տվյալները։")
        return

    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute("SELECT buyer_id, details FROM deals WHERE id = ?", (deal_id,))
        row = await cur.fetchone()
        if not row:
            await state.clear()
            return
        buyer_id, details = row
        await db.execute("UPDATE deals SET delivery_data = ?, status = 'delivered' WHERE id = ?", (payload, deal_id))
        await db.commit()

    await state.clear()
    await message.answer(f"📤 Տվյալները փոխանցվեցին գնորդին (<b>Գործարք #{deal_id}</b>)։", reply_markup=main_menu_kb(), parse_mode="HTML")
    if buyer_id:
        await bot.send_message(
            buyer_id,
            f"📦 <b>Գործարք #{deal_id}</b> — վաճառողը փոխանցեց տվյալները՝\n"
            f"📝 {details}\n"
            f"🔐 <code>{payload}</code>\n\n"
            f"Ստուգեք ամեն ինչ և հաստատեք ստացումը։",
            reply_markup=deal_action_kb(deal_id, "delivered", "buyer"),
            parse_mode="HTML",
        )


@router.callback_query(F.data.startswith("complete_"))
async def complete_deal_cb(callback: CallbackQuery, bot: Bot):
    deal_id = int(callback.data.split("_")[1])
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute("SELECT buyer_id, seller_id, amount, status FROM deals WHERE id = ?", (deal_id,))
        row = await cur.fetchone()
        if not row or row[3] == "completed":
            await callback.answer("Գործարքն արդեն ավարտված է", show_alert=True)
            return
        buyer_id, seller_id, amount, _ = row
        fee = round(amount * COMMISSION_PERCENT / 100, 2)
        seller_payout = round(amount - fee, 2)

        await db.execute("UPDATE deals SET status = 'completed' WHERE id = ?", (deal_id,))
        if seller_id:
            await db.execute(
                "INSERT OR IGNORE INTO users (user_id, balance) VALUES (?, 0.0)",
                (seller_id,),
            )
            await db.execute("UPDATE users SET balance = balance + ? WHERE user_id = ?", (seller_payout, seller_id))

            ref_cur = await db.execute("SELECT referrer_id FROM users WHERE user_id = ?", (seller_id,))
            ref_row = await ref_cur.fetchone()
            if ref_row and ref_row[0]:
                ref_bonus = round(fee * REFERRAL_PERCENT / 100, 2)
                if ref_bonus > 0:
                    await db.execute(
                        "UPDATE users SET balance = balance + ?, ref_earnings = ref_earnings + ? WHERE user_id = ?",
                        (ref_bonus, ref_bonus, ref_row[0]),
                    )
        await db.commit()

    await callback.message.answer(f"🎉 <b>Գործարք #{deal_id}</b> հաջողությամբ ավարտվեց։", parse_mode="HTML")
    if seller_id:
        await bot.send_message(
            seller_id,
            f"💸 Գնորդը հաստատեց <b>Գործարք #{deal_id}</b>-ը։ Ձեր բալանսին գրանցվեց <b>{seller_payout:.2f}</b>։",
            parse_mode="HTML",
        )
    await callback.answer()


@router.callback_query(F.data.startswith("dispute_"))
async def dispute_cb(callback: CallbackQuery, bot: Bot):
    deal_id = int(callback.data.split("_")[1])
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("UPDATE deals SET status = 'dispute' WHERE id = ?", (deal_id,))
        cur = await db.execute("SELECT buyer_id, seller_id, amount, details, delivery_data FROM deals WHERE id = ?", (deal_id,))
        row = await cur.fetchone()
        await db.commit()

    await callback.message.answer(f"⚠️ <b>Գործարք #{deal_id}</b>-ով բացվեց վեճ։ Ադմինիստրատորը կմիջամտի։", parse_mode="HTML")
    if row:
        buyer_id, seller_id, amount, details, deliv = row
        await bot.send_message(
            ADMIN_ID,
            f"🚨 <b>ՎԵՃ — Գործարք #{deal_id}</b>\n"
            f"Գնորդ՝ <code>{buyer_id}</code> | Վաճառող՝ <code>{seller_id}</code>\n"
            f"💰 Գումար՝ <b>{amount:.2f}</b>\n"
            f"📝 {details}\n"
            f"🔐 <code>{deliv or 'Չկա'}</code>",
            parse_mode="HTML",
        )
    await callback.answer()


@router.callback_query(F.data.startswith("cancel_"))
async def cancel_deal_cb(callback: CallbackQuery):
    deal_id = int(callback.data.split("_")[1])
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute("SELECT buyer_id, amount, status FROM deals WHERE id = ?", (deal_id,))
        row = await cur.fetchone()
        if not row:
            return
        buyer_id, amount, status = row
        if status == "funded" and buyer_id:
            await db.execute("UPDATE users SET balance = balance + ? WHERE user_id = ?", (amount, buyer_id))
        await db.execute("UPDATE deals SET status = 'cancelled' WHERE id = ?", (deal_id,))
        await db.commit()

    await callback.message.answer(f"❌ <b>Գործարք #{deal_id}</b> չեղարկվեց։", parse_mode="HTML")
    await callback.answer()


@router.message(F.text == BTN_CABINET)
async def cabinet_view(message: Message):
    uid = message.from_user.id
    async with aiosqlite.connect(DB_PATH) as db:
        await ensure_user(db, message)
        u_cur = await db.execute("SELECT balance, ref_earnings FROM users WHERE user_id = ?", (uid,))
        u_row = await u_cur.fetchone()
        d_cur = await db.execute(
            "SELECT COUNT(*) FROM deals WHERE (creator_id = ? OR buyer_id = ? OR seller_id = ?) AND status = 'completed'",
            (uid, uid, uid),
        )
        d_row = await d_cur.fetchone()

    balance = float(u_row[0]) if u_row else 0.0
    ref_earn = float(u_row[1]) if u_row else 0.0
    done_cnt = int(d_row[0]) if d_row else 0

    await message.answer(
        f"💼 <b>ԱՆՁՆԱԿԱՆ ԿԱԲԻՆԵՏ</b>\n\n"
        f"🆔 ID՝ <code>{uid}</code>\n"
        f"💰 Բալանս՝ <b>{balance:.2f}</b>\n"
        f"🎁 Ռեֆերալային եկամուտ՝ <b>{ref_earn:.2f}</b>\n"
        f"✅ Ավարտված գործարքներ՝ <b>{done_cnt}</b>",
        reply_markup=cabinet_inline_kb(),
        parse_mode="HTML",
    )


# --- ➕ ՀԱՄԱԼՐԵԼ (CryptoBot) ---
@router.callback_query(F.data == "wallet_topup")
async def wallet_topup_start(callback: CallbackQuery, state: FSMContext):
    await state.set_state(WalletStates.topup_amount)
    await callback.message.answer(
        f"💎 <b>Համալրում CryptoBot-ով ({CRYPTO_ASSET})</b>\n\n"
        f"Գրեք գումարը {CRYPTO_ASSET}-ով (օրինակ՝ <code>10</code> կամ <code>5.50</code>)՝",
        reply_markup=cancel_kb(),
        parse_mode="HTML",
    )
    await callback.answer()


@router.message(WalletStates.topup_amount)
async def wallet_topup_amount(message: Message, state: FSMContext):
    raw = (message.text or "").replace(",", ".").strip()
    try:
        crypto_amount = round(float(raw), 2)
        if crypto_amount <= 0:
            raise ValueError()
    except ValueError:
        await message.answer("❗️ Գրեք ճիշտ դրական գումար։", reply_markup=cancel_kb())
        return

    uid = message.from_user.id
    credited_amount = round(crypto_amount * RATE_PER_ASSET, 2)

    try:
        invoice = await create_cryptobot_invoice(
            amount=crypto_amount,
            asset=CRYPTO_ASSET,
            description=f"Համալրում ID {uid}",
        )
    except Exception as e:
        logging.exception("Failed to create CryptoBot invoice: %s", e)
        await message.answer(
            "❌ Չհաջողվեց ստեղծել CryptoBot հաշիվ։ Ստուգեք `CRYPTO_PAY_TOKEN`-ը։",
            reply_markup=main_menu_kb(),
        )
        await state.clear()
        return

    invoice_id = int(invoice["invoice_id"])
    pay_url = invoice.get("bot_invoice_url") or invoice.get("pay_url")
    now_str = datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S")

    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            """
            INSERT INTO crypto_invoices (invoice_id, user_id, asset, crypto_amount, credited_amount, status, created_at)
            VALUES (?, ?, ?, ?, ?, 'active', ?)
            """,
            (invoice_id, uid, CRYPTO_ASSET, crypto_amount, credited_amount, now_str),
        )
        await db.commit()

    await state.clear()
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="💎 Վճարել CryptoBot-ով", url=pay_url)],
            [InlineKeyboardButton(text="🔄 Ստուգել վճարումը", callback_data=f"check_crypto_{invoice_id}")],
        ]
    )
    await message.answer(
        f"🧾 <b>Հաշիվ #{invoice_id} ստեղծվեց</b>\n\n"
        f"💰 Գումար՝ <b>{crypto_amount:.2f} {CRYPTO_ASSET}</b>\n"
        f"📥 Բալանսին կնստի՝ <b>{credited_amount:.2f}</b>\n\n"
        f"Սեղմեք վճարման կոճակը, վճարեք CryptoBot-ում և հետո սեղմեք «Ստուգել վճարումը»։",
        reply_markup=kb,
        parse_mode="HTML",
    )


@router.callback_query(F.data.startswith("check_crypto_"))
async def cryptobot_check_payment(callback: CallbackQuery, bot: Bot):
    invoice_id = int(callback.data.split("_")[2])
    uid = callback.from_user.id

    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            "SELECT user_id, credited_amount, status FROM crypto_invoices WHERE invoice_id = ?",
            (invoice_id,),
        )
        row = await cur.fetchone()
        if not row:
            await callback.answer("Հաշիվը չի գտնվել", show_alert=True)
            return
        owner_id, credited_amount, local_status = row
        if owner_id != uid:
            await callback.answer("Այս հաշիվը ձերը չէ", show_alert=True)
            return
        if local_status == "paid":
            await callback.answer("Այս վճարումն արդեն հաշվարկված է", show_alert=True)
            return

        inv = await get_cryptobot_invoice(invoice_id)
        if not inv or inv.get("status") != "paid":
            await callback.answer("Վճարումը դեռ հաստատված չէ (փորձեք մի քանի վայրկյան անց)", show_alert=True)
            return

        await db.execute("UPDATE crypto_invoices SET status = 'paid' WHERE invoice_id = ?", (invoice_id,))
        await db.execute("INSERT OR IGNORE INTO users (user_id, balance) VALUES (?, 0.0)", (uid,))
        await db.execute("UPDATE users SET balance = balance + ? WHERE user_id = ?", (credited_amount, uid))
        await db.commit()

    await callback.message.edit_text(
        f"✅ <b>Վճարումը հաստատվեց։</b>\n\n"
        f"Ձեր բալանսին ավելացավ <b>{credited_amount:.2f}</b>։",
        parse_mode="HTML",
    )
    await bot.send_message(
        ADMIN_ID,
        f"💎 <b>CryptoBot համալրում</b>\n"
        f"👤 Օգտատեր՝ <code>{uid}</code>\n"
        f"🧾 Invoice ID՝ <code>{invoice_id}</code>\n"
        f"💰 Գրանցվեց՝ <b>{credited_amount:.2f}</b>",
        parse_mode="HTML",
    )
    await callback.answer()


# --- 💸 ԿԱՆԽԻԿԱՑՆԵԼ ---
@router.callback_query(F.data == "wallet_withdraw")
async def wallet_withdraw_start(callback: CallbackQuery, state: FSMContext):
    uid = callback.from_user.id
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute("SELECT balance FROM users WHERE user_id = ?", (uid,))
        row = await cur.fetchone()
    bal = float(row[0]) if row else 0.0
    if bal <= 0:
        await callback.answer("Բալանսում կանխիկացնելու գումար չկա", show_alert=True)
        return

    await state.set_state(WalletStates.withdraw_amount)
    await callback.message.answer(
        f"💸 <b>Կանխիկացում</b>\n\nՁեր առկա բալանսը՝ <b>{bal:.2f}</b>\nԳրեք կանխիկացվող գումարը՝",
        reply_markup=cancel_kb(),
        parse_mode="HTML",
    )
    await callback.answer()


@router.message(WalletStates.withdraw_amount)
async def wallet_withdraw_amount(message: Message, state: FSMContext):
    raw = (message.text or "").replace(",", ".").strip()
    try:
        amount = round(float(raw), 2)
        if amount <= 0:
            raise ValueError()
    except ValueError:
        await message.answer("❗️ Գրեք ճիշտ դրական գումար։", reply_markup=cancel_kb())
        return

    uid = message.from_user.id
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute("SELECT balance FROM users WHERE user_id = ?", (uid,))
        row = await cur.fetchone()
    bal = float(row[0]) if row else 0.0
    if amount > bal:
        await message.answer(f"❗️ Բալանսում բավարար գումար չկա (առկա է՝ <b>{bal:.2f}</b>)։", reply_markup=cancel_kb(), parse_mode="HTML")
        return

    await state.update_data(withdraw_amount=amount)
    await state.set_state(WalletStates.withdraw_requisites)
    await message.answer(
        "💳 Գրեք ստացման տվյալները (CryptoBot հաշիվ, քարտի համար կամ փոխանցման մանրամասներ)՝",
        reply_markup=cancel_kb(),
    )


@router.message(WalletStates.withdraw_requisites)
async def wallet_withdraw_requisites(message: Message, bot: Bot, state: FSMContext):
    req = (message.text or "").strip()
    if len(req) < 3:
        await message.answer("❗️ Խնդրում եմ գրել ստացման տվյալները։", reply_markup=cancel_kb())
        return

    data = await state.get_data()
    amount = float(data["withdraw_amount"])
    await state.clear()

    uid = message.from_user.id
    username = f"@{message.from_user.username}" if message.from_user.username else "առանց @"

    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute("SELECT balance FROM users WHERE user_id = ?", (uid,))
        row = await cur.fetchone()
        bal = float(row[0]) if row else 0.0
        if bal < amount:
            await message.answer("❗️ Բալանսում բավարար գումար չկա։", reply_markup=main_menu_kb())
            return
        await db.execute("UPDATE users SET balance = balance - ? WHERE user_id = ?", (amount, uid))
        await db.commit()

    admin_kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="✅ Հաստատել կանխիկացումը", callback_data=f"wd_ok_{uid}_{amount}"),
                InlineKeyboardButton(text="❌ Մերժել ու վերադարձնել", callback_data=f"wd_no_{uid}_{amount}"),
            ]
        ]
    )

    await message.answer(
        f"📨 Կանխիկացման հայտը (<b>{amount:.2f}</b>) ընդունվեց և ուղարկվեց ադմինիստրատորին։",
        reply_markup=main_menu_kb(),
        parse_mode="HTML",
    )
    await bot.send_message(
        ADMIN_ID,
        f"💸 <b>ՆՈՐ ԿԱՆԽԻԿԱՑՄԱՆ ՀԱՅՏ</b>\n"
        f"👤 Օգտատեր՝ <code>{uid}</code> ({username})\n"
        f"💰 Գումար՝ <b>{amount:.2f}</b>\n"
        f"💳 Տվյալներ՝ <code>{req}</code>",
        reply_markup=admin_kb,
        parse_mode="HTML",
    )


@router.callback_query(F.data.startswith("wd_ok_"))
async def wd_approve_cb(callback: CallbackQuery, bot: Bot):
    if callback.from_user.id != ADMIN_ID:
        await callback.answer("Միայն ադմինի համար", show_alert=True)
        return
    _, _, uid_str, amt_str = callback.data.split("_")
    uid = int(uid_str)
    amount = float(amt_str)

    await callback.message.edit_text(f"✅ Կանխիկացումը հաստատվեց՝ <code>{uid}</code> (<b>{amount:.2f}</b>)։", parse_mode="HTML")
    await bot.send_message(uid, f"✅ Ձեր <b>{amount:.2f}</b> կանխիկացման հայտը հաստատվեց և փոխանցվեց։", parse_mode="HTML")
    await callback.answer()


@router.callback_query(F.data.startswith("wd_no_"))
async def wd_reject_cb(callback: CallbackQuery, bot: Bot):
    if callback.from_user.id != ADMIN_ID:
        await callback.answer("Միայն ադմինի համար", show_alert=True)
        return
    _, _, uid_str, amt_str = callback.data.split("_")
    uid = int(uid_str)
    amount = float(amt_str)

    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("UPDATE users SET balance = balance + ? WHERE user_id = ?", (amount, uid))
        await db.commit()

    await callback.message.edit_text(f"❌ Կանխիկացումը մերժվեց, <b>{amount:.2f}</b> վերադարձվեց <code>{uid}</code>-ի բալանսին։", parse_mode="HTML")
    await bot.send_message(uid, f"❌ Ձեր <b>{amount:.2f}</b> կանխիկացման հայտը մերժվեց, գումարը վերադարձվեց բալանսին։", parse_mode="HTML")
    await callback.answer()


@router.message(F.text == BTN_REFERRALS)
async def referrals_view(message: Message, bot: Bot):
    me = await bot.get_me()
    ref_link = f"https://t.me/{me.username}?start={message.from_user.id}"
    await message.answer(
        f"👥 <b>Ռեֆերալային ծրագիր</b>\n\n"
        f"Հրավիրեք ընկերներին և ստացեք <b>{REFERRAL_PERCENT:.0f}%</b> գործարքների միջնորդավճարից։\n\n"
        f"Ձեր հղումը՝\n{ref_link}",
        reply_markup=main_menu_kb(),
        parse_mode="HTML",
    )


@router.message(F.text == BTN_ABOUT)
async def about_view(message: Message):
    days_active = max(1, (datetime.utcnow() - START_DATE).days)
    async with aiosqlite.connect(DB_PATH) as db:
        u_cur = await db.execute("SELECT COUNT(*) FROM users")
        total_users = (await u_cur.fetchone())[0]

        today_str = datetime.utcnow().strftime("%Y-%m-%d")
        t_cur = await db.execute("SELECT COUNT(*) FROM users WHERE created_at LIKE ?", (f"{today_str}%",))
        new_today = (await t_cur.fetchone())[0]

        c_cur = await db.execute("SELECT COUNT(*), COALESCE(SUM(amount), 0.0) FROM deals WHERE status = 'completed'")
        done_count, done_sum = await c_cur.fetchone()

        b_cur = await db.execute("SELECT COALESCE(SUM(balance), 0.0) FROM users")
        total_bal = (await b_cur.fetchone())[0]

    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="💬 Կարծիքներ / Չատ", url=REVIEWS_CHAT_URL)]
    ])
    text = (
        f"📊 <b>Ընդհանուր վիճակագրություն ⬇</b>\n"
        f"├ 🕒 Աշխատում ենք (օր)՝ <b>{days_active}</b>\n"
        f"├ 👤 Ընդամենը օգտատերեր՝ <b>{total_users}</b>\n"
        f"└ 🆕 Նոր օգտատերեր այսօր՝ <b>{new_today}</b>\n"
        f"════════════════════\n"
        f"<b>Գործարքներ.</b>\n"
        f"├ 🤝 Գործարքներ կատարվել է՝ <b>{done_count}</b>\n"
        f"└ 💵 Գործարքների գումար՝ <b>{float(done_sum):.2f}</b>\n"
        f"════════════════════\n"
        f"<b>Ֆինանսներ.</b>\n"
        f"├ 📥 Բալանսներում ընդամենը՝ <b>{float(total_bal):.2f}</b>\n"
        f"└ 📤 Վճարված գործարքների ծավալ՝ <b>{float(done_sum):.2f}</b>"
    )
    await message.answer(text, reply_markup=kb, parse_mode="HTML")


@router.message(F.text == BTN_HELP)
async def help_view(message: Message):
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🚀 Ուզում եմ նման բոտ", url=SUPPORT_URL)],
        [InlineKeyboardButton(text="⚠️ Գտա խնդիր կամ բագ", url=SUPPORT_URL)],
    ])
    text = (
        "❓ <b>Օգնություն</b>\n\n"
        "Այս բոտն օգնում է անվտանգ անցկացնել գործարքները։\n\n"
        "1. Ստեղծեք գործարք\n"
        "2. Նշեք գումարը և մանրամասները\n"
        "3. Ավելացրեք երկրորդ մասնակցին\n"
        "4. Անցկացրեք գործարքը բոտի չատում\n"
        "5. Հաստատեք ապրանքի/տվյալների ստացումը\n\n"
        f"Միջնորդավճար՝ <b>{COMMISSION_PERCENT:.0f}%</b>"
    )
    await message.answer(text, reply_markup=kb, parse_mode="HTML")


@router.message(Command("addbal"))
async def admin_add_balance(message: Message, command: CommandObject):
    if message.from_user.id != ADMIN_ID:
        return
    if not command.args:
        await message.answer("Օգտագործում՝ <code>/addbal USER_ID AMOUNT</code>", parse_mode="HTML")
        return
    parts = command.args.split()
    if len(parts) != 2 or not parts[0].isdigit():
        await message.answer("Օգտագործում՝ <code>/addbal USER_ID AMOUNT</code>", parse_mode="HTML")
        return
    target_id = int(parts[0])
    try:
        delta = float(parts[1].replace(",", "."))
    except ValueError:
        await message.answer("Սխալ գումար։")
        return

    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute("INSERT OR IGNORE INTO users (user_id, balance) VALUES (?, 0.0)", (target_id,))
        await db.execute("UPDATE users SET balance = balance + ? WHERE user_id = ?", (delta, target_id))
        await db.commit()

    await message.answer(f"✅ <code>{target_id}</code> օգտատիրոջ բալանսը փոփոխվեց <b>{delta:+.2f}</b>-ով։", parse_mode="HTML")


async def main():
    await init_db()
    bot = Bot(token=BOT_TOKEN)
    dp = Dispatcher()
    dp.include_router(router)
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())