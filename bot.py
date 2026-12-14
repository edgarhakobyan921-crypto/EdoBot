import asyncio
import logging
import os
import sqlite3
from datetime import datetime
from html import escape
from pathlib import Path

from aiogram import Bot, Dispatcher, F
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.filters import Command, CommandStart
from aiogram.types import (
    Message, CallbackQuery, InlineKeyboardMarkup, InlineKeyboardButton,
    ReplyKeyboardMarkup, KeyboardButton, LabeledPrice, PreCheckoutQuery
)

BASE_DIR = Path(__file__).resolve().parent

TOKEN = os.getenv("BOT_TOKEN", "9081518200:AAFLzSYqkS2Mjvf7epozn1L9HGroL0rC7O8").strip()
ADMIN_ID = int(os.getenv("ADMIN_ID", "8198455481"))
SUPPORT = os.getenv("SUPPORT_USERNAME", "Edo_Hakobyan").lstrip("@")
CARD_BANK = os.getenv("CARD_BANK", "Ameriabank")
CARD_NUMBER = os.getenv("CARD_NUMBER", "4083060017694403")
CARD_HOLDER = os.getenv("CARD_HOLDER", "Edgar Hakobyan")
DB_PATH = os.getenv("DB_PATH", str(BASE_DIR / "edo_services.db"))

REF_TARGET = 10
REF_BONUS_AMD = 500

if not TOKEN:
    raise RuntimeError("BOT_TOKEN-ը նշված չէ։ Ավելացրու այն միջավայրի փոփոխականներում։")

logging.basicConfig(level=logging.INFO)
bot = Bot(TOKEN, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
dp = Dispatcher()

BOT_USERNAME: str = ""

DEFAULT_SERVICES = {
    "ai_video": {"name": "🎬 AI վիդեո", "description": "Անվանական, ամանորյա, ծննդյան և գովազդային AI վիդեոներ։", "amd": 2000, "stars": 50},
    "song": {"name": "🎵 Տեքստից երգ", "description": "Քո տեքստից՝ անհատական երգ։", "amd": 1000, "stars": 25},
    "telegram_bot": {"name": "🤖 Telegram բոտ", "description": "Պատվերով Telegram բոտերի պատրաստում։", "amd": 10000, "stars": 250},
    "stickers": {"name": "✨ Ստիկերներ և emoji", "description": "Անհատական ստիկերներ, emoji և GIF-եր։", "amd": 1000, "stars": 25},
    "logo": {"name": "🎨 Լոգո և դիզայն", "description": "Լոգոներ, գովազդային նկարներ և դիզայն։", "amd": 3000, "stars": 75},
    "website": {"name": "🌐 Կայք", "description": "Պարզ և բիզնես կայքերի պատրաստում։", "amd": 15000, "stars": 375},
    "other": {"name": "💡 Այլ ծառայություն", "description": "Ունես այլ գաղափա՞ր։ Նկարագրիր այն։", "amd": 0, "stars": 0},
}

SERVICES: dict[str, dict] = {}

# User & admin states
pending_order: dict[int, str] = {}
pending_stars_order: dict[int, str] = {}
topup_waiting_amount: set[int] = set()
topup_waiting_receipt: dict[int, int] = {}
admin_state: dict[int, dict] = {}


def clear_user_states(uid: int) -> None:
    pending_order.pop(uid, None)
    pending_stars_order.pop(uid, None)
    topup_waiting_amount.discard(uid)
    topup_waiting_receipt.pop(uid, None)
    admin_state.pop(uid, None)


def now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


def db():
    db_file = Path(DB_PATH)
    if db_file.parent and str(db_file.parent) not in ("", "."):
        db_file.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(str(db_file), timeout=30.0)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA busy_timeout = 30000")
    return con


def init_db():
    global SERVICES
    with db() as con:
        con.execute("PRAGMA journal_mode = WAL;")
        con.executescript("""
        CREATE TABLE IF NOT EXISTS users(
            user_id INTEGER PRIMARY KEY,
            username TEXT,
            full_name TEXT,
            balance INTEGER NOT NULL DEFAULT 0,
            referred_by INTEGER DEFAULT NULL,
            ref_bonus_claimed INTEGER NOT NULL DEFAULT 0,
            ref_bonus_claims INTEGER NOT NULL DEFAULT 0,
            joined_at TEXT
        );
        CREATE TABLE IF NOT EXISTS orders(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER,
            service_key TEXT,
            details TEXT,
            price_amd INTEGER,
            price_stars INTEGER,
            payment_method TEXT DEFAULT 'pending',
            status TEXT,
            created_at TEXT
        );
        CREATE TABLE IF NOT EXISTS topups(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER,
            amount INTEGER,
            photo_id TEXT,
            status TEXT,
            created_at TEXT
        );
        CREATE TABLE IF NOT EXISTS ledger(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER,
            amount INTEGER,
            note TEXT,
            created_at TEXT
        );
        CREATE TABLE IF NOT EXISTS service_prices(
            service_key TEXT PRIMARY KEY,
            amd INTEGER NOT NULL,
            stars INTEGER NOT NULL
        );
        """)
        user_cols = [r["name"] for r in con.execute("PRAGMA table_info(users)").fetchall()]
        if "referred_by" not in user_cols:
            con.execute("ALTER TABLE users ADD COLUMN referred_by INTEGER DEFAULT NULL")
        if "ref_bonus_claimed" not in user_cols:
            con.execute("ALTER TABLE users ADD COLUMN ref_bonus_claimed INTEGER NOT NULL DEFAULT 0")
        if "ref_bonus_claims" not in user_cols:
            con.execute("ALTER TABLE users ADD COLUMN ref_bonus_claims INTEGER NOT NULL DEFAULT 0")

        # Եթե հին բազայում ref_bonus_claimed=1 է եղել, միգրացնենք ref_bonus_claims-ի
        con.execute("""
            UPDATE users
            SET ref_bonus_claims = CASE
                WHEN ref_bonus_claimed = 1 AND ref_bonus_claims = 0 THEN 1
                ELSE ref_bonus_claims
            END
        """)

        order_cols = [r["name"] for r in con.execute("PRAGMA table_info(orders)").fetchall()]
        if "payment_method" not in order_cols:
            con.execute("ALTER TABLE orders ADD COLUMN payment_method TEXT DEFAULT 'pending'")

        for key, item in DEFAULT_SERVICES.items():
            con.execute("""
                INSERT INTO service_prices(service_key, amd, stars)
                VALUES(?, ?, ?)
                ON CONFLICT(service_key) DO NOTHING
            """, (key, item["amd"], item["stars"]))

        price_rows = {
            r["service_key"]: (int(r["amd"]), int(r["stars"]))
            for r in con.execute("SELECT service_key, amd, stars FROM service_prices").fetchall()
        }

    SERVICES = {}
    for key, item in DEFAULT_SERVICES.items():
        amd_val, stars_val = price_rows.get(key, (item["amd"], item["stars"]))
        SERVICES[key] = {
            "name": item["name"],
            "description": item["description"],
            "amd": amd_val,
            "stars": stars_val,
        }


def register_user(user, referrer_id: int | None = None) -> tuple[bool, int | None]:
    """
    Գրանցում է օգտատիրոջը։ Եթե նոր է և ունի վավեր հրավիրող (referrer_id),
    կցում է հրավիրողին և վերադարձնում (True, referrer_id)։
    """
    if not user:
        return False, None
    uid = user.id
    with db() as con:
        con.execute("BEGIN IMMEDIATE")
        existing = con.execute("SELECT user_id FROM users WHERE user_id=?", (uid,)).fetchone()
        if existing:
            con.execute(
                "UPDATE users SET username=?, full_name=? WHERE user_id=?",
                (user.username or "", user.full_name or "", uid)
            )
            return False, None

        valid_ref: int | None = None
        if referrer_id and referrer_id != uid:
            ref_row = con.execute("SELECT user_id FROM users WHERE user_id=?", (referrer_id,)).fetchone()
            if ref_row:
                valid_ref = referrer_id

        con.execute("""
            INSERT INTO users(user_id, username, full_name, balance, referred_by, ref_bonus_claimed, ref_bonus_claims, joined_at)
            VALUES(?, ?, ?, 0, ?, 0, 0, ?)
        """, (uid, user.username or "", user.full_name or "", valid_ref, now_iso()))
        return True, valid_ref


def get_referral_stats(user_id: int) -> tuple[int, int, int]:
    """
    Վերադարձնում է՝ (total_referrals, claims_used, unclaimed_bonuses)
    """
    with db() as con:
        cnt_row = con.execute(
            "SELECT COUNT(*) AS n FROM users WHERE referred_by=?",
            (user_id,)
        ).fetchone()
        total_refs = int(cnt_row["n"]) if cnt_row else 0

        u_row = con.execute(
            "SELECT ref_bonus_claims FROM users WHERE user_id=?",
            (user_id,)
        ).fetchone()
        claims_used = int(u_row["ref_bonus_claims"]) if u_row else 0

        unclaimed = max(0, (total_refs // REF_TARGET) - claims_used)
        return total_refs, claims_used, unclaimed


def get_balance(user_id: int) -> int:
    with db() as con:
        row = con.execute("SELECT balance FROM users WHERE user_id=?", (user_id,)).fetchone()
        return int(row["balance"]) if row else 0


def format_card_block(amount: int) -> str:
    masked_or_full = CARD_NUMBER or "Ավելացրու CARD_NUMBER փոփոխականը"
    holder = CARD_HOLDER or "Ավելացրու CARD_HOLDER փոփոխականը"
    return (
        f"💳 <b>Բալանսի լիցքավորում · Քայլ 2/2</b>\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"💰 Գումար՝ <b>{amount:,} ֏</b>\n"
        f"🏦 Բանկ՝ <b>{escape(CARD_BANK)}</b>\n"
        f"💳 Քարտ՝ <code>{escape(masked_or_full)}</code>\n"
        f"👤 Ստացող՝ <b>{escape(holder)}</b>\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        "📸 Փոխանցումից հետո ուղարկիր կտրոնի կամ փոխանցման <b>սքրինշոթը</b> (որպես նկար)։\n"
        "⏳ Բալանսը կավելացվի ադմինի կողմից մուտքը ստուգելուց հետո։"
    )


def cancel_inline_kb():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✖️ Չեղարկել", callback_data="action:cancel")]
    ])


def main_menu():
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="🛍 Ծառայություններ"), KeyboardButton(text="💰 Իմ բալանսը")],
            [KeyboardButton(text="📦 Իմ պատվերները"), KeyboardButton(text="👥 Ռեֆերալ")],
            [KeyboardButton(text="ℹ️ Ինչպես է աշխատում"), KeyboardButton(text="👨‍💻 Կապ մեզ հետ")]
        ],
        resize_keyboard=True,
        input_field_placeholder="Ընտրիր բաժինը կամ գործողությունը…"
    )


def services_kb():
    rows: list[list[InlineKeyboardButton]] = []
    keys = list(SERVICES.keys())
    for i in range(0, len(keys), 2):
        pair = keys[i:i + 2]
        row: list[InlineKeyboardButton] = []
        for key in pair:
            item = SERVICES[key]
            row.append(InlineKeyboardButton(text=item["name"], callback_data=f"service:{key}"))
        rows.append(row)
    return InlineKeyboardMarkup(inline_keyboard=rows)


def referral_kb(total_refs: int, unclaimed: int) -> InlineKeyboardMarkup:
    if unclaimed > 0:
        btn_text = f"🎁 Ստանալ ռեֆերալ բոնուսը (+{REF_BONUS_AMD:,} ֏)"
    else:
        in_cycle = total_refs % REF_TARGET
        btn_text = f"🎁 Ռեֆերալ բոնուս ({in_cycle}/{REF_TARGET})"
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=btn_text, callback_data="ref:claim")]
    ])


def admin_kb():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="📦 Պատվերներ", callback_data="admin:orders"),
         InlineKeyboardButton(text="💳 Սպասող լիցքավորումներ", callback_data="admin:topups")],
        [InlineKeyboardButton(text="📊 Վիճակագրություն", callback_data="admin:stats"),
         InlineKeyboardButton(text="📢 Ռասիլկա", callback_data="admin:broadcast")],
        [InlineKeyboardButton(text="💲 Գների կարգավորում", callback_data="admin:prices"),
         InlineKeyboardButton(text="💰 Բալանսի տրամադրում", callback_data="admin:setbal")],
    ])


def order_admin_kb(order_id: int):
    return InlineKeyboardMarkup(inline_keyboard=[
        [
            InlineKeyboardButton(text="⏳ Ընթացքում", callback_data=f"ord:{order_id}:in_progress"),
            InlineKeyboardButton(text="✅ Ավարտված", callback_data=f"ord:{order_id}:done"),
        ],
        [
            InlineKeyboardButton(text="❌ Չեղարկված", callback_data=f"ord:{order_id}:cancelled"),
        ]
    ])


async def notify_admin_order(order_id: int, user, item: dict, details: str, pay_label: str):
    uname = f"@{escape(user.username)}" if user.username else "չկա"
    text = (
        f"🆕 <b>Նոր պատվեր №{order_id}</b>\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"👤 <b>Հաճախորդ՝</b> {escape(user.full_name or 'Օգտատեր')} ({uname})\n"
        f"🆔 <b>ID՝</b> <code>{user.id}</code>\n"
        f"🛍 <b>Ծառայություն՝</b> {item['name']}\n"
        f"💳 <b>Վճարում՝</b> {escape(pay_label)}\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"📝 <b>Մանրամասներ՝</b>\n{escape(details)}"
    )
    try:
        await bot.send_message(ADMIN_ID, text, reply_markup=order_admin_kb(order_id))
    except Exception:
        logging.exception("Չհաջողվեց ուղարկել պատվերը ադմինին")


def create_order_record(user_id: int, service_key: str, details: str, payment_method: str, status: str) -> int:
    item = SERVICES[service_key]
    with db() as con:
        cur = con.execute("""
            INSERT INTO orders(user_id, service_key, details, price_amd, price_stars, payment_method, status, created_at)
            VALUES(?, ?, ?, ?, ?, ?, ?, ?)
        """, (user_id, service_key, details, item["amd"], item["stars"], payment_method, status, now_iso()))
        return int(cur.lastrowid)


def build_referral_text(uid: int, total_refs: int, claims_used: int, unclaimed: int) -> str:
    ref_link = f"https://t.me/{BOT_USERNAME}?start=ref_{uid}" if BOT_USERNAME else f"ref_{uid}"
    in_cycle = total_refs % REF_TARGET
    next_milestone = ((total_refs // REF_TARGET) + 1) * REF_TARGET
    left_for_next = next_milestone - total_refs

    bar_filled = "🟩" * in_cycle
    bar_empty = "⬜" * (REF_TARGET - in_cycle)

    if unclaimed > 0:
        status_line = (
            f"🎉 <b>Հասանելի բոնուս կա՝</b> կարող ես ստանալ <b>{unclaimed * REF_BONUS_AMD:,} ֏</b> "
            f"({unclaimed} × {REF_BONUS_AMD:,} ֏)։ Սեղմիր կոճակը ներքևում։"
        )
    else:
        status_line = (
            f"⏳ Հաջորդ <b>{REF_BONUS_AMD:,} ֏</b> բոնուսի համար մնացել է հրավիրել <b>{left_for_next}</b> հոգի "
            f"(նպատակը՝ <code>{next_milestone}</code> հրավիրված)։"
        )

    return (
        "👥 <b>ՌԵՖԵՐԱԼ ԾՐԱԳԻՐ · ԱՄԵՆ 10 ՀՈԳՈՒ ԴԻՄԱՑ 500 ֏</b>\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        f"Ամեն <b>{REF_TARGET}</b> նոր հրավիրված ընկերոջ դիմաց (ովքեր կսեղմեն <b>Start</b>) ստանում ես <b>{REF_BONUS_AMD:,} ֏</b> քո բալանսին՝ առանց սահմանափակման։\n\n"
        f"📊 <b>Ընդամենը հրավիրված՝</b> <code>{total_refs}</code>\n"
        f"🔄 <b>Ընթացիկ ցիկլ՝</b> <code>{in_cycle}/{REF_TARGET}</code>\n"
        f"🏆 <b>Ստացված բոնուսներ՝</b> <code>{claims_used}</code> անգամ ({claims_used * REF_BONUS_AMD:,} ֏)\n"
        f"{bar_filled}{bar_empty}\n\n"
        f"🔗 <b>Քո ռեֆերալ հղումը (սեղմիր՝ պատճենելու համար)՝</b>\n"
        f"<code>{escape(ref_link)}</code>\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        f"{status_line}"
    )


@dp.message(CommandStart())
async def start(message: Message):
    clear_user_states(message.from_user.id)

    ref_id: int | None = None
    parts = (message.text or "").split(maxsplit=1)
    if len(parts) > 1 and parts[1].startswith("ref_"):
        raw_ref = parts[1][4:].strip()
        if raw_ref.isdigit():
            ref_id = int(raw_ref)

    is_new, valid_ref = register_user(message.from_user, referrer_id=ref_id)
    if is_new and valid_ref:
        ref_count, _, _ = get_referral_stats(valid_ref)
        in_cycle = ref_count % REF_TARGET
        try:
            await bot.send_message(
                valid_ref,
                f"🎉 Քո ռեֆերալ հղումով միացավ նոր օգտատեր՝ <b>{escape(message.from_user.first_name or 'ընկեր')}</b>։\n"
                f"📊 Ընդամենը հրավիրված՝ <b>{ref_count}</b> (ընթացիկ ցիկլ՝ <b>{in_cycle}/{REF_TARGET}</b>)"
            )
        except Exception:
            logging.exception("Չհաջողվեց ծանուցել հրավիրողին")

    name = escape(message.from_user.first_name or "ընկեր")
    bal = get_balance(message.from_user.id)
    await message.answer(
        f"✨ <b>EDO SERVICES</b> · Բարի գալուստ, <b>{name}</b>։ 👋\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        "Այստեղ կարող ես արագ պատվիրել թվային ծառայություններ, լիցքավորել բալանսը, վճարել Stars-ով կամ հրավիրել ընկերների և ստանալ <b>500 ֏</b> բոնուս ամեն 10 հոգու դիմաց։\n\n"
        f"💰 <b>Ընթացիկ բալանս՝</b> <code>{bal:,} ֏</code>\n"
        "👇 Ընտրիր անհրաժեշտ բաժինը ներքևի մենյուից։",
        reply_markup=main_menu()
    )


@dp.message(F.text == "👥 Ռեֆերալ")
async def referral_menu(message: Message):
    clear_user_states(message.from_user.id)
    register_user(message.from_user)
    uid = message.from_user.id
    total_refs, claims_used, unclaimed = get_referral_stats(uid)
    await message.answer(
        build_referral_text(uid, total_refs, claims_used, unclaimed),
        reply_markup=referral_kb(total_refs, unclaimed)
    )


@dp.callback_query(F.data == "ref:claim")
async def claim_referral_bonus(call: CallbackQuery):
    uid = call.from_user.id
    register_user(call.from_user)

    with db() as con:
        con.execute("BEGIN IMMEDIATE")
        u_row = con.execute(
            "SELECT balance, ref_bonus_claims FROM users WHERE user_id=?",
            (uid,)
        ).fetchone()
        claims_used = int(u_row["ref_bonus_claims"]) if u_row else 0

        cnt_row = con.execute(
            "SELECT COUNT(*) AS n FROM users WHERE referred_by=?",
            (uid,)
        ).fetchone()
        total_refs = int(cnt_row["n"]) if cnt_row else 0

        unclaimed = max(0, (total_refs // REF_TARGET) - claims_used)
        if unclaimed <= 0:
            con.rollback()
            next_milestone = ((total_refs // REF_TARGET) + 1) * REF_TARGET
            left = next_milestone - total_refs
            return await call.answer(
                f"❌ Դեռ հասանելի բոնուս չկա ({total_refs} հրավիրված)։ Հաջորդ 500 ֏-ի համար մնացել է ևս {left} հոգի։",
                show_alert=True
            )

        reward_amount = REF_BONUS_AMD * unclaimed
        new_claims_used = claims_used + unclaimed
        con.execute(
            "UPDATE users SET balance = balance + ?, ref_bonus_claimed = 1, ref_bonus_claims = ? WHERE user_id=?",
            (reward_amount, new_claims_used, uid)
        )
        con.execute(
            "INSERT INTO ledger(user_id, amount, note, created_at) VALUES(?, ?, ?, ?)",
            (uid, reward_amount, f"Ռեֆերալ բոնուս ({unclaimed} × {REF_BONUS_AMD} ֏)", now_iso())
        )
        new_bal = int(con.execute("SELECT balance FROM users WHERE user_id=?", (uid,)).fetchone()["balance"])

    await call.answer(f"🎉 Շնորհավորում ենք։ +{reward_amount:,} ֏ ավելացվեց քո բալանսին։", show_alert=True)
    await call.message.edit_text(
        build_referral_text(uid, total_refs, new_claims_used, 0) + f"\n\n💰 <b>Նոր բալանս՝</b> <code>{new_bal:,} ֏</code>",
        reply_markup=referral_kb(total_refs, 0)
    )


@dp.message(Command("admin"))
async def admin(message: Message):
    if message.from_user.id != ADMIN_ID:
        return await message.answer("⛔ Այս բաժինը հասանելի է միայն ադմինին։")
    clear_user_states(message.from_user.id)
    await message.answer(
        "🛠 <b>EDO SERVICES · ԿԱՌԱՎԱՐՄԱՆ ԿԵՆՏՐՈՆ</b>\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        "Ընտրիր գործողությունը ստորև՝",
        reply_markup=admin_kb()
    )


@dp.callback_query(F.data == "action:cancel")
async def inline_cancel(call: CallbackQuery):
    clear_user_states(call.from_user.id)
    await call.message.edit_text("✖️ Գործողությունը չեղարկվեց։")
    await call.answer("Չեղարկված է")


@dp.message(Command("cancel"))
async def cancel(message: Message):
    clear_user_states(message.from_user.id)
    await message.answer("✖️ Գործողությունը չեղարկվեց։", reply_markup=main_menu())


@dp.message(F.text == "🛍 Ծառայություններ")
async def services(message: Message):
    clear_user_states(message.from_user.id)
    await message.answer(
        "🛍 <b>ՄԵՐ ԾԱՌԱՅՈՒԹՅՈՒՆՆԵՐԸ</b>\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        "Ընտրիր քեզ հետաքրքրող ծառայությունը՝ գներն ու մանրամասները տեսնելու համար․",
        reply_markup=services_kb()
    )


@dp.callback_query(F.data.startswith("service:"))
async def service_details(call: CallbackQuery):
    key = call.data.split(":", 1)[1]
    item = SERVICES.get(key)
    if not item:
        return await call.answer("Ծառայությունը չի գտնվել։", show_alert=True)

    bal = get_balance(call.from_user.id)
    text = (
        f"💎 <b>{item['name']}</b>\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"{escape(item['description'])}\n\n"
    )
    if item["amd"] > 0:
        text += (
            f"💵 <b>Արժեքը՝</b> <code>{item['amd']:,} ֏</code>\n"
            f"⭐ <b>Stars արժեքը՝</b> <code>{item['stars']} ⭐</code>\n"
            f"💰 <b>Քո բալանսը՝</b> <code>{bal:,} ֏</code>\n"
            f"━━━━━━━━━━━━━━━━━━━━"
        )
    else:
        text += (
            "💬 <b>Արժեքը՝</b> Ըստ մանրամասների քննարկման\n"
            "━━━━━━━━━━━━━━━━━━━━"
        )

    buttons = [[InlineKeyboardButton(text="📝 Պատվիրել (հետագա վճարում)", callback_data=f"order:{key}")]]
    if item["amd"] > 0:
        buttons.append([InlineKeyboardButton(text=f"💰 Վճարել բալանսից · {item['amd']:,} ֏", callback_data=f"pay:bal:{key}")])
    if item["stars"] > 0:
        buttons.append([InlineKeyboardButton(text=f"⭐ Վճարել Stars-ով · {item['stars']} ⭐", callback_data=f"pay:stars:{key}")])
    buttons.append([InlineKeyboardButton(text="⬅️ Բոլոր ծառայությունները", callback_data="back:services")])

    await call.message.edit_text(text, reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons))
    await call.answer()


@dp.callback_query(F.data == "back:services")
async def back_services(call: CallbackQuery):
    await call.message.edit_text(
        "🛍 <b>ՄԵՐ ԾԱՌԱՅՈՒԹՅՈՒՆՆԵՐԸ</b>\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        "Ընտրիր քեզ հետաքրքրող ծառայությունը՝ գներն ու մանրամասները տեսնելու համար․",
        reply_markup=services_kb()
    )
    await call.answer()


@dp.callback_query(F.data.startswith("order:"))
async def begin_order(call: CallbackQuery):
    key = call.data.split(":", 1)[1]
    if key not in SERVICES:
        return await call.answer("Ծառայությունը չի գտնվել։", show_alert=True)
    clear_user_states(call.from_user.id)
    pending_order[call.from_user.id] = key
    await call.message.answer(
        f"📝 <b>{SERVICES[key]['name']} · Պատվեր (Քայլ 1/1)</b>\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        "Գրիր մանրամասն՝ ինչ ես ուզում ստանալ (տեքստը, անունը, ոճը, գույները, ժամկետները կամ հղումը)։\n\n"
        "Չեղարկելու համար սեղմիր ներքևի կոճակը կամ գրիր /cancel։",
        reply_markup=cancel_inline_kb()
    )
    await call.answer()


@dp.callback_query(F.data.startswith("pay:bal:"))
async def pay_from_balance_start(call: CallbackQuery):
    key = call.data.split(":", 2)[2]
    item = SERVICES.get(key)
    uid = call.from_user.id
    if not item or item["amd"] <= 0:
        return await call.answer("Այս ծառայության համար բալանսով վճարում հասանելի չէ։", show_alert=True)

    bal = get_balance(uid)
    if bal < item["amd"]:
        return await call.answer(
            f"Բալանսում բավարար գումար չկա։ Անհրաժեշտ է {item['amd']:,} ֏, ունես {bal:,} ֏։",
            show_alert=True
        )

    clear_user_states(uid)
    pending_order[uid] = f"bal:{key}"
    await call.message.answer(
        f"💰 <b>Վճարում բալանսից · {item['amd']:,} ֏</b>\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        f"🛍 Ծառայություն՝ <b>{item['name']}</b>\n"
        f"💵 Գանձվելիք գումար՝ <code>{item['amd']:,} ֏</code>\n\n"
        "Գրիր պատվերի մանրամասները․ գումարը կգանձվի պատվերը ուղարկելուն պես։",
        reply_markup=cancel_inline_kb()
    )
    await call.answer()


@dp.message(F.text == "💰 Իմ բալանսը")
async def my_balance(message: Message):
    clear_user_states(message.from_user.id)
    register_user(message.from_user)
    uid = message.from_user.id
    bal = get_balance(uid)
    with db() as con:
        tx_rows = con.execute(
            "SELECT amount, note, created_at FROM ledger WHERE user_id=? ORDER BY id DESC LIMIT 5",
            (uid,)
        ).fetchall()

    lines = [
        "💰 <b>ԻՄ ԲԱԼԱՆՍԸ</b>",
        "━━━━━━━━━━━━━━━━━━━━",
        f"💵 Առկա մնացորդ՝ <b>{bal:,} ֏</b>",
        "━━━━━━━━━━━━━━━━━━━━"
    ]
    if tx_rows:
        lines.append("🕒 <b>Վերջին գործարքները՝</b>")
        for t in tx_rows:
            amt = int(t["amount"])
            sign = "+" if amt > 0 else ""
            icon = "🟢" if amt > 0 else "🔴"
            lines.append(f"{icon} <code>{sign}{amt:,} ֏</code> · {escape(t['note'] or '')}")
    else:
        lines.append("ℹ️ Դեռ գործարքների պատմություն չկա։")

    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="➕ Լիցքավորել բալանսը", callback_data="balance:add")]
    ])
    await message.answer("\n".join(lines), reply_markup=kb)


@dp.message(F.text == "📦 Իմ պատվերները")
async def my_orders(message: Message):
    clear_user_states(message.from_user.id)
    with db() as con:
        rows = con.execute(
            "SELECT id, service_key, status, price_amd, payment_method FROM orders WHERE user_id=? ORDER BY id DESC LIMIT 10",
            (message.from_user.id,)
        ).fetchall()
    if not rows:
        return await message.answer(
            "📦 <b>ԻՄ ՊԱՏՎԵՐՆԵՐԸ</b>\n"
            "━━━━━━━━━━━━━━━━━━━━\n"
            "Դեռ պատվեր չունես։ Բացիր «🛍 Ծառայություններ» բաժինը՝ առաջին պատվերը ձևակերպելու համար։"
        )
    lines = [
        "📦 <b>ՔՈ ՎԵՐՋԻՆ ՊԱՏՎԵՐՆԵՐԸ</b>",
        "━━━━━━━━━━━━━━━━━━━━"
    ]
    for r in rows:
        label = SERVICES.get(r["service_key"], {}).get("name", r["service_key"])
        st = r["status"]
        st_icon = "✅" if "Ավարտ" in st else ("⏳" if "Ընթաց" in st else ("❌" if "Չեղարկ" in st else "🆕"))
        price_str = f" · <code>{int(r['price_amd']):,} ֏</code>" if int(r["price_amd"] or 0) > 0 else ""
        lines.append(f"{st_icon} <b>№{r['id']}</b> · {label}{price_str}\n     Կարգավիճակ՝ <b>{escape(st)}</b>")
    await message.answer("\n".join(lines))


@dp.message(F.text == "ℹ️ Ինչպես է աշխատում")
async def how_it_works(message: Message):
    await message.answer(
        "ℹ️ <b>ԻՆՉՊԵՍ Է ԱՇԽԱՏՈՒՄ EDO SERVICES-Ը</b>\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        "1️⃣ <b>Ընտրիր ծառայությունը</b> «🛍 Ծառայություններ» բաժնից։\n"
        "2️⃣ <b>Ընտրիր վճարման եղանակը</b>՝ բալանսով, Telegram Stars-ով կամ հետագա պայմանավորվածությամբ։\n"
        "3️⃣ <b>Ուղարկիր մանրամասները</b> և ստացիր պատվերի համարը։\n"
        "4️⃣ <b>Հրավիրիր 10 ընկեր</b> «👥 Ռեֆերալ» բաժնով և ստացիր <b>500 ֏</b> բոնուս ամեն 10 հոգու դիմաց։"
    )


@dp.message(F.text == "👨‍💻 Կապ մեզ հետ")
async def contact_support(message: Message):
    await message.answer(
        "👨‍💻 <b>ԿԱՊ ՄԵԶ ՀԵՏ</b>\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        "Անհատական հարցերի, հատուկ առաջարկների կամ պատվերի մանրամասները քննարկելու համար գրիր՝\n"
        f"👉 @{SUPPORT}"
    )


@dp.callback_query(F.data == "balance:add")
async def topup_start(call: CallbackQuery):
    clear_user_states(call.from_user.id)
    topup_waiting_amount.add(call.from_user.id)
    await call.message.answer(
        "➕ <b>Բալանսի լիցքավորում · Քայլ 1/2</b>\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        "Գրիր լիցքավորման գումարը դրամով (<code>100</code>-ից մինչև <code>1,000,000</code> ֏, օրինակ՝ <code>5000</code>)։",
        reply_markup=cancel_inline_kb()
    )
    await call.answer()


async def handle_admin_text(message: Message, state: dict) -> bool:
    uid = message.from_user.id
    text = (message.text or "").strip()
    step = state.get("step")

    if step == "broadcast":
        admin_state.pop(uid, None)
        with db() as con:
            user_ids = [r["user_id"] for r in con.execute("SELECT user_id FROM users").fetchall()]
        sent = 0
        failed = 0
        for target_id in user_ids:
            try:
                await bot.copy_message(chat_id=target_id, from_chat_id=message.chat.id, message_id=message.message_id)
                sent += 1
                await asyncio.sleep(0.05)
            except Exception:
                failed += 1
        await message.answer(
            f"📢 <b>ՌԱՍԻԼԿԱՆ ԱՎԱՐՏՎԵՑ</b>\n"
            f"━━━━━━━━━━━━━━━━━━━━\n"
            f"✅ Հաջողված՝ <b>{sent}</b>\n"
            f"❌ Ձախողված՝ <b>{failed}</b>",
            reply_markup=admin_kb()
        )
        return True

    if step == "set_price_amd":
        if not text.isdigit() or int(text) < 0:
            await message.answer("Գրիր ոչ բացասական ամբողջ թիվ AMD-ով (օրինակ՝ <code>2500</code> կամ <code>0</code>)։")
            return True
        amd_val = int(text)
        key = state["service_key"]
        admin_state[uid] = {"step": "set_price_stars", "service_key": key, "amd": amd_val}
        await message.answer(
            f"💵 AMD գինը՝ <b>{amd_val:,} ֏</b>\n"
            "Այժմ գրիր Stars գինը (ամբողջ թիվ, օրինակ՝ <code>60</code> կամ <code>0</code>)։",
            reply_markup=cancel_inline_kb()
        )
        return True

    if step == "set_price_stars":
        if not text.isdigit() or int(text) < 0:
            await message.answer("Գրիր ոչ բացասական ամբողջ թիվ Stars-ով (օրինակ՝ <code>60</code> կամ <code>0</code>)։")
            return True
        stars_val = int(text)
        amd_val = int(state["amd"])
        key = state["service_key"]
        admin_state.pop(uid, None)
        with db() as con:
            con.execute("""
                INSERT INTO service_prices(service_key, amd, stars)
                VALUES(?, ?, ?)
                ON CONFLICT(service_key) DO UPDATE SET amd=excluded.amd, stars=excluded.stars
            """, (key, amd_val, stars_val))
        SERVICES[key]["amd"] = amd_val
        SERVICES[key]["stars"] = stars_val
        await message.answer(
            f"✅ <b>ԳՆԵՐԸ ԹԱՐՄԱՑՎԵՑԻՆ</b>\n"
            f"━━━━━━━━━━━━━━━━━━━━\n"
            f"🛍 {SERVICES[key]['name']}\n"
            f"💵 <b>{amd_val:,} ֏</b> · ⭐ <b>{stars_val} Stars</b>",
            reply_markup=admin_kb()
        )
        return True

    if step == "setbal_user":
        if not text.isdigit():
            await message.answer("Գրիր օգտատիրոջ ճիշտ Telegram ID-ն (միայն թվեր)։")
            return True
        target_uid = int(text)
        admin_state[uid] = {"step": "setbal_delta", "target_uid": target_uid}
        await message.answer(
            f"👤 Օգտատեր՝ <code>{target_uid}</code>\n"
            "Գրիր գումարի փոփոխությունը դրամով (օրինակ՝ <code>5000</code> ավելացնելու կամ <code>-2000</code> հանելու համար)։",
            reply_markup=cancel_inline_kb()
        )
        return True

    if step == "setbal_delta":
        try:
            delta = int(text)
        except ValueError:
            await message.answer("Գրիր ամբողջ թիվ (օրինակ՝ <code>5000</code> կամ <code>-2000</code>)։")
            return True
        target_uid = int(state["target_uid"])
        admin_state.pop(uid, None)
        with db() as con:
            con.execute("""
                INSERT INTO users(user_id, username, full_name, balance, joined_at)
                VALUES(?, '', '', 0, ?)
                ON CONFLICT(user_id) DO NOTHING
            """, (target_uid, now_iso()))
            con.execute("UPDATE users SET balance = balance + ? WHERE user_id=?", (delta, target_uid))
            con.execute(
                "INSERT INTO ledger(user_id, amount, note, created_at) VALUES(?, ?, ?, ?)",
                (target_uid, delta, "Ադմինի կարգավորում", now_iso())
            )
            new_bal = int(con.execute("SELECT balance FROM users WHERE user_id=?", (target_uid,)).fetchone()["balance"])
        try:
            sign = "+" if delta >= 0 else ""
            await bot.send_message(
                target_uid,
                f"💰 <b>Բալանսը թարմացվեց</b>\n"
                f"━━━━━━━━━━━━━━━━━━━━\n"
                f"Փոփոխություն՝ <b>{sign}{delta:,} ֏</b>\n"
                f"Ընթացիկ բալանս՝ <code>{new_bal:,} ֏</code>"
            )
        except Exception:
            logging.exception("Չհաջողվեց ծանուցել օգտատիրոջը բալանսի փոփոխության մասին")
        await message.answer(
            f"✅ ID <code>{target_uid}</code> օգտատիրոջ նոր բալանսը՝ <b>{new_bal:,} ֏</b>։",
            reply_markup=admin_kb()
        )
        return True

    return False


@dp.message(F.text)
async def text_router(message: Message):
    uid = message.from_user.id
    register_user(message.from_user)
    text = message.text.strip()

    if uid == ADMIN_ID and uid in admin_state:
        handled = await handle_admin_text(message, admin_state[uid])
        if handled:
            return

    if uid in topup_waiting_amount:
        if not text.isdigit() or not (100 <= int(text) <= 1000000):
            return await message.answer("Խնդրում եմ գրիր թիվ՝ <code>100</code>-ից մինչև <code>1,000,000</code> դրամի սահմաններում (օրինակ՝ <code>5000</code>)։")
        amount = int(text)
        topup_waiting_amount.discard(uid)
        topup_waiting_receipt[uid] = amount
        return await message.answer(format_card_block(amount), reply_markup=cancel_inline_kb())

    if uid in pending_order:
        if len(text) < 3:
            return await message.answer("Մի փոքր ավելի մանրամասն գրիր, խնդրում եմ։")

        raw_state = pending_order.pop(uid)
        if raw_state.startswith("bal:"):
            key = raw_state.split(":", 1)[1]
            item = SERVICES[key]
            with db() as con:
                con.execute("BEGIN IMMEDIATE")
                row = con.execute("SELECT balance FROM users WHERE user_id=?", (uid,)).fetchone()
                bal = int(row["balance"]) if row else 0
                if bal < item["amd"]:
                    con.rollback()
                    return await message.answer(
                        f"❌ Բալանսում գումարը չհերիքեց (<code>{bal:,} ֏</code> < <code>{item['amd']:,} ֏</code>)։ Պատվերը չձևակերպվեց։",
                        reply_markup=main_menu()
                    )
                con.execute("UPDATE users SET balance = balance - ? WHERE user_id=?", (item["amd"], uid))
                cur = con.execute("""
                    INSERT INTO orders(user_id, service_key, details, price_amd, price_stars, payment_method, status, created_at)
                    VALUES(?, ?, ?, ?, ?, ?, ?, ?)
                """, (uid, key, text, item["amd"], item["stars"], "balance_amd", "Վճարված (բալանս)", now_iso()))
                order_id = int(cur.lastrowid)
                con.execute(
                    "INSERT INTO ledger(user_id, amount, note, created_at) VALUES(?, ?, ?, ?)",
                    (uid, -item["amd"], f"Վճարում պատվեր №{order_id}", now_iso())
                )
            await message.answer(
                f"✅ <b>Պատվերը ձևակերպվեց և վճարվեց</b>\n"
                f"━━━━━━━━━━━━━━━━━━━━\n"
                f"📦 Համար՝ <code>№{order_id}</code>\n"
                f"🛍 Ծառայություն՝ <b>{item['name']}</b>\n"
                f"💳 Գանձվեց՝ <code>-{item['amd']:,} ֏</code>\n"
                "━━━━━━━━━━━━━━━━━━━━\n"
                "Մեր թիմը կկապվի քեզ հետ՝ մանրամասները ճշտելու համար։",
                reply_markup=main_menu()
            )
            await notify_admin_order(order_id, message.from_user, item, text, f"Բալանս ({item['amd']:,} ֏)")
            return

        key = raw_state
        item = SERVICES[key]
        order_id = create_order_record(uid, key, text, "later", "Նոր")
        await message.answer(
            f"✅ <b>Պատվերդ ընդունվեց</b>\n"
            f"━━━━━━━━━━━━━━━━━━━━\n"
            f"📦 Համար՝ <code>№{order_id}</code>\n"
            f"🛍 Ծառայություն՝ <b>{item['name']}</b>\n"
            f"📌 Կարգավիճակ՝ <b>Նոր</b>\n"
            "━━━━━━━━━━━━━━━━━━━━\n"
            "Մեր թիմը կկապվի քեզ հետ՝ մանրամասները ճշտելու համար։",
            reply_markup=main_menu()
        )
        await notify_admin_order(order_id, message.from_user, item, text, "Հետագա / պայմանագրային")
        return

    if uid in pending_stars_order:
        if len(text) < 3:
            return await message.answer("Մի փոքր ավելի մանրամասն գրիր, խնդրում եմ։")
        key = pending_stars_order.pop(uid)
        item = SERVICES[key]
        order_id = create_order_record(uid, key, text, "stars_xtr", "Վճարված (Stars)")
        await message.answer(
            f"✅ <b>Stars պատվերը գրանցվեց</b>\n"
            f"━━━━━━━━━━━━━━━━━━━━\n"
            f"📦 Համար՝ <code>№{order_id}</code>\n"
            f"🛍 Ծառայություն՝ <b>{item['name']}</b>\n"
            f"⭐ Վճարված է՝ <code>{item['stars']} Stars</code>\n"
            "━━━━━━━━━━━━━━━━━━━━\n"
            "Պատվերն արդեն փոխանցվել է ադմինին։",
            reply_markup=main_menu()
        )
        await notify_admin_order(order_id, message.from_user, item, text, f"Telegram Stars ({item['stars']} ⭐)")
        return

    await message.answer("Ընտրիր բաժինը ներքևի մենյուից կամ գրիր /start։", reply_markup=main_menu())


@dp.message(F.photo)
async def receipt_photo(message: Message):
    uid = message.from_user.id
    if uid == ADMIN_ID and admin_state.get(uid, {}).get("step") == "broadcast":
        await handle_admin_text(message, admin_state[uid])
        return

    if uid not in topup_waiting_receipt:
        return
    amount = topup_waiting_receipt.pop(uid)
    photo_id = message.photo[-1].file_id
    with db() as con:
        cur = con.execute(
            "INSERT INTO topups(user_id, amount, photo_id, status, created_at) VALUES(?, ?, ?, ?, ?)",
            (uid, amount, photo_id, "Սպասում է", now_iso())
        )
        topup_id = int(cur.lastrowid)

    kb = InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="✅ Հաստատել", callback_data=f"topup:approve:{topup_id}"),
        InlineKeyboardButton(text="❌ Մերժել", callback_data=f"topup:reject:{topup_id}")
    ]])
    await bot.send_photo(
        ADMIN_ID,
        photo_id,
        caption=(
            f"💳 <b>Լիցքավորման հայտ №{topup_id}</b>\n"
            f"━━━━━━━━━━━━━━━━━━━━\n"
            f"👤 {escape(message.from_user.full_name or 'Օգտատեր')}\n"
            f"🆔 <code>{uid}</code>\n"
            f"💰 Գումար՝ <b>{amount:,} ֏</b>\n"
            "━━━━━━━━━━━━━━━━━━━━\n"
            "Ստուգիր իրական մուտքը բանկային հավելվածում։"
        ),
        reply_markup=kb
    )
    await message.answer(
        "📨 <b>Կտրոնն ուղարկվեց ստուգման</b>\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        f"💳 Հայտ՝ <code>№{topup_id}</code> · <b>{amount:,} ֏</b>\n"
        "Բալանսը կավելացվի ադմինի կողմից փոխանցումը հաստատելուց հետո։",
        reply_markup=main_menu()
    )


@dp.callback_query(F.data.startswith("topup:"))
async def topup_admin_action(call: CallbackQuery):
    if call.from_user.id != ADMIN_ID:
        return await call.answer("Միայն ադմինը կարող է կատարել այս գործողությունը։", show_alert=True)
    _, action, raw_id = call.data.split(":")
    topup_id = int(raw_id)
    with db() as con:
        row = con.execute("SELECT * FROM topups WHERE id=?", (topup_id,)).fetchone()
        if not row or row["status"] != "Սպասում է":
            return await call.answer("Այս հայտը արդեն մշակված է։", show_alert=True)
        if action == "approve":
            con.execute("UPDATE topups SET status='Հաստատված' WHERE id=?", (topup_id,))
            con.execute("UPDATE users SET balance = balance + ? WHERE user_id=?", (row["amount"], row["user_id"]))
            con.execute(
                "INSERT INTO ledger(user_id, amount, note, created_at) VALUES(?, ?, ?, ?)",
                (row["user_id"], row["amount"], f"Լիցքավորում №{topup_id}", now_iso())
            )
        else:
            con.execute("UPDATE topups SET status='Մերժված' WHERE id=?", (topup_id,))

    if action == "approve":
        await bot.send_message(
            row["user_id"],
            f"✅ <b>Լիցքավորումը հաստատվեց</b>\n"
            f"Քո բալանսին ավելացվեց <b>{row['amount']:,} ֏</b>։"
        )
        await call.message.edit_caption((call.message.caption or "") + "\n\n✅ ՀԱՍՏԱՏՎԱԾ")
    else:
        await bot.send_message(
            row["user_id"],
            "❌ <b>Լիցքավորումը մերժվեց</b>\n"
            f"Եթե կարծում ես՝ սխալ է, գրիր @{SUPPORT}։"
        )
        await call.message.edit_caption((call.message.caption or "") + "\n\n❌ ՄԵՐԺՎԱԾ")
    await call.answer("Կատարված է։")


@dp.callback_query(F.data.startswith("ord:"))
async def order_status_action(call: CallbackQuery):
    if call.from_user.id != ADMIN_ID:
        return await call.answer("Միայն ադմինը կարող է փոխել կարգավիճակը։", show_alert=True)
    _, raw_oid, st_code = call.data.split(":")
    oid = int(raw_oid)
    status_map = {
        "in_progress": ("Ընթացքում", "⏳ Քո <code>№{oid}</code> պատվերն արդեն ընթացքում է։"),
        "done": ("Ավարտված", "✅ Քո <code>№{oid}</code> պատվերն ավարտված է։"),
        "cancelled": ("Չեղարկված", "❌ Քո <code>№{oid}</code> պատվերը չեղարկվել է։"),
    }
    if st_code not in status_map:
        return await call.answer("Անհայտ կարգավիճակ։", show_alert=True)

    st_label, user_msg = status_map[st_code]
    with db() as con:
        row = con.execute("SELECT * FROM orders WHERE id=?", (oid,)).fetchone()
        if not row:
            return await call.answer("Պատվերը չի գտնվել։", show_alert=True)
        con.execute("UPDATE orders SET status=? WHERE id=?", (st_label, oid))

    try:
        await bot.send_message(row["user_id"], user_msg.format(oid=oid))
    except Exception:
        logging.exception("Չհաջողվեց ծանուցել օգտատիրոջը պատվերի կարգավիճակի մասին")

    await call.message.edit_text((call.message.text or "") + f"\n\n📌 Կարգավիճակ՝ <b>{st_label}</b>", reply_markup=order_admin_kb(oid))
    await call.answer(f"Կարգավիճակը՝ {st_label}")


@dp.callback_query(F.data.startswith("admprice:"))
async def admin_pick_service_price(call: CallbackQuery):
    if call.from_user.id != ADMIN_ID:
        return await call.answer("Մուտքն արգելված է։", show_alert=True)
    key = call.data.split(":", 1)[1]
    item = SERVICES.get(key)
    if not item:
        return await call.answer("Ծառայությունը չի գտնվել։", show_alert=True)
    admin_state[call.from_user.id] = {"step": "set_price_amd", "service_key": key}
    await call.message.answer(
        f"💲 <b>{item['name']}</b>\n"
        f"Ներկա գին՝ <b>{item['amd']:,} ֏</b> / <b>{item['stars']} ⭐</b>\n\n"
        "Գրիր նոր AMD գինը (օրինակ՝ <code>2500</code> կամ <code>0</code>)։",
        reply_markup=cancel_inline_kb()
    )
    await call.answer()


@dp.callback_query(F.data.startswith("admin:"))
async def admin_actions(call: CallbackQuery):
    if call.from_user.id != ADMIN_ID:
        return await call.answer("Մուտքն արգելված է։", show_alert=True)
    action = call.data.split(":")[1]
    uid = call.from_user.id

    if action == "broadcast":
        admin_state[uid] = {"step": "broadcast"}
        await call.message.answer(
            "📢 <b>ՌԱՍԻԼԿԱ</b>\n"
            "━━━━━━━━━━━━━━━━━━━━\n"
            "Ուղարկիր ցանկացած հաղորդագրություն կամ նկար՝ բոլոր օգտատերերին փոխանցելու համար։",
            reply_markup=cancel_inline_kb()
        )
        return await call.answer()

    if action == "setbal":
        admin_state[uid] = {"step": "setbal_user"}
        await call.message.answer(
            "💰 <b>ԲԱԼԱՆՍԻ ՏՐԱՄԱԴՐՈՒՄ</b>\n"
            "━━━━━━━━━━━━━━━━━━━━\n"
            "Գրիր օգտատիրոջ Telegram ID-ն (միայն թվեր)։",
            reply_markup=cancel_inline_kb()
        )
        return await call.answer()

    if action == "prices":
        rows = [
            [InlineKeyboardButton(text=f"{item['name']} · {item['amd']:,} ֏ / {item['stars']}⭐", callback_data=f"admprice:{key}")]
            for key, item in SERVICES.items()
        ]
        await call.message.answer(
            "💲 <b>ԳՆԵՐԻ ԿԱՐԳԱՎՈՐՈՒՄ</b>\n"
            "━━━━━━━━━━━━━━━━━━━━\n"
            "Ընտրիր ծառայությունը՝ գինը փոխելու համար․",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=rows)
        )
        return await call.answer()

    with db() as con:
        if action == "stats":
            users = con.execute("SELECT COUNT(*) n FROM users").fetchone()["n"]
            orders = con.execute("SELECT COUNT(*) n FROM orders").fetchone()["n"]
            pending = con.execute("SELECT COUNT(*) n FROM orders WHERE status='Նոր'").fetchone()["n"]
            topups = con.execute("SELECT COUNT(*) n FROM topups WHERE status='Սպասում է'").fetchone()["n"]
            total_bal = con.execute("SELECT COALESCE(SUM(balance), 0) s FROM users").fetchone()["s"]
            total_refs = con.execute("SELECT COUNT(*) n FROM users WHERE referred_by IS NOT NULL").fetchone()["n"]
            await call.message.answer(
                f"📊 <b>ՎԻՃԱԿԱԳՐՈՒԹՅՈՒՆ</b>\n"
                f"━━━━━━━━━━━━━━━━━━━━\n"
                f"👥 Օգտատերեր՝ <code>{users}</code>\n"
                f"🔗 Ռեֆերալ հրավերներ՝ <code>{total_refs}</code>\n"
                f"📦 Ընդամենը պատվերներ՝ <code>{orders}</code>\n"
                f"🆕 Նոր պատվերներ՝ <code>{pending}</code>\n"
                f"💳 Սպասող լիցքավորումներ՝ <code>{topups}</code>\n"
                f"💰 Ընդհանուր բալանսներ՝ <code>{total_bal:,} ֏</code>"
            )
        elif action == "orders":
            rows = con.execute("SELECT * FROM orders ORDER BY id DESC LIMIT 10").fetchall()
            if not rows:
                await call.message.answer("Պատվերներ դեռ չկան։")
            else:
                for r in rows:
                    item = SERVICES.get(r["service_key"], {}).get("name", r["service_key"])
                    await call.message.answer(
                        f"📦 <b>Պատվեր №{r['id']}</b> · {item}\n"
                        f"👤 User ID՝ <code>{r['user_id']}</code>\n"
                        f"📌 Կարգավիճակ՝ <b>{escape(r['status'])}</b>\n"
                        f"📝 {escape(r['details'])}",
                        reply_markup=order_admin_kb(r["id"])
                    )
        elif action == "topups":
            rows = con.execute("SELECT * FROM topups WHERE status='Սպասում է' ORDER BY id DESC LIMIT 10").fetchall()
            if not rows:
                await call.message.answer("Սպասող լիցքավորումներ չկան։")
            else:
                for r in rows:
                    kb = InlineKeyboardMarkup(inline_keyboard=[[
                        InlineKeyboardButton(text="✅ Հաստատել", callback_data=f"topup:approve:{r['id']}"),
                        InlineKeyboardButton(text="❌ Մերժել", callback_data=f"topup:reject:{r['id']}")
                    ]])
                    await call.message.answer_photo(
                        r["photo_id"],
                        caption=f"💳 Հայտ №{r['id']} · <b>{r['amount']:,} ֏</b> · User ID <code>{r['user_id']}</code>",
                        reply_markup=kb
                    )
    await call.answer()


@dp.callback_query(F.data.startswith("pay:stars:"))
async def stars_invoice(call: CallbackQuery):
    key = call.data.split(":")[-1]
    item = SERVICES.get(key)
    if not item or item["stars"] <= 0:
        return await call.answer("Այս ծառայության համար Stars գինը դեռ սահմանված չէ։", show_alert=True)
    await bot.send_invoice(
        chat_id=call.from_user.id,
        title=item["name"][:32],
        description=item["description"][:255],
        payload=f"service:{key}",
        provider_token="",
        currency="XTR",
        prices=[LabeledPrice(label=item["name"], amount=item["stars"])]
    )
    await call.answer()


@dp.pre_checkout_query()
async def pre_checkout(query: PreCheckoutQuery):
    await query.answer(ok=True)


@dp.message(F.successful_payment)
async def successful_payment(message: Message):
    payload = message.successful_payment.invoice_payload
    if not payload.startswith("service:"):
        return
    key = payload.split(":", 1)[1]
    if key not in SERVICES:
        return
    clear_user_states(message.from_user.id)
    pending_stars_order[message.from_user.id] = key
    await message.answer(
        f"⭐ <b>Stars վճարումը հաջողվեց</b>\n"
        f"━━━━━━━━━━━━━━━━━━━━\n"
        f"🛍 Ծառայություն՝ <b>{SERVICES[key]['name']}</b>\n\n"
        "Այժմ գրիր պատվերի մանրամասները (տեքստ, ոճ, տվյալներ), որպեսզի պատվերդ գրանցվի։",
        reply_markup=cancel_inline_kb()
    )


async def main():
    global BOT_USERNAME
    init_db()
    me = await bot.get_me()
    BOT_USERNAME = me.username or ""
    logging.info("Edo Services bot (@%s) is running | DB: %s", BOT_USERNAME, DB_PATH)
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())