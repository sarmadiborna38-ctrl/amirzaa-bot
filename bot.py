"""
آمیرزا یار — ربات تلگرام
تمام ترکیب‌های ممکن حروف + فیلتر فارسی با Hazm
"""

import os
import logging
from itertools import permutations
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import (
    ApplicationBuilder, CommandHandler, MessageHandler,
    CallbackQueryHandler, ContextTypes, filters
)

# ── تنظیمات ──────────────────────────────────────────────────────────────────
TOKEN = os.environ.get("BOT_TOKEN", "YOUR_TOKEN_HERE")
MAX_LETTERS = 8          # بیشتر از این حرف باشه => هشدار میده
CHUNK_SIZE = 50          # هر پیام چند کلمه نشان بده

logging.basicConfig(
    format="%(asctime)s | %(levelname)s | %(message)s",
    level=logging.INFO
)
log = logging.getLogger(__name__)


# ── بارگذاری Hazm (اختیاری) ──────────────────────────────────────────────────
try:
    from hazm import WordTokenizer, Normalizer
    _normalizer = Normalizer()
    _tokenizer  = WordTokenizer()
    # دیکشنری hazm
    HAZM_WORDS = set(_tokenizer.words)
    HAS_HAZM = True
    log.info(f"Hazm loaded — {len(HAZM_WORDS):,} words")
except Exception as e:
    HAS_HAZM = False
    HAZM_WORDS = set()
    log.warning(f"Hazm not available: {e}")


# ── توابع اصلی ───────────────────────────────────────────────────────────────
def normalize(text: str) -> str:
    """نرمال‌سازی متن فارسی"""
    text = text.replace("ك", "ک").replace("ي", "ی")
    text = text.replace("\u200c", "").replace(" ", "")
    return text.strip()


def all_subsets_permutations(letters: list[str]) -> set[str]:
    """
    همه ترکیب‌های بدون تکرار از همه زیرمجموعه‌های طولی >= 2
    مثال: ['آ','م','ی'] => آم، آی، مآ، می، یآ، یم، آمی، آیم، ...
    """
    result = set()
    n = len(letters)
    for length in range(2, n + 1):
        for perm in permutations(letters, length):
            result.add("".join(perm))
    return result


def filter_persian(words: set[str]) -> list[str]:
    """فقط کلمه‌هایی که در دیکشنری Hazm هستند"""
    if not HAS_HAZM:
        return []
    return sorted(
        [w for w in words if w in HAZM_WORDS],
        key=lambda x: (len(x), x)
    )


def group_by_length(words: list[str]) -> dict[int, list[str]]:
    grouped: dict[int, list[str]] = {}
    for w in words:
        grouped.setdefault(len(w), []).append(w)
    return grouped


def format_grouped(grouped: dict[int, list[str]], title: str) -> list[str]:
    """
    خروجی رو به چانک‌های امن تلگرام تبدیل میکنه
    هر پیام max 4000 کاراکتر
    """
    lines = [f"*{title}*\n"]
    for length in sorted(grouped):
        ws = grouped[length]
        lines.append(f"\n📌 *{length} حرفی* ({len(ws)} کلمه):")
        lines.append("  ".join(ws))

    # ترکیب خطوط به پیام‌های ≤4000 کاراکتر
    messages = []
    current = ""
    for line in lines:
        if len(current) + len(line) + 1 > 3800:
            messages.append(current)
            current = line
        else:
            current += "\n" + line
    if current:
        messages.append(current)
    return messages


# ── هندلرها ──────────────────────────────────────────────────────────────────
async def cmd_start(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    text = (
        "سلام! 👋 به *آمیرزا یار* خوش اومدی\n\n"
        "کافیه حروف مورد نظرت رو بفرستی\n"
        "مثال: `آمیرزا` یا `باران`\n\n"
        f"_حداکثر {MAX_LETTERS} حرف توصیه میشه_"
    )
    await update.message.reply_text(text, parse_mode="Markdown")


async def cmd_help(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    hazm_status = "✅ فعال" if HAS_HAZM else "❌ غیرفعال"
    text = (
        "*راهنما*\n\n"
        "1️⃣ حروف بفرست\n"
        "2️⃣ ربات همه ترکیب‌های بدون تکرار رو حساب میکنه\n"
        "3️⃣ نتیجه رو گروه‌بندی شده میگیری\n\n"
        f"فیلتر فارسی (Hazm): {hazm_status}\n\n"
        "دستورها:\n"
        "/start — شروع\n"
        "/help — راهنما"
    )
    await update.message.reply_text(text, parse_mode="Markdown")


async def handle_letters(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    raw = update.message.text.strip()
    letters = list(normalize(raw))

    # فیلتر کاراکترهای غیرفارسی (اختیاری — حذف کن اگه نمیخوای)
    persian_range = range(0x0600, 0x06FF + 1)
    letters = [ch for ch in letters if ord(ch) in persian_range]

    if not letters:
        await update.message.reply_text("⚠️ لطفاً فقط حروف فارسی بفرست.")
        return

    if len(letters) > MAX_LETTERS:
        keyboard = [[
            InlineKeyboardButton("✅ ادامه بده", callback_data=f"force|{''.join(letters)}"),
            InlineKeyboardButton("❌ انصراف",    callback_data="cancel")
        ]]
        await update.message.reply_text(
            f"⚠️ {len(letters)} حرف زیاده — ممکنه چند ثانیه طول بکشه.\n"
            f"تعداد ترکیب‌های احتمالی: خیلی زیاد!\nادامه بدم؟",
            reply_markup=InlineKeyboardMarkup(keyboard)
        )
        return

    await process_letters(update, ctx, letters)


async def process_letters(update, ctx, letters: list[str]):
    msg = await update.message.reply_text("⏳ در حال محاسبه...")

    # همه ترکیب‌ها
    all_words = all_subsets_permutations(letters)
    grouped_all = group_by_length(sorted(all_words))

    total = len(all_words)

    # ارسال همه ترکیب‌ها
    chunks = format_grouped(
        grouped_all,
        f"🔤 همه ترکیب‌ها ({total:,} مورد) از حروف: {''.join(letters)}"
    )

    await msg.delete()

    for chunk in chunks:
        await update.message.reply_text(chunk, parse_mode="Markdown")

    # فیلتر فارسی
    if HAS_HAZM:
        persian_words = filter_persian(all_words)
        if persian_words:
            grouped_fa = group_by_length(persian_words)
            fa_chunks = format_grouped(
                grouped_fa,
                f"✅ کلمات فارسی ({len(persian_words)} مورد)"
            )
            for chunk in fa_chunks:
                await update.message.reply_text(chunk, parse_mode="Markdown")
        else:
            await update.message.reply_text("🔍 کلمه فارسی شناخته‌شده‌ای پیدا نشد.")
    else:
        await update.message.reply_text(
            "ℹ️ فیلتر فارسی (Hazm) نصب نیست — فقط ترکیب‌های خام نمایش داده شد."
        )


async def handle_callback(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    data = query.data
    if data == "cancel":
        await query.edit_message_text("❌ عملیات لغو شد.")
        return

    if data.startswith("force|"):
        letters = list(data.split("|", 1)[1])
        await query.edit_message_text("⏳ در حال محاسبه...")
        # ارجاع به تابع اصلی با ساختار مصنوعی
        await query.message.reply_text("شروع محاسبه...")
        await _force_process(query, ctx, letters)


async def _force_process(query, ctx, letters: list[str]):
    all_words = all_subsets_permutations(letters)
    grouped_all = group_by_length(sorted(all_words))
    total = len(all_words)

    chunks = format_grouped(
        grouped_all,
        f"🔤 همه ترکیب‌ها ({total:,} مورد)"
    )
    for chunk in chunks:
        await query.message.reply_text(chunk, parse_mode="Markdown")

    if HAS_HAZM:
        persian_words = filter_persian(all_words)
        if persian_words:
            grouped_fa = group_by_length(persian_words)
            fa_chunks = format_grouped(grouped_fa, f"✅ کلمات فارسی ({len(persian_words)} مورد)")
            for chunk in fa_chunks:
                await query.message.reply_text(chunk, parse_mode="Markdown")


# ── اجرا ─────────────────────────────────────────────────────────────────────
def main():
    app = ApplicationBuilder().token(TOKEN).build()

    app.add_handler(CommandHandler("start", cmd_start))
    app.add_handler(CommandHandler("help",  cmd_help))
    app.add_handler(CallbackQueryHandler(handle_callback))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_letters))

    log.info("Bot started...")
    app.run_polling(drop_pending_updates=True)


if __name__ == "__main__":
    main()
