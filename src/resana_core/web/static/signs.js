// Signs the pages do not write out: before the words of a field and of a button, chosen by those words
// (the rules of @resana/ui in the products). Decoration only. A label or button with its own sign, and
// one whose words fit no rule, stays as it is.
(() => {
  // <icons> the same drawings as icon() in templates/_macros.html; tests/unit/test_page_signs.py compares them
  const ICONS = {
    "add": "M12 5v14M5 12h14",
    "ai": "M3 10v4m4-8v12m5-15v18m5-14v10m4-7v4",
    "at": "M16 8v5a2.500 2.500 0 0 0 5 0v-1a9 9 0 1 0-4 7.500M12 8a4 4 0 1 0 0 8 4 4 0 1 0 0-8Z",
    "bolt": "M13 2 4 14h7l-1 8 9-12h-7Z",
    "bot": "M5 8h14a1 1 0 0 1 1 1v10a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V9a1 1 0 0 1 1-1ZM12 8V4M9 13v2m6-2v2M1 13v3m22-3v3",
    "building": "M5 21V4a1 1 0 0 1 1-1h12a1 1 0 0 1 1 1v17M3 21h18M9 7h1m4 0h1M9 11h1m4 0h1M9 15h1m4 0h1M10 21v-3h4v3",
    "card": "M2 5h20v14H2ZM2 10h20M6 15h4",
    "case": "M4 7h16q2 0 2 2v9q0 2-2 2H4q-2 0-2-2V9q0-2 2-2ZM8 7V4h8v3M2 11q10 5 20 0M12 12v3",
    "chat": "M4 4h16a1 1 0 0 1 1 1v11a1 1 0 0 1-1 1h-8l-5 4v-4H4a1 1 0 0 1-1-1V5a1 1 0 0 1 1-1ZM8 9h8m-8 4h5",
    "check": "M12 3a9 9 0 1 0 0 18 9 9 0 1 0 0-18ZM8 12l3 3 5-6",
    "clock": "M12 3a9 9 0 1 0 0 18 9 9 0 1 0 0-18ZM12 7v5l3 2",
    "close": "M6 6l12 12M18 6 6 18",
    "date": "M3 5h18v16H3ZM7 3v4m10-4v4M3 10h18M8 15h2",
    "download": "M12 3v12m-5-5 5 5 5-5M4 15v4q0 1 1 1h14q1 0 1-1v-4",
    "edit": "M4 20l1-5L16 4l4 4L9 19ZM13 7l4 4",
    "eye": "M2 12q10-14 20 0-10 14-20 0ZM12 9a3 3 0 1 0 0 6 3 3 0 1 0 0-6Z",
    "flag": "M5 21V4q4-2 7 0t7 0v10q-4 2-7 0t-7 0",
    "flow": "M5 3h5v5H5ZM14 16h5v5h-5ZM7.500 8v7a3 3 0 0 0 3 3H14",
    "globe": "M12 3a9 9 0 1 0 0 18 9 9 0 1 0 0-18ZM3 12h18M12 3q-8 9 0 18 8-9 0-18",
    "grid": "M4 3h5a1 1 0 0 1 1 1v5a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1Zm11 0h5a1 1 0 0 1 1 1v5a1 1 0 0 1-1 1h-5a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1ZM4 14h5a1 1 0 0 1 1 1v5a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1v-5a1 1 0 0 1 1-1Zm11 0h5a1 1 0 0 1 1 1v5a1 1 0 0 1-1 1h-5a1 1 0 0 1-1-1v-5a1 1 0 0 1 1-1Z",
    "hash": "M4 9h16M4 15h16M10 3 8 21M16 3l-2 18",
    "help": "M12 3a9 9 0 1 0 0 18 9 9 0 1 0 0-18ZM9.500 9.500a2.500 2.500 0 1 1 3.500 2.300q-1 .500-1 1.700M12 17h.01",
    "history": "M3 5v5h5M3 10a9 9 0 1 1 1 7M12 7v6l3 2",
    "horn": "M3 10v4h4l9 5V5L7 10ZM19 9q2 3 0 6M7 14l1 6h3l-1-5",
    "key": "M8 11a5 5 0 1 0 0 10 5 5 0 1 0 0-10ZM11.500 12.500 21 3m-4 4 3 3",
    "layers": "m12 3 9 5-9 5-9-5ZM3 12l9 5 9-5M3 16l9 5 9-5",
    "link": "M9 15l6-6M11 6l2-2a5 5 0 0 1 7 7l-2 2M6 11l-2 2a5 5 0 0 0 7 7l2-2",
    "mail": "M3 5h18v14H3ZM3 7l9 7 9-7",
    "money": "M2 6h20v12H2ZM12 9a3 3 0 1 0 0 6 3 3 0 1 0 0-6ZM6 12h.01M18 12h.01",
    "page": "M5 2h10l4 4v16H5ZM14 2v5h5M9 12h6m-6 5h4",
    "pause": "M8 5v14M16 5v14",
    "phone": "M8 2h8a2 2 0 0 1 2 2v16a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2ZM11 18h2",
    "pin": "M12 22s7-7 7-12a7 7 0 1 0-14 0c0 5 7 12 7 12ZM12 7a3 3 0 1 0 0 6 3 3 0 1 0 0-6Z",
    "play": "M7 4l12 8-12 8z",
    "plug": "M9 3v5m6-5v5M6 8h12v3a6 6 0 0 1-12 0ZM12 17v4",
    "search": "M18 10a7.5 7.5 0 1 1-15 0 7.5 7.5 0 1 1 15 0ZM16 16l5 5",
    "send": "M21 3 3 10l7 4 4 7ZM10 14 21 3",
    "shield": "M12 2 3 6v6q1 7 9 10 8-3 9-10V6zM8 12l3 3 5-6",
    "sort": "M7 4v16m-4-4 4 4 4-4M13 6h8m-8 6h6m-6 6h4",
    "star": "m12 3 2.700 5.800 6.300.700-4.700 4.300 1.300 6.200-5.600-3.200L6.400 20l1.300-6.200L3 9.500l6.300-.700Z",
    "tag": "M3 11V4a1 1 0 0 1 1-1h7l10 10-8 8ZM7.500 7.500h.01",
    "text": "M4 6h16M4 11h16M4 16h9",
    "trash": "M4 7h16M9 7V4h6v3M6 7l1 14h10l1-14M10 11v6m4-6v6",
    "tune": "M4 6h8m4 0h4M4 12h2m4 0h10M4 18h10m4 0h2M14 4v4M8 10v4m8 2v4",
    "upload": "M12 16V4m-5 5 5-5 5 5M4 15v4q0 1 1 1h14q1 0 1-1v-4",
    "user": "M16 7a4 4 0 1 1-8 0 4 4 0 1 1 8 0ZM4 21a8 7 0 0 1 16 0"
  };
  // </icons>
  const FIELDS = [
    [/e-?mail|ایمیل|رایانامه/i, "mail"],
    [/phone|mobile|\btel\b|تلفن|موبایل|شمار(?:ه|هٔ|ه‌ی) (?:تماس|همراه)/i, "phone"],
    [/password|passcode|\bcode\b|secret|رمز|گذرواژه|(?:^|\s)کد(?:\s|$)|کلید/i, "key"],
    [/user ?name|handle|نام کاربری|شناسه/i, "at"],
    [/website|\burl\b|\blink\b|web address|address of the page|وب‌?سایت|پیوند|لینک|نشانی وب|^آدرس$|^address$/i, "link"],
    [/\bfile|document|logo|r[eé]sum[eé]|\bcv\b|فایل|سند|مدرک|رزومه|نشان شرکت|لوگو/i, "upload"],
    [/search|جست‌?وجو|جستجو/i, "search"],
    [/salary|\bpay\b|price|amount|budget|currency|حقوق|دستمزد|مبلغ|قیمت|بودجه|واحد پول|هزینه/i, "money"],
    [/time ?zone|language|\blocale\b|منطقه(?:‌ی|ٔ)? زمانی|زبان/i, "globe"],
    [/skill|مهارت/i, "star"],
    [/\bcity|country|location|\bplace|province|address|شهر|کشور|استان|مکان|محل|نشانی|آدرس/i, "pin"],
    [/company|employer|organi[sz]ation|branch|legal name|شرکت|سازمان|کارفرما|شعبه|نام حقوقی|نام ثبتی/i, "building"],
    [/\btime|hour|minute|duration|ساعت|زمان|دقیقه|مدت/i, "clock"],
    [/deadline|\bdate|\bdays?\b|month|year|birth|تاریخ|مهلت|(?:^|\s)(?:روز|ماه|سال)/i, "date"],
    [/reason|\bwhy|question|دلیل|علت|چرا|پرسش|سؤال/i, "help"],
    [/sort|order by|ترتیب|مرتب/i, "sort"],
    [/how many|number of|count|quantity|at most|maximum|minimum|national id|registration|\bruns\b|تعداد|بیشترین|کمترین|حداکثر|حداقل|شناسهٔ ملی|شمارهٔ ثبت|سقف/i, "hash"],
    [/priority|urgen|اولویت|فوریت/i, "flag"],
    [/product|محصول/i, "grid"],
    [/channel|کانال/i, "horn"],
    [/\bevent|when\b|رویداد|وقتی/i, "bolt"],
    [/\bstate|status|stage|وضعیت|مرحله/i, "flow"],
    [/\brole|access|نقش|دسترسی/i, "shield"],
    [/agent|assistant|دستیار/i, "bot"],
    [/\bmodel\b|مدل/i, "ai"],
    [/tool|field|compare|value|ابزار|مقایسه|مقدار|داده/i, "tune"],
    [/work mode|type of work|job|position|title of the role|شیوهٔ کار|نوع همکاری|شغل|سمت/i, "case"],
    [/voice|tone|لحن/i, "chat"],
    [/facts|واقعیت/i, "check"],
    [/first name|last name|full name|your name|owner|person|\bby\b|نام و نام خانوادگی|نام خانوادگی|نام شما|مسئول|مالک|انجام‌دهنده/i, "user"],
    [/\btype|\bkind|category|نوع|دسته/i, "layers"],
    [/description|text|comment|message|instruction|letter|note|wording|purpose|شرح|توضیح|متن|نظر|پیام|دستور|یادداشت|واژه|هدف/i, "text"],
    [/action|to$|اقدام|^به$/i, "send"],
    [/\bname|title|label|headline|نام|عنوان|برچسب/i, "tag"],
    [/number|شماره|عدد/i, "hash"],
  ];
  const BUTTONS = [
    [/^(delete|remove|forget|clear|حذف|پاک)/i, "trash"],
    [/^(cancel|reject|decline|refuse|لغو|رد |رد$|نپذیر|انصراف|بستن|close)/i, "close"],
    [/^(undo|restore|try again|retry|again|rotate|refresh|برگردان|بازگردان|دوباره|تلاش|تازه‌سازی|کلید امضای تازه)/i, "history"],
    [/^(pay|پرداخت|ادامه و پرداخت)/i, "card"],
    [/^(book|reserve|رزرو|گرفتن (وقت|نوبت))/i, "date"],
    [/^(send|submit|ask|message|request|invite|apply for|فرستادن|ارسال|بفرست|پرسیدن|درخواست|دعوت)/i, "send"],
    [/^(add|create|make|new|افزودن|اضافه|ساختن|ساخت|جدید)|( تازه| جدید)$/i, "add"],
    [/^(connect|link|install|پیوند|وصل|اتصال|نصب)/i, "plug"],
    [/^(publish|انتشار|منتشر)/i, "horn"],
    [/^(download|export|دریافت|خروجی|دانلود)/i, "download"],
    [/^(upload|import|بارگذاری|وارد کردن)/i, "upload"],
    [/^(search|find|show|filter|جست|یافتن|پیدا|نمایش|پالایش)/i, "search"],
    [/^(open|preview|view|see|باز کردن|مشاهده|پیش‌نمایش|دیدن)/i, "eye"],
    [/^(join|enter|sign in|sign up|register|ورود|پیوستن|ثبت‌نام)/i, "user"],
    [/^(start|test|try|use|switch on|turn on|شروع|آزمایش|امتحان|استفاده|فعال|روشن)/i, "play"],
    [/^(pause|stop|turn off|توقف|خاموش)/i, "pause"],
    [/^(edit|change|rename|ویرایش|تغییر)/i, "edit"],
    [/^(copy|کپی)/i, "page"],
    [/^(suggest|improve|rewrite|draft|پیشنهاد|بهتر|بازنویسی|پیش‌نویس)/i, "ai"],
    [/^(save|confirm|accept|approve|verify|done|keep|apply|ذخیره|تأیید|تایید|پذیر|قبول|انجام|ثبت|اعمال)/i, "check"],
  ];

  const draw = (name) => {
    const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg"), path = document.createElementNS(svg.namespaceURI, "path");
    for (const [k, v] of Object.entries({ viewBox: "0 0 24 24", class: "ico", "aria-hidden": "true", fill: "none", stroke: "currentColor", "stroke-width": "1.65", "stroke-linecap": "round", "stroke-linejoin": "round" })) svg.setAttribute(k, v);
    path.setAttribute("d", ICONS[name]); svg.append(path);
    return svg;
  };
  const words = (node) => node.textContent.replace(/ي/g, "ی").replace(/ك/g, "ک").replace(/\s+/g, " ").trim();
  const fit = (rules, text) => rules.find(([test]) => test.test(text))?.[1];
  const CONTROL = "input,select,textarea,.lead,.when,.file-field,.password-wrap";

  function field(label) {
    if (label.dataset.signed || label.closest(".check,.chip-check,.sr-only") || label.matches(".check,.chip-check,.sr-only")) return;
    const own = label.querySelector(CONTROL);
    if (label.querySelector("input[type=checkbox],input[type=radio]")) return;
    if (!own && !label.htmlFor) return;
    // the words stand before the control; what follows it is help
    const said = [];
    for (const node of label.childNodes) {
      if (node === own || node.nodeType === 1 && (node.matches(CONTROL) || own && node.contains(own))) break;
      said.push(node);
    }
    if (said.some((n) => n.nodeType === 1 && (n.matches("svg,img") || n.querySelector("svg,img")))) return;
    const line = document.createElement("span");
    line.className = "label-line";
    const text = said.map((n) => n.textContent).join(" ");
    const name = text.trim() && fit(FIELDS, words({ textContent: text }));
    if (!text.trim()) return;
    label.dataset.signed = name || "none";
    label.prepend(line);
    line.append(...(name ? [draw(name)] : []), ...said);
  }

  function button(node) {
    if (node.dataset.signed || node.dataset.copy || node.querySelector("svg,img")) return;
    const name = fit(BUTTONS, words(node));
    if (!name) return;
    node.dataset.signed = name;
    node.prepend(draw(name));
  }

  if (document.getElementById("cp-live")) return; // the studio draws its own
  function all(root) {
    root.querySelectorAll("main label").forEach(field);
    root.querySelectorAll("main .btn").forEach(button);
  }
  all(document);
  // rows a form adds later
  new MutationObserver((changes) => {
    for (const change of changes) for (const node of change.addedNodes) if (node.nodeType === 1) {
      node.querySelectorAll("label").forEach(field);
      node.querySelectorAll(".btn").forEach(button);
    }
  }).observe(document.querySelector("main"), { childList: true, subtree: true });
})();
