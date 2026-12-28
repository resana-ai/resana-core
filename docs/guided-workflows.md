# Read a Copilot report

[Installation](getting-started.md) · [All product guides](product-guides.md) · [Tool catalogue](agent-actions.md) · [راهنمای فارسی](#راهنمای-فارسی)

In Copilot (`/copilot`), choose a workspace and the hiring or personal career assistant. Choose a workflow and check the list of products it will read. Use a review mode such as **actions**, **risks** or **handover** when you want a recommendation. Review the measurements before you decide what to do.

<table>
  <tr><th>Hiring team · فارسی</th><th>Personal tracker · English</th></tr>
  <tr>
    <td><img width="301" src="images/sources-hire-fa.png" alt="A Persian hiring report switches between Kadr, Moaref and Ahanroba"></td>
    <td><img width="301" src="images/sources-talent-en.png" alt="A job seeker checks the interview and follow-up counts in Jaryan"></td>
  </tr>
</table>

The screenshots show a test account with synthetic data. Both demonstrate a stopped summary after all product reads completed.

## Check what the assistant read

1. Expand **Source figures**. After an incomplete summary it opens automatically if all reads succeeded. If a product did not respond or a result was cut short, inspect the work map and resolve the missing step.
2. Select a product or result. On a keyboard, focus a result and press the arrow keys, **Home** or **End**. Horizontal keys follow the page direction. Each result has its own field labels. Some workflows query one product twice.
3. Read the note below the figures. A notice about additional pages means you are looking at one page. Do not infer the size of the full collection. Open **Product guide** for the selected product’s instructions.
4. **Check status** reads the saved run again. Switching results, reopening the panel or checking status does not repeat any action. A new report starts a different request after you review its inputs and submit it.

The hiring assistant can open a focus-time form for the report author. The personal assistant opens **My calendar**. Visiting either page does not create an appointment.

<details open>
<summary><strong>What the figures mean across products</strong></summary>

| Decision | Products | How to interpret the figures |
| --- | --- | --- |
| Where to recruit | Kadr, Moaref, Ahanroba | Openings, referral links and people in pools can overlap. Review them separately. |
| Staffing capacity | Niroo, Fori | An available branch and an approved hiring project measure different things. |
| Interview planning | Vaght, Sohbat, Tavan | Check your schedule, available interview guides and assessments before inviting anyone. |
| Offer preparation | Shafaf, Tik | Check the currency, pay period and available verification options. Reading a report does not order a check. |
| First week | Pazira | Compare outstanding tasks, missing documents and published plans. |
| Job search | Jaryan, Vitrin, Jooya | Compare openings, résumé versions and applications. An awaiting decision still belongs to the applicant. |
| Saved jobs | Jaryan | Switch between saved listings and tracked applications. The two counts need not match. |
| Offer review | Separ, Shafaf | Check case progress and which market benchmark the report used. |
| Career planning | Masir, Tajrobe | Compare the remaining work this week with available mentoring time. |
| Hiring pipeline | Core | Use the separate stage table to review applications, requests and invitations. |

</details>

## Read the same result through the API

Use the run owner’s authenticated request and the same workspace. On a completed guided report, `GET /platform/v1/agents/runs/{run_id}?steps=true` can return `guided_sources`. This optional array is ordered by the workflow’s read steps. Each entry has a product identifier, an English and Persian caption, labelled integer fields, an optional note and a `more_pages` flag. Use index 0 for English and 1 for Persian. Do not reconstruct missing fields or treat an absent response as zero.

The compact `steps=false` response omits this panel. Core checks the agent, workflow, caller, saved outcome and read sequence. Unknown keys are excluded from the panel. The original trace has its own access policy. Keep traces and personal exports private.

## راهنمای فارسی

در بخش دستیار، فضای کاری و دستیار استخدام یا مسیر شغلی را انتخاب کنید. پیش از اجرا، فهرست محصولاتی را که دستیار می‌خواند بررسی کنید.

- با باز کردن **آمار منابع**، نتیجهٔ هر بررسی را جدا ببینید. کلیدهای جهت‌نما، خانه و پایان هم بین نتیجه‌ها جابه‌جا می‌شوند.
- اگر جمع‌بندی آماده نشود اما همهٔ بررسی‌ها کامل باشند، آمار به‌صورت خودکار باز می‌شود. اگر حتی یک بررسی ناقص باشد، مرحلهٔ مربوط را در نقشهٔ کار پیدا کنید.
- اگر پیام وجود صفحه‌های بیشتر را می‌بینید، عددها فقط مربوط به صفحهٔ بررسی‌شده هستند. برای آشنایی با معنی هر عدد، **راهنمای محصول** را باز کنید.
- **بررسی وضعیت** همان اجرای قبلی را می‌خواند. با تغییر منبع، درخواست تازه، دعوت‌نامه یا رزرو ایجاد نمی‌شود.
- در گزارش استخدام، نویسنده می‌تواند برای مرور نتیجه وقت بگذارد. دستیار مسیر شغلی، **تقویم من** را باز می‌کند.
