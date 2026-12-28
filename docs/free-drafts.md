# Draft text with a zero-price requirement

[Platform contract](contract.md#ai-layer-owned-by-core-ai) · [Interactive reference](../src/resana_core/web/static/reference/index.html) · [Agent actions](agent-actions.md)

Use `POST /platform/v1/ai/openai/free/v1/chat/completions` when the editor must stay usable if free inference is unavailable. The caller needs `core.ai:use`. For an organization request, select an organization the caller can access. Keep provider keys on the server.

When `CORE_AI_FREE_MODELS_ONLY=true`, Core checks the OpenRouter catalog and also sends zero maximum prices for prompt tokens, completion tokens and the request itself. The ceiling applies to native chat, registered prompts, agent tool rounds and streams. A permitted model can still return a rate limit or refuse the data policy. Preserve the user's work in either case.

## Request one draft

```json
{
  "model": "fast",
  "messages": [
    {"role": "system", "content": "Rewrite clearly. Keep every stated fact."},
    {"role": "user", "content": "The team can meet on Tuesday or Thursday."}
  ],
  "max_tokens": 1200,
  "temperature": 0.2,
  "timeout_seconds": 45
}
```

Choose `fast` or `smart`. Each message contains exactly a role and nonempty text. Valid roles are `system`, `developer`, `user` and `assistant`. Set `max_tokens` to a whole number from 1 through 4,096. The model can impose a lower output limit. Reasoning can consume part of that allowance. Optional `response_format.type` accepts `text` or `json_object`. The server caps the requested deadline.

The route uses free OpenRouter chat models with zero-priced catalog entries. It refuses provider data collection, sets zero maximum prices for input, output and requests, and disables response caching. Direct model IDs, streaming, tools, prompt templates and arbitrary request extensions are outside this API.

## Show the result safely

| Outcome | Editor behavior |
| --- | --- |
| Successful completion | Read the assistant text, `finish_reason`, `resana.call_id` and `resana.cost_usd`. Review the proposed wording alongside the original. |
| Missing price, nonzero cost, invalid usage or incomplete text | Keep the original input. Show that no verified suggestion is available. Save the call ID if one was returned. |
| Budget, permission or validation failure | Fix the caller’s access, budget or request before retrying. |
| No eligible provider, timeout or older Core | Offer manual editing. Do not retry on a paid endpoint. |

A model suggestion never establishes permission to apply, invite, book, publish or send a message. Keep the user’s final decision and the downstream delivery receipt separate.

## Tune a registered JSON prompt

This separate setting applies to registered structured prompts on the fast and smart routes. The text endpoint above does not accept prompt IDs.

`CORE_AI_PROMPT_REASONING_TOKENS` maps exact OpenRouter model IDs to nonnegative integer budgets. The default map is empty. A positive budget applies only if at least twice that many output tokens remain available. A zero budget requests `effort=none` only when the current catalog declares reasoning optional and explicitly lists that effort. Mandatory or unknown capabilities retain the route setting. An explicit request-level reasoning choice wins.

Refresh the catalog after migrating Core. Check the selected model’s advertised controls against [OpenRouter’s reasoning documentation](https://openrouter.ai/docs/guides/best-practices/reasoning-tokens) and measure complete, schema-valid outputs. A successful HTTP response alone is insufficient.

For providers that expose effort levels, `CORE_AI_ROUTES` also accepts `"reasoning_effort": "minimal"` inside a route. Preserve the other entries in the route map. The default remains `low` on fast and `medium` on smart. Use this setting only when the selected providers support the level. It is a preference and the output limit still includes reasoning. A matching explicit prompt token setting takes precedence. Changing the route effort uses a separate response cache entry.

### When a short result reaches the completion limit

Check the finish reason, elapsed time and number of schema-valid answers separately. A model can spend tokens on internal computation before producing a single field. A larger budget can help with length errors. It also increases possible token usage and may leave too little time for a response.

The deployment setting `CORE_AI_PROMPT_COMPLETION_LIMITS` defaults to `{}`. It maps a single allowed free model and an exact registered prompt ID to a total completion budget. The ordinary range is 1 through 4,096 tokens. For example, an isolated evaluation environment can set these values.

```sh
export CORE_AI_FREE_MODELS_ONLY=true
export CORE_AI_OPENROUTER_DATA_COLLECTION=deny
export CORE_AI_OPENROUTER_FALLBACK_MODELS=false
export CORE_AI_MODEL_ALLOW='["recursive/flint-v1.1:free"]'
export CORE_AI_PROMPT_COMPLETION_LIMITS='{"recursive/flint-v1.1:free":{"prompts/kadr/field_writer":3072}}'
```

Use this configuration on a dedicated test process. Restricting the model list affects all requests routed by that process. Confirm that the proposed model is still in your zero-price catalog before testing.

* The override applies to registered fast and smart prompts only if the deployment has exactly one model on its allowlist, uses the free-only policy, denies provider data collection and disables provider fallback models.
* A caller can request a lower ceiling through `max_tokens` or `max_completion_tokens` on either registered prompt endpoint, `/platform/v1/ai/chat/completions` or `/platform/v1/ai/completions`. When both are present, Core uses the lower number. A higher request cannot raise the configured ceiling.
* Normal schema checks, provider output limits, quotas and the deadline still apply. Test on synthetic records first. Compare completed calls and validated results at the same deadline, including timeouts and provider refusals.
* Restore the previous environment to undo the test. An empty map restores the prompt’s registered limit.

### Testing a larger reasoning budget

A long registered prompt may use up to 8,192 completion tokens. Keep the single free model, deny data collection and disable provider fallback as above. Set a positive reasoning budget for that same model. Core rejects a larger limit at startup if these conditions are missing.

```sh
export CORE_AI_PROMPT_REASONING_TOKENS='{"recursive/flint-v1.1:free":128}'
export CORE_AI_PROMPT_COMPLETION_LIMITS='{"recursive/flint-v1.1:free":{"prompts/kadr/criteria_suggester":8192}}'
```

Use a separate test process with synthetic records. Measure time until a **valid result**, including time spent on reasoning. Long replies can outlast a web request. Retain the last user edit on timeout and retry only after reviewing the saved state. The caller’s smaller limit, the model ceiling and the normal request deadline still apply. The interactive draft endpoint keeps its 4,096-token maximum.

## Returning structured prompt data

An operator can set `CORE_AI_PROMPT_SCHEMA_TOOLS` to a JSON array of exact free model IDs. Its default is `[]`. Use the option only after checking the selected model against your own registered prompts. In an OpenSandbox trial, a model that previously exhausted the output budget returned a valid earlier-match result and reference summary. It still truncated the debrief and item sorter. This setting gives no guarantee of completion.

Core uses the option for registered fast and smart prompts with an object schema and an explicit output budget. The selected OpenRouter model must be free, support tools and the output limit, and lack native schema support. The layer must require free models and deny data collection. The adapter sends the schema once, as the parameters of a single `return_result` function. Nothing is registered in the agent tool registry. Streaming, free-text drafts, ordinary agent tool use and user-selected models keep their normal formats.

The router requires a receipt with zero price, accepts one completed result call and applies the prompt's ordinary schema validation. It rejects refusals, incomplete output, duplicate fields, unexpected calls and mixed text. Any correction stays within the original deadline. A failure must leave manual input usable. When disabling the option, remove the model ID from the array. The response cache uses separate entries for the two settings.

## راهنمای فارسی

<p dir="rtl" lang="fa">اگر مدل پیش از تکمیل پاسخ به سقف توکن رسید، ابتدا زمان اجرا و تعداد پاسخ‌های معتبر را بررسی کنید. تنظیم <code>CORE_AI_PROMPT_COMPLETION_LIMITS</code> با مقدار پیش‌فرض <code>{}</code> فقط برای مسیرهای سریع و هوشمند و یک مدل رایگان مشخص کار می‌کند. در محیط آزمایشی می‌توانید برای هر شناسهٔ ثبت‌شده سقفی بین ۱ تا ۴۰۹۶ توکن تعیین کنید. در هر دو مسیر گفت‌وگو و تکمیل متن، اگر درخواست‌کننده سقف پایین‌تری تعیین کند همان مقدار رعایت می‌شود. اگر هر دو فیلد <code>max_tokens</code> و <code>max_completion_tokens</code> ارسال شوند، عدد کوچک‌تر ملاک است. افزایش این عدد مهلت پاسخ را بیشتر نمی‌کند.</p>

<p dir="rtl" lang="fa">برای دریافت داده‌های ساخت‌یافته می‌توان قالب خروجی را برای مدل‌های رایگان منتخب فعال کرد. این قابلیت به‌طور پیش‌فرض غیرفعال است. پاسخ باید کامل و مطابق ساختار تعریف‌شده باشد و هزینهٔ صفر آن تأیید شود. این قابلیت اجازهٔ انجام هیچ عملیاتی را به دستیار نمی‌دهد.</p>

<p dir="rtl" lang="fa">اگر مدل رایگان در دسترس نبود یا متن ناقص برگشت، پیش‌نویس کاربر را نگه دارید و ویرایش دستی را فعال بگذارید. پس از دریافت پیشنهاد، متن و اطلاعات واقعی را کنار هم نشان دهید. ثبت درخواست شغلی یا ارسال پیام فقط پس از تأیید جداگانه انجام می‌شود.</p>

<p dir="rtl" lang="fa">برای آزمودن سقف بیش از ۴۰۹۶ تا ۸۱۹۲ توکن فقط یک مدل رایگان را مجاز کنید. سقف استدلال همان مدل باید مثبت باشد. جمع‌آوری داده و انتخاب خودکار مدل جایگزین را غیرفعال نگه دارید. این تغییر فقط برای شناسهٔ مشخص‌شده در الگوی ثبت‌شده است. زمان دریافت پاسخ معتبر را با دادهٔ آزمایشی اندازه بگیرید. اگر مهلت درخواست تمام شد، پیش‌نویس کاربر را حفظ کنید. سقف پیش‌نویس تعاملی همچنان ۴۰۹۶ توکن است.</p>

## Single-field writing suggestions for Masir and Jooya

`CORE_AI_TALENT_SCHEMA_TOOLS` takes a JSON array of exact model IDs and defaults to `[]`. This option is separate from registered prompts. The default keeps ordinary JSON output. If you enable it, choose a catalogued, zero-priced OpenRouter model that accepts function arguments and does not provide native structured outputs. Core must require free models and deny data collection.

Two requests can use this option.

- Masir sends a signed-in correction for `week.reflection` in English or Persian. It must be a single line of up to 320 characters with no extra instruction or populated facts. Masir shows the proposed correction alongside the original and waits for the person to use it.
- Jooya explicitly selects a free draft limit from 1,501 through 4,096 using `JOOYA_AI_LETTER_MAX_TOKENS`. Only its fast free-only letter request carries `{"type":"json_object","name":"jooya_letter"}`. Older Core builds with the free drafting endpoint use the JSON type alone. Jooya checks supporting evidence and keeps review separate from submission.

Core declares one output function, `return_result`, with one string field, `text` or `letter`. The model has no executable actions. The function arguments are checked inside Core and only the normal JSON result reaches the caller. This changes neither product scopes nor who can approve a draft. Missing eligible models, an incomplete reply or an unverified price stop the request. There is no automatic switch to a different model or a paid endpoint. Keep the draft available for manual editing.
