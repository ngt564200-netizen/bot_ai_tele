import asyncio
import json
import os
from aiohttp import web
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import ApplicationBuilder, CommandHandler, MessageHandler, filters, ContextTypes
from google import genai
from google.genai import types

# ================= CẤU HÌNH =================
TELEGRAM_TOKEN = os.environ.get("TELEGRAM_TOKEN", "").strip()
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "").strip()
PORT = int(os.environ.get("PORT", "10000"))

CREATOR_URL = "https://t.me/nhmchnhiu"
OWNER_URL = "https://t.me/anhbachacu9"

DATA_FILE = "bot_data.json"
MAX_STORED_MESSAGES = 2000
MAX_CONTEXT_MESSAGES = 40
MODEL_NAME = "gemini-3.8-flash"
TG_MAX_LEN = 4000
# ============================================

if not TELEGRAM_TOKEN:
    raise ValueError("Thiếu biến môi trường TELEGRAM_TOKEN.")

if not GEMINI_API_KEY:
    raise ValueError("Thiếu biến môi trường GEMINI_API_KEY.")

ai_client = genai.Client(api_key=GEMINI_API_KEY)


def load_data() -> dict:
    if not os.path.exists(DATA_FILE):
        return {}
    try:
        with open(DATA_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
            return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def save_data(data: dict) -> None:
    with open(DATA_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def get_user_record(data: dict, user) -> dict:
    uid = str(user.id)
    display_name = user.full_name or user.first_name or "Người dùng"
    if uid not in data or not isinstance(data[uid], dict):
        data[uid] = {
            "name": display_name,
            "username": user.username or "",
            "memories": [],
            "history": [],
        }
    else:
        data[uid]["name"] = display_name
        if user.username:
            data[uid]["username"] = user.username
        data[uid].setdefault("memories", [])
        data[uid].setdefault("history", [])
    return data[uid]


def get_footer_markup() -> InlineKeyboardMarkup:
    keyboard = [
        [
            InlineKeyboardButton("Người tạo", url=CREATOR_URL),
            InlineKeyboardButton("Chủ sở hữu", url=OWNER_URL),
        ]
    ]
    return InlineKeyboardMarkup(keyboard)


def build_system_instruction(record: dict) -> str:
    memories = record.get("memories", [])
    memory_lines = "\n".join(f"- {m}" for m in memories) if memories else "- Chưa có ghi chú riêng."
    return (
        f"Bạn là trợ lý AI trên Telegram.\n"
        f"Tên người dùng: {record.get('name', 'Người dùng')}\n"
        f"Thông tin ghi nhớ về người dùng:\n{memory_lines}\n"
        f"Hãy trả lời tự nhiên, rõ ràng, đúng trọng tâm và tận dụng thông tin ghi nhớ khi phù hợp."
    )


def build_gemini_contents(history_slice: list) -> list:
    contents = []
    for item in history_slice:
        role = item.get("role")
        text = item.get("text", "")
        if role in ("user", "model") and text:
            contents.append(
                types.Content(
                    role=role,
                    parts=[types.Part.from_text(text=text)],
                )
            )
    return contents


async def send_long_reply(message, text: str, reply_markup: InlineKeyboardMarkup) -> None:
    if len(text) <= TG_MAX_LEN:
        await message.reply_text(text, reply_markup=reply_markup)
        return

    chunks = [text[i : i + TG_MAX_LEN] for i in range(0, len(text), TG_MAX_LEN)]
    for idx, chunk in enumerate(chunks):
        markup = reply_markup if idx == len(chunks) - 1 else None
        await message.reply_text(chunk, reply_markup=markup)


async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.message or not update.effective_user:
        return
    data = load_data()
    record = get_user_record(data, update.effective_user)
    save_data(data)

    text = (
        f"Chào {record['name']}! Mình là bot AI hỗ trợ trò chuyện và ghi nhớ thông tin.\n\n"
        f"Các lệnh có sẵn:\n"
        f"• /remember <nội dung> — Lưu thông tin cần ghi nhớ\n"
        f"• /memory — Xem danh sách ghi nhớ\n"
        f"• /forget <số thứ tự> — Xóa 1 ghi nhớ\n"
        f"• /clear — Xóa lịch sử chat hiện tại"
    )
    await update.message.reply_text(text, reply_markup=get_footer_markup())


async def cmd_remember(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.message or not update.effective_user:
        return
    note = " ".join(context.args).strip()
    if not note:
        await update.message.reply_text(
            "Cách dùng: /remember <thông tin cần nhớ>\nVí dụ: /remember Mình thích chơi Free Fire",
            reply_markup=get_footer_markup(),
        )
        return

    data = load_data()
    record = get_user_record(data, update.effective_user)
    record["memories"].append(note)
    save_data(data)

    await update.message.reply_text(f"✅ Đã ghi nhớ: {note}", reply_markup=get_footer_markup())


async def cmd_memory(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.message or not update.effective_user:
        return
    data = load_data()
    record = get_user_record(data, update.effective_user)
    memories = record.get("memories", [])

    if not memories:
        msg = f"Hiện chưa có ghi nhớ nào ({len(record['history'])}/{MAX_STORED_MESSAGES} tin nhắn đã lưu). Dùng /remember <nội dung> để thêm."
    else:
        lines = "\n".join(f"{i + 1}. {m}" for i, m in enumerate(memories))
        msg = f"🧠 Danh sách đang ghi nhớ ({len(record['history'])}/{MAX_STORED_MESSAGES} tin nhắn đã lưu):\n{lines}"

    await update.message.reply_text(msg, reply_markup=get_footer_markup())


async def cmd_forget(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.message or not update.effective_user:
        return
    data = load_data()
    record = get_user_record(data, update.effective_user)
    memories = record.get("memories", [])

    if not context.args or not context.args[0].isdigit():
        await update.message.reply_text("Cách dùng: /forget <số thứ tự>\nVí dụ: /forget 1", reply_markup=get_footer_markup())
        return

    idx = int(context.args[0]) - 1
    if idx < 0 or idx >= len(memories):
        await update.message.reply_text("Số thứ tự ghi nhớ không hợp lệ.", reply_markup=get_footer_markup())
        return

    removed = memories.pop(idx)
    save_data(data)
    await update.message.reply_text(f"🗑️ Đã xóa ghi nhớ: {removed}", reply_markup=get_footer_markup())


async def cmd_clear(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.message or not update.effective_user:
        return
    data = load_data()
    record = get_user_record(data, update.effective_user)
    record["history"] = []
    save_data(data)

    await update.message.reply_text(
        "🧹 Đã xóa toàn bộ lịch sử chat (các mục /remember vẫn được giữ lại).",
        reply_markup=get_footer_markup(),
    )


async def reply_with_ai(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.message or not update.message.text or not update.effective_user:
        return

    user_message = update.message.text.strip()
    if not user_message:
        return

    await context.bot.send_chat_action(chat_id=update.effective_chat.id, action="typing")

    data = load_data()
    record = get_user_record(data, update.effective_user)

    temp_history = (list(record["history"]) + [{"role": "user", "text": user_message}])[-MAX_STORED_MESSAGES:]
    context_slice = temp_history[-MAX_CONTEXT_MESSAGES:]

    config = types.GenerateContentConfig(
        system_instruction=build_system_instruction(record)
    )
    reply_markup = get_footer_markup()

    try:
        response = ai_client.models.generate_content(
            model=MODEL_NAME,
            contents=build_gemini_contents(context_slice),
            config=config,
        )
        reply_text = (response.text or "").strip() or "Mình chưa có câu trả lời cho tin nhắn này."

        record["history"] = (temp_history + [{"role": "model", "text": reply_text}])[-MAX_STORED_MESSAGES:]
        save_data(data)

        await send_long_reply(update.message, reply_text, reply_markup)
    except Exception as e:
        await update.message.reply_text(f"⚠️ Có lỗi xảy ra: {e}", reply_markup=reply_markup)


async def start_health_server():
    async def health(request):
        return web.Response(text="Bot is alive")

    web_app = web.Application()
    web_app.router.add_get("/", health)
    web_app.router.add_get("/health", health)

    runner = web.AppRunner(web_app)
    await runner.setup()
    site = web.TCPSite(runner, "0.0.0.0", PORT)
    await site.start()


async def run_all():
    await start_health_server()

    tg_app = ApplicationBuilder().token(TELEGRAM_TOKEN).build()
    tg_app.add_handler(CommandHandler("start", cmd_start))
    tg_app.add_handler(CommandHandler("remember", cmd_remember))
    tg_app.add_handler(CommandHandler("memory", cmd_memory))
    tg_app.add_handler(CommandHandler("forget", cmd_forget))
    tg_app.add_handler(CommandHandler("clear", cmd_clear))
    tg_app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, reply_with_ai))

    await tg_app.initialize()
    await tg_app.start()
    await tg_app.updater.start_polling(drop_pending_updates=True)

    print("Bot AI đang chạy trên Render Web Service...")
    try:
        while True:
            await asyncio.sleep(3600)
    finally:
        await tg_app.updater.stop()
        await tg_app.stop()
        await tg_app.shutdown()


if __name__ == "__main__":
    asyncio.run(run_all())
