import asyncio
import logging
import sqlite3
from datetime import datetime
from aiogram import Bot, Dispatcher, types, F
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton, ReplyKeyboardMarkup, KeyboardButton
import random
import string

# ================== НАСТРОЙКИ ==================
BOT_TOKEN = "8613106459:AAH5mNQV6g4jdVJt_IhdDjzQ2IzCy2dkXPI"  # Замени на свой токен
ADMIN_IDS = [5060774905]  # Замени на свой Telegram ID
REFERRAL_BONUS = 1.5  # Бонус за реферала
MIN_WITHDRAW = 10  # Минимальная сумма вывода
# ==============================================

# Настройка логирования
logging.basicConfig(level=logging.INFO)

# Инициализация бота и диспетчера
bot = Bot(token=BOT_TOKEN)
storage = MemoryStorage()
dp = Dispatcher(storage=storage)


# ================== БАЗА ДАННЫХ ==================
class Database:
    def __init__(self):
        self.conn = sqlite3.connect('bot_database.db', check_same_thread=False)
        self.cursor = self.conn.cursor()
        self.create_tables()

    def create_tables(self):
        # Таблица пользователей
        self.cursor.execute('''
            CREATE TABLE IF NOT EXISTS users (
                user_id INTEGER PRIMARY KEY,
                username TEXT,
                first_name TEXT,
                balance REAL DEFAULT 0,
                total_earned REAL DEFAULT 0,
                referrer_id INTEGER,
                referrals_count INTEGER DEFAULT 0,
                joined_date TEXT
            )
        ''')

        # Таблица рефералов
        self.cursor.execute('''
            CREATE TABLE IF NOT EXISTS referrals (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                referrer_id INTEGER,
                referral_id INTEGER,
                date TEXT
            )
        ''')

        # Таблица обязательных каналов
        self.cursor.execute('''
            CREATE TABLE IF NOT EXISTS required_channels (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                channel_id TEXT,
                channel_username TEXT,
                channel_title TEXT,
                added_date TEXT
            )
        ''')

        # Таблица промокодов
        self.cursor.execute('''
            CREATE TABLE IF NOT EXISTS promocodes (
                code TEXT PRIMARY KEY,
                amount REAL,
                max_uses INTEGER,
                current_uses INTEGER DEFAULT 0
            )
        ''')

        # Таблица использованных промокодов
        self.cursor.execute('''
            CREATE TABLE IF NOT EXISTS promocode_uses (
                user_id INTEGER,
                code TEXT,
                date TEXT
            )
        ''')

        # Таблица заданий
        self.cursor.execute('''
            CREATE TABLE IF NOT EXISTS tasks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT,
                description TEXT,
                reward REAL,
                type TEXT,
                target TEXT
            )
        ''')

        # Таблица выполненных заданий
        self.cursor.execute('''
            CREATE TABLE IF NOT EXISTS completed_tasks (
                user_id INTEGER,
                task_id INTEGER,
                date TEXT
            )
        ''')

        # Таблица заявок на вывод
        self.cursor.execute('''
            CREATE TABLE IF NOT EXISTS withdrawals (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER,
                amount REAL,
                wallet TEXT,
                status TEXT DEFAULT 'pending',
                date TEXT
            )
        ''')

        self.conn.commit()

    # ===== Управление каналами =====
    def add_channel(self, channel_id, channel_username, channel_title):
        date = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        self.cursor.execute('''
            INSERT OR IGNORE INTO required_channels (channel_id, channel_username, channel_title, added_date)
            VALUES (?, ?, ?, ?)
        ''', (str(channel_id), channel_username, channel_title, date))
        self.conn.commit()
        return self.cursor.lastrowid

    def remove_channel(self, channel_id):
        self.cursor.execute('DELETE FROM required_channels WHERE channel_id = ?', (str(channel_id),))
        self.conn.commit()

    def get_channels(self):
        self.cursor.execute('SELECT * FROM required_channels')
        return self.cursor.fetchall()

    def channel_exists(self, channel_username):
        self.cursor.execute('SELECT * FROM required_channels WHERE channel_username = ?', (channel_username,))
        return self.cursor.fetchone() is not None

    # ===== Пользователи =====
    def add_user(self, user_id, username, first_name, referrer_id=None):
        date = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        self.cursor.execute('''
            INSERT OR IGNORE INTO users (user_id, username, first_name, referrer_id, joined_date)
            VALUES (?, ?, ?, ?, ?)
        ''', (user_id, username, first_name, referrer_id, date))
        self.conn.commit()

        # Если есть реферер, начисляем бонус
        if referrer_id:
            self.cursor.execute('''
                UPDATE users SET balance = balance + ?, total_earned = total_earned + ?, referrals_count = referrals_count + 1
                WHERE user_id = ?
            ''', (REFERRAL_BONUS, REFERRAL_BONUS, referrer_id))

            self.cursor.execute('''
                INSERT INTO referrals (referrer_id, referral_id, date)
                VALUES (?, ?, ?)
            ''', (referrer_id, user_id, date))
            self.conn.commit()

    def get_user(self, user_id):
        self.cursor.execute('SELECT * FROM users WHERE user_id = ?', (user_id,))
        return self.cursor.fetchone()

    def update_balance(self, user_id, amount):
        self.cursor.execute('''
            UPDATE users SET balance = balance + ?, total_earned = total_earned + ?
            WHERE user_id = ?
        ''', (amount, amount, user_id))
        self.conn.commit()

    # ===== Промокоды =====
    def create_promocode(self, code, amount, max_uses):
        self.cursor.execute('''
            INSERT INTO promocodes (code, amount, max_uses)
            VALUES (?, ?, ?)
        ''', (code, amount, max_uses))
        self.conn.commit()

    def use_promocode(self, user_id, code):
        # Проверяем существование промокода
        self.cursor.execute('SELECT * FROM promocodes WHERE code = ?', (code,))
        promo = self.cursor.fetchone()

        if not promo:
            return False, "Промокод не найден"

        # Проверяем лимит использований
        if promo[3] >= promo[2]:
            return False, "Промокод больше недействителен"

        # Проверял ли пользователь уже этот промокод
        self.cursor.execute('SELECT * FROM promocode_uses WHERE user_id = ? AND code = ?', (user_id, code))
        if self.cursor.fetchone():
            return False, "Вы уже использовали этот промокод"

        # Начисляем бонус
        self.cursor.execute('UPDATE users SET balance = balance + ?, total_earned = total_earned + ? WHERE user_id = ?',
                            (promo[1], promo[1], user_id))

        # Обновляем счетчик использований
        self.cursor.execute('UPDATE promocodes SET current_uses = current_uses + 1 WHERE code = ?', (code,))

        # Записываем использование
        date = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        self.cursor.execute('INSERT INTO promocode_uses (user_id, code, date) VALUES (?, ?, ?)',
                            (user_id, code, date))

        self.conn.commit()
        return True, f"Промокод активирован! +{promo[1]} G"

    # ===== Задания =====
    def add_task(self, name, description, reward, type, target):
        self.cursor.execute('''
            INSERT INTO tasks (name, description, reward, type, target)
            VALUES (?, ?, ?, ?, ?)
        ''', (name, description, reward, type, target))
        self.conn.commit()
        return self.cursor.lastrowid

    def get_tasks(self):
        self.cursor.execute('SELECT * FROM tasks')
        return self.cursor.fetchall()

    def complete_task(self, user_id, task_id):
        # Проверяем, выполнял ли пользователь задание
        self.cursor.execute('SELECT * FROM completed_tasks WHERE user_id = ? AND task_id = ?', (user_id, task_id))
        if self.cursor.fetchone():
            return False, "Вы уже выполняли это задание"

        # Получаем задание
        self.cursor.execute('SELECT * FROM tasks WHERE id = ?', (task_id,))
        task = self.cursor.fetchone()

        # Начисляем награду
        self.cursor.execute('UPDATE users SET balance = balance + ?, total_earned = total_earned + ? WHERE user_id = ?',
                            (task[3], task[3], user_id))

        # Записываем выполнение
        date = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        self.cursor.execute('INSERT INTO completed_tasks (user_id, task_id, date) VALUES (?, ?, ?)',
                            (user_id, task_id, date))

        self.conn.commit()
        return True, f"Задание выполнено! +{task[3]} G"

    # ===== Вывод средств =====
    def create_withdraw_request(self, user_id, amount, wallet):
        # Проверяем баланс
        user = self.get_user(user_id)
        if user[3] < amount:
            return False, "Недостаточно средств"

        if amount < MIN_WITHDRAW:
            return False, f"Минимальная сумма вывода {MIN_WITHDRAW} G"

        # Списываем средства
        self.cursor.execute('UPDATE users SET balance = balance - ? WHERE user_id = ?', (amount, user_id))

        # Создаем заявку
        date = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        self.cursor.execute('''
            INSERT INTO withdrawals (user_id, amount, wallet, date)
            VALUES (?, ?, ?, ?)
        ''', (user_id, amount, wallet, date))

        self.conn.commit()
        return True, "Заявка на вывод создана! Ожидайте подтверждения"

    def get_pending_withdrawals(self):
        self.cursor.execute('SELECT * FROM withdrawals WHERE status = "pending"')
        return self.cursor.fetchall()

    def complete_withdrawal(self, withdrawal_id):
        self.cursor.execute('UPDATE withdrawals SET status = "completed" WHERE id = ?', (withdrawal_id,))
        self.conn.commit()

    # ===== Рефералы =====
    def get_referrals(self, user_id):
        self.cursor.execute('''
            SELECT u.user_id, u.username, u.first_name, r.date 
            FROM referrals r
            JOIN users u ON r.referral_id = u.user_id
            WHERE r.referrer_id = ?
        ''', (user_id,))
        return self.cursor.fetchall()

    # ===== Статистика =====
    def get_total_users(self):
        self.cursor.execute('SELECT COUNT(*) FROM users')
        return self.cursor.fetchone()[0]

    def get_total_balance(self):
        self.cursor.execute('SELECT SUM(balance) FROM users')
        return self.cursor.fetchone()[0] or 0


# Инициализация базы данных
db = Database()


# ================== FSM СОСТОЯНИЯ ==================
class AdminStates(StatesGroup):
    waiting_for_promocode = State()
    waiting_for_promocode_amount = State()
    waiting_for_promocode_uses = State()
    waiting_for_task_name = State()
    waiting_for_task_desc = State()
    waiting_for_task_reward = State()
    waiting_for_task_target = State()
    waiting_for_withdraw_id = State()
    waiting_for_channel = State()  # Для добавления канала
    waiting_for_channel_remove = State()  # Для удаления канала


class WithdrawStates(StatesGroup):
    waiting_for_amount = State()
    waiting_for_wallet = State()


# ================== КЛАВИАТУРЫ ==================
def get_main_keyboard():
    keyboard = ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="👤 Профиль"), KeyboardButton(text="💰 Баланс")],
            [KeyboardButton(text="📊 Статистика"), KeyboardButton(text="👥 Рефералы")],
            [KeyboardButton(text="🎁 Задания"), KeyboardButton(text="💳 Вывод")],
            [KeyboardButton(text="🏠 Главное меню")]
        ],
        resize_keyboard=True
    )
    return keyboard


def get_back_keyboard():
    keyboard = ReplyKeyboardMarkup(
        keyboard=[[KeyboardButton(text="🔙 Назад")]],
        resize_keyboard=True
    )
    return keyboard


def get_admin_keyboard():
    keyboard = ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="📢 Управление каналами")],
            [KeyboardButton(text="🎫 Создать промокод")],
            [KeyboardButton(text="📝 Создать задание")],
            [KeyboardButton(text="📋 Заявки на вывод")],
            [KeyboardButton(text="📊 Статистика бота")],
            [KeyboardButton(text="🔙 Назад")]
        ],
        resize_keyboard=True
    )
    return keyboard


def get_channels_keyboard():
    keyboard = ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="➕ Добавить канал")],
            [KeyboardButton(text="➖ Удалить канал")],
            [KeyboardButton(text="📋 Список каналов")],
            [KeyboardButton(text="🔙 Назад")]
        ],
        resize_keyboard=True
    )
    return keyboard


# ================== ПРОВЕРКА ПОДПИСКИ ==================
async def check_subscription(user_id):
    try:
        channels = db.get_channels()
        if not channels:  # Если нет обязательных каналов
            return True

        for channel in channels:
            # Пробуем получить информацию о канале
            try:
                member = await bot.get_chat_member(chat_id=channel[2], user_id=user_id)
                if member.status == 'left':
                    return False
            except:
                # Если канал недоступен, пропускаем его
                continue
        return True
    except Exception as e:
        logging.error(f"Ошибка проверки подписки: {e}")
        return False


async def get_subscription_keyboard():
    channels = db.get_channels()
    keyboard = InlineKeyboardMarkup(inline_keyboard=[])

    for channel in channels:
        keyboard.inline_keyboard.append([
            InlineKeyboardButton(
                text=f"📢 {channel[3]}",
                url=f"https://t.me/{channel[2][1:]}"
            )
        ])

    keyboard.inline_keyboard.append([
        InlineKeyboardButton(text="✅ Проверить подписку", callback_data="check_sub")
    ])

    return keyboard


async def subscription_required(message: types.Message):
    if not await check_subscription(message.from_user.id):
        keyboard = await get_subscription_keyboard()
        await message.answer(
            "❌ Для использования бота необходимо подписаться на наши каналы!",
            reply_markup=keyboard
        )
        return False
    return True


# ================== ХЕНДЛЕРЫ ==================

# Команда /start
@dp.message(CommandStart())
async def cmd_start(message: types.Message):
    user_id = message.from_user.id
    username = message.from_user.username or "Нет юзернейма"
    first_name = message.from_user.first_name

    # Проверяем реферальный код
    referrer_id = None
    args = message.text.split()
    if len(args) > 1:
        try:
            referrer_id = int(args[1].split('_')[1])
            if referrer_id == user_id:
                referrer_id = None
        except:
            pass

    # Добавляем пользователя в базу
    db.add_user(user_id, username, first_name, referrer_id)

    # Проверяем подписку
    if not await check_subscription(user_id):
        keyboard = await get_subscription_keyboard()
        await message.answer(
            f"👋 Привет, {first_name}!\n\n"
            "Для доступа к боту нужно подписаться на наши каналы!",
            reply_markup=keyboard
        )
        return

    # Реферальная ссылка
    bot_info = await bot.get_me()
    ref_link = f"https://t.me/{bot_info.username}?start=ref_{user_id}"

    await message.answer(
        f"👋 Добро пожаловать, {first_name}!\n\n"
        f"💰 Твой баланс: {db.get_user(user_id)[3]} G\n"
        f"👥 Приглашено друзей: {db.get_user(user_id)[6] if db.get_user(user_id) else 0}\n\n"
        f"🔗 Твоя реферальная ссылка:\n{ref_link}\n\n"
        f"За каждого приглашенного друга ты получаешь {REFERRAL_BONUS} G!",
        reply_markup=get_main_keyboard()
    )


# Проверка подписки по callback
@dp.callback_query(F.data == "check_sub")
async def check_sub_callback(callback: types.CallbackQuery):
    if await check_subscription(callback.from_user.id):
        await callback.message.delete()
        user = db.get_user(callback.from_user.id)
        bot_info = await bot.get_me()
        ref_link = f"https://t.me/{bot_info.username}?start=ref_{callback.from_user.id}"

        await callback.message.answer(
            f"✅ Подписка подтверждена!\n\n"
            f"💰 Твой баланс: {user[3]} G\n"
            f"🔗 Твоя реферальная ссылка:\n{ref_link}",
            reply_markup=get_main_keyboard()
        )
    else:
        await callback.answer("❌ Вы еще не подписались на все каналы!", show_alert=True)


# Профиль
@dp.message(F.text == "👤 Профиль")
async def show_profile(message: types.Message):
    if not await subscription_required(message):
        return

    user = db.get_user(message.from_user.id)
    bot_info = await bot.get_me()
    ref_link = f"https://t.me/{bot_info.username}?start=ref_{message.from_user.id}"

    text = (
        f"👤 <b>Твой профиль</b>\n\n"
        f"🆔 ID: {message.from_user.id}\n"
        f"👤 Имя: {message.from_user.first_name}\n"
        f"💰 Баланс: {user[3]} G\n"
        f"💵 Всего заработано: {user[4]} G\n"
        f"👥 Приглашено: {user[6]} чел.\n\n"
        f"🔗 Реферальная ссылка:\n<code>{ref_link}</code>"
    )

    await message.answer(text, parse_mode="HTML", reply_markup=get_main_keyboard())


# Баланс
@dp.message(F.text == "💰 Баланс")
async def show_balance(message: types.Message):
    if not await subscription_required(message):
        return

    user = db.get_user(message.from_user.id)
    await message.answer(
        f"💰 <b>Твой баланс</b>\n\n"
        f"Доступно: {user[3]} G\n"
        f"Всего заработано: {user[4]} G",
        parse_mode="HTML",
        reply_markup=get_main_keyboard()
    )


# Рефералы
@dp.message(F.text == "👥 Рефералы")
async def show_referrals(message: types.Message):
    if not await subscription_required(message):
        return

    referrals = db.get_referrals(message.from_user.id)
    user = db.get_user(message.from_user.id)

    text = f"👥 <b>Твои рефералы</b>\n\n"
    text += f"Всего приглашено: {user[6]}\n"
    text += f"Заработано с рефералов: {user[6] * REFERRAL_BONUS} G\n\n"

    if referrals:
        text += "<b>Список рефералов:</b>\n"
        for ref in referrals:
            text += f"• {ref[2]} (@{ref[1]}) - {ref[3]}\n"
    else:
        text += "У тебя пока нет рефералов. Приглашай друзей и получай бонусы!"

    await message.answer(text, parse_mode="HTML", reply_markup=get_main_keyboard())


# Статистика
@dp.message(F.text == "📊 Статистика")
async def show_stats(message: types.Message):
    if not await subscription_required(message):
        return

    user = db.get_user(message.from_user.id)

    text = (
        f"📊 <b>Твоя статистика</b>\n\n"
        f"💰 Текущий баланс: {user[3]} G\n"
        f"💵 Всего заработано: {user[4]} G\n"
        f"👥 Приглашено рефералов: {user[6]}\n"
        f"📅 В боте с: {user[7]}"
    )

    await message.answer(text, parse_mode="HTML", reply_markup=get_main_keyboard())


# Задания
@dp.message(F.text == "🎁 Задания")
async def show_tasks(message: types.Message):
    if not await subscription_required(message):
        return

    tasks = db.get_tasks()

    if not tasks:
        await message.answer("🎁 Пока нет доступных заданий!", reply_markup=get_main_keyboard())
        return

    keyboard = InlineKeyboardMarkup(inline_keyboard=[])
    for task in tasks:
        keyboard.inline_keyboard.append([
            InlineKeyboardButton(
                text=f"{task[1]} - {task[3]} G",
                callback_data=f"task_{task[0]}"
            )
        ])

    await message.answer(
        "🎁 <b>Доступные задания</b>\n\n"
        "Выполняй задания и получай голду!",
        parse_mode="HTML",
        reply_markup=keyboard
    )


# Выполнение задания
@dp.callback_query(F.data.startswith("task_"))
async def complete_task_callback(callback: types.CallbackQuery):
    task_id = int(callback.data.split("_")[1])

    # Получаем задание
    db.cursor.execute('SELECT * FROM tasks WHERE id = ?', (task_id,))
    task = db.cursor.fetchone()

    if task[4] == "subscription":
        # Проверяем подписку на целевой канал
        try:
            member = await bot.get_chat_member(chat_id=task[5], user_id=callback.from_user.id)
            if member.status != 'left':
                success, msg = db.complete_task(callback.from_user.id, task_id)
                await callback.answer(msg, show_alert=True)
                await callback.message.delete()
            else:
                keyboard = InlineKeyboardMarkup(
                    inline_keyboard=[
                        [InlineKeyboardButton(text="📢 Подписаться", url=f"https://t.me/{task[5][1:]}")],
                        [InlineKeyboardButton(text="✅ Проверить", callback_data=f"check_task_{task_id}")]
                    ]
                )
                await callback.message.edit_text(
                    f"Для выполнения задания подпишись на канал {task[5]}",
                    reply_markup=keyboard
                )
        except:
            await callback.answer("Ошибка проверки подписки", show_alert=True)


@dp.callback_query(F.data.startswith("check_task_"))
async def check_task_callback(callback: types.CallbackQuery):
    task_id = int(callback.data.split("_")[2])

    db.cursor.execute('SELECT * FROM tasks WHERE id = ?', (task_id,))
    task = db.cursor.fetchone()

    try:
        member = await bot.get_chat_member(chat_id=task[5], user_id=callback.from_user.id)
        if member.status != 'left':
            success, msg = db.complete_task(callback.from_user.id, task_id)
            await callback.answer(msg, show_alert=True)
            await callback.message.delete()
        else:
            await callback.answer("❌ Вы еще не подписались!", show_alert=True)
    except:
        await callback.answer("Ошибка проверки", show_alert=True)


# Вывод средств
@dp.message(F.text == "💳 Вывод")
async def withdraw_start(message: types.Message, state: FSMContext):
    if not await subscription_required(message):
        return

    user = db.get_user(message.from_user.id)

    if user[3] < MIN_WITHDRAW:
        await message.answer(
            f"❌ Минимальная сумма вывода {MIN_WITHDRAW} G\n"
            f"Твой баланс: {user[3]} G",
            reply_markup=get_main_keyboard()
        )
        return

    await state.set_state(WithdrawStates.waiting_for_amount)
    await message.answer(
        f"💰 Введите сумму для вывода (мин. {MIN_WITHDRAW} G):\n"
        f"Доступно: {user[3]} G",
        reply_markup=get_back_keyboard()
    )


@dp.message(WithdrawStates.waiting_for_amount)
async def withdraw_amount(message: types.Message, state: FSMContext):
    if message.text == "🔙 Назад":
        await state.clear()
        await message.answer("Главное меню", reply_markup=get_main_keyboard())
        return

    try:
        amount = float(message.text)
        user = db.get_user(message.from_user.id)

        if amount < MIN_WITHDRAW:
            await message.answer(f"❌ Минимальная сумма {MIN_WITHDRAW} G")
            return

        if amount > user[3]:
            await message.answer("❌ Недостаточно средств")
            return

        await state.update_data(amount=amount)
        await state.set_state(WithdrawStates.waiting_for_wallet)
        await message.answer(
            "📝 Введите паттерн/скин для вывода:",
            reply_markup=get_back_keyboard()
        )

    except ValueError:
        await message.answer("❌ Введите корректное число")


@dp.message(WithdrawStates.waiting_for_wallet)
async def withdraw_wallet(message: types.Message, state: FSMContext):
    if message.text == "🔙 Назад":
        await state.clear()
        await message.answer("Главное меню", reply_markup=get_main_keyboard())
        return

    data = await state.get_data()
    success, msg = db.create_withdraw_request(
        message.from_user.id,
        data['amount'],
        message.text
    )

    await state.clear()
    await message.answer(msg, reply_markup=get_main_keyboard())

    # Уведомление админу
    for admin_id in ADMIN_IDS:
        try:
            user = db.get_user(message.from_user.id)
            await bot.send_message(
                admin_id,
                f"📬 <b>Новая заявка на вывод!</b>\n\n"
                f"👤 От: @{message.from_user.username}\n"
                f"💰 Сумма: {data['amount']} G\n"
                f"💳 Кошелек: {message.text}\n"
                f"💵 Баланс после вывода: {user[3] - data['amount']} G",
                parse_mode="HTML"
            )
        except:
            pass


# Промокод
@dp.message(F.text.startswith("/promo"))
async def use_promocode(message: types.Message):
    if not await subscription_required(message):
        return

    args = message.text.split()
    if len(args) != 2:
        await message.answer("Использование: /promo КОД")
        return

    code = args[1].upper()
    success, msg = db.use_promocode(message.from_user.id, code)
    await message.answer(msg)


# ================== АДМИН-ПАНЕЛЬ ==================
@dp.message(F.text == "/admin")
async def admin_panel(message: types.Message):
    if message.from_user.id not in ADMIN_IDS:
        await message.answer("У вас нет прав администратора")
        return

    await message.answer(
        "👑 <b>Админ-панель</b>\n\n"
        "Выберите действие:",
        parse_mode="HTML",
        reply_markup=get_admin_keyboard()
    )


# ===== УПРАВЛЕНИЕ КАНАЛАМИ =====
@dp.message(F.text == "📢 Управление каналами")
async def manage_channels(message: types.Message):
    if message.from_user.id not in ADMIN_IDS:
        return

    await message.answer(
        "📢 <b>Управление обязательными каналами</b>\n\n"
        "Здесь вы можете добавлять или удалять каналы, "
        "на которые пользователи обязаны подписаться.",
        parse_mode="HTML",
        reply_markup=get_channels_keyboard()
    )


@dp.message(F.text == "➕ Добавить канал")
async def add_channel_start(message: types.Message, state: FSMContext):
    if message.from_user.id not in ADMIN_IDS:
        return

    await state.set_state(AdminStates.waiting_for_channel)
    await message.answer(
        "📝 Отправьте username канала (например @mychannel)\n"
        "Или перешлите любое сообщение из канала:",
        reply_markup=get_back_keyboard()
    )


@dp.message(AdminStates.waiting_for_channel)
async def add_channel_process(message: types.Message, state: FSMContext):
    if message.text == "🔙 Назад":
        await state.clear()
        await message.answer("Управление каналами", reply_markup=get_channels_keyboard())
        return

    channel_username = None
    channel_title = None
    channel_id = None

    # Проверяем, может это пересланное сообщение
    if message.forward_from_chat:
        channel = message.forward_from_chat
        channel_username = channel.username
        channel_title = channel.title
        channel_id = channel.id
    else:
        # Или просто username
        channel_username = message.text.strip()
        if not channel_username.startswith('@'):
            channel_username = '@' + channel_username

    if not channel_username:
        await message.answer("❌ Не удалось определить канал. Попробуйте еще раз.")
        return

    # Проверяем, не добавлен ли уже канал
    if db.channel_exists(channel_username):
        await message.answer("❌ Этот канал уже добавлен в список обязательных!")
        await state.clear()
        return

    # Получаем информацию о канале
    try:
        chat = await bot.get_chat(channel_username)
        channel_title = chat.title
        channel_id = chat.id

        # Добавляем канал в БД
        db.add_channel(channel_id, channel_username, channel_title)

        await message.answer(
            f"✅ Канал успешно добавлен!\n\n"
            f"Название: {channel_title}\n"
            f"Username: {channel_username}\n\n"
            f"Теперь пользователи обязаны подписаться на этот канал.",
            reply_markup=get_channels_keyboard()
        )
    except Exception as e:
        await message.answer(
            f"❌ Ошибка: Не удалось получить информацию о канале. Убедитесь, что бот добавлен в администраторы канала.")
        logging.error(f"Ошибка добавления канала: {e}")

    await state.clear()


@dp.message(F.text == "📋 Список каналов")
async def list_channels(message: types.Message):
    if message.from_user.id not in ADMIN_IDS:
        return

    channels = db.get_channels()

    if not channels:
        await message.answer(
            "📋 Список обязательных каналов пуст.",
            reply_markup=get_channels_keyboard()
        )
        return

    text = "📋 <b>Обязательные каналы:</b>\n\n"
    for idx, channel in enumerate(channels, 1):
        text += f"{idx}. {channel[3]} - {channel[2]}\n"

    await message.answer(text, parse_mode="HTML", reply_markup=get_channels_keyboard())


@dp.message(F.text == "➖ Удалить канал")
async def remove_channel_start(message: types.Message, state: FSMContext):
    if message.from_user.id not in ADMIN_IDS:
        return

    channels = db.get_channels()

    if not channels:
        await message.answer(
            "❌ Нет каналов для удаления.",
            reply_markup=get_channels_keyboard()
        )
        return

    keyboard = InlineKeyboardMarkup(inline_keyboard=[])
    for channel in channels:
        keyboard.inline_keyboard.append([
            InlineKeyboardButton(
                text=f"❌ {channel[3]}",
                callback_data=f"remove_channel_{channel[0]}"
            )
        ])

    await message.answer(
        "Выберите канал для удаления:",
        reply_markup=keyboard
    )


@dp.callback_query(F.data.startswith("remove_channel_"))
async def remove_channel_callback(callback: types.CallbackQuery):
    if callback.from_user.id not in ADMIN_IDS:
        await callback.answer("Нет прав")
        return

    channel_id = int(callback.data.split("_")[2])

    db.cursor.execute('SELECT * FROM required_channels WHERE id = ?', (channel_id,))
    channel = db.cursor.fetchone()

    if channel:
        db.remove_channel(channel[1])  # Удаляем по channel_id
        await callback.message.edit_text(
            f"✅ Канал {channel[3]} удален из обязательных!"
        )
    else:
        await callback.answer("Канал не найден", show_alert=True)


# ===== СОЗДАНИЕ ПРОМОКОДА =====
@dp.message(F.text == "🎫 Создать промокод")
async def create_promocode_start(message: types.Message, state: FSMContext):
    if message.from_user.id not in ADMIN_IDS:
        return

    await state.set_state(AdminStates.waiting_for_promocode)
    await message.answer(
        "Введите название промокода:",
        reply_markup=get_back_keyboard()
    )


@dp.message(AdminStates.waiting_for_promocode)
async def create_promocode_code(message: types.Message, state: FSMContext):
    if message.text == "🔙 Назад":
        await state.clear()
        await message.answer("Админ-панель", reply_markup=get_admin_keyboard())
        return

    await state.update_data(code=message.text.upper())
    await state.set_state(AdminStates.waiting_for_promocode_amount)
    await message.answer("Введите сумму награды:")


@dp.message(AdminStates.waiting_for_promocode_amount)
async def create_promocode_amount(message: types.Message, state: FSMContext):
    if message.text == "🔙 Назад":
        await state.clear()
        await message.answer("Админ-панель", reply_markup=get_admin_keyboard())
        return

    try:
        amount = float(message.text)
        await state.update_data(amount=amount)
        await state.set_state(AdminStates.waiting_for_promocode_uses)
        await message.answer("Введите максимальное количество использований:")
    except ValueError:
        await message.answer("❌ Введите корректное число")


@dp.message(AdminStates.waiting_for_promocode_uses)
async def create_promocode_uses(message: types.Message, state: FSMContext):
    if message.text == "🔙 Назад":
        await state.clear()
        await message.answer("Админ-панель", reply_markup=get_admin_keyboard())
        return

    try:
        uses = int(message.text)
        data = await state.get_data()

        db.create_promocode(data['code'], data['amount'], uses)

        await state.clear()
        await message.answer(
            f"✅ Промокод создан!\n\n"
            f"Код: {data['code']}\n"
            f"Награда: {data['amount']} G\n"
            f"Макс. использований: {uses}",
            reply_markup=get_admin_keyboard()
        )
    except ValueError:
        await message.answer("❌ Введите корректное число")


# ===== СОЗДАНИЕ ЗАДАНИЯ =====
@dp.message(F.text == "📝 Создать задание")
async def create_task_start(message: types.Message, state: FSMContext):
    if message.from_user.id not in ADMIN_IDS:
        return

    await state.set_state(AdminStates.waiting_for_task_name)
    await message.answer(
        "Введите название задания:",
        reply_markup=get_back_keyboard()
    )


@dp.message(AdminStates.waiting_for_task_name)
async def create_task_name(message: types.Message, state: FSMContext):
    if message.text == "🔙 Назад":
        await state.clear()
        await message.answer("Админ-панель", reply_markup=get_admin_keyboard())
        return

    await state.update_data(name=message.text)
    await state.set_state(AdminStates.waiting_for_task_desc)
    await message.answer("Введите описание задания:")


@dp.message(AdminStates.waiting_for_task_desc)
async def create_task_desc(message: types.Message, state: FSMContext):
    if message.text == "🔙 Назад":
        await state.clear()
        await message.answer("Админ-панель", reply_markup=get_admin_keyboard())
        return

    await state.update_data(desc=message.text)
    await state.set_state(AdminStates.waiting_for_task_reward)
    await message.answer("Введите награду за задание (в G):")


@dp.message(AdminStates.waiting_for_task_reward)
async def create_task_reward(message: types.Message, state: FSMContext):
    if message.text == "🔙 Назад":
        await state.clear()
        await message.answer("Админ-панель", reply_markup=get_admin_keyboard())
        return

    try:
        reward = float(message.text)
        await state.update_data(reward=reward)
        await state.set_state(AdminStates.waiting_for_task_target)
        await message.answer(
            "Введите тип задания и цель:\n"
            "Для подписки: введите username канала (например @channel)"
        )
    except ValueError:
        await message.answer("❌ Введите корректное число")


@dp.message(AdminStates.waiting_for_task_target)
async def create_task_target(message: types.Message, state: FSMContext):
    if message.text == "🔙 Назад":
        await state.clear()
        await message.answer("Админ-панель", reply_markup=get_admin_keyboard())
        return

    data = await state.get_data()

    # Пока только тип subscription
    task_type = "subscription"
    target = message.text

    db.add_task(data['name'], data['desc'], data['reward'], task_type, target)

    await state.clear()
    await message.answer(
        f"✅ Задание создано!\n\n"
        f"Название: {data['name']}\n"
        f"Награда: {data['reward']} G",
        reply_markup=get_admin_keyboard()
    )


# ===== ЗАЯВКИ НА ВЫВОД =====
@dp.message(F.text == "📋 Заявки на вывод")
async def show_withdrawals(message: types.Message):
    if message.from_user.id not in ADMIN_IDS:
        return

    withdrawals = db.get_pending_withdrawals()

    if not withdrawals:
        await message.answer(
            "📋 Нет активных заявок на вывод",
            reply_markup=get_admin_keyboard()
        )
        return

    keyboard = InlineKeyboardMarkup(inline_keyboard=[])
    for w in withdrawals:
        user = db.get_user(w[1])
        username = user[1] if user else "Unknown"
        keyboard.inline_keyboard.append([
            InlineKeyboardButton(
                text=f"💰 {w[2]} G - @{username}",
                callback_data=f"withdraw_{w[0]}"
            )
        ])

    await message.answer(
        "📋 <b>Заявки на вывод:</b>",
        parse_mode="HTML",
        reply_markup=keyboard
    )


@dp.callback_query(F.data.startswith("withdraw_"))
async def process_withdrawal(callback: types.CallbackQuery):
    if callback.from_user.id not in ADMIN_IDS:
        await callback.answer("Нет прав")
        return

    withdrawal_id = int(callback.data.split("_")[1])

    db.cursor.execute('SELECT * FROM withdrawals WHERE id = ?', (withdrawal_id,))
    withdrawal = db.cursor.fetchone()

    if not withdrawal:
        await callback.answer("Заявка не найдена")
        return

    user = db.get_user(withdrawal[1])

    keyboard = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="✅ Подтвердить", callback_data=f"confirm_withdraw_{withdrawal_id}"),
                InlineKeyboardButton(text="❌ Отклонить", callback_data=f"reject_withdraw_{withdrawal_id}")
            ]
        ]
    )

    await callback.message.edit_text(
        f"📬 <b>Заявка на вывод</b>\n\n"
        f"👤 Пользователь: @{user[1]}\n"
        f"💰 Сумма: {withdrawal[2]} G\n"
        f"💳 Кошелек: {withdrawal[3]}\n"
        f"📅 Дата: {withdrawal[5]}\n\n"
        f"Действие:",
        parse_mode="HTML",
        reply_markup=keyboard
    )


@dp.callback_query(F.data.startswith("confirm_withdraw_"))
async def confirm_withdrawal(callback: types.CallbackQuery):
    if callback.from_user.id not in ADMIN_IDS:
        return

    withdrawal_id = int(callback.data.split("_")[2])

    db.cursor.execute('SELECT * FROM withdrawals WHERE id = ?', (withdrawal_id,))
    withdrawal = db.cursor.fetchone()

    if withdrawal:
        db.complete_withdrawal(withdrawal_id)

        # Уведомляем пользователя
        try:
            await bot.send_message(
                withdrawal[1],
                f"✅ Ваша заявка на вывод {withdrawal[2]} G подтверждена!"
            )
        except:
            pass

        await callback.message.edit_text(
            f"✅ Заявка #{withdrawal_id} подтверждена!\n"
            f"Сумма {withdrawal[2]} G выплачена пользователю."
        )
    else:
        await callback.answer("Заявка не найдена")


@dp.callback_query(F.data.startswith("reject_withdraw_"))
async def reject_withdrawal(callback: types.CallbackQuery):
    if callback.from_user.id not in ADMIN_IDS:
        return

    withdrawal_id = int(callback.data.split("_")[2])

    db.cursor.execute('SELECT * FROM withdrawals WHERE id = ?', (withdrawal_id,))
    withdrawal = db.cursor.fetchone()

    if withdrawal:
        # Возвращаем средства
        db.cursor.execute('UPDATE users SET balance = balance + ? WHERE user_id = ?',
                          (withdrawal[2], withdrawal[1]))
        db.cursor.execute('UPDATE withdrawals SET status = "rejected" WHERE id = ?', (withdrawal_id,))
        db.conn.commit()

        # Уведомляем пользователя
        try:
            await bot.send_message(
                withdrawal[1],
                f"❌ Ваша заявка на вывод {withdrawal[2]} G отклонена.\n"
                f"Средства возвращены на баланс."
            )
        except:
            pass

        await callback.message.edit_text(
            f"❌ Заявка #{withdrawal_id} отклонена.\n"
            f"Средства возвращены пользователю."
        )
    else:
        await callback.answer("Заявка не найдена")


# ===== СТАТИСТИКА БОТА =====
@dp.message(F.text == "📊 Статистика бота")
async def bot_stats(message: types.Message):
    if message.from_user.id not in ADMIN_IDS:
        return

    total_users = db.get_total_users()
    total_balance = db.get_total_balance()
    channels = db.get_channels()
    pending_withdrawals = len(db.get_pending_withdrawals())

    text = (
        f"📊 <b>Статистика бота</b>\n\n"
        f"👥 Всего пользователей: {total_users}\n"
        f"💰 Общий баланс: {total_balance} G\n"
        f"📢 Обязательных каналов: {len(channels)}\n"
        f"⏳ Ожидают вывода: {pending_withdrawals}\n\n"
        f"🤖 Бот работает стабильно!"
    )

    await message.answer(text, parse_mode="HTML", reply_markup=get_admin_keyboard())


# Назад в главное меню
@dp.message(F.text == "🔙 Назад")
async def go_back(message: types.Message):
    if message.from_user.id in ADMIN_IDS and message.text == "🔙 Назад":
        # Проверяем, откуда пришли
        await message.answer("Главное меню", reply_markup=get_main_keyboard())
    else:
        await message.answer("Главное меню", reply_markup=get_main_keyboard())


@dp.message(F.text == "🏠 Главное меню")
async def main_menu(message: types.Message):
    await message.answer("Главное меню", reply_markup=get_main_keyboard())


# ================== ЗАПУСК БОТА ==================
async def main():
    logging.info("Бот запущен...")
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())