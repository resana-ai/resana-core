"""What went wrong with a form, in the visitor's language.

Services state problems in English for the API. The ones a person can cause on a workspace page are
translated here; anything else falls back to the message of its code.
"""

import re
from typing import Final

from resana_core.errors import ProblemError, invalid
from resana_core.i18n import Translator
from resana_core.kit.text import to_fa_digits

FA: Final[dict[str, str]] = {
    "only current managers can change limits": "فقط مدیران کنونی می‌توانند سقف مصرف را تغییر دهند.",
    "choose a monthly cap and a warning threshold": "سقف ماهانه و درصد هشدار را انتخاب کنید.",
    "choose at least one current owner or admin": "حداقل یک مالک یا مدیر کنونی را انتخاب کنید.",
    "this delivery changed or is already being retried": "وضعیت ارسال تغییر کرده یا تلاش دیگری در جریان است.",
    "the original webhook destination is no longer active": "مقصد اولیهٔ وب‌هوک دیگر فعال نیست.",
    "sign in again to change agent autonomy": "برای بیشتر کردن اجازه‌ها، خارج شوید و دوباره وارد شوید.",
    "only owners and admins set autonomy for the organization": "فقط مالک و مدیر سازمان این قاعده را تعیین می‌کنند.",
    "unknown autonomy mode": "یکی از گزینه‌ها را انتخاب کنید.",
    "choose an event or a time": "یک اتفاق یا زمان انتخاب کنید.",
    "choose an event of an installed product": "اتفاقی از یکی از محصولات فعالتان انتخاب کنید.",
    "name a field of the event": "یکی از موارد فهرست را انتخاب کنید.",
    "choose a channel": "یک کانال انتخاب کنید.",
    "confirm that the channel is yours": "تأیید کنید که کانال مال خودتان است.",
    "choose a webhook": "یک وب‌هوک انتخاب کنید.",
    "channel not found": "این کانال دیگر وصل نیست.",
    "needs an event of an application": "به متقاضی فقط وقتی می‌شود خبر داد که اتفاق به درخواست شغلی او مربوط باشد.",
    "cannot carry event data": "در پیام به متقاضی نمی‌شود اطلاعات داخل آکولاد آورد.",
    "only an owner or admin can let a rule send without asking": "فقط مالک یا مدیر سازمان می‌تواند ارسال بدون پرسش را فعال کند.",
    "only an owner or admin can make a rule that posts to a channel or webhook": "فقط مالک یا مدیر سازمان می‌تواند خودکارسازی‌ای بسازد که به کانال یا وب‌هوک می‌فرستد.",
    "this is not a slack webhook address": "این آدرس وب‌هوک اسلک نیست.",
    "this is not a discord webhook address": "این آدرس وب‌هوک دیسکورد نیست.",
    "only a failed message can be sent again": "فقط پیامی را که نرسیده می‌شود دوباره فرستاد.",
    "delivery not found": "این پیام پیدا نشد.",
    "this service is not connected": "این سرویس وصل نیست.",
    "the mail server refused the message": "سرور ایمیل پیام را قبول نکرد.",
    "the sign-in service did not answer": "سرویس ورود پاسخ نداد.",
    "this text message provider cannot be asked without sending": "این سرویس پیامک را فقط با فرستادن پیام می‌شود آزمایش کرد.",
    "add one to five actions": "بین یک تا پنج کار اضافه کنید.",
    "choose at least one day of the week": "دست‌کم یک روز هفته را انتخاب کنید.",
    "the time must be HH:MM": "ساعت را به شکل ۰۸:۳۰ بنویسید.",
    "must be a number": "عدد بنویسید.",
    "agent not found": "این دستیار دیگر وجود ندارد یا در دسترس شما نیست.",
    "the person this agent works for is no longer in the organization": "مالک این دستیار دیگر عضو سازمان نیست.",
    "this agent is paused": "این دستیار متوقف است.",
    "install the product of this agent first": "اول محصول این دستیار را فعال کنید.",
    "say what a scheduled run should do": "بنویسید در این زمان‌ها چه کاری انجام دهد.",
    "these tools are not available here": "بعضی از این ابزارها برای سازمان شما فعال نیست.",
    "choose at most 40 tools": "حداکثر ۴۰ ابزار انتخاب کنید.",
    "choose at least one section": "دست‌کم یک بخش انتخاب کنید.",
    "choose when the summary is sent": "زمان ارسال خلاصه را انتخاب کنید.",
    "quiet hours need a start and a different end": "شروع و پایان ساعت سکوت را مشخص کنید؛ باید متفاوت باشند.",
    "choose scopes a key may hold": "دست‌کم یکی از دسترسی‌ها را انتخاب کنید.",
    "choose the events of one product": "فقط رویدادهای یک محصول را انتخاب کنید.",
    "choose at least one event": "دست‌کم یک رویداد انتخاب کنید.",
    "the webhook URL must be an absolute https URL": "آدرس کامل https را وارد کنید.",
    "webhook URLs must use https": "آدرس باید با https شروع شود.",
    "credentials in the URL are not allowed": "نام کاربری و رمز را در آدرس ننویسید.",
    "this role cannot be given this area": "این نقش نمی‌تواند به این بخش دسترسی داشته باشد.",
    "the file is larger than 1 MB": "حجم فایل بیشتر از ۱ مگابایت است.",
    "the file is not JSON": "این فایل درست نیست. فایلی را بدهید که از رسانا گرفته‌اید.",
    "this is not a Resana setup file": "این فایل از تنظیمات رسانا نیست.",
    "this file was made by a different version": "این فایل با نسخهٔ دیگری ساخته شده است. دوباره از رسانا بگیرید.",
    "the guide changed since you opened it; reload it": "راهنما همین الان عوض شده است. صفحه را دوباره باز کنید.",
    "someone changed this agent since you opened it; reload it": "این دستیار همین الان عوض شده است. صفحه را دوباره باز کنید.",
    "someone changed this prompt since you opened it; reload it": "این دستور همین الان عوض شده است. صفحه را دوباره باز کنید.",
    "someone changed this automation since you opened it; reload it": "این خودکارسازی همین الان عوض شده است. صفحه را دوباره باز کنید.",
    "your role in this organization does not include this": "نقش شما در این سازمان به این بخش دسترسی ندارد.",
    "memory needs a key and a value": "عنوان و متن یادداشت را بنویسید.",
    "this agent's memory is full; forget something first": "جای یادداشت‌ها پر است. اول یکی را پاک کنید.",
    "search with a job title or skill, not personal data": "با عنوان شغل یا مهارت جست‌وجو کنید، نه با اطلاعات شخصی.",
    "unknown job type": "یکی از نوع‌های همکاری را انتخاب کنید.",
    "choose one of the periods": "یکی از بازه‌های زمانی را انتخاب کنید.",
    "unknown order": "یکی از ترتیب‌ها را انتخاب کنید.",
    "unknown source": "یکی از سایت‌های فهرست را انتخاب کنید.",
    "too many searches; wait a minute": "چند بار پشت سر هم جست‌وجو کردید. یک دقیقه صبر کنید.",
    "too many tries; wait a moment": "چند بار پشت سر هم تلاش کردید. کمی صبر کنید.",
    "a saved search needs a job title, a skill or a company": "برای ذخیره، عنوان شغل، مهارت یا نام شرکت را بنویسید.",
    "choose where the alert goes": "انتخاب کنید کجا خبر بدهیم.",
    "link your Telegram chat first": "ابتدا گفت‌وگوی تلگرام خود را وصل کنید.",
    "link your Bale chat first": "ابتدا گفت‌وگوی بلهٔ خود را وصل کنید.",
    "confirm your e-mail address first": "ابتدا ایمیل خود را تأیید کنید.",
    "enter the https address of a public job board": "آدرس کامل صفحهٔ استخدام شرکت را وارد کنید؛ با https شروع می‌شود.",
    "this source is switched off here": "جست‌وجو در این سایت خاموش است.",
    "no open jobs were found at this address": "در این صفحه آگهی فعالی پیدا نشد.",
    "this site does not allow programs to read the page": "این سایت اجازه نمی‌دهد آگهی‌هایش را بخوانیم.",
    "the address did not answer in time": "این سایت پاسخ نداد. کمی بعد دوباره امتحان کنید.",
    "the source limits requests; try again later": "این سایت الان شلوغ است. کمی بعد دوباره امتحان کنید.",
    "the address could not be read": "نتوانستیم این صفحه را باز کنیم. آدرس را بررسی کنید.",
    "this messenger is not connected to Resana yet": "این پیام‌رسان هنوز به رسانا وصل نیست.",
    "this button no longer works": "این دکمه دیگر کار نمی‌کند؛ اعلان را در رسانا باز کنید.",
    "link this chat first": "ابتدا این گفت‌وگو را وصل کنید.",
    "the messenger refused: open the bot, press Start and link it again": "پیام نرسید. گفت‌وگو را دوباره وصل کنید و در بات «شروع» را بزنید.",
    "unknown notice kind or chat": "یکی از اعلان‌های فهرست را انتخاب کنید.",
    "the messenger did not answer; try again": "پیام‌رسان پاسخ نداد؛ دوباره امتحان کنید.",
    "paste a link or the text of a job": "لینک یا متن آگهی را اینجا بگذارید.",
    "paste the address of one post": "لینک خود پست را بگذارید، نه لینک صفحهٔ حساب.",
    "this post was deleted, is private or never existed": "این پست پیدا نشد. شاید پاک شده یا خصوصی است. اگر متنش را دارید، همان را بگذارید.",
    "this address cannot be opened": "نمی‌توانیم این آدرس را باز کنیم. متن آگهی را بگذارید.",
    "the address does not answer now; paste the text instead": "این سایت الان پاسخ نمی‌دهد. کمی بعد دوباره امتحان کنید یا متن آگهی را بگذارید.",
    "a job needs a title": "عنوان شغل را بنویسید.",
    "the least is more than the most": "حداقل حقوق نباید از حداکثر بیشتر باشد.",
    "choose one of the list": "یکی از گزینه‌ها را انتخاب کنید.",
    "a contact is an e-mail, phone, Telegram name or link": "راه تماس باید ایمیل، تلفن، نام تلگرام یا لینک باشد.",
    "not a date": "تاریخ را درست وارد کنید.",
}
RULES: Final = (
    (re.compile(r"^a whole number from (\d+) to (\d+)$"), "عددی کامل از {0} تا {1} بنویسید."),
    (re.compile(r"^needs (\d+) to (\d+) characters$"), "بین {0} تا {1} کاراکتر بنویسید."),
    (re.compile(r"needs? (\d+) to (\d+) characters$"), "بین {0} تا {1} کاراکتر بنویسید."),
    (re.compile(r"^(?:must be )?between (\d+) and (\d+)"), "عددی بین {0} و {1} بنویسید."),
    (re.compile(r"^at most (\d+) characters a line$"), "هر خط حداکثر {0} کاراکتر باشد."),
    (re.compile(r"^at most (\d+) characters$"), "حداکثر {0} کاراکتر بنویسید."),
    (re.compile(r"^at most (\d+) lines$"), "حداکثر {0} خط بنویسید."),
    (re.compile(r"^use (\d+) to (\d+) characters$"), "بین {0} تا {1} کاراکتر بنویسید."),
    (
        re.compile(r"^at most (\d+) (?:boards|saved searches|contacts|skills)$"),
        "بیشتر از {0} مورد نمی‌شود. اول یکی را حذف کنید.",
    ),
    (
        re.compile(r"^at most (\d+) imported jobs; remove some first$"),
        "بیشتر از {0} آگهی نمی‌شود نگه داشت. اول چند تا را حذف کنید.",
    ),
    (re.compile(r"can have (\d+)"), "بیشتر از {0} مورد نمی‌شود. اول یکی را حذف کنید."),
)
FIELDS: Final[dict[str, tuple[str, str]]] = {
    "write_per_day": ("Changes a day", "تغییر در روز"),
    "outward_per_day": ("Messages a day", "پیام در روز"),
    "name": ("Name", "نام"),
    "title": ("Title", "عنوان"),
    "text": ("Text", "متن"),
    "message": ("Work to do", "کاری که باید انجام شود"),
    "instructions": ("Instructions", "چه کاری انجام دهد"),
    "task": ("Scheduled work", "کار زمان‌بندی‌شده"),
    "trigger": ("When", "زمان شروع"),
    "conditions": ("Conditions", "شرط‌ها"),
    "actions": ("Actions", "کارها"),
    "max_per_day": ("Runs a day", "حداکثر در روز"),
    "limits": ("Limits", "سقف‌ها"),
    "schedule": ("Schedule", "زمان‌بندی"),
    "voice": ("Voice", "لحن"),
    "facts": ("Facts", "اطلاعات"),
    "wording": ("Wording", "کلمه‌ها"),
    "avoid": ("Leave alone", "موضوع‌هایی که ننویسد"),
    "monthly_tokens": ("Monthly cap", "سقف ماهانه"),
    "url": ("Address", "آدرس"),
    "days": ("Validity", "مدت اعتبار"),
    "company": ("Company", "شرکت"),
    "place": ("Place", "مکان"),
    "pay": ("Pay", "حقوق"),
    "tags": ("Skills", "مهارت‌ها"),
    "contacts": ("Contacts", "راه‌های تماس"),
    "expires_at": ("Deadline", "مهلت"),
}


def say(t: Translator, detail: str) -> str:
    """A stored reason (a run's result, an import line) in the visitor's language."""
    return explain(t, invalid(detail))


def explain(t: Translator, exc: ProblemError) -> str:
    text = exc.detail
    if t.locale == "fa":
        found = FA.get(exc.detail)
        if found is None:
            for pattern, answer in RULES:
                if match := pattern.search(exc.detail):
                    found = to_fa_digits(answer.format(*match.groups()))
                    break
        if found is None:
            key = f"errors.{exc.code}"
            found = t(key) if t.has(key) else t("errors.validation_error")
        text = found
    elif text and not text.endswith("."):
        text = text[0].upper() + text[1:] + "."
    parts = str(exc.extra.get("field") or "").split(".")
    # actions.1.text names the second action's text
    name = next((FIELDS[p] for p in reversed(parts) if p in FIELDS), None)
    if name is None:
        return text
    where = name[1] if t.locale == "fa" else name[0]
    if len(parts) > 2 and parts[1].isdigit():
        where += f" {t.num(int(parts[1]) + 1)}"
    return f"{where}: {text}"
