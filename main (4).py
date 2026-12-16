import asyncio
import logging
import os
import re
import shutil
import urllib.parse
from datetime import datetime, timedelta

import aiohttp
from aiogram import Bot, Dispatcher, F
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import (
    Message, CallbackQuery, BufferedInputFile, FSInputFile,
    InlineKeyboardMarkup, InlineKeyboardButton,
    LabeledPrice, PreCheckoutQuery
)
from sqlalchemy import (
    BigInteger, Boolean, DateTime, Float, ForeignKey,
    Integer, String, Text, select, func, and_
)
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

# ============ КОНФИГ ============
BOT_TOKEN = "9051982735:AAFr3LUJJrl1ZzjIRmIra31eQ8lW38lYqBU"
OWNER_ID = 8811081979
ADMIN_USERNAME = "sawdull"
CARD_NUMBER = "2200701244900467"
REF_BONUS = 10.0          # бонус за реферала
DAILY_BONUS = 5.0         # ежедневный бонус
BACKUP_HOUR = 4           # во сколько делать бэкап

logging.basicConfig(level=logging.INFO)

# ============ БАЗА ============
engine = create_async_engine("sqlite+aiosqlite:///shop.db", echo=False)
SessionLocal = async_sessionmaker(engine, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    username: Mapped[str] = mapped_column(String(64), nullable=True)
    full_name: Mapped[str] = mapped_column(String(128), nullable=True)
    balance: Mapped[float] = mapped_column(Float, default=0)
    role: Mapped[str] = mapped_column(String(16), default="user")
    banned: Mapped[bool] = mapped_column(Boolean, default=False)
    lang: Mapped[str] = mapped_column(String(4), default="ru")
    last_bonus: Mapped[datetime] = mapped_column(DateTime, nullable=True)
    last_seen: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    ref_by: Mapped[int] = mapped_column(BigInteger, nullable=True)
    ref_count: Mapped[int] = mapped_column(Integer, default=0)
    level: Mapped[int] = mapped_column(Integer, default=1)
    total_spent: Mapped[float] = mapped_column(Float, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class Product(Base):
    __tablename__ = "products"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    category: Mapped[str] = mapped_column(String(32))
    title: Mapped[str] = mapped_column(String(128))
    description: Mapped[str] = mapped_column(Text, default="")
    price: Mapped[float] = mapped_column(Float, default=0)
    stock: Mapped[int] = mapped_column(Integer, default=1)
    content: Mapped[str] = mapped_column(Text, default="")
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    soon: Mapped[bool] = mapped_column(Boolean, default=False)


class Order(Base):
    __tablename__ = "orders"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(BigInteger, ForeignKey("users.id"))
    product_id: Mapped[int] = mapped_column(Integer, ForeignKey("products.id"))
    price: Mapped[float] = mapped_column(Float)
    status: Mapped[str] = mapped_column(String(16), default="paid")
    delivered_content: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class Transaction(Base):
    __tablename__ = "transactions"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(BigInteger)
    amount: Mapped[float] = mapped_column(Float)
    type: Mapped[str] = mapped_column(String(32))  # topup/buy/bonus/refund/promo/bonus_daily/ref
    comment: Mapped[str] = mapped_column(String(256), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class Application(Base):
    __tablename__ = "applications"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(BigInteger)
    username: Mapped[str] = mapped_column(String(64), nullable=True)
    age: Mapped[str] = mapped_column(String(8))
    experience: Mapped[str] = mapped_column(Text)
    hours: Mapped[str] = mapped_column(String(32))
    about: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(16), default="pending")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class Promo(Base):
    __tablename__ = "promos"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    code: Mapped[str] = mapped_column(String(32), unique=True)
    amount: Mapped[float] = mapped_column(Float, default=0)
    uses_left: Mapped[int] = mapped_column(Integer, default=1)
    active: Mapped[bool] = mapped_column(Boolean, default=True)


class TopUpRequest(Base):
    __tablename__ = "topup"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(BigInteger)
    amount: Mapped[float] = mapped_column(Float)
    photo_id: Mapped[str] = mapped_column(String(128))
    purpose: Mapped[str] = mapped_column(String(32), default="balance")
    status: Mapped[str] = mapped_column(String(16), default="pending")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class AdvertRequest(Base):
    __tablename__ = "adverts"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(BigInteger)
    text: Mapped[str] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="waiting_text")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class BotRequest(Base):
    __tablename__ = "bot_requests"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(BigInteger)
    description: Mapped[str] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="waiting_desc")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class StarsRequest(Base):
    __tablename__ = "stars_requests"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(BigInteger)
    purpose: Mapped[str] = mapped_column(String(32))
    amount: Mapped[int] = mapped_column(Integer)
    photo_id: Mapped[str] = mapped_column(String(128))
    status: Mapped[str] = mapped_column(String(16), default="pending")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class Favorite(Base):
    __tablename__ = "favorites"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(BigInteger)
    product_id: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class Achievement(Base):
    __tablename__ = "achievements"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(BigInteger)
    name: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class AdminLog(Base):
    __tablename__ = "admin_logs"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    admin_id: Mapped[int] = mapped_column(BigInteger)
    action: Mapped[str] = mapped_column(String(128))
    target_id: Mapped[int] = mapped_column(BigInteger, nullable=True)
    comment: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


async def init_db():
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)


async def get_user(tg_id: int) -> User:
    async with SessionLocal() as s:
        u = await s.get(User, tg_id)
        if not u:
            u = User(id=tg_id)
            s.add(u)
            await s.commit()
            await s.refresh(u)
        else:
            u.last_seen = datetime.utcnow()
            await s.commit()
        return u


async def is_admin(tg_id: int) -> bool:
    u = await get_user(tg_id)
    return u.role in ("admin", "owner", "moderator", "support") or tg_id == OWNER_ID


async def is_owner(tg_id: int) -> bool:
    return tg_id == OWNER_ID


async def log_action(admin_id: int, action: str, target_id: int = None, comment: str = ""):
    async with SessionLocal() as s:
        s.add(AdminLog(admin_id=admin_id, action=action, target_id=target_id, comment=comment))
        await s.commit()


async def add_transaction(user_id: int, amount: float, ttype: str, comment: str = ""):
    async with SessionLocal() as s:
        s.add(Transaction(user_id=user_id, amount=amount, type=ttype, comment=comment))
        await s.commit()


async def give_achievement(user_id: int, name: str):
    async with SessionLocal() as s:
        exists = (await s.execute(
            select(Achievement).where(Achievement.user_id == user_id, Achievement.name == name)
        )).scalar_one_or_none()
        if not exists:
            s.add(Achievement(user_id=user_id, name=name))
            await s.commit()


# ============ АНТИ-МАТ ============
BAD_WORDS = ["бля", "блять", "блядь", "сука", "сучка", "пизда", "пиздец", "хуй", "хуя",
             "ебать", "ебу", "ебал", "ебан", "ебаный", "еблан", "мудак", "мудила",
             "гандон", "долбоеб", "долбоёб", "залупа", "манда", "шлюха", "проститутка",
             "пидор", "пидорас", "пидр", "гей", "педик", "говно", "говнюк", "срать",
             "порно", "секс", "трахать", "трахаться", "член", "хер", "херня", "нахуй",
             "fuck", "shit", "bitch", "pussy", "dick", "cunt", "asshole", "slut"]


def has_bad_words(text: str) -> bool:
    low = text.lower()
    for w in BAD_WORDS:
        if re.search(r"\b" + re.escape(w) + r"\w*", low):
            return True
    return False


# ============ ЛОКАЛИЗАЦИЯ ============
L = {
    "ru": {
        "menu": "🏠 Главное меню",
        "shop": "🛒 Магазин",
        "projects": "🎮 Проекты",
        "balance": "💰 Баланс",
        "profile": "👤 Профиль",
        "avatar": "🎨 Создать аватарку",
        "advert": "📢 Реклама в боте",
        "createbot": "🛠 Создать бота — 100₽",
        "support_bot": "💵 Поддержать бота",
        "apply": "💼 Подать заявку в админы",
        "to_owner": "✍️ Написать основателю",
        "help": "🆘 Поддержка",
        "admin": "🛠 Админ-панель",
        "back": "◀️ В меню",
    },
    "en": {
        "menu": "🏠 Main menu",
        "shop": "🛒 Shop",
        "projects": "🎮 Projects",
        "balance": "💰 Balance",
        "profile": "👤 Profile",
        "avatar": "🎨 Create avatar",
        "advert": "📢 Advertise in bot",
        "createbot": "🛠 Create bot — 100₽",
        "support_bot": "💵 Support bot",
        "apply": "💼 Apply for admin",
        "to_owner": "✍️ Write to owner",
        "help": "🆘 Support",
        "admin": "🛠 Admin panel",
        "back": "◀️ Menu",
    }
}


def t(lang: str, key: str) -> str:
    return L.get(lang, L["ru"]).get(key, key)


# ============ КЛАВИАТУРЫ ============
def main_menu_inline(lang="ru", is_admin_flag=False):
    rows = [
        [InlineKeyboardButton(text=t(lang, "shop"), callback_data="menu_shop"),
         InlineKeyboardButton(text=t(lang, "projects"), callback_data="menu_projects")],
        [InlineKeyboardButton(text=t(lang, "balance"), callback_data="menu_balance"),
         InlineKeyboardButton(text=t(lang, "profile"), callback_data="menu_profile")],
        [InlineKeyboardButton(text=t(lang, "avatar"), callback_data="menu_avatar"),
         InlineKeyboardButton(text=t(lang, "advert"), callback_data="menu_advert")],
        [InlineKeyboardButton(text=t(lang, "createbot"), callback_data="menu_createbot")],
        [InlineKeyboardButton(text=t(lang, "support_bot"), callback_data="menu_support_bot")],
        [InlineKeyboardButton(text=t(lang, "apply"), callback_data="menu_apply"),
         InlineKeyboardButton(text=t(lang, "to_owner"), callback_data="menu_to_owner")],
        [InlineKeyboardButton(text=t(lang, "help"), callback_data="menu_help")],
        [InlineKeyboardButton(text="🌐 Язык / Language", callback_data="menu_lang")],
    ]
    if is_admin_flag:
        rows.append([InlineKeyboardButton(text=t(lang, "admin"), callback_data="menu_admin")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def back_to_menu_kb(lang="ru"):
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=t(lang, "back"), callback_data="menu_back")]
    ])


def balance_kb(lang="ru"):
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="💳 Пополнить", callback_data="topup"),
         InlineKeyboardButton(text="📜 История", callback_data="tx_history")],
        [InlineKeyboardButton(text=t(lang, "back"), callback_data="menu_back")],
    ])


def topup_confirm_kb(rid: int):
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✅ Подтвердить", callback_data=f"topup_ok:{rid}"),
         InlineKeyboardButton(text="❌ Отклонить", callback_data=f"topup_no:{rid}")]
    ])


def promo_cancel_kb(lang="ru"):
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="◀️ Отмена", callback_data="cancel_promo")]
    ])


def admin_panel_kb(lang="ru"):
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="📦 Товары", callback_data="admin_products"),
         InlineKeyboardButton(text="📊 Статистика", callback_data="admin_stats")],
        [InlineKeyboardButton(text="📝 Заявки", callback_data="admin_apps"),
         InlineKeyboardButton(text="💰 Выдать баланс", callback_data="admin_balance")],
        [InlineKeyboardButton(text="🎫 Промокоды", callback_data="admin_promos"),
         InlineKeyboardButton(text="📢 Рассылка", callback_data="admin_broadcast")],
        [InlineKeyboardButton(text="🤖 Заказы ботов", callback_data="admin_botreqs"),
         InlineKeyboardButton(text="👥 Пользователи", callback_data="admin_users")],
        [InlineKeyboardButton(text="💾 Бэкап БД", callback_data="admin_backup"),
         InlineKeyboardButton(text="📜 Логи админов", callback_data="admin_logs")],
        [InlineKeyboardButton(text="📣 Авторассылка", callback_data="admin_auto"),
         InlineKeyboardButton(text="🎁 Достижения", callback_data="admin_ach")],
        [InlineKeyboardButton(text=t(lang, "back"), callback_data="menu_back")],
    ])


def product_kb(pid: int, fav: bool = False):
    rows = [[
        InlineKeyboardButton(text="💳 Купить", callback_data=f"buy:{pid}"),
        InlineKeyboardButton(text=("💔 Убрать" if fav else "❤️ В избранное"), callback_data=f"fav:{pid}")
    ]]
    return InlineKeyboardMarkup(inline_keyboard=rows)


def app_review_kb(app_id: int):
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✅ Принять", callback_data=f"app_ok:{app_id}"),
         InlineKeyboardButton(text="❌ Отклонить", callback_data=f"app_no:{app_id}")]
    ])


def advert_pay_kb(lang="ru"):
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="💳 Оплатить 20₽", callback_data="advert_card")],
        [InlineKeyboardButton(text="⭐ Оплатить 15 Stars", callback_data="advert_stars")],
        [InlineKeyboardButton(text=t(lang, "back"), callback_data="menu_back")],
    ])


def confirm_edit_kb(prefix: str):
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✅ Подтвердить", callback_data=f"{prefix}_ok"),
         InlineKeyboardButton(text="✏️ Изменить", callback_data=f"{prefix}_edit")]
    ])


def support_bot_kb(lang="ru"):
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="💳 Деньгами (на карту)", callback_data="sup_money")],
        [InlineKeyboardButton(text="⭐ Звёздами", callback_data="sup_stars")],
        [InlineKeyboardButton(text=t(lang, "back"), callback_data="menu_back")],
    ])


def stars_send_kb(purpose: str, lang="ru"):
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="📸 Я отправил(а) звёзды", callback_data=f"stars_sent:{purpose}")],
        [InlineKeyboardButton(text=t(lang, "back"), callback_data="menu_back")],
    ])


def stars_confirm_kb(rid: int):
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✅ Подтвердить", callback_data=f"stars_ok:{rid}"),
         InlineKeyboardButton(text="❌ Отклонить", callback_data=f"stars_no:{rid}")]
    ])


def shop_filter_kb(category: str, lang="ru"):
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🔍 Поиск", callback_data=f"search:{category}"),
         InlineKeyboardButton(text="❤️ Избранное", callback_data="fav_list")],
        [InlineKeyboardButton(text=t(lang, "back"), callback_data="menu_back")],
    ])


def filter_price_kb(category: str):
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="До 100₽", callback_data=f"filter:{category}:0:100"),
         InlineKeyboardButton(text="100–500₽", callback_data=f"filter:{category}:100:500")],
        [InlineKeyboardButton(text="500₽+", callback_data=f"filter:{category}:500:999999")],
        [InlineKeyboardButton(text="◀️ Назад", callback_data=f"menu_{category}")],
    ])


# ============ СОСТОЯНИЯ ============
class ApplyForm(StatesGroup):
    age = State(); experience = State(); hours = State(); about = State(); confirm = State()


class AddProduct(StatesGroup):
    category = State(); title = State(); description = State()
    price = State(); stock = State(); content = State(); soon = State()


class Broadcast(StatesGroup):
    text = State(); segment = State()


class BalanceGive(StatesGroup):
    user_id = State(); amount = State()


class TopUpForm(StatesGroup):
    amount = State(); photo = State()


class PromoAdd(StatesGroup):
    code = State(); amount = State(); uses = State()


class PromoUse(StatesGroup):
    code = State()


class MsgToOwner(StatesGroup):
    text = State()


class SupportForm(StatesGroup):
    text = State()


class AvatarForm(StatesGroup):
    prompt = State()


class AdvertTextForm(StatesGroup):
    text = State()


class BotDescForm(StatesGroup):
    desc = State()


class StarsPhotoForm(StatesGroup):
    photo = State(); purpose = State()


class AdminBotFile(StatesGroup):
    user_id = State(); file = State()


class SearchForm(StatesGroup):
    query = State(); category = State()


class UserSearch(StatesGroup):
    query = State()


class AdminRefund(StatesGroup):
    order_id = State(); amount = State()


# ============ ХЕНДЛЕРЫ ============
def setup_handlers(dp: Dispatcher):

    # ---------- /start ----------
    @dp.message(F.text == "/start")
    async def start(m: Message, state: FSMContext):
        await state.clear()
        args = m.text.split()
        ref_id = None
        if len(args) > 1 and args[1].startswith("ref_"):
            try:
                ref_id = int(args[1].replace("ref_", ""))
            except Exception:
                ref_id = None

        u = await get_user(m.from_user.id)
        if ref_id and ref_id != m.from_user.id and u.ref_by is None:
            async with SessionLocal() as s:
                ref = await s.get(User, ref_id)
                if ref:
                    u.ref_by = ref_id
                    ref.ref_count += 1
                    ref.balance += REF_BONUS
                    s.add(Transaction(user_id=ref_id, amount=REF_BONUS, type="ref", comment="Реферальный бонус"))
                    u.balance += 2.0
                    s.add(Transaction(user_id=u.id, amount=2.0, type="ref", comment="Бонус за переход по ссылке"))
                    await s.commit()
                    await give_achievement(ref_id, "Пригласил друга")
                    try:
                        await dp.bot.send_message(ref_id, f"🎉 Твой реферал присоединился! +{REF_BONUS:.0f}₽ на баланс.")
                    except Exception:
                        pass
        await m.answer(
            f"👋 Привет, <b>{m.from_user.first_name}</b>!\n\n"
            f"🆔 Твой ID: <code>{u.id}</code>\n"
            f"🎖 Уровень: <b>{u.level}</b>\n"
            f"💰 Баланс: <b>{u.balance:.2f} ₽</b>\n\n"
            f"Выбери действие кнопками ниже:",
            reply_markup=main_menu_inline(u.lang, await is_admin(m.from_user.id)),
            parse_mode="HTML"
        )

    @dp.callback_query(F.data == "menu_back")
    async def menu_back(cb: CallbackQuery, state: FSMContext):
        await state.clear()
        u = await get_user(cb.from_user.id)
        adm = await is_admin(cb.from_user.id)
        try:
            await cb.message.edit_text("🏠 <b>Главное меню</b>", reply_markup=main_menu_inline(u.lang, adm), parse_mode="HTML")
        except Exception:
            await cb.message.answer("🏠 <b>Главное меню</b>", reply_markup=main_menu_inline(u.lang, adm), parse_mode="HTML")
        await cb.answer()

    @dp.callback_query(F.data == "menu_lang")
    async def lang_menu(cb: CallbackQuery):
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="🇷🇺 Русский", callback_data="setlang:ru"),
             InlineKeyboardButton(text="🇬🇧 English", callback_data="setlang:en")],
            [InlineKeyboardButton(text="◀️ Назад", callback_data="menu_back")]
        ])
        await cb.message.edit_text("🌐 Выбери язык / Choose language:", reply_markup=kb)
        await cb.answer()

    @dp.callback_query(F.data.startswith("setlang:"))
    async def set_lang(cb: CallbackQuery):
        lang = cb.data.split(":")[1]
        async with SessionLocal() as s:
            u = await s.get(User, cb.from_user.id)
            u.lang = lang
            await s.commit()
        await cb.answer("OK ✅")
        await cb.message.edit_text("🏠 <b>Главное меню</b>", reply_markup=main_menu_inline(lang, await is_admin(cb.from_user.id)), parse_mode="HTML")

    # ---------- ПРОФИЛЬ ----------
    @dp.callback_query(F.data == "menu_profile")
    async def profile(cb: CallbackQuery):
        u = await get_user(cb.from_user.id)
        async with SessionLocal() as s:
            orders = (await s.execute(select(Order).where(Order.user_id == u.id))).scalars().all()
            achs = (await s.execute(select(Achievement).where(Achievement.user_id == u.id))).scalars().all()
            favs = (await s.execute(select(Favorite).where(Favorite.user_id == u.id))).scalars().all()
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="🎫 Ввести промокод", callback_data="promo_enter")],
            [InlineKeyboardButton(text="🎁 Забрать ежедневный бонус", callback_data="daily_bonus")],
            [InlineKeyboardButton(text="❤️ Избранное", callback_data="fav_list")],
            [InlineKeyboardButton(text="🎖 Достижения", callback_data="my_ach")],
            [InlineKeyboardButton(text="🔗 Реферальная ссылка", callback_data="my_ref")],
            [InlineKeyboardButton(text="◀️ В меню", callback_data="menu_back")],
        ])
        ach_names = ", ".join(a.name for a in achs) or "—"
        await cb.message.edit_text(
            f"👤 <b>Профиль</b>\n\n"
            f"🆔 ID: <code>{u.id}</code>\n"
            f"💰 Баланс: <b>{u.balance:.2f} ₽</b>\n"
            f"🛍 Покупок: <b>{len(orders)}</b>\n"
            f"❤️ В избранном: <b>{len(favs)}</b>\n"
            f"🎖 Уровень: <b>{u.level}</b>\n"
            f"🏆 Достижения: {ach_names}\n"
            f"👥 Рефералов: <b>{u.ref_count}</b>\n"
            f"💸 Всего потрачено: <b>{u.total_spent:.2f} ₽</b>",
            parse_mode="HTML", reply_markup=kb
        )
        await cb.answer()

    @dp.callback_query(F.data == "my_ach")
    async def my_ach(cb: CallbackQuery):
        async with SessionLocal() as s:
            achs = (await s.execute(select(Achievement).where(Achievement.user_id == cb.from_user.id))).scalars().all()
        text = "🎖 <b>Твои достижения</b>\n\n" + ("\n".join(f"• {a.name}" for a in achs) if achs else "Пока нет.")
        await cb.message.edit_text(text, parse_mode="HTML", reply_markup=back_to_menu_kb())
        await cb.answer()

    @dp.callback_query(F.data == "my_ref")
    async def my_ref(cb: CallbackQuery, bot: Bot):
        me = await bot.get_me()
        link = f"https://t.me/{me.username}?start=ref_{cb.from_user.id}"
        await cb.message.edit_text(
            f"🔗 <b>Твоя реферальная ссылка</b>\n\n<code>{link}</code>\n\n"
            f"За каждого приглашённого: +{REF_BONUS:.0f}₽ тебе и +2₽ ему.",
            parse_mode="HTML", reply_markup=back_to_menu_kb()
        )
        await cb.answer()

    # ---------- БАЛАНС ----------
    @dp.callback_query(F.data == "menu_balance")
    async def balance(cb: CallbackQuery):
        u = await get_user(cb.from_user.id)
        await cb.message.edit_text(
            f"💰 <b>Твой баланс:</b> <b>{u.balance:.2f} ₽</b>\n\n"
            f"Нажми «Пополнить», чтобы пополнить баланс.",
            parse_mode="HTML", reply_markup=balance_kb(u.lang)
        )
        await cb.answer()

    @dp.callback_query(F.data == "tx_history")
    async def tx_history(cb: CallbackQuery):
        async with SessionLocal() as s:
            txs = (await s.execute(
                select(Transaction).where(Transaction.user_id == cb.from_user.id)
                .order_by(Transaction.created_at.desc()).limit(20)
            )).scalars().all()
        if not txs:
            text = "📜 <b>История операций</b>\n\nПока пусто."
        else:
            text = "📜 <b>История операций (последние 20)</b>\n\n" + "\n".join(
                f"{'➕' if t.amount >= 0 else '➖'} {abs(t.amount):.2f}₽ — {t.type} ({t.comment or '—'}) — {t.created_at.strftime('%d.%m %H:%M')}"
                for t in txs
            )
        await cb.message.edit_text(text, parse_mode="HTML", reply_markup=balance_kb())
        await cb.answer()

    @dp.callback_query(F.data == "topup")
    async def topup_start(cb: CallbackQuery, state: FSMContext):
        await state.set_state(TopUpForm.amount)
        await cb.message.edit_text("💳 Введи сумму пополнения (₽):", reply_markup=back_to_menu_kb())
        await cb.answer()

    @dp.message(TopUpForm.amount)
    async def topup_amount(m: Message, state: FSMContext):
        try:
            amount = float(m.text.replace(",", "."))
            if amount <= 0:
                raise ValueError
        except Exception:
            await m.answer("Введи положительное число!")
            return
        await state.update_data(amount=amount)
        await state.set_state(TopUpForm.photo)
        await m.answer(
            f"💳 Переведи <b>{amount:.2f} ₽</b> на карту:\n\n"
            f"<code>{CARD_NUMBER}</code>\n\n"
            f"📸 После перевода <b>отправь фото чека</b> сюда.",
            parse_mode="HTML"
        )

    @dp.message(TopUpForm.photo, F.photo)
    async def topup_photo(m: Message, state: FSMContext, bot: Bot):
        data = await state.get_data()
        amount = data.get("amount", 0)
        photo_id = m.photo[-1].file_id
        async with SessionLocal() as s:
            req = TopUpRequest(user_id=m.from_user.id, amount=amount, photo_id=photo_id, purpose="balance")
            s.add(req); await s.commit(); await s.refresh(req)
        await m.answer("✅ Фото чека отправлено на проверку. Жди подтверждения.")
        try:
            await bot.send_photo(
                OWNER_ID, photo_id,
                caption=f"💳 <b>Заявка на пополнение #{req.id}</b>\n\n"
                        f"👤 @{m.from_user.username or '—'} (<code>{m.from_user.id}</code>)\n"
                        f"💰 Сумма: <b>{amount:.2f} ₽</b>",
                reply_markup=topup_confirm_kb(req.id), parse_mode="HTML"
            )
        except Exception:
            pass
        await state.clear()

    @dp.message(TopUpForm.photo)
    async def topup_photo_wrong(m: Message):
        await m.answer("📸 Нужно именно фото чека! Отправь изображение.")

    @dp.callback_query(F.data.startswith("topup_ok:"))
    async def topup_ok(cb: CallbackQuery, bot: Bot):
        if not await is_owner(cb.from_user.id):
            await cb.answer("Только владелец", show_alert=True); return
        rid = int(cb.data.split(":")[1])
        async with SessionLocal() as s:
            req = await s.get(TopUpRequest, rid)
            if not req or req.status != "pending":
                await cb.answer("Уже обработано"); return
            req.status = "approved"
            u = await s.get(User, req.user_id)
            if u:
                u.balance += req.amount
                s.add(Transaction(user_id=u.id, amount=req.amount, type="topup", comment=f"Заявка #{rid}"))
            await s.commit()
            uid, amount = req.user_id, req.amount
        await log_action(cb.from_user.id, "topup_approve", uid, f"{amount}₽")
        try:
            await bot.send_message(uid, f"✅ Пополнение на <b>{amount:.2f} ₽</b> подтверждено!", parse_mode="HTML")
        except Exception:
            pass
        try:
            await cb.message.edit_caption(caption=cb.message.caption + "\n\n✅ ПОДТВЕРЖДЕНО")
        except Exception:
            await cb.message.edit_text(cb.message.text + "\n\n✅ ПОДТВЕРЖДЕНО")
        await cb.answer("Одобрено")

    @dp.callback_query(F.data.startswith("topup_no:"))
    async def topup_no(cb: CallbackQuery, bot: Bot):
        if not await is_owner(cb.from_user.id):
            await cb.answer("Только владелец", show_alert=True); return
        rid = int(cb.data.split(":")[1])
        async with SessionLocal() as s:
            req = await s.get(TopUpRequest, rid)
            if not req or req.status != "pending":
                await cb.answer("Уже обработано"); return
            req.status = "rejected"
            await s.commit()
            uid = req.user_id
        await log_action(cb.from_user.id, "topup_reject", uid, f"#{rid}")
        try:
            await bot.send_message(uid, "❌ К сожалению, пополнение отклонено. Свяжись с поддержкой.")
        except Exception:
            pass
        try:
            await cb.message.edit_caption(caption=cb.message.caption + "\n\n❌ ОТКЛОНЕНО")
        except Exception:
            await cb.message.edit_text(cb.message.text + "\n\n❌ ОТКЛОНЕНО")
        await cb.answer("Отклонено")

    # ---------- ЕЖЕДНЕВНЫЙ БОНУС ----------
    @dp.callback_query(F.data == "daily_bonus")
    async def daily_bonus(cb: CallbackQuery):
        async with SessionLocal() as s:
            u = await s.get(User, cb.from_user.id)
            now = datetime.utcnow()
            if u.last_bonus and (now - u.last_bonus) < timedelta(hours=24):
                left = timedelta(hours=24) - (now - u.last_bonus)
                hours = int(left.total_seconds() // 3600)
                mins = int((left.total_seconds() % 3600) // 60)
                await cb.answer(f"⏳ Следующий бонус через {hours}ч {mins}м", show_alert=True)
                return
            u.balance += DAILY_BONUS
            u.last_bonus = now
            s.add(Transaction(user_id=u.id, amount=DAILY_BONUS, type="bonus_daily", comment="Ежедневный бонус"))
            await s.commit()
        await cb.answer(f"🎁 +{DAILY_BONUS:.0f}₽ на баланс!", show_alert=True)

    # ---------- ПРОМОКОДЫ ----------
    @dp.callback_query(F.data == "promo_enter")
    async def promo_start(cb: CallbackQuery, state: FSMContext):
        await state.set_state(PromoUse.code)
        await cb.message.edit_text("🎫 Введи промокод:", reply_markup=promo_cancel_kb())
        await cb.answer()

    @dp.callback_query(F.data == "cancel_promo")
    async def promo_cancel(cb: CallbackQuery, state: FSMContext):
        await state.clear()
        await cb.message.edit_text("Отменено.")
        await cb.answer()

    @dp.message(PromoUse.code)
    async def promo_apply(m: Message, state: FSMContext):
        code = m.text.strip().upper()
        async with SessionLocal() as s:
            p = (await s.execute(select(Promo).where(Promo.code == code, Promo.active == True))).scalar_one_or_none()
            if not p or p.uses_left <= 0:
                await m.answer("❌ Промокод недействителен."); await state.clear(); return
            p.uses_left -= 1
            if p.uses_left <= 0:
                p.active = False
            u = await s.get(User, m.from_user.id)
            u.balance += p.amount
            s.add(Transaction(user_id=u.id, amount=p.amount, type="promo", comment=code))
            await s.commit()
            amt = p.amount
        await m.answer(f"🎉 Промокод активирован! Начислено <b>{amt:.2f} ₽</b>", parse_mode="HTML")
        await state.clear()

    # ---------- НАПИСАТЬ ОСНОВАТЕЛЮ ----------
    @dp.callback_query(F.data == "menu_to_owner")
    async def to_owner_start(cb: CallbackQuery, state: FSMContext):
        await state.set_state(MsgToOwner.text)
        await cb.message.edit_text("✍️ Напиши своё сообщение основателю:", reply_markup=back_to_menu_kb())
        await cb.answer()

    @dp.message(MsgToOwner.text)
    async def to_owner_send(m: Message, state: FSMContext, bot: Bot):
        text = (
            f"✉️ <b>Сообщение основателю</b>\n\n"
            f"👤 @{m.from_user.username or '—'} (<code>{m.from_user.id}</code>)\n"
            f"💬 {m.text}"
        )
        try:
            await bot.send_message(OWNER_ID, text, parse_mode="HTML")
        except Exception:
            pass
        await m.answer("✅ Сообщение отправлено основателю!")
        await state.clear()

    # ---------- ПОДДЕРЖКА ----------
    @dp.callback_query(F.data == "menu_help")
    async def support_start(cb: CallbackQuery, state: FSMContext):
        await state.set_state(SupportForm.text)
        await cb.message.edit_text("🆘 Опиши свою проблему:", reply_markup=back_to_menu_kb())
        await cb.answer()

    @dp.message(SupportForm.text)
    async def support_send(m: Message, state: FSMContext, bot: Bot):
        text = (
            f"🆘 <b>Обращение в поддержку</b>\n\n"
            f"👤 @{m.from_user.username or '—'} (<code>{m.from_user.id}</code>)\n"
            f"💬 {m.text}"
        )
        try:
            await bot.send_message(OWNER_ID, text, parse_mode="HTML")
        except Exception:
            pass
        await m.answer("✅ Обращение отправлено в поддержку!")
        await state.clear()

    # ---------- АВАТАРКА ----------
    @dp.callback_query(F.data == "menu_avatar")
    async def avatar_start(cb: CallbackQuery, state: FSMContext):
        await state.set_state(AvatarForm.prompt)
        await cb.message.edit_text(
            "🎨 Опиши, какую аватарку ты хочешь.\nНапример: <i>аниме-девушка с красными волосами на закате, неон</i>",
            parse_mode="HTML", reply_markup=back_to_menu_kb()
        )
        await cb.answer()

    @dp.message(AvatarForm.prompt)
    async def avatar_gen(m: Message, state: FSMContext):
        prompt = m.text.strip()
        if has_bad_words(prompt):
            await m.answer("🚫 Запрос содержит неприемлемые слова. Попробуй переформулировать.")
            return
        await m.answer("⏳ Генерирую...")
        await state.clear()
        try:
            safe_prompt = prompt + ", safe content, fully clothed, sfw, anime style, high quality"
            url = f"https://image.pollinations.ai/prompt/{urllib.parse.quote(safe_prompt)}?width=512&height=512&nologo=true&safe=true"
            async with aiohttp.ClientSession() as session:
                async with session.get(url, timeout=60) as resp:
                    if resp.status != 200:
                        await m.answer("❌ Не удалось сгенерировать картинку."); return
                    data = await resp.read()
            file = BufferedInputFile(data, filename="avatar.png")
            await m.answer_photo(file, caption=f"🎨 Готово!\n\n<i>{prompt}</i>", parse_mode="HTML")
        except Exception as e:
            await m.answer(f"❌ Ошибка генерации: {e}")

    # ---------- РЕКЛАМА ----------
    @dp.callback_query(F.data == "menu_advert")
    async def advert_menu(cb: CallbackQuery):
        await cb.message.edit_text(
            "📢 <b>Реклама в боте</b>\n\n"
            "Твой рекламный текст будет отправлен всем пользователям бота.\n\n"
            "Стоимость: <b>20 ₽</b> или <b>15 ⭐ Stars</b>.",
            parse_mode="HTML", reply_markup=advert_pay_kb()
        )
        await cb.answer()

    @dp.callback_query(F.data == "advert_card")
    async def advert_card(cb: CallbackQuery, state: FSMContext):
        price = 20.0
        async with SessionLocal() as s:
            u = await s.get(User, cb.from_user.id)
            if u.balance >= price:
                u.balance -= price
                s.add(Transaction(user_id=u.id, amount=-price, type="advert", comment="Реклама"))
                req = AdvertRequest(user_id=u.id, status="waiting_text")
                s.add(req); await s.commit(); await s.refresh(req)
                await cb.message.edit_text("✅ Оплачено с баланса! Напиши рекламный текст:", reply_markup=back_to_menu_kb())
                await state.set_state(AdvertTextForm.text)
                await state.update_data(req_id=req.id)
                await cb.answer()
                return
        await state.set_state(TopUpForm.amount)
        await state.update_data(amount=price, purpose="advert")
        await state.set_state(TopUpForm.photo)
        await cb.message.edit_text(
            f"💳 Недостаточно средств на балансе.\n\n"
            f"Переведи <b>20 ₽</b> на карту:\n\n<code>{CARD_NUMBER}</code>\n\n"
            f"📸 Отправь фото чека сюда.",
            parse_mode="HTML"
        )
        await cb.answer()

    @dp.callback_query(F.data == "advert_stars")
    async def advert_stars(cb: CallbackQuery, state: FSMContext):
        await state.set_state(StarsPhotoForm.photo)
        await state.update_data(purpose="advert")
        await cb.message.edit_text(
            f"⭐ <b>Оплата звёздами</b>\n\n"
            f"1. Переведи <b>15 ⭐</b> на аккаунт: @{ADMIN_USERNAME}\n"
            f"2. Сделай скрин перевода\n"
            f"3. Отправь скрин сюда",
            parse_mode="HTML", reply_markup=stars_send_kb("advert")
        )
        await cb.answer()

    @dp.callback_query(F.data.startswith("stars_sent:"))
    async def stars_sent(cb: CallbackQuery, state: FSMContext):
        purpose = cb.data.split(":")[1]
        await state.set_state(StarsPhotoForm.photo)
        await state.update_data(purpose=purpose)
        await cb.message.edit_text("📸 Отправь скрин перевода звёзд сюда:")
        await cb.answer()

    @dp.message(StarsPhotoForm.photo, F.photo)
    async def stars_photo(m: Message, state: FSMContext, bot: Bot):
        data = await state.get_data()
        purpose = data.get("purpose", "advert")
        amount = 15
        photo_id = m.photo[-1].file_id
        async with SessionLocal() as s:
            sr = StarsRequest(user_id=m.from_user.id, purpose=purpose, amount=amount, photo_id=photo_id)
            s.add(sr); await s.commit(); await s.refresh(sr)
        await m.answer("✅ Скрин отправлен на проверку. Жди подтверждения.")
        try:
            await bot.send_photo(
                OWNER_ID, photo_id,
                caption=f"⭐ <b>Оплата звёздами #{sr.id}</b>\n\n"
                        f"👤 @{m.from_user.username or '—'} (<code>{m.from_user.id}</code>)\n"
                        f"🎯 Цель: <b>{purpose}</b>\n"
                        f"💫 Сумма: <b>{amount} ⭐</b>",
                reply_markup=stars_confirm_kb(sr.id), parse_mode="HTML"
            )
        except Exception:
            pass
        await state.clear()

    @dp.message(StarsPhotoForm.photo)
    async def stars_photo_wrong(m: Message):
        await m.answer("📸 Отправь именно фото/скрин.")

    @dp.callback_query(F.data.startswith("stars_ok:"))
    async def stars_ok(cb: CallbackQuery, bot: Bot):
        if not await is_owner(cb.from_user.id):
            await cb.answer("Только владелец", show_alert=True); return
        rid = int(cb.data.split(":")[1])
        async with SessionLocal() as s:
            sr = await s.get(StarsRequest, rid)
            if not sr or sr.status != "pending":
                await cb.answer("Уже обработано"); return
            sr.status = "approved"
            uid, purpose = sr.user_id, sr.purpose
            await s.commit()
        if purpose == "advert":
            async with SessionLocal() as s:
                req = AdvertRequest(user_id=uid, status="waiting_text")
                s.add(req); await s.commit()
            try:
                await bot.send_message(uid, "✅ Оплата звёздами подтверждена! Напиши рекламный текст:")
            except Exception:
                pass
        await log_action(cb.from_user.id, "stars_approve", uid, f"{purpose}")
        try:
            await cb.message.edit_caption(caption=cb.message.caption + "\n\n✅ ПОДТВЕРЖДЕНО")
        except Exception:
            pass
        await cb.answer("Одобрено")

    @dp.callback_query(F.data.startswith("stars_no:"))
    async def stars_no(cb: CallbackQuery, bot: Bot):
        if not await is_owner(cb.from_user.id):
            await cb.answer("Только владелец", show_alert=True); return
        rid = int(cb.data.split(":")[1])
        async with SessionLocal() as s:
            sr = await s.get(StarsRequest, rid)
            if not sr or sr.status != "pending":
                await cb.answer("Уже обработано"); return
            sr.status = "rejected"
            uid = sr.user_id
            await s.commit()
        try:
            await bot.send_message(uid, "❌ Оплата звёздами отклонена.")
        except Exception:
            pass
        try:
            await cb.message.edit_caption(caption=cb.message.caption + "\n\n❌ ОТКЛОНЕНО")
        except Exception:
            pass
        await cb.answer("Отклонено")

    @dp.message(AdvertTextForm.text)
    async def advert_text(m: Message, state: FSMContext):
        if has_bad_words(m.text):
            await m.answer("🚫 Текст содержит нецензурную лексику. Переформулируй."); return
        data = await state.get_data()
        req_id = data.get("req_id")
        async with SessionLocal() as s:
            req = await s.get(AdvertRequest, req_id) if req_id else None
            if req:
                req.text = m.text
                req.status = "waiting_confirm"
                await s.commit()
        await m.answer(
            f"📢 <b>Проверь рекламный текст:</b>\n\n{m.text}",
            parse_mode="HTML",
            reply_markup=confirm_edit_kb("advert")
        )
        await state.clear()

    @dp.callback_query(F.data == "advert_edit")
    async def advert_edit(cb: CallbackQuery, state: FSMContext, bot: Bot):
        async with SessionLocal() as s:
            req = (await s.execute(
                select(AdvertRequest).where(AdvertRequest.user_id == cb.from_user.id)
                .order_by(AdvertRequest.created_at.desc())
            )).scalars().first()
        await state.set_state(AdvertTextForm.text)
        await state.update_data(req_id=req.id if req else None)
        await cb.message.edit_text("✏️ Напиши новый рекламный текст:")
        await cb.answer()

    @dp.callback_query(F.data == "advert_ok")
    async def advert_ok(cb: CallbackQuery, bot: Bot):
        async with SessionLocal() as s:
            req = (await s.execute(
                select(AdvertRequest).where(AdvertRequest.user_id == cb.from_user.id)
                .order_by(AdvertRequest.created_at.desc())
            )).scalars().first()
            if not req or not req.text:
                await cb.answer("Текст не найден", show_alert=True); return
            req.status = "approved"
            await s.commit()
            text = req.text
            users = (await s.execute(select(User))).scalars().all()
        await cb.message.edit_text("✅ Рассылка запущена...")
        ok, fail = 0, 0
        for u in users:
            try:
                await bot.send_message(u.id, text, parse_mode="HTML")
                ok += 1
            except Exception:
                fail += 1
        await cb.message.edit_text(f"📢 Реклама отправлена!\n✅ {ok}\n❌ {fail}")
        await cb.answer("Готово")

    # ---------- СОЗДАТЬ БОТА (100₽) ----------
    @dp.callback_query(F.data == "menu_createbot")
    async def createbot_menu(cb: CallbackQuery, state: FSMContext):
        price = 100.0
        async with SessionLocal() as s:
            u = await s.get(User, cb.from_user.id)
            if u.balance >= price:
                u.balance -= price
                s.add(Transaction(user_id=u.id, amount=-price, type="createbot", comment="Создание бота"))
                req = BotRequest(user_id=u.id, status="waiting_desc")
                s.add(req); await s.commit(); await s.refresh(req)
                await cb.message.edit_text("✅ Оплачено с баланса! О чём должен быть бот? Опиши подробно:", reply_markup=back_to_menu_kb())
                await state.set_state(BotDescForm.desc)
                await state.update_data(req_id=req.id)
                await cb.answer()
                return
        await state.set_state(TopUpForm.amount)
        await state.update_data(amount=price, purpose="bot")
        await state.set_state(TopUpForm.photo)
        await cb.message.edit_text(
            f"💳 Недостаточно средств. Стоимость: <b>100 ₽</b>\n\n"
            f"Переведи на карту:\n\n<code>{CARD_NUMBER}</code>\n\n"
            f"📸 Отправь фото чека сюда.",
            parse_mode="HTML"
        )
        await cb.answer()

    @dp.message(BotDescForm.desc)
    async def bot_desc(m: Message, state: FSMContext):
        data = await state.get_data()
        req_id = data.get("req_id")
        async with SessionLocal() as s:
            req = await s.get(BotRequest, req_id) if req_id else None
            if req:
                req.description = m.text
                req.status = "waiting_confirm"
                await s.commit()
        await m.answer(
            f"🤖 <b>Проверь описание:</b>\n\n{m.text}",
            parse_mode="HTML",
            reply_markup=confirm_edit_kb("botreq")
        )
        await state.clear()

    @dp.callback_query(F.data == "botreq_edit")
    async def botreq_edit(cb: CallbackQuery, state: FSMContext):
        async with SessionLocal() as s:
            req = (await s.execute(
                select(BotRequest).where(BotRequest.user_id == cb.from_user.id)
                .order_by(BotRequest.created_at.desc())
            )).scalars().first()
        await state.set_state(BotDescForm.desc)
        await state.update_data(req_id=req.id if req else None)
        await cb.message.edit_text("✏️ Напиши новое описание бота:")
        await cb.answer()

    @dp.callback_query(F.data == "botreq_ok")
    async def botreq_ok(cb: CallbackQuery, bot: Bot):
        async with SessionLocal() as s:
            req = (await s.execute(
                select(BotRequest).where(BotRequest.user_id == cb.from_user.id)
                .order_by(BotRequest.created_at.desc())
            )).scalars().first()
            if not req or not req.description:
                await cb.answer("Описание не найдено", show_alert=True); return
            req.status = "approved"
            await s.commit()
            text = (
                f"🤖 <b>Новый заказ на бота #{req.id}</b>\n\n"
                f"👤 @{cb.from_user.username or '—'} (<code>{cb.from_user.id}</code>)\n"
                f"📝 Описание:\n{req.description}"
            )
        await cb.message.edit_text("✅ Заявка отправлена админу!")
        await cb.answer("Готово")
        try:
            await bot.send_message(OWNER_ID, text, parse_mode="HTML")
        except Exception:
            pass

    # ---------- ПОДДЕРЖАТЬ БОТА ----------
    @dp.callback_query(F.data == "menu_support_bot")
    async def support_bot_menu(cb: CallbackQuery):
        await cb.message.edit_text(
            "💵 <b>Поддержать бота</b>\n\n"
            "Ты можешь поддержать разработку деньгами или звёздами.",
            parse_mode="HTML", reply_markup=support_bot_kb()
        )
        await cb.answer()

    @dp.callback_query(F.data == "sup_money")
    async def sup_money(cb: CallbackQuery, state: FSMContext):
        await state.set_state(TopUpForm.amount)
        await state.update_data(purpose="support")
        await cb.message.edit_text("💳 Введи сумму поддержки (₽):", reply_markup=back_to_menu_kb())
        await cb.answer()

    @dp.callback_query(F.data == "sup_stars")
    async def sup_stars(cb: CallbackQuery, state: FSMContext):
        await state.set_state(StarsPhotoForm.photo)
        await state.update_data(purpose="support")
        await cb.message.edit_text(
            f"⭐ Переведи любое количество звёзд на @{ADMIN_USERNAME} и отправь скрин.",
            parse_mode="HTML", reply_markup=stars_send_kb("support")
        )
        await cb.answer()

    # ---------- МАГАЗИН ----------
    @dp.callback_query(F.data == "menu_shop")
    async def shop_menu(cb: CallbackQuery):
        await cb.message.edit_text(
            "🛒 <b>Магазин</b>\n\nВыбери действие:",
            parse_mode="HTML", reply_markup=shop_filter_kb("account")
        )
        await cb.answer()

    @dp.callback_query(F.data == "menu_projects")
    async def projects_menu(cb: CallbackQuery):
        await cb.message.edit_text(
            "🎮 <b>Проекты</b>\n\nВыбери действие:",
            parse_mode="HTML", reply_markup=shop_filter_kb("project")
        )
        await cb.answer()

    @dp.callback_query(F.data.startswith("search:"))
    async def search_start(cb: CallbackQuery, state: FSMContext):
        category = cb.data.split(":")[1]
        await state.set_state(SearchForm.query)
        await state.update_data(category=category)
        await cb.message.edit_text("🔍 Введи название для поиска:")
        await cb.answer()

    @dp.message(SearchForm.query)
    async def search_do(m: Message, state: FSMContext):
        data = await state.get_data()
        category = data.get("category", "account")
        q = m.text.strip().lower()
        async with SessionLocal() as s:
            items = (await s.execute(
                select(Product).where(Product.category == category, Product.active == True)
            )).scalars().all()
            items = [p for p in items if q in p.title.lower() or q in p.description.lower()]
        await state.clear()
        if not items:
            await m.answer("😔 Ничего не найдено.")
            return
        for p in items:
            await m.answer(
                f"<b>{p.title}</b>\n{p.description}\n\n💰 Цена: <b>{p.price:.2f} ₽</b>\n📦 В наличии: {p.stock}",
                parse_mode="HTML", reply_markup=product_kb(p.id)
            )

    @dp.callback_query(F.data.startswith("filter:"))
    async def filter_do(cb: CallbackQuery):
        _, category, minp, maxp = cb.data.split(":")
        minp, maxp = float(minp), float(maxp)
        async with SessionLocal() as s:
            items = (await s.execute(
                select(Product).where(
                    Product.category == category, Product.active == True,
                    Product.price >= minp, Product.price <= maxp
                )
            )).scalars().all()
        if not items:
            await cb.message.edit_text("😔 Ничего не найдено.", reply_markup=back_to_menu_kb()); await cb.answer(); return
        await cb.message.edit_text(f"Найдено: {len(items)}")
        for p in items:
            await cb.message.answer(
                f"<b>{p.title}</b>\n{p.description}\n\n💰 Цена: <b>{p.price:.2f} ₽</b>\n📦 В наличии: {p.stock}",
                parse_mode="HTML", reply_markup=product_kb(p.id)
            )
        await cb.answer()

    @dp.callback_query(F.data.startswith("fav:"))
    async def fav_toggle(cb: CallbackQuery):
        pid = int(cb.data.split(":")[1])
        async with SessionLocal() as s:
            exists = (await s.execute(
                select(Favorite).where(Favorite.user_id == cb.from_user.id, Favorite.product_id == pid)
            )).scalar_one_or_none()
            if exists:
                await s.delete(exists)
                await s.commit()
                await cb.answer("Убрано из избранного")
            else:
                s.add(Favorite(user_id=cb.from_user.id, product_id=pid))
                await s.commit()
                await cb.answer("❤️ Добавлено в избранное")

    @dp.callback_query(F.data == "fav_list")
    async def fav_list(cb: CallbackQuery):
        async with SessionLocal() as s:
            favs = (await s.execute(select(Favorite).where(Favorite.user_id == cb.from_user.id))).scalars().all()
            if not favs:
                await cb.message.edit_text("❤️ Избранное пусто.", reply_markup=back_to_menu_kb()); await cb.answer(); return
            pids = [f.product_id for f in favs]
            items = (await s.execute(select(Product).where(Product.id.in_(pids)))).scalars().all()
        await cb.message.edit_text("❤️ <b>Избранное:</b>", parse_mode="HTML")
        for p in items:
            await cb.message.answer(
                f"<b>{p.title}</b>\n{p.description}\n\n💰 Цена: <b>{p.price:.2f} ₽</b>",
                parse_mode="HTML", reply_markup=product_kb(p.id, fav=True)
            )
        await cb.answer()

    @dp.callback_query(F.data.startswith("buy:"))
    async def buy(cb: CallbackQuery):
        pid = int(cb.data.split(":")[1])
        async with SessionLocal() as s:
            p = await s.get(Product, pid)
            if not p or p.stock <= 0:
                await cb.answer("Нет в наличии ❌", show_alert=True); return
            u = await s.get(User, cb.from_user.id)
            if u.balance < p.price:
                await cb.answer(f"Недостаточно средств. Нужно {p.price:.2f} ₽", show_alert=True); return
            u.balance -= p.price
            u.total_spent += p.price
            p.stock -= 1
            s.add(Order(user_id=u.id, product_id=p.id, price=p.price, delivered_content=p.content))
            s.add(Transaction(user_id=u.id, amount=-p.price, type="buy", comment=f"Товар #{p.id}"))
            await s.commit()
            content = p.content
            # уровни лояльности
            if u.total_spent >= 1000 and u.level < 2:
                u.level = 2; await s.commit()
            if u.total_spent >= 5000 and u.level < 3:
                u.level = 3; await s.commit()
            await give_achievement(u.id, "Первая покупка")
        await cb.message.answer(f"✅ Покупка успешна!\n\n📦 Товар:\n<code>{content}</code>", parse_mode="HTML")
        await cb.answer("Куплено ✅")

    # ---------- АНКЕТА ----------
    @dp.callback_query(F.data == "menu_apply")
    async def start_apply(cb: CallbackQuery, state: FSMContext):
        await state.set_state(ApplyForm.age)
        await cb.message.edit_text("📝 <b>Анкета в админы</b>\n\n1️⃣ Сколько тебе лет?", parse_mode="HTML")
        await cb.answer()

    @dp.message(ApplyForm.age)
    async def a1(m: Message, state: FSMContext):
        await state.update_data(age=m.text)
        await state.set_state(ApplyForm.experience)
        await m.answer("2️⃣ Опыт администрирования:")

    @dp.message(ApplyForm.experience)
    async def a2(m: Message, state: FSMContext):
        await state.update_data(experience=m.text)
        await state.set_state(ApplyForm.hours)
        await m.answer("3️⃣ Сколько часов в день готов уделять?")

    @dp.message(ApplyForm.hours)
    async def a3(m: Message, state: FSMContext):
        await state.update_data(hours=m.text)
        await state.set_state(ApplyForm.about)
        await m.answer("4️⃣ Почему именно ты?")

    @dp.message(ApplyForm.about)
    async def a4(m: Message, state: FSMContext):
        await state.update_data(about=m.text)
        data = await state.get_data()
        await state.set_state(ApplyForm.confirm)
        await m.answer(
            f"📋 <b>Проверь анкету:</b>\n\n"
            f"👤 Возраст: {data['age']}\n💼 Опыт: {data['experience']}\n"
            f"⏰ Часов/день: {data['hours']}\n📝 О себе: {data['about']}",
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="✅ Отправить", callback_data="apply_send"),
                 InlineKeyboardButton(text="❌ Отмена", callback_data="apply_cancel")]
            ])
        )

    @dp.callback_query(F.data == "apply_cancel")
    async def cancel(cb: CallbackQuery, state: FSMContext):
        await state.clear()
        await cb.message.edit_text("❌ Заявка отменена.")

    @dp.callback_query(F.data == "apply_send")
    async def send(cb: CallbackQuery, state: FSMContext, bot: Bot):
        data = await state.get_data()
        async with SessionLocal() as s:
            app = Application(
                user_id=cb.from_user.id, username=cb.from_user.username,
                age=data["age"], experience=data["experience"],
                hours=data["hours"], about=data["about"]
            )
            s.add(app); await s.commit(); await s.refresh(app)
        text = (
            f"📥 <b>Новая заявка #{app.id}</b>\n\n"
            f"👤 @{cb.from_user.username or '—'} (<code>{cb.from_user.id}</code>)\n"
            f"Возраст: {data['age']}\nОпыт: {data['experience']}\n"
            f"Часов/день: {data['hours']}\nО себе: {data['about']}"
        )
        try:
            await bot.send_message(OWNER_ID, text, reply_markup=app_review_kb(app.id), parse_mode="HTML")
        except Exception:
            pass
        await cb.message.edit_text("✅ Заявка отправлена на рассмотрение!")
        await state.clear()

    # ---------- АДМИН-ПАНЕЛЬ ----------
    @dp.callback_query(F.data == "menu_admin")
    async def panel(cb: CallbackQuery):
        if not await is_admin(cb.from_user.id):
            await cb.answer("Нет доступа", show_alert=True); return
        u = await get_user(cb.from_user.id)
        await cb.message.edit_text("🛠 <b>Админ-панель</b>", reply_markup=admin_panel_kb(u.lang), parse_mode="HTML")
        await cb.answer()

    @dp.callback_query(F.data == "admin_stats")
    async def stats(cb: CallbackQuery):
        if not await is_admin(cb.from_user.id):
            return
        async with SessionLocal() as s:
            users = (await s.execute(select(func.count(User.id)))).scalar()
            orders = (await s.execute(select(func.count(Order.id)))).scalar()
            revenue = (await s.execute(select(func.coalesce(func.sum(Order.price), 0)))).scalar()
            apps = (await s.execute(select(func.count(Application.id)).where(Application.status == "pending"))).scalar()
            txs = (await s.execute(select(func.coalesce(func.sum(Transaction.amount), 0)).where(Transaction.type == "topup"))).scalar()
        await cb.message.edit_text(
            f"📊 <b>Статистика</b>\n\n"
            f"👥 Юзеров: <b>{users}</b>\n🛍 Заказов: <b>{orders}</b>\n"
            f"💰 Выручка: <b>{revenue:.2f} ₽</b>\n💳 Пополнений: <b>{txs:.2f} ₽</b>\n"
            f"📝 Заявок в ожидании: <b>{apps}</b>",
            parse_mode="HTML", reply_markup=back_to_menu_kb()
        )
        await cb.answer()

    # --- товары ---
    @dp.callback_query(F.data == "admin_products")
    async def products_menu(cb: CallbackQuery):
        if not await is_admin(cb.from_user.id):
            return
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="➕ Добавить товар", callback_data="product_add")],
            [InlineKeyboardButton(text="📋 Список товаров", callback_data="product_list")],
            [InlineKeyboardButton(text="◀️ Назад", callback_data="menu_admin")],
        ])
        await cb.message.edit_text("📦 Управление товарами:", reply_markup=kb)
        await cb.answer()

    @dp.callback_query(F.data == "product_add")
    async def add_product(cb: CallbackQuery, state: FSMContext):
        if not await is_admin(cb.from_user.id):
            return
        await state.set_state(AddProduct.category)
        await cb.message.edit_text("Категория? Напиши: <code>account</code> или <code>project</code>", parse_mode="HTML")
        await cb.answer()

    @dp.message(AddProduct.category)
    async def p1(m: Message, state: FSMContext):
        await state.update_data(category=m.text.strip())
        await state.set_state(AddProduct.title)
        await m.answer("Название товара:")

    @dp.message(AddProduct.title)
    async def p2(m: Message, state: FSMContext):
        await state.update_data(title=m.text)
        await state.set_state(AddProduct.description)
        await m.answer("Описание:")

    @dp.message(AddProduct.description)
    async def p3(m: Message, state: FSMContext):
        await state.update_data(description=m.text)
        await state.set_state(AddProduct.price)
        await m.answer("Цена (число, ₽):")

    @dp.message(AddProduct.price)
    async def p4(m: Message, state: FSMContext):
        try:
            price = float(m.text.replace(",", "."))
        except Exception:
            await m.answer("Введи число!"); return
        await state.update_data(price=price)
        await state.set_state(AddProduct.stock)
        await m.answer("Кол-во в наличии:")

    @dp.message(AddProduct.stock)
    async def p5(m: Message, state: FSMContext):
        try:
            stock = int(m.text)
        except Exception:
            await m.answer("Введи целое число!"); return
        await state.update_data(stock=stock)
        await state.set_state(AddProduct.content)
        await m.answer("Что выдавать после оплаты:")

    @dp.message(AddProduct.content)
    async def p6(m: Message, state: FSMContext):
        await state.update_data(content=m.text)
        await state.set_state(AddProduct.soon)
        await m.answer("Товар «Скоро в продаже»? Напиши да/нет:")

    @dp.message(AddProduct.soon)
    async def p7(m: Message, state: FSMContext):
        data = await state.get_data()
        soon = m.text.strip().lower() in ("да", "yes", "1")
        async with SessionLocal() as s:
            s.add(Product(
                category=data["category"], title=data["title"], description=data["description"],
                price=data["price"], stock=data["stock"], content=data["content"], soon=soon
            ))
            await s.commit()
        await state.clear()
        await m.answer("✅ Товар добавлен!")

    @dp.callback_query(F.data == "product_list")
    async def product_list(cb: CallbackQuery):
        if not await is_admin(cb.from_user.id):
            return
        async with SessionLocal() as s:
            items = (await s.execute(select(Product))).scalars().all()
        text = "📋 <b>Товары:</b>\n\n" + "\n".join(
            f"#{p.id} [{p.category}] {p.title} — {p.price:.0f}₽ (ост. {p.stock}){' 🕒' if p.soon else ''}"
            for p in items
        ) if items else "Пусто."
        await cb.message.edit_text(text, parse_mode="HTML", reply_markup=back_to_menu_kb())
        await cb.answer()

    # --- заявки ---
    @dp.callback_query(F.data == "admin_apps")
    async def apps_menu(cb: CallbackQuery):
        if not await is_admin(cb.from_user.id):
            return
        async with SessionLocal() as s:
            apps = (await s.execute(select(Application).where(Application.status == "pending"))).scalars().all()
        if not apps:
            await cb.message.edit_text("Нет новых заявок.", reply_markup=back_to_menu_kb()); await cb.answer(); return
        for a in apps:
            await cb.message.answer(
                f"📝 Заявка #{a.id}\n@{a.username or '—'} | {a.age} лет\n"
                f"Опыт: {a.experience}\nЧасов: {a.hours}\nО себе: {a.about}",
                reply_markup=app_review_kb(a.id)
            )
        await cb.answer()

    @dp.callback_query(F.data.startswith("app_ok:"))
    async def app_ok(cb: CallbackQuery, bot: Bot):
        if not await is_admin(cb.from_user.id):
            return
        aid = int(cb.data.split(":")[1])
        async with SessionLocal() as s:
            a = await s.get(Application, aid)
            if not a: return
            a.status = "approved"
            u = await s.get(User, a.user_id)
            if u: u.role = "moderator"
            await s.commit()
            uid = a.user_id
        await log_action(cb.from_user.id, "app_approve", uid, f"#{aid}")
        try:
            await bot.send_message(uid, "🎉 Поздравляем! Твоя заявка одобрена. Ты теперь модератор.")
        except Exception:
            pass
        await cb.message.edit_text(cb.message.text + "\n\n✅ ОДОБРЕНО")
        await cb.answer("Одобрено")

    @dp.callback_query(F.data.startswith("app_no:"))
    async def app_no(cb: CallbackQuery, bot: Bot):
        if not await is_admin(cb.from_user.id):
            return
        aid = int(cb.data.split(":")[1])
        async with SessionLocal() as s:
            a = await s.get(Application, aid)
            if not a: return
            a.status = "rejected"
            await s.commit()
            uid = a.user_id
        await log_action(cb.from_user.id, "app_reject", uid, f"#{aid}")
        try:
            await bot.send_message(uid, "😔 К сожалению, заявка отклонена.")
        except Exception:
            pass
        await cb.message.edit_text(cb.message.text + "\n\n❌ ОТКЛОНЕНО")
        await cb.answer("Отклонено")

    # --- баланс ---
    @dp.callback_query(F.data == "admin_balance")
    async def bal_start(cb: CallbackQuery, state: FSMContext):
        if not await is_admin(cb.from_user.id):
            return
        await state.set_state(BalanceGive.user_id)
        await cb.message.edit_text("Введи ID юзера:")
        await cb.answer()

    @dp.message(BalanceGive.user_id)
    async def bal_uid(m: Message, state: FSMContext):
        if not m.text.isdigit():
            await m.answer("Только цифры!"); return
        await state.update_data(uid=int(m.text))
        await state.set_state(BalanceGive.amount)
        await m.answer("Сколько ₽ начислить (можно минус):")

    @dp.message(BalanceGive.amount)
    async def bal_amt(m: Message, state: FSMContext):
        try:
            amt = float(m.text.replace(",", "."))
        except Exception:
            await m.answer("Число!"); return
        data = await state.get_data()
        async with SessionLocal() as s:
            u = await s.get(User, data["uid"])
            if not u:
                await m.answer("Юзер не найден"); await state.clear(); return
            u.balance += amt
            s.add(Transaction(user_id=u.id, amount=amt, type="admin_adjust", comment=f"От админа {m.from_user.id}"))
            await s.commit()
        await log_action(m.from_user.id, "balance_adjust", data["uid"], f"{amt}₽")
        await m.answer(f"✅ Начислено {amt:.2f} ₽ юзеру {data['uid']}")
        await state.clear()

    # --- промокоды ---
    @dp.callback_query(F.data == "admin_promos")
    async def promos_menu(cb: CallbackQuery):
        if not await is_admin(cb.from_user.id):
            return
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="➕ Создать промокод", callback_data="promo_add")],
            [InlineKeyboardButton(text="📋 Список", callback_data="promo_list")],
            [InlineKeyboardButton(text="◀️ Назад", callback_data="menu_admin")],
        ])
        await cb.message.edit_text("🎫 Промокоды:", reply_markup=kb)
        await cb.answer()

    @dp.callback_query(F.data == "promo_add")
    async def promo_add_start(cb: CallbackQuery, state: FSMContext):
        if not await is_admin(cb.from_user.id):
            return
        await state.set_state(PromoAdd.code)
        await cb.message.edit_text("Введи код промокода (латиница/цифры):")
        await cb.answer()

    @dp.message(PromoAdd.code)
    async def promo_add_code(m: Message, state: FSMContext):
        await state.update_data(code=m.text.strip().upper())
        await state.set_state(PromoAdd.amount)
        await m.answer("Сумма на баланс при активации (₽):")

    @dp.message(PromoAdd.amount)
    async def promo_add_amt(m: Message, state: FSMContext):
        try:
            amt = float(m.text.replace(",", "."))
        except Exception:
            await m.answer("Число!"); return
        await state.update_data(amount=amt)
        await state.set_state(PromoAdd.uses)
        await m.answer("Сколько раз можно активировать?")

    @dp.message(PromoAdd.uses)
    async def promo_add_uses(m: Message, state: FSMContext):
        try:
            uses = int(m.text)
        except Exception:
            await m.answer("Целое число!"); return
        data = await state.get_data()
        async with SessionLocal() as s:
            exists = (await s.execute(select(Promo).where(Promo.code == data["code"]))).scalar_one_or_none()
            if exists:
                await m.answer("❌ Такой код уже есть."); await state.clear(); return
            s.add(Promo(code=data["code"], amount=data["amount"], uses_left=uses))
            await s.commit()
        await m.answer(f"✅ Промокод <code>{data['code']}</code> создан на {data['amount']:.0f} ₽ ({uses} исп.)", parse_mode="HTML")
        await state.clear()

    @dp.callback_query(F.data == "promo_list")
    async def promo_list(cb: CallbackQuery):
        if not await is_admin(cb.from_user.id):
            return
        async with SessionLocal() as s:
            items = (await s.execute(select(Promo))).scalars().all()
        text = "🎫 <b>Промокоды:</b>\n\n" + "\n".join(
            f"<code>{p.code}</code> — {p.amount:.0f}₽ (осталось: {p.uses_left}, {'активен' if p.active else 'неактивен'})"
            for p in items
        ) if items else "Пусто."
        await cb.message.edit_text(text, parse_mode="HTML", reply_markup=back_to_menu_kb())
        await cb.answer()

    # --- рассылка с сегментацией ---
    @dp.callback_query(F.data == "admin_broadcast")
    async def b_start(cb: CallbackQuery, state: FSMContext):
        if not await is_owner(cb.from_user.id):
            await cb.answer("Только владелец", show_alert=True); return
        await state.set_state(Broadcast.segment)
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="Все", callback_data="seg:all"),
             InlineKeyboardButton(text="Покупатели", callback_data="seg:buyers")],
            [InlineKeyboardButton(text="Неактивные 7д+", callback_data="seg:inactive"),
             InlineKeyboardButton(text="Админы", callback_data="seg:admins")],
        ])
        await cb.message.edit_text("📢 Выбери сегмент:", reply_markup=kb)
        await cb.answer()

    @dp.callback_query(F.data.startswith("seg:"))
    async def seg_pick(cb: CallbackQuery, state: FSMContext):
        seg = cb.data.split(":")[1]
        await state.update_data(segment=seg)
        await state.set_state(Broadcast.text)
        await cb.message.edit_text("Введи текст рассылки:")
        await cb.answer()

    @dp.message(Broadcast.text)
    async def b_send(m: Message, state: FSMContext, bot: Bot):
        if not await is_owner(m.from_user.id):
            return
        if has_bad_words(m.text):
            await m.answer("🚫 Содержит нецензурную лексику!"); return
        data = await state.get_data()
        seg = data.get("segment", "all")
        async with SessionLocal() as s:
            if seg == "buyers":
                users = (await s.execute(
                    select(User).where(User.id.in_(select(Order.user_id)))
                )).scalars().all()
            elif seg == "inactive":
                week_ago = datetime.utcnow() - timedelta(days=7)
                users = (await s.execute(select(User).where(User.last_seen < week_ago))).scalars().all()
            elif seg == "admins":
                users = (await s.execute(select(User).where(User.role.in_(["admin", "owner", "moderator", "support"])))).scalars().all()
            else:
                users = (await s.execute(select(User))).scalars().all()
        ok, fail = 0, 0
        for u in users:
            try:
                await bot.send_message(u.id, m.text, parse_mode="HTML")
                ok += 1
            except Exception:
                fail += 1
        await m.answer(f"📢 Рассылка завершена.\n✅ {ok}\n❌ {fail}")
        await state.clear()

    # --- авторассылка ---
    @dp.callback_query(F.data == "admin_auto")
    async def auto_menu(cb: CallbackQuery):
        if not await is_owner(cb.from_user.id):
            await cb.answer("Только владелец", show_alert=True); return
        await cb.message.edit_text(
            "📣 <b>Авторассылка</b>\n\n"
            "• Приветственная — раз в день новым юзерам\n"
            "• «Ты давно не заходил» — неактивным 7д+\n"
            "• Новые товары — всем при добавлении\n\n"
            "Авторассылки работают в фоне при запуске бота.",
            parse_mode="HTML", reply_markup=back_to_menu_kb()
        )
        await cb.answer()

    # --- заказы ботов ---
    @dp.callback_query(F.data == "admin_botreqs")
    async def botreqs(cb: CallbackQuery):
        if not await is_admin(cb.from_user.id):
            return
        async with SessionLocal() as s:
            reqs = (await s.execute(select(BotRequest).where(BotRequest.status != "done"))).scalars().all()
        if not reqs:
            await cb.message.edit_text("Нет заказов.", reply_markup=back_to_menu_kb()); await cb.answer(); return
        for r in reqs:
            kb = InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="📤 Отправить файл", callback_data=f"botfile:{r.id}")],
            ])
            await cb.message.answer(
                f"🤖 Заказ #{r.id}\n👤 <code>{r.user_id}</code>\n📝 {r.description}\nСтатус: {r.status}",
                parse_mode="HTML", reply_markup=kb
            )
        await cb.answer()

    @dp.callback_query(F.data.startswith("botfile:"))
    async def botfile_start(cb: CallbackQuery, state: FSMContext):
        if not await is_admin(cb.from_user.id):
            return
        rid = int(cb.data.split(":")[1])
        await state.set_state(AdminBotFile.file)
        await state.update_data(req_id=rid)
        await cb.message.answer("📤 Отправь .txt файл с кодом бота:")
        await cb.answer()

    @dp.message(AdminBotFile.file, F.document)
    async def botfile_send(m: Message, state: FSMContext, bot: Bot):
        if not await is_admin(m.from_user.id):
            return
        if not (m.document.file_name or "").endswith(".txt"):
            await m.answer("Нужен именно .txt файл!")
            return
        data = await state.get_data()
        rid = data.get("req_id")
        async with SessionLocal() as s:
            req = await s.get(BotRequest, rid)
            if not req:
                await m.answer("Заказ не найден"); await state.clear(); return
            req.status = "done"
            uid = req.user_id
            await s.commit()
        await m.answer("✅ Файл отправлен пользователю.")
        try:
            await bot.send_message(uid, "🤖 <b>Ваш бот готов!</b>\n\nВ течение 12 часов админ отправит вам .txt файл с кодом бота.")
            await bot.send_document(uid, m.document.file_id, caption="📄 Код вашего бота")
        except Exception:
            pass
        await state.clear()

    # --- пользователи ---
    @dp.callback_query(F.data == "admin_users")
    async def users_menu(cb: CallbackQuery):
        if not await is_admin(cb.from_user.id):
            return
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="🔍 Найти по ID", callback_data="user_search")],
            [InlineKeyboardButton(text="📊 Топ по тратам", callback_data="user_top")],
            [InlineKeyboardButton(text="🚫 Бан-лист", callback_data="user_bans")],
            [InlineKeyboardButton(text="◀️ Назад", callback_data="menu_admin")],
        ])
        await cb.message.edit_text("👥 Пользователи:", reply_markup=kb)
        await cb.answer()

    @dp.callback_query(F.data == "user_search")
    async def user_search_start(cb: CallbackQuery, state: FSMContext):
        if not await is_admin(cb.from_user.id):
            return
        await state.set_state(UserSearch.query)
        await cb.message.edit_text("Введи ID или @username:")
        await cb.answer()

    @dp.message(UserSearch.query)
    async def user_search_do(m: Message, state: FSMContext):
        q = m.text.strip().lstrip("@")
        async with SessionLocal() as s:
            if q.isdigit():
                u = await s.get(User, int(q))
            else:
                u = (await s.execute(select(User).where(User.username == q))).scalar_one_or_none()
            if not u:
                await m.answer("Не найден"); await state.clear(); return
            kb = InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text=("✅ Разбанить" if u.banned else "🚫 Забанить"),
                                      callback_data=f"ban:{u.id}")],
                [InlineKeyboardButton(text="💰 Дать баланс", callback_data=f"givebal:{u.id}")],
            ])
            await m.answer(
                f"👤 <b>{u.full_name or '—'}</b>\n"
                f"🆔 <code>{u.id}</code>\n@{u.username or '—'}\n"
                f"💰 {u.balance:.2f}₽ | Ур. {u.level}\n"
                f"🎖 Роль: {u.role}\n"
                f"{'🚫 ЗАБАНЕН' if u.banned else '✅ Активен'}",
                parse_mode="HTML", reply_markup=kb
            )
        await state.clear()

    @dp.callback_query(F.data.startswith("ban:"))
    async def ban_toggle(cb: CallbackQuery):
        if not await is_admin(cb.from_user.id):
            return
        uid = int(cb.data.split(":")[1])
        async with SessionLocal() as s:
            u = await s.get(User, uid)
            if not u: await cb.answer("Нет юзера"); return
            u.banned = not u.banned
            await s.commit()
            status = "забанен" if u.banned else "разбанен"
        await log_action(cb.from_user.id, "ban", uid, status)
        await cb.answer(f"Юзер {status}", show_alert=True)

    @dp.callback_query(F.data.startswith("givebal:"))
    async def givebal_start(cb: CallbackQuery, state: FSMContext):
        if not await is_admin(cb.from_user.id):
            return
        uid = int(cb.data.split(":")[1])
        await state.set_state(BalanceGive.amount)
        await state.update_data(uid=uid)
        await cb.message.answer("Сколько ₽ начислить (можно минус):")
        await cb.answer()

    @dp.callback_query(F.data == "user_top")
    async def user_top(cb: CallbackQuery):
        if not await is_admin(cb.from_user.id):
            return
        async with SessionLocal() as s:
            users = (await s.execute(
                select(User).order_by(User.total_spent.desc()).limit(10)
            )).scalars().all()
        text = "🏆 <b>Топ по тратам</b>\n\n" + "\n".join(
            f"{i+1}. @{u.username or '—'} — {u.total_spent:.2f}₽"
            for i, u in enumerate(users)
        ) if users else "Пусто."
        await cb.message.edit_text(text, parse_mode="HTML", reply_markup=back_to_menu_kb())
        await cb.answer()

    @dp.callback_query(F.data == "user_bans")
    async def user_bans(cb: CallbackQuery):
        if not await is_admin(cb.from_user.id):
            return
        async with SessionLocal() as s:
            users = (await s.execute(select(User).where(User.banned == True))).scalars().all()
        text = "🚫 <b>Бан-лист</b>\n\n" + "\n".join(
            f"<code>{u.id}</code> — @{u.username or '—'}" for u in users
        ) if users else "Пусто."
        await cb.message.edit_text(text, parse_mode="HTML", reply_markup=back_to_menu_kb())
        await cb.answer()

    # --- бэкап БД ---
    @dp.callback_query(F.data == "admin_backup")
    async def backup_cmd(cb: CallbackQuery, bot: Bot):
        if not await is_owner(cb.from_user.id):
            await cb.answer("Только владелец", show_alert=True); return
        try:
            backup_name = f"shop_backup_{datetime.utcnow().strftime('%Y%m%d_%H%M%S')}.db"
            shutil.copyfile("shop.db", backup_name)
            await bot.send_document(cb.from_user.id, FSInputFile(backup_name), caption=f"💾 Бэкап БД {datetime.utcnow().strftime('%d.%m.%Y %H:%M')}")
            os.remove(backup_name)
            await cb.answer("Бэкап отправлен")
        except Exception as e:
            await cb.answer(f"Ошибка: {e}", show_alert=True)

    @dp.callback_query(F.data == "admin_logs")
    async def logs_cmd(cb: CallbackQuery):
        if not await is_admin(cb.from_user.id):
            return
        async with SessionLocal() as s:
            logs = (await s.execute(select(AdminLog).order_by(AdminLog.created_at.desc()).limit(30))).scalars().all()
        if not logs:
            await cb.message.edit_text("📜 Логов нет.", reply_markup=back_to_menu_kb()); await cb.answer(); return
        text = "📜 <b>Логи админов (последние 30)</b>\n\n" + "\n".join(
            f"{l.created_at.strftime('%d.%m %H:%M')} — {l.admin_id}: {l.action} → {l.target_id or '—'} ({l.comment or ''})"
            for l in logs
        )
        await cb.message.edit_text(text, parse_mode="HTML", reply_markup=back_to_menu_kb())
        await cb.answer()

    # ---------- /backup ----------
    @dp.message(F.text == "/backup")
    async def backup_text(m: Message, bot: Bot):
        if not await is_owner(m.from_user.id):
            return
        try:
            backup_name = f"shop_backup_{datetime.utcnow().strftime('%Y%m%d_%H%M%S')}.db"
            shutil.copyfile("shop.db", backup_name)
            await bot.send_document(m.from_user.id, FSInputFile(backup_name), caption="💾 Бэкап БД")
            os.remove(backup_name)
        except Exception as e:
            await m.answer(f"Ошибка: {e}")

    # ---------- /bonus (ручной запуск авторассылки) ----------
    @dp.message(F.text == "/bonus")
    async def manual_bonus(m: Message, bot: Bot):
        if not await is_owner(m.from_user.id):
            return
        async with SessionLocal() as s:
            users = (await s.execute(select(User))).scalars().all()
        for u in users:
            try:
                u.balance += DAILY_BONUS
                s.add(Transaction(user_id=u.id, amount=DAILY_BONUS, type="bonus_daily", comment="Ручной бонус"))
            except Exception:
                pass
        async with SessionLocal() as s:
            for u in users:
                u.balance += DAILY_BONUS
            await s.commit()
        await m.answer(f"🎁 Бонус {DAILY_BONUS:.0f}₽ выдан всем ({len(users)} чел.)")


# ============ ФОНОВЫЕ ЗАДАЧИ ============
async def background_tasks(bot: Bot):
    while True:
        try:
            # Авто-бэкап раз в сутки
            now = datetime.utcnow()
            if now.hour == BACKUP_HOUR and now.minute < 5:
                backup_name = f"shop_backup_{now.strftime('%Y%m%d_%H%M%S')}.db"
                shutil.copyfile("shop.db", backup_name)
                try:
                    await bot.send_document(OWNER_ID, FSInputFile(backup_name), caption="💾 Авто-бэкап БД")
                except Exception:
                    pass
                os.remove(backup_name)
        except Exception as e:
            logging.warning(f"backup error: {e}")
        await asyncio.sleep(3600)


# ============ ЗАПУСК ============
async def main():
    await init_db()
    async with SessionLocal() as s:
        u = await s.get(User, OWNER_ID)
        if not u:
            s.add(User(id=OWNER_ID, role="owner"))
            await s.commit()
        elif u.role != "owner":
            u.role = "owner"
            await s.commit()

    bot = Bot(BOT_TOKEN)
    dp = Dispatcher(storage=MemoryStorage())
    dp.bot = bot
    setup_handlers(dp)
    asyncio.create_task(background_tasks(bot))
    print("Бот запущен ✅")
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())