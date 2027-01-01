# رسانا · دستیار و عامل‌ها

[معرفی](index.md) · [امکانات](features.md) · **دستیار و عامل‌ها** · [رابط‌ها](interfaces.md) · [راه‌اندازی](deployment.md) · [همهٔ محصولات](products.md) · [English](../en/agents.md)

تیم پشتیبانی یک موقعیت باز دارد. متقاضیان از دو مسیر آمده‌اند و یک پیشنهاد منتظر تأیید است. در فضای سازمان، محصولات متصل را ببینید، گزارش کانال‌ها را با پرونده‌ها تطبیق دهید و اقدام بعدی را به همکارتان بسپارید.

<p align="center"><img src="../figures/ai.svg" alt="درخواست، اجرا و بررسی" width="496"></p>

## درخواست نمونه

> برای موقعیت پشتیبانی، آگهی‌های باز، فرصت‌های قابل معرفی و فهرست‌های استعداد در دسترس را مقایسه کن. اگر منبعی پاسخ نداد، نامش را بگو. چیزی را تغییر نده.

در دستیار رسانا، حساب، محصول و فضای کاری را روی صفحه بررسی کنید. برای اولین اجرا از پرونده‌ای استفاده کنید که خودتان بتوانید نتیجه‌اش را بررسی کنید. اگر دستیار به بیش از یک پرونده رسید، شناسهٔ همان مورد را انتخاب کنید.

![رسانا](../../images/assistant-guide.png)

## مرور شغل‌ها، معرفی‌ها و بانک کاندیدها

```mermaid
sequenceDiagram
    actor Person
    participant Run as Workflow
    participant P0 as Kadr
    participant P1 as Moaref
    participant P2 as Ahanroba
    Person->>Run: channel_review
    Note over Person,Run: Check account, permissions and inputs
    Run->>P0: list_jobs
    P0-->>Run: Result or request for review
    Run->>P1: list_referable_jobs
    P1-->>Run: Result or request for review
    Run->>P2: list_pools
    P2-->>Run: Result or request for review
    Run-->>Person: Inspect the record and any outstanding decision
```

نمودار ترتیب ابزارهای گردش کار را نشان می‌دهد. انتخاب آزاد ابزار با مدل ممکن است مسیر دیگری طی کند. پیش‌نیاز و ورودی هر مرحله را پایین بخوانید.

پیش از اتکا به جمع کل، سطر منبع را باز کنید. اگر برنامه‌ای قطع است، گزارش ناقص است. اتصال را برقرار و گزارش را تکرار کنید تا نتیجهٔ خالی را با عدد صفر اشتباه نگیرید.

در سازمان درست، صفحهٔ عضو را باز کنید. نقش فعلی، نقش درخواستی و تصمیم‌گیرندهٔ مجاز را تطبیق دهید. اگر نقش در این فاصله تغییر کرده است، درخواست پیشین را رد کنید.

## گردش‌های کار ثبت‌شده

### بررسی دعوت‌نامهٔ همکار

`invite_teammate` · `resana.hire_copilot` · توالی ابزارها

**ورودی‌ها** `email`, `role`

1. `core.invite_member`

### جلسه‌های هفت روز آیندهٔ من

`my_meetings` · `resana.hire_copilot` · توالی ابزارها

**ورودی‌ها** —

1. `core.my_work`

### وضعیت استخدام و محصولات فعال

`pipeline_snapshot` · `resana.hire_copilot` · توالی ابزارها

**ورودی‌ها** `days`

1. `core.hiring_overview`
2. `core.list_products`

### مقایسهٔ آگهی‌ها و پروژه‌های آزاد

`market_comparison` · `resana.hire_copilot` · توالی ابزارها

**ورودی‌ها** `job`

1. `core.search_jobs`
2. `core.market_research`
3. `core.market_research`

### مرور شغل‌ها، معرفی‌ها و بانک کاندیدها

`channel_review` · `resana.hire_copilot` · توالی ابزارها

**ورودی‌ها** `job`

1. `kadr.list_jobs`
2. `moaref.list_referable_jobs`
3. `ahanroba.list_pools`

### مرور شعبه‌ها و استخدام‌ها

`staffing` · `resana.hire_copilot` · توالی ابزارها

**ورودی‌ها** —

1. `fori.list_branches`
2. `niroo.list_hires`

### مرور قرارها، مصاحبه‌ها و آزمون‌ها

`interview_kit` · `resana.hire_copilot` · توالی ابزارها

**ورودی‌ها** —

1. `vaght.list_bookings`
2. `sohbat.list_interviews`
3. `tavan.list_assessments`

### بررسی حقوق بازار و بسته‌های استعلام

`offer_checks` · `resana.hire_copilot` · توالی ابزارها

**ورودی‌ها** `job`

1. `shafaf.get_salary_benchmark`
2. `tik.list_verification_packages`

### پیش‌نمایش برنامهٔ ورود از روی نمونه

`onboarding_preview` · `resana.hire_copilot` · توالی ابزارها

**ورودی‌ها** `onboarding_template_id`

1. `pazira.draft_onboarding_plan`

### پیگیری کارهای هفتهٔ اول

`first_week` · `resana.hire_copilot` · توالی ابزارها

**ورودی‌ها** `new_hire_id`

1. `pazira.get_onboarding_status`
2. `pazira.get_first_week_plan`

### وضعیت استخدام در این مدت

`pipeline_insights` · `resana.hire_copilot` · با مدل

**ورودی‌ها** `days`

1. `core.hiring_overview`

### جست‌وجوی شغل‌های کادر

`kadr_roles` · `resana.hire_copilot` · توالی ابزارها

**ورودی‌ها** `job`

1. `kadr.list_jobs`

### مرور استخدام‌های نیرو

`niroo_hires` · `resana.hire_copilot` · توالی ابزارها

**ورودی‌ها** —

1. `niroo.list_hires`

### بررسی شعبه‌های فوری

`fori_branches` · `resana.hire_copilot` · توالی ابزارها

**ورودی‌ها** —

1. `fori.list_branches`

### دیدن بانک‌های کاندید در آهنربا

`ahanroba_pools` · `resana.hire_copilot` · توالی ابزارها

**ورودی‌ها** —

1. `ahanroba.list_pools`

### پیدا کردن شغل برای معرفی

`moaref_roles` · `resana.hire_copilot` · توالی ابزارها

**ورودی‌ها** `job`

1. `moaref.list_referable_jobs`

### قرارهای من در وقت

`vaght_calendar` · `resana.hire_copilot` · توالی ابزارها

**ورودی‌ها** —

1. `vaght.list_bookings`

### بررسی مصاحبه‌های باز

`sohbat_interviews` · `resana.hire_copilot` · توالی ابزارها

**ورودی‌ها** —

1. `sohbat.list_interviews`

### مرور آزمون‌های فعال

`tavan_library` · `resana.hire_copilot` · توالی ابزارها

**ورودی‌ها** —

1. `tavan.list_assessments`

### مقایسهٔ بسته‌های استعلام

`tik_packages` · `resana.hire_copilot` · توالی ابزارها

**ورودی‌ها** —

1. `tik.list_verification_packages`

### حقوق بازار برای یک شغل

`shafaf_salary` · `resana.hire_copilot` · توالی ابزارها

**ورودی‌ها** `job`

1. `shafaf.get_salary_benchmark`

### مرحله‌های استخدام یک شعبه

`fori_branch` · `resana.hire_copilot` · توالی ابزارها

**ورودی‌ها** `branch_id`

1. `fori.get_branch_funnel`

### پیشرفت یک استخدام

`niroo_hire` · `resana.hire_copilot` · توالی ابزارها

**ورودی‌ها** `hire_id`

1. `niroo.get_hire_summary`

### پیدا کردن شغل و مرور رزومه‌ها

`job_search` · `resana.talent_copilot` · توالی ابزارها

**ورودی‌ها** `job`

1. `jaryan.search_jobs`
2. `vitrin.list_resumes`
3. `jooya.list_jooya_applications`

### مقایسهٔ پیشنهاد همکاری با بازار

`offer_review` · `resana.talent_copilot` · توالی ابزارها

**ورودی‌ها** `job`

1. `separ.list_my_cases`
2. `shafaf.get_salary_benchmark`

### مرور برنامه و پیدا کردن منتور

`career_plan` · `resana.talent_copilot` · توالی ابزارها

**ورودی‌ها** `job`

1. `masir.get_next_steps`
2. `tajrobe.find_mentors`

### مرور آگهی‌های ذخیره‌شده

`jaryan_saved` · `resana.talent_copilot` · توالی ابزارها

**ورودی‌ها** —

1. `jaryan.list_saved_jobs`
2. `jaryan.list_tracked_applications`

### فهرست رزومه‌های من

`vitrin_resumes` · `resana.talent_copilot` · توالی ابزارها

**ورودی‌ها** —

1. `vitrin.list_resumes`

### پرسش دربارهٔ دستمزد یا حقوق کار

`separ_rights` · `resana.talent_copilot` · با مدل

**ورودی‌ها** `question`

1. `separ.ask_labor_law`

### مرور پیشنهادهای همکاری و قراردادهای من

`separ_cases` · `resana.talent_copilot` · توالی ابزارها

**ورودی‌ها** —

1. `separ.list_my_cases`

### درخواست‌هایی که منتظر من‌اند

`jooya_applications` · `resana.talent_copilot` · توالی ابزارها

**ورودی‌ها** —

1. `jooya.list_jooya_applications`
2. `jooya.list_jooya_opportunities`

### مرور پیشرفت مطالعه

`masir_library` · `resana.talent_copilot` · توالی ابزارها

**ورودی‌ها** —

1. `masir.list_my_library`

### قدم‌های بعدی یادگیری من

`masir_next` · `resana.talent_copilot` · توالی ابزارها

**ورودی‌ها** —

1. `masir.get_next_steps`

### یافتن منتور و رزرو جلسه

`tajrobe_choose_mentor` · `resana.talent_copilot` · توالی ابزارها

**ورودی‌ها** `topic`

1. `tajrobe.find_mentors`

### انتخاب وقت خالی

`tajrobe_open_times` · `resana.talent_copilot` · توالی ابزارها

**ورودی‌ها** `from_run`, `offering_id`

1. `tajrobe.get_mentor_slots`

### بررسی جلسهٔ منتوری

`tajrobe_request_session` · `resana.talent_copilot` · توالی ابزارها

**ورودی‌ها** `from_run`, `offering_id`, `start`, `goal`

1. `tajrobe.book_session`

### یافتن جلسهٔ منتوری با کد رزرو

`tajrobe_find_session` · `resana.talent_copilot` · توالی ابزارها

**ورودی‌ها** `code`

1. `tajrobe.search_records`

### مرور جلسه‌های منتوری من

`tajrobe_sessions` · `resana.talent_copilot` · توالی ابزارها

**ورودی‌ها** —

1. `tajrobe.list_my_sessions`

## دسترسی و دامنهٔ کار

<p align="center"><img src="../figures/access.svg" alt="رضایت و دسترسی‌ها" width="496"></p>

فهرست زیر ابزارهای ثبت‌شده را نشان می‌دهد. آنچه دستیار این حساب می‌بیند به نصب محصول، رضایت کاربر، مجوز عامل و نقش کاربر بستگی دارد. اجازهٔ کار در محصول لزوماً مجوز اجرای آن توسط دستیار نیست.

`critical` × 3 · `outward` × 4 · `read` × 45 · `write` × 15

برای درخواست تغییر، پیش از تصمیم‌گیری مقصد، متن، فرد یا پرونده و اثر کار را با اصل پرونده تطبیق دهید. اگر داده تغییر کرده است، پیشنهاد قدیمی را رد کنید. پس از تأیید، نتیجه را در محصول باز کنید. برای کار بیرونی رسید مستقل ارسال یا پذیرش را نگه دارید.

[فهرست رابط‌ها و مجوزها](interfaces.md)

## اتصال مدل در هسته

مسیر مدل را در سرویس هسته تنظیم کنید. کلید را با سازوکار مدیریت اسرار به فرایند سرور بدهید. آن را وارد مرورگر، مخزن، تصویر یا گزارش نکنید. دسترسی به مدل‌های رایگان تابع ظرفیت و فهرست ارائه‌دهنده است.

```dotenv
CORE_AI_FREE_MODELS_ONLY=true
CORE_AI_OPENROUTER_DATA_COLLECTION=deny
CORE_AI_TRACE_CONTENT=false
```

برای OpenRouter، مقدار `CORE_AI_OPENROUTER_API_KEY` را در سمت سرور تنظیم کنید. با یک پروندهٔ آزمایشی، مسیر انتخاب‌شده، مصرف ثبت‌شده، هزینه، نتیجه و شناسهٔ اجرا را بررسی کنید. یک گردش کار بدون مدل هم می‌تواند موفق باشد. برای اثبات اجرای مدل، سابقهٔ همان فراخوانی لازم است.

## وقتی کار متوقف می‌شود

| نشانه | کار بعدی |
| --- | --- |
| ابزار پیدا نمی‌شود | نصب محصول، حساب، دامنهٔ دسترسی و رضایت را بررسی کنید. |
| در انتظار تأیید | نسخه، اختیار تصمیم و تعداد رأی‌های لازم را ببینید. |
| پاسخ مدل ناقص است | پیش‌نویس اصلی را نگه دارید. علت توقف و ظرفیت مسیر را بررسی کنید. |
| وضعیت نامشخص پس از تلاش مجدد | ابتدا تاریخچهٔ اجرا و پروندهٔ مقصد را بخوانید تا عملیات تکراری نشود. |

خواندن عضویت‌ها در API و ادامهٔ درخواست منتظر در پردازشگر دستیار را جدا بررسی کنید. صفحهٔ ورود به‌تنهایی وضعیت تحویل را نشان نمی‌دهد. یک زمان‌بند مؤثر نگه دارید و پیش از افزودن پردازشگر، عقب‌ماندگی صف را با تعداد کارهای پایان‌یافته مقایسه کنید.

[معرفی](index.md) · [امکانات](features.md) · **دستیار و عامل‌ها** · [رابط‌ها](interfaces.md) · [راه‌اندازی](deployment.md) · [همهٔ محصولات](products.md)
