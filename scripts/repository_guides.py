"""Build the English project pages and accessible Markdown companions to the web manuals.

The source of each feature page is the same four-part handbook, operating example and
field note as the interactive reader. Existing implementation notes move once to DEVELOPMENT.md.
README text and images are generated from the English guide data. The rendered files ship with each product.
"""

from __future__ import annotations

import argparse
import json
import re
from collections import Counter
from functools import cache
from html import escape
from pathlib import Path
from urllib.parse import urlencode

from guide_figures import badge_data, badges, filename, render_guides
from product_guides import CONFIG, SCRIPTS, describe, repo_name, viewer
from readme_art.check_readmes import LOCALIZED, forbidden

EXAMPLES = json.loads((SCRIPTS / "reader-examples.json").read_text())
OPENINGS = json.loads((SCRIPTS / "reader-openings.json").read_text())
CHECKS = json.loads((SCRIPTS / "reader-checks.json").read_text())
ENGLISH = re.compile(r"[\u0600-\u06ff\u0750-\u077f\ufb50-\ufdff\ufe70-\ufeff]")
START = "<!-- product engineering notes -->"
STOP = "<!-- end product engineering notes -->"
SCENARIOS = {
    "ahanroba": (
        "From a candidate search to a campaign shortlist",
        "A person can appear in more than one pool. Check exclusions again before delivery so a merged profile cannot bring an opted-out contact back into the audience.",
    ),
    "core": (
        "Who can approve the next offer?",
        "A role change can grant access across several products. Verify the member, current role, proposed role and authorized approver in the organization before confirming.",
    ),
    "fori": (
        "Cover a weekend shift at two branches",
        "An interview booking and an accepted shift count different things. Check the branch, date and confirmed headcount before closing the opening.",
    ),
    "jaryan": (
        "Find a remote job worth following up on",
        "A saved posting can outlive the opening. Reopen the original listing and check who receives the application before sending any documents.",
    ),
    "jooya": (
        "Write a letter for one specific opening",
        "Delivery can succeed while the page is still waiting for a response. Review the last attempt and its recipient before retrying a send.",
    ),
    "kadr": (
        "Hire two support engineers",
        "A missing detail in a parsed résumé can change a screening result. Open the source document and record a human decision before declining a candidate.",
    ),
    "masir": (
        "Turn one skill gap into a week of practice",
        "An AI estimate can overstate progress. Attach an example of the work and compare it with the milestone criteria before recording mastery.",
    ),
    "moaref": (
        "Trace a referral from its first click to a reward",
        "A copied link can carry someone else’s referral attribution. Verify the original referrer and the qualifying milestone before approving a payout.",
    ),
    "niroo": (
        "Staff the morning shift in three weeks",
        "An extension can spend more of the project budget. Match the new end date to the existing project and check the remaining allowance before confirming.",
    ),
    "pazira": (
        "Get a Saturday starter ready for day one",
        "Changing one clause can invalidate an earlier review. Compare the exact revision being sent with the revision each reviewer approved.",
    ),
    "separ": (
        "Find the clause that changed between offers",
        "A summary may omit an exception or effective date. Retain both original documents and review the full clause with a qualified person before signing.",
    ),
    "shafaf": (
        "Compare two offers on the same terms",
        "A small sample can make a pay range misleading. Check the cohort size, pay period and currency before sharing a comparison.",
    ),
    "sohbat": (
        "Run a structured support interview",
        "An interview transcript can contain private details. Keep evidence inside the authorized round and share only the parts needed for the scorecard.",
    ),
    "tajrobe": (
        "Prepare a mentoring session with a clear outcome",
        "A portfolio example can reveal a client’s private information. Remove identities and confidential project details before sharing material with a mentor.",
    ),
    "tavan": (
        "Try a skills assessment as a candidate",
        "A suggested pass mark can screen out a qualified applicant. Have a subject expert review the questions and scoring rules before using them for selection.",
    ),
    "tik": (
        "Request one verification with clear consent",
        "A discrepancy can belong to a different person or document version. Confirm the source and let the candidate clarify it before acting on the result.",
    ),
    "vaght": (
        "Book an interview across time zones",
        "Rescheduling can leave a stale meeting link in someone’s calendar. Check the invitation each participant received and the status of the original slot.",
    ),
    "vitrin": (
        "Share the right résumé with one reader",
        "A recipient can keep a downloaded copy after a link expires. Preview the recipient view and check download and contact permissions separately.",
    ),
}
SCREENSHOTS = ["resana-dark", "workspace", "workflow", "detail", "assistant-guide", "manual-dark"]
SECTIONS = ("index", "features", "agents", "interfaces", "deployment")
LANGUAGES = ("en", "fa")
CODE_FENCE = "```"


def fmt(value: object) -> str:
    return f"`{value}`"


def cell(value: object) -> str:
    return " ".join(str(value).replace("|", r"\|").split())


def snippet(body: str, language: str = "bash") -> str:
    return f"{CODE_FENCE}{language}\n{body.strip()}\n{CODE_FENCE}"


def table(headers, rows) -> str:
    def row(values):
        return "| " + " | ".join(map(cell, values)) + " |"

    return "\n".join([row(headers), row(["---"] * len(headers)), *(row(values) for values in rows)])


def prose(*blocks: str) -> str:
    return "\n\n".join(s.strip() for s in blocks if s and s.strip()) + "\n"


def logo(code: str) -> str:
    return (
        "src/resana_core/web/static/img/resana-mark.svg"
        if code == "core"
        else f"{viewer(code)}/mark.svg"
    )


@cache
def name(code: str, lang: str = "en") -> str:
    return describe(code)["name"][lang]


def flow(data: dict) -> dict:
    return next(f for f in data["flows"] if f["id"] == data["book"]["flow"])


def rules(data: dict) -> list[dict]:
    return [entry if isinstance(entry, dict) else {"name": entry} for entry in data["scopes"]]


def names(items) -> str:
    return ", ".join(map(fmt, items)) or "—"


def titles(code: str, lang: str = "en"):
    return (
        ["Introduction", "Features", "AI agents", "Interfaces", "Deployment"]
        if lang == "en"
        else [
            "معرفی",
            "امکانات",
            "دستیار و عامل‌ها",
            "رابط‌ها",
            "راه‌اندازی",
        ]
    )


def terms_view(code: str) -> str:
    return {
        "core": "Before approving a role change, check the workspace, member, old role, new role and authorized decision maker. The assistant can propose the change. The server checks authority again when the decision is made.",
        "kadr": "Free includes 100 AI screenings per month. Team includes 1,000 and costs 39,000,000 IRR a month. Active reservations count against the current allowance. A plan change preserves reservations. ZIP uploads respect the lower of the plan and service limits.",
        "niroo": "Free covers one 30-day project. A 60-day project costs 14,900,000 IRR. A 30-day extension costs 7,450,000 IRR. Plus costs 34,900,000 IRR per 30-day term with up to three concurrent projects. A project purchase and a subscription have different receipts.",
        "ahanroba": "Check both an active subscription and funded seats. Agency requires at least three seats. A seat change adjusts the remaining term by seat-days. Plan allowances belong to the workspace. Without a current subscription, Core returns zero entitlements.",
        "fori": "Two different eligible owners or administrators review high-impact assistant requests. The requester and tracked editors cannot vote on their own work. A refusal in Core is final. Inspect the pending action again after changing an offer.",
        "pazira": "A new contract-template revision starts with two independent legal reviews by default. Reviewers need the legal reviewer role and template write permission. Editing, submitting and approving are distinct steps.",
        "sohbat": "Workspace search exposes interview round and kit metadata to eligible recruiters. Open the source interview for protected material. Consent to record and access to interview evidence are separate decisions.",
        "tavan": "Question-library sales require independent expert review of question versions and their pass marks. A completed technical review records the workflow. The subject expert supplies the content decision.",
        "tik": "The web client requests approval access at sign-in. A person who declines can open the approval in Core. Verification also depends on the applicant’s consent and the selected provider.",
        "vaght": "The web client requests approval access at sign-in. If that permission is declined, follow the link to Core for the decision. Calendar availability and video meeting creation require their own connections.",
        "vitrin": "The first-party assistant has separate permissions for reading and writing facts and starting imports. Those scopes stay private to the first-party assistant. Review the underlying document before confirming an imported statement.",
        "jooya": "The first-party assistant can read and update settings and prepare application changes within its granted rights. Inspect the employer, chosen résumé, letter and destination before a send. Check delivery independently.",
    }.get(code, "")


def system_graph(data: dict) -> str:
    code = data["id"]
    person, entry, check, record, _, _, _ = EXAMPLES[code]
    if code == "core":
        graph = """flowchart LR
  U["Signed-in person"] --> W["Workspace and consent"]
  W --> O["Identity and policy"]
  W --> A["Copilot and playbooks"]
  A --> G["Tool gateway"]
  O --> G
  A -. "When requested" .-> M["Model router"]
  G --> P["Authorized product API"]
  G --> H["Human approval"]
  H --> P
  P --> E["Result and product events"]
  E --> R["History and audit"]"""
    else:
        graph = f"""flowchart LR
  U["{person}"] --> W["{entry}"]
  W --> P["{data["name"]["en"]} API"]
  P --> C["{check}"]
  C --> S[("{record}")]
  U -. "Connected workflow" .-> A["Resana Copilot"]
  A --> G["Core identity and tool policy"]
  G --> P
  A -. "Optional inference" .-> M["Model router"]
  S --> V["{data["store"][0]}"]"""
    return snippet(graph, "mermaid")


def sequence_graph(data: dict) -> str:
    task = flow(data)
    steps = task["steps"]
    parties = dict.fromkeys(tool.partition(".")[0] for tool in steps)
    ids = {c: f"P{j}" for j, c in enumerate(parties)}
    names_list = [
        f"    participant {key} as {name(c) if c in CONFIG else c}" for c, key in ids.items()
    ]
    calls = []
    for tool in steps:
        remote, _, operation = tool.partition(".")
        calls.extend(
            [
                f"    Run->>{ids[remote]}: {operation or tool}",
                f"    {ids[remote]}-->>Run: Result or request for review",
            ]
        )
    body = "\n".join(
        [
            "sequenceDiagram",
            "    actor Person",
            "    participant Run as Workflow",
            *names_list,
            f"    Person->>Run: {task['id']}",
            "    Note over Person,Run: Check account, permissions and inputs",
            *calls,
            "    Run-->>Person: Inspect the record and any outstanding decision",
        ]
    )
    return snippet(body, "mermaid")


def clean_engineering(code: str, text: str) -> str:
    if START in text or STOP in text:
        if text.count(START) != 1 or text.count(STOP) != 1 or text.index(START) >= text.index(STOP):
            raise ValueError(f"{code} needs one engineering reference")
        body = text.partition(START)[2].partition(STOP)[0].strip()
    else:
        _, head, rest = text.partition("\n## ")
        if not head:
            raise ValueError(f"Missing original engineering material in {code}")
        body = "## " + rest.strip()
    if not body.strip():
        raise ValueError(f"Missing engineering reference in {code}")
    # The maintained gallery above the fold always comes from an English browser
    # session. Localized marketing artwork belongs in the separate brand library.
    body = re.sub(r"(?mi)^\|[^\n]*?(?:-logo-fa(?:-on-dark)?|banner)\.svg[^\n]*?\n", "", body)
    body = body.replace(" and http://localhost:3100/fa/c/diginow", "")
    body = body.replace(
        "MCP server at `/mcp/` (seven tools)",
        "MCP server at `/mcp/` with [the registered tools](docs/guide/en/interfaces.md)",
    )
    body = body.replace(
        "Every image and GIF is produced by the Playwright",
        "The application demo is recorded by the Playwright",
    )
    body = re.sub(
        r"(?m)^The screenshots and GIFs are recorded by .*?\n",
        "The application demo is recorded by [Playwright](apps/web/e2e/demo.spec.ts). "
        "Use `make docs` to refresh the demo and the [engineering diagrams](docs/diagrams/render.py).\n",
        body,
    )
    body = re.sub(
        r"<details>\s*<summary>Earlier interface · [^<]+</summary>.*?</details>",
        "",
        body,
        flags=re.DOTALL | re.IGNORECASE,
    )
    body = re.sub(r"<picture\b.*?</picture\s*>", "", body, flags=re.DOTALL | re.IGNORECASE)
    body = re.sub(r"<img\b[^>]*>", "", body, flags=re.IGNORECASE)
    body = re.sub(r"(?m)^.*!\[[^\]\n]*\]\([^)\n]+\).*$", "", body)
    body = re.sub(r"<p\b[^>]*>(?:\s|&nbsp;|<br\s*/?>)*</p>", "", body, flags=re.IGNORECASE)
    if code == "core":
        body = body[body.index("## What Core owns") :]
        if "```yaml\nid: kadr " in body:
            a = body.index("```yaml\nid: kadr ")
            end = body.index("\n```", a + 3) + 4
            body = (
                body[:a]
                + (
                    "See the [Kadr manifest](deploy/products/kadr.yaml) for the complete working "
                    "registration, including callback URLs, scoped clients and the pricing catalogue."
                )
                + body[end:]
            )
    if code == "fori" and "A deployment can require two distinct administrators" in body:
        a = body.index("A deployment can require two distinct administrators")
        b = body.index("1. Read `GET /v1/agent-actions/", a)
        body = (
            body[:a]
            + (
                "Apply migrations through `0013` to the API before using the updated manager. "
                + terms_view(code)
                + " The `FORI_AGENT_APPROVALS_REQUIRED` setting controls the "
                "baseline for other requests held locally. Setting it to `2` adds a second vote for "
                "those requests as well. Keep the API replicas consistent and resolve or expire "
                "pending decisions before rolling back. See [ADR 0019](docs/adr/0019-agent-actions-decided-by-resana-policy.md).\n\n"
            )
            + body[b:]
        )
        body = re.sub(r"\nدر حالت دو تأیید،.*?(?=\n## )", "\n", body, flags=re.DOTALL)
    body = re.sub(r"\n{3,}", "\n\n", body)
    return body.strip()


def startup(data: dict) -> str:
    ops = data["ops"]
    run = data["run"].splitlines()
    preparation = [line for line in ops["prepareCommand"].splitlines() if line not in run]
    # Compose service discovery needs the same exported port overrides as startup.
    exports = [line for line in run if line.startswith("export ")]
    launch = [line for line in run if line not in exports]
    return snippet("\n".join(["set -eu", *preparation, *exports, *launch]))


def resource_table(data: dict, lang: str = "en") -> str:
    fa = lang == "fa"
    rows = []
    for item in data["ops"]["resources"].values():
        initial = item["replicas"]
        rows.append(
            (
                fmt(item["key"]),
                ("بله" if fa else "Yes") if item["enabled"] else ("خیر" if fa else "No"),
                initial if initial is not None else "—",
                item["cpu"] or "—",
                item["memory"] or "—",
                f"{item['controller']} {item['minimum']}–{item['maximum']}"
                if item["scaling"]
                else ("خاموش" if fa else "Off"),
            )
        )
    return table(
        ["کلید تنظیم", "فعال", "نمونه", "پردازنده", "حافظه", "مقیاس خودکار"]
        if fa
        else [
            "Chart key",
            "Enabled",
            "Replicas",
            "CPU request",
            "Memory request",
            "Autoscaling",
        ],
        rows,
    )


def capacity_summary(data: dict, *, lang: str = "en", readme: bool = False) -> str:
    chart = data["ops"]["capacity"][data["id"]]
    fa = lang == "fa"
    link = ("docs/" if readme else "../../") + f"explore.html?lang={lang}#kubernetes"
    row = chart["minimum"]
    pod_note = ""
    for unit in data["ops"]["resources"].values():
        if unit.get("containers"):
            listed = names(unit["containers"])
            pod_note = (
                f"در پاد {fmt(unit['key'])}، اعداد مربوط به مجموع کانتینرهای {listed} هستند."
                if fa
                else f"The {fmt(unit['key'])} pod includes the combined requests for {listed}."
            )
    if readme:
        view = " across the suite" if data["id"] == "core" else ""
        return (
            f"At the chart minimum, {row['pods']} application pods request "
            f"{row['milliCPU'] / 1000:g} CPU cores and {row['memoryMiB']:,} MiB of RAM. "
            f"[Compare replica counts{view}]({link}) in the downloaded guide and export the estimate as JSON."
            + (" " + pod_note if pod_note else "")
        )
    profiles = [
        ("single", "یک پاد برای هر جزء فعال" if fa else "One pod per enabled workload"),
        ("minimum", "حداقل چارت" if fa else "Chart minimum"),
        ("maximum", "حداکثر چارت" if fa else "Chart maximum"),
    ]
    entries = []
    for key, label in profiles:
        use = chart[key]
        entries.append((label, use["pods"], use["milliCPU"], use["memoryMiB"]))
    return prose(
        "### محاسبهٔ منابع برنامه" if fa else "### Estimate application requests",
        pod_note,
        table(
            ["سناریو", "پاد", "پردازنده (میلی‌هسته)", "حافظه (میبی‌بایت)"]
            if fa
            else ["Scenario", "Pods", "CPU (millicores)", "Memory (MiB)"],
            entries,
        ),
        (
            f"در [راهنمای تعاملی]({link})، بخش «برآورد منابع برنامه‌ها» را باز کنید. "
            "سناریوی مناسب را انتخاب کنید و خروجی JSON را با تنظیمات محیط خود بسنجید. "
            "حداقل و حداکثر برای اجزای ثابت برابر با تعداد نمونه‌های تعریف‌شده است."
            if fa
            else f"Open **Plan application capacity** in the [interactive guide]({link}). "
            "Choose a scenario and download the JSON estimate. Compare it with your values file. "
            "Fixed workloads keep their configured replica count in both the minimum and maximum."
        ),
        (
            "در راهنمای هسته، محصول‌های فعال را انتخاب کنید تا مجموع درخواست‌های آن‌ها را کنار هم ببینید."
            if fa
            else "In the Core guide, select the products that share a cluster to add up their requests."
        )
        if data["id"] == "core"
        else "",
    )


def reference_link(data: dict) -> str:
    return f"{viewer(data['id'])}/index.html"


def topic_link(row: dict, lang: str, prefix: str) -> str:
    return f"[{cell(row[lang][0])}]({prefix}features.md#topic-{row['id']})"


def paragraph_list(text: str) -> str:
    sentences = re.split(r"(?<=[.!?؟])\s+(?=[A-Z\u0600-\u06ff])", text)
    return "\n".join(f"{i}. {step}" for i, step in enumerate(sentences, 1))


def journey(title: str, link: str, prefix: str = "") -> str:
    from html import escape

    images = prefix + "docs/images/"
    return (
        f'<p align="center">\n<a href="{prefix}{link}">\n'
        "<picture>\n"
        f'  <source media="(prefers-reduced-motion: reduce)" srcset="{images}journey.png">\n'
        f'  <img src="{images}journey.gif" alt="{escape(title)}" width="100%">\n'
        "</picture>\n</a>\n</p>"
    )


DEPLOYMENTS = {
    "docker": ("Docker Compose", "داکر کامپوز"),
    "kubernetes": ("Kubernetes and Helm", "کوبرنتیز و هلم"),
    "ansible": ("Ansible", "انسیبل"),
    "infrastructure": ("OpenTofu and Terraform", "اوپن‌توفو و ترافورم"),
    "vagrant": ("Vagrant", "وگرنت"),
    "flux": ("GitOps with Flux", "گیت‌آپس با فلاکس"),
}


def maintenance(code: str, original: str) -> str:
    """Migrate an old checkout once, retaining repository-root links."""
    body = clean_engineering(code, original)
    if forbidden(body):
        raise ValueError(f"{code} needs English in the development notes")
    return prose(
        f"# Developing {name(code)}",
        "[Product overview](README.md) · [Installation](docs/guide/en/deployment.md) · "
        "[API and tool inventory](docs/guide/en/interfaces.md)",
        body,
    )


BADGE_LINKS = {
    "features": "docs/guide/en/features.md",
    "interfaces": "docs/guide/en/interfaces.md#http-operations",
    "agents": "docs/guide/en/agents.md#registered-workflows",
    "tools": "docs/guide/en/interfaces.md#mcp-tools",
    "kubernetes": "docs/guide/en/deployment.md#deploy-kubernetes",
    "python": "DEVELOPMENT.md",
    "fastapi": "docs/guide/en/interfaces.md",
    "postgres": "docs/architecture/system.json",
    "web": "docs/guide/en/index.md",
    "copilot": "docs/guide/en/agents.md",
    "permissions": "docs/guide/en/agents.md#access-and-effects",
    "docker": "docs/guide/en/deployment.md#deploy-docker",
    "helm": "docs/guide/en/deployment.md#deploy-kubernetes",
    "ansible": "docs/guide/en/deployment.md#deploy-ansible",
    "tofu": "docs/guide/en/deployment.md#deploy-infrastructure",
    "terraform": "deploy/cloud/preview/main.tf",
    "vagrant": "docs/guide/en/deployment.md#deploy-vagrant",
    "flux": "docs/guide/en/deployment.md#deploy-flux",
    "ghcr": "docs/releases.md",
    "signatures": ".github/workflows/release.yml",
}


def badge_row(data: dict, *keys: str, prefix: str = "", center: bool = False) -> str:
    details = badge_data(data)
    chips = []
    for key in keys:
        title, value, _, _ = details[key]
        alt = escape(f"{value} {title}" if value else title, quote=True)
        chips.append(
            f'<a href="{prefix}{BADGE_LINKS[key]}">'
            f'<img src="{prefix}docs/guide/badges/{key}.svg" alt="{alt}" height="28"></a>'
        )
    align = ' align="center"' if center else ""
    return f"<p{align}>\n" + "\n".join(chips) + "\n</p>"


def counters(data: dict, prefix: str = "") -> str:
    return badge_row(
        data, "features", "interfaces", "agents", "tools", "kubernetes", prefix=prefix, center=True
    )


def page_view(shot: str, opening: dict) -> str:
    """Keep each full-size view tied to its task in the English manual."""
    text = opening[shot]
    topic = opening.get("shot_topics", {}).get(shot)
    target = "docs/guide/en/features.md" + (f"#topic-{topic}" if topic else "")
    return prose(f"**[{text}]({target})**", f"![{text}](docs/images/{shot}.png)")


def extra_view(after: str, opening: dict) -> str:
    entry = opening.get("extra_views", {}).get(after)
    if entry is None:
        return ""
    shot = entry["shot"]
    if shot not in opening["shot_topics"]:
        raise ValueError(f"Missing feature link for {shot}")
    return prose(f"### {entry['heading']}", entry["body"], page_view(shot, opening))


def illustration(key: str, title: str, *, main: bool = False) -> str:
    relative = "docs/guide/" if main else "../"
    alt = escape(title, quote=True)
    size = 624 if main else 496
    image = f'<img src="{relative}figures/{filename(key)}" alt="{alt}" width="{size}">'
    return f'<p align="center">{image}</p>'


def chapter_links(fa: bool) -> str:
    return " · ".join(
        f"[{label[fa]}](deployment.md#deploy-{topic})" for topic, label in DEPLOYMENTS.items()
    )


def deployment_topic(key: str, fa: bool, heading: str) -> str:
    return prose(
        f'<a id="deploy-{key}"></a>',
        heading,
        illustration(key, DEPLOYMENTS[key][fa]),
    )


def notice(kind: str, text: str) -> str:
    return "> [!" + kind + "]\n" + "\n".join("> " + line for line in text.splitlines())


def home(code: str, original: str) -> str:
    if forbidden(original):
        raise ValueError(f"{code} needs English in the README")
    d = describe(code)
    nm, ops, book, task = d["name"]["en"], d["ops"], d["book"], flow(d)
    result, detail = EXAMPLES[code][4:6]
    opening = OPENINGS[code]
    chapters = {row["id"] for row in d["chapters"]}
    for shot, topic in opening.get("shot_topics", {}).items():
        if shot not in opening or topic not in chapters:
            raise ValueError(f"Unknown screenshot or chapter for {code}: {shot} → {topic}")
    position = opening.get("workspace_position", "start")
    if position not in {"start", "before_page"} or (
        position == "before_page" and "page" not in opening
    ):
        raise ValueError(f"Invalid workspace position for {code}: {position}")
    workspace = (
        page_view("workspace", opening)
        if "workspace" in opening
        else f"![{nm} workspace in English](docs/images/workspace.png)"
    )
    manual = escape(opening.get("manual_label", "Interactive manual"))
    slug = {"core": "resana-core", "pazira": "pazir"}.get(code, code)
    github = f"https://github.com/resana-ai/{slug}"
    intro = prose(
        f'<p align="center"><img src="{logo(code)}" alt="{nm}" width="64" height="64"></p>',
        f'<h1 align="center">{nm}</h1>',
        f'<p align="center"><strong>{escape(opening["title"])}</strong></p>',
        opening["intro"],
        counters(d),
        badge_row(d, "python", "fastapi", "postgres", "web", center=True),
        '<p align="center">\n'
        '<a href="docs/guide/en/index.md">Start here</a> · '
        '<a href="docs/guide/en/features.md">Features</a> · '
        '<a href="docs/guide/en/agents.md">AI agents</a> · '
        '<a href="docs/guide/en/deployment.md#deploy-kubernetes">Kubernetes</a> · '
        '<a href="docs/guide/en/deployment.md#deploy-infrastructure">OpenTofu &amp; Terraform</a> · '
        '<a href="docs/guide/en/interfaces.md">API and MCP</a> · '
        f'<a href="docs/explore.html">{manual}</a>\n</p>',
        journey(
            f"{nm} workflow. " + " → ".join(row["en"][0] for row in d["tour"]),
            "docs/guide/en/features.md",
        ),
        " · ".join(
            f"**{i}** " + topic_link(row, "en", "docs/guide/en/")
            for i, row in enumerate(d["tour"], 1)
        ),
        f"### Inside {nm}",
        book["hook"][0] + " " + d["summary"]["en"],
        f"[![{nm} home in dark mode](docs/images/resana-dark.png)](docs/guide/en/index.md)",
        "## Start with a real task",
        f"### {SCENARIOS[code][0]}",
        book["example"][0],
        workspace if position == "start" else "",
        "### Follow the workflow",
        illustration("guide/" + d["tour"][0]["id"], d["tour"][0]["en"][0], main=True),
        table(
            ["Step", "Guide", "How to check your work"],
            [
                (str(i), topic_link(r, "en", "docs/guide/en/"), CHECKS[code][r["id"]])
                for i, r in enumerate(d["tour"], 1)
            ],
        ),
        page_view("workflow", opening),
        notice("TIP", f"**{result}.** {detail}"),
        terms_view(code),
        page_view("detail", opening),
        extra_view("detail", opening),
        f"### {opening['heading']}" if "page" in opening else "",
        opening.get("advice", ""),
        workspace if position == "before_page" else "",
        page_view("page", opening) if "page" in opening else "",
        extra_view("page", opening),
        "## AI agents and human review",
        badge_row(d, "copilot", "permissions"),
        "Open Copilot in the relevant account. Try this request against a record you can inspect.",
        illustration("ai", f"Request, assistant and review in {nm}", main=True),
        notice("NOTE", book["prompt"][0]),
        f"Choose **{task['title']['en']}** in the workflow guide. "
        f"The registered agent is {fmt(task['agent'])}. "
        + (
            "This workflow can request model output. "
            if task.get("model")
            else "This sequence uses registered tools. "
        )
        + book["checkpoint"][0],
        "<details>\n<summary>Trace the agent’s tool calls</summary>",
        sequence_graph(d),
        "</details>",
        notice(
            "IMPORTANT",
            "Check the active account and workspace before confirming a proposal. "
            "If a tool stops at a permission or approval step, inspect the saved record before retrying.",
        ),
        f"[![The {nm} AI guide and example request](docs/images/assistant-guide.png)](docs/guide/en/agents.md)",
        notice("CAUTION", SCENARIOS[code][1]),
        extra_view("assistant", opening),
        page_view("context", opening) if "context" in opening else "",
        "## System design",
        d["data"][0] + " " + book["connect"][0],
        f"[![{nm} system architecture, components and data flow](docs/images/system-design.png)](docs/images/system-design.svg)",
        "Open the [architecture explorer](docs/architecture/explore.html) in your checkout. "
        "Select a service to follow the request, trace a Copilot review or change replica counts "
        "to see how Kubernetes resource requests change.",
        "[Open the vector diagram](docs/images/system-design.svg) · "
        "[Diagram source](docs/architecture/system.py) · "
        "[Components and data paths](docs/architecture/system.json) · "
        "[Rendering instructions](docs/architecture/render.md)",
        (
            "[![Core and the 17 Resana products](docs/images/ecosystem.png)](docs/images/ecosystem.svg)\n\n"
            "[Explore the products](docs/guide/en/products.md) · "
            "[Rebuild the platform map](docs/architecture/ecosystem.py)"
        )
        if code == "core"
        else "",
        "<details>\n<summary>Trace an individual request</summary>",
        system_graph(d),
        "</details>",
        f"**{len(d['api']):,} documented HTTP operations** · **{len(d['tools']):,} MCP tools** · "
        f"**{len(d['flows'])} guided workflows** · **{len(d['chapters'])} feature guides**",
        f"Use the [interface inventory](docs/guide/en/interfaces.md) to identify the operation and its product. "
        f"The [interactive reference]({reference_link(d)}) includes the exported request and response definitions. "
        "A registered tool still needs the relevant user's access and an enabled product.",
        "## Install with Docker",
        badge_row(d, "docker"),
        "Run these commands in a checkout of this repository with Docker, Compose v2 and Make available. "
        + ops["prepare"][0],
        startup(d),
        f"Open [the development site](http://localhost:{d['port']}). "
        f"Reserve the published host ports {names(d['host_ports'])} when running the complete development stack. "
        "Use the same Compose project when reading the logs.",
        snippet(ops["inspect"]),
        "[Deployment guide](docs/guide/en/deployment.md) · [First workflow](docs/guide/en/features.md) · [Developer setup](DEVELOPMENT.md)",
        "## Kubernetes and Helm",
        badge_row(d, "helm"),
        illustration(
            "kubernetes", f"{nm} Helm chart and {len(ops['components'])} workloads", main=True
        ),
        f"The [{ops['chart']} chart](deploy/helm/{ops['chart']}/Chart.yaml) describes "
        f"{len(ops['components'])} application components. Inspect its "
        f"[values](deploy/helm/{ops['chart']}/values.yaml) and render a preview before selecting an environment.",
        snippet(ops["render"]),
        resource_table(d),
        capacity_summary(d, readme=True),
        "The table shows requests per replica and the chart’s autoscaling range. A dash means the value "
        "is unspecified. KEDA workloads require its operator and event sources.",
        notice(
            "WARNING",
            "Allow capacity for data services, system pods and overlapping replicas during a rollout. "
            "Keep cluster credentials and production values out of the checkout.",
        ),
        ops["observe"][0],
        "## Ansible release checks",
        badge_row(d, "ansible"),
        "Use [the release playbook](deploy/ansible/release.yml) from the product checkout. "
        "The initial check leaves the cluster unchanged. Prepare an absolute, private values file for your target environment.",
        snippet(ops["install"] + "\n" + ops["check"]),
        "[Review values, rollout and recovery](docs/guide/en/deployment.md) before enabling an install. "
        "Choose a single owner for a release. Check the existing state before switching tools.",
        "## OpenTofu, Terraform and GitOps",
        badge_row(d, "tofu", "terraform", "vagrant", "flux"),
        illustration("infrastructure", "OpenTofu, Helm and Terraform", main=True),
        f"Compare a local render of the {ops['chart']} chart with the Helm provider. "
        "Install Python 3.10+, Helm 3 and one of the two supported engines. "
        "Pick one command and set the preview Kubernetes version to match your target.",
        snippet(
            ops["cloud"]["engines"]["tofu"]["preview"]
            + "\n"
            + ops["cloud"]["engines"]["terraform"]["preview"]
        ),
        f"The sample chart renders **{ops['cloud']['baseline']['total']} Kubernetes objects** without test hooks. "
        "Open the [OpenTofu guide](docs/explore.html?lang=en&engine=tofu#infrastructure) or "
        "[Terraform guide](docs/explore.html?lang=en&engine=terraform#infrastructure) in the checkout "
        "to compare the JSON counts, then review the plan with the release owner.",
        table(
            ["Path", "What it does"],
            [
                (
                    "[OpenTofu and Terraform](deploy/cloud/preview/main.tf)",
                    "Compare resources by kind with a provider plan. The preview has no writable release.",
                ),
                (
                    "[Remote state](deploy/cloud/release/main.tf)",
                    "Prepare a separate stage, review the Kubernetes namespace and lock state before applying a plan.",
                ),
                (
                    "[Vagrant lab](deploy/cloud/Vagrantfile)",
                    "Package the chart at HEAD. Compare both engines in an isolated Ubuntu or Debian guest.",
                ),
                (
                    "[Flux GitOps](deploy/cloud/run.py)",
                    "Generate a suspended HelmRelease for a reviewed Git source and a namespace-scoped values Secret.",
                ),
            ],
        ),
        "### Verify a release from GitHub and GHCR",
        badge_row(d, "ghcr", "signatures"),
        f"[Download the release package]({github}/releases) · "
        "[Browse GitHub Packages](https://github.com/orgs/resana-ai/packages)",
        f"Before rolling out {nm}, match the signed container images to the Helm chart and Git commit. "
        "The [release guide](docs/releases.md) lists the image paths, checksums and verification commands.",
        "[Follow the release, VM and GitOps instructions](docs/guide/en/deployment.md) · "
        "[Explore the interactive guide](docs/explore.html#infrastructure)",
        "## Explore the guides",
        f"[![{nm} interactive manual in dark mode](docs/images/manual-dark.png)](docs/explore.html)",
        "Open `docs/explore.html` from the checkout in your browser. Select a numbered part of the illustration, "
        "search for a feature with **Ctrl+K** and follow its links to the relevant API and agent tools. "
        "The Markdown editions work directly in the repository.",
        "[English guides](docs/guide/en/index.md) · [Workflow steps](docs/guide/en/agents.md) · [API inventory](docs/guide/en/interfaces.md)",
        (
            "[All 17 products and Core](docs/guide/en/products.md) · "
            "[Download the offline guides](docs/Resana-guides.zip) · "
            "[Production permission decisions](docs/production-access.md)"
        )
        if code == "core"
        else "",
        "[Docker Compose](docs/guide/en/deployment.md#deploy-docker) · "
        "[Helm](docs/guide/en/deployment.md#deploy-kubernetes) · "
        "[Ansible](docs/guide/en/deployment.md#deploy-ansible) · "
        "[OpenTofu and Terraform](docs/guide/en/deployment.md#deploy-infrastructure) · "
        "[Vagrant](docs/guide/en/deployment.md#deploy-vagrant) · "
        "[Flux](docs/guide/en/deployment.md#deploy-flux)",
    )
    non_english = [line[:112] for line in intro.splitlines() if ENGLISH.search(line)]
    if non_english or forbidden(intro) or LOCALIZED.search(intro):
        raise ValueError(f"{code} needs English in the README: {non_english[:4]}")
    return intro


def intro(d: dict, lang: str) -> str:
    fa = lang == "fa"
    logo_path = "../../../" + logo(d["id"])
    illustration = "guide-fa" if fa else "manual-dark"
    product = d["name"][lang]
    b = d["book"]
    subject = b["hook"][fa]
    tour = [topic_link(r, lang, "") for r in d["tour"]]
    related = " · ".join(name(peer, lang) for peer in b["peers"])
    return prose(
        f'<img src="{logo_path}" alt="{product}" width="56" height="56">',
        "## " + subject,
        d["summary"][lang],
        f"![{product}](../../images/{illustration}.png)",
        "## از اینجا شروع کنید" if fa else "## A first task",
        b["example"][fa],
        "\n".join(f"{i}. {step}" for i, step in enumerate(tour, 1)),
        b["checkpoint"][fa],
        "## کار با دستیار" if fa else "## Ask the assistant",
        "> " + b["prompt"][fa],
        (
            "[مراحل اجرای کار را ببینید](agents.md) و شواهد را با پروندهٔ اصلی مقایسه کنید. "
            "درخواست باز را می‌توانید در حسابی که مجوز تصمیم دارد بررسی کنید."
            if fa
            else "[Trace the workflow](agents.md) and compare the evidence with the original record. "
            "Use the account with the required authority to decide a pending request."
        ),
        "## ارتباط با محصولات دیگر" if fa else "## Related products",
        f"**{related}**",
        b["connect"][fa],
        d["data"][fa],
        ("[راهنمای همهٔ محصولات](products.md)" if fa else "[All product guides](products.md)")
        if d["id"] == "core"
        else "",
        "## نصب و انتشار" if fa else "## Installation and releases",
        chapter_links(fa),
        "## راهنمای تعاملی" if fa else "## Interactive reader",
        (
            "در نسخهٔ دریافت‌شدهٔ مخزن، [راهنمای تعاملی](../../explore.html?lang=fa) را در مرورگر باز کنید. "
            "با کلیدهای `Ctrl+K` جست‌وجو کنید. از منوی کناری به صفحهٔ هر قابلیت بروید. "
            "زبان صفحه و حالت روشن یا تاریک را از نوار بالا انتخاب کنید."
            if fa
            else "Open [the interactive reader](../../explore.html?lang=en) in a browser from a checkout. "
            "Press **Ctrl+K** to find a task. Use the numbered illustration to follow an example or choose "
            "an individual feature from the sidebar. The header changes the language and theme."
        ),
        "[بازگشت به مخزن](../../../README.md)"
        if fa
        else "[Back to the repository](../../../README.md)",
    )


def case_references(d: dict, lang: str, scenario: dict) -> str:
    """Link directly from the chapter to the operation in its own checkout."""
    kinds = {tool: effect for effect, tool, _ in d["tools"]}
    url = "../../../" + reference_link(d)
    links = []

    def link(mode: str, item: str, label: str) -> str:
        query = urlencode({"lang": lang, "product": d["id"], "section": mode, "item": item})
        return f"- [{fmt(label)}]({url}?{query})"

    for route in scenario["api"]:
        verb, path = route.split(" ", 1)
        links.append(link("api", f"{verb.lower()} {path}", route))
    links.extend(link("tools", f"{kinds[name]} {name}", name) for name in scenario["tools"])
    if not links:
        return ""
    title = (
        "### رابط‌ها و ابزارهای این کار" if lang == "fa" else "### Related API operations and tools"
    )
    return prose(title, "\n".join(links))


def features(d: dict, lang: str) -> str:
    fa = lang == "fa"
    records = d["chapters"]
    parts = [
        d["book"]["example"][fa],
        illustration(
            "features",
            "آغاز کار و راهنماها" if fa else "First task, feature index and AI assistant",
        ),
        table(
            ["راهنما", "پیش از شروع"] if fa else ["Guide", "Before you start"],
            [(topic_link(row, lang, ""), row[lang][1]) for row in records],
        ),
        f"![{d['name'][lang]}](../../images/workspace.png)",
        d["data"][fa],
    ]
    for row in records:
        title, before, steps, result = row[lang]
        parts.extend(
            [
                f'<a id="topic-{row["id"]}"></a>',
                f"## {title}",
                illustration("guide/" + row["id"], title),
                before,
                "### مراحل انجام" if fa else "### Steps",
                paragraph_list(steps),
                *(
                    [f"![{title}](../../images/preparation.png)"]
                    if d["id"] == "sohbat" and row["id"] == "room-preparation"
                    else []
                ),
                "### نمونهٔ عملی" if fa else "### Worked example",
                row["case"]["example"][fa],
                row["case"]["check"][fa],
                "### بررسی نتیجه" if fa else "### Check the result",
                result,
                ("> **نکتهٔ کاربردی**\n>\n> " if fa else "> **Field note**\n>\n> ") + row["tip"][fa],
                case_references(d, lang, row["case"]),
                (
                    f"[{'صفحهٔ تعاملی' if fa else 'Interactive chapter'}]"
                    f"(../../explore.html?lang={lang}#guide/{row['id']}) · "
                    f"[{'همهٔ قابلیت‌ها' if fa else 'All features'}](features.md)"
                ),
            ]
        )
    return prose(*parts)


def agents(d: dict, lang: str) -> str:
    fa = lang == "fa"
    b = d["book"]
    selected = flow(d)
    code = d["id"]
    op = d["ops"]
    parts = [
        b["example"][fa],
        illustration("ai", "درخواست، اجرا و بررسی" if fa else "Request, assistant and review"),
        "## درخواست نمونه" if fa else "## Try this request",
        "> " + b["prompt"][fa],
        (
            "در دستیار رسانا، حساب، محصول و فضای کاری را روی صفحه بررسی کنید. "
            "برای اولین اجرا از پرونده‌ای استفاده کنید که خودتان بتوانید نتیجه‌اش را بررسی کنید. "
            "اگر دستیار به بیش از یک پرونده رسید، شناسهٔ همان مورد را انتخاب کنید."
            if fa
            else "Open Copilot and check the active account, product and workspace. Choose a record you can "
            "inspect yourself. If several records match, identify the intended one before continuing."
        ),
        f"![{d['name'][lang]}](../../images/assistant-guide.png)",
        "## " + selected["title"][lang],
        sequence_graph(d),
        (
            "نمودار ترتیب ابزارهای گردش کار را نشان می‌دهد. انتخاب آزاد ابزار با مدل ممکن است "
            "مسیر دیگری طی کند. پیش‌نیاز و ورودی هر مرحله را پایین بخوانید."
            if fa
            else "The diagram follows the published workflow definition. A free-form model request can choose a "
            "different route. Read the inputs and tool order below before starting."
        ),
        b["checkpoint"][fa],
        EXAMPLES[code][6 if fa else 5],
        "## گردش‌های کار ثبت‌شده" if fa else "## Registered workflows",
    ]
    for task in d["flows"]:
        method = (
            ("با مدل" if fa else "Model-assisted")
            if task.get("model")
            else ("توالی ابزارها" if fa else "Tool sequence")
        )
        inputs = names(task.get("inputs", []))
        parts.extend(
            [
                f"### {task['title'][lang]}",
                f"{fmt(task['id'])} · {fmt(task['agent'])} · {method}",
                ("**ورودی‌ها** " if fa else "**Inputs** ") + inputs,
                "\n".join(f"{n}. {fmt(tool)}" for n, tool in enumerate(task["steps"], 1)),
            ]
        )
    classes = Counter(t[0] for t in d["tools"])
    parts.extend(
        [
            "## دسترسی و دامنهٔ کار" if fa else "## Access and effects",
            illustration(
                "access", "رضایت و دسترسی‌ها" if fa else "Consent, scopes and restrictions"
            ),
            (
                "فهرست زیر ابزارهای ثبت‌شده را نشان می‌دهد. آنچه دستیار این حساب می‌بیند به نصب محصول، "
                "رضایت کاربر، مجوز عامل و نقش کاربر بستگی دارد. اجازهٔ کار در محصول لزوماً مجوز اجرای آن توسط دستیار نیست."
                if fa
                else "The list below describes registered tools. Product installation, consent, delegated scopes "
                "and the current role determine what a particular assistant can use. Direct product access "
                "and assistant access are checked separately."
            ),
            " · ".join(f"{fmt(cls)} × {count}" for cls, count in sorted(classes.items())),
            (
                "برای درخواست تغییر، پیش از تصمیم‌گیری مقصد، متن، فرد یا پرونده و اثر کار را با اصل پرونده تطبیق دهید. "
                "اگر داده تغییر کرده است، پیشنهاد قدیمی را رد کنید. پس از تأیید، نتیجه را در محصول باز کنید. "
                "برای کار بیرونی رسید مستقل ارسال یا پذیرش را نگه دارید."
                if fa
                else "For a proposed change, compare the destination, contents, subject and effect with the source. "
                "Decline a stale proposal. After approval, open the resulting record in the product. "
                "For external actions, check the separate delivery or acceptance receipt."
            ),
            "[فهرست رابط‌ها و مجوزها](interfaces.md)"
            if fa
            else "[Interface and permission inventory](interfaces.md)",
            "## اتصال مدل در هسته" if fa else "## Connect a model in Core",
            (
                "مسیر مدل را در سرویس هسته تنظیم کنید. کلید را با سازوکار مدیریت اسرار به فرایند سرور بدهید. "
                "آن را وارد مرورگر، مخزن، تصویر یا گزارش نکنید. دسترسی به مدل‌های رایگان تابع ظرفیت و فهرست ارائه‌دهنده است."
                if fa
                else "Configure inference on the Core service. Supply the credential through the server's secret manager. "
                "Keep it out of the browser, repository, image and logs. Free routes depend on provider capacity "
                "and the models currently in its catalogue."
            ),
            snippet(
                "CORE_AI_FREE_MODELS_ONLY=true\nCORE_AI_OPENROUTER_DATA_COLLECTION=deny\nCORE_AI_TRACE_CONTENT=false",
                "dotenv",
            ),
            (
                "برای OpenRouter، مقدار `CORE_AI_OPENROUTER_API_KEY` را در سمت سرور تنظیم کنید. "
                "با یک پروندهٔ آزمایشی، مسیر انتخاب‌شده، مصرف ثبت‌شده، هزینه، نتیجه و شناسهٔ اجرا را بررسی کنید. "
                "یک گردش کار بدون مدل هم می‌تواند موفق باشد. برای اثبات اجرای مدل، سابقهٔ همان فراخوانی لازم است."
                if fa
                else "For OpenRouter, provide `CORE_AI_OPENROUTER_API_KEY` on the server. Use a synthetic record "
                "and inspect the selected route, usage, cost, result and run identifier. A guided workflow may "
                "complete entirely through tools. Look for the actual inference receipt to confirm a model call."
            ),
            "## وقتی کار متوقف می‌شود" if fa else "## When a run stops",
            table(
                ["نشانه", "کار بعدی"] if fa else ["Symptom", "Next check"],
                [
                    (
                        "ابزار پیدا نمی‌شود",
                        "نصب محصول، حساب، دامنهٔ دسترسی و رضایت را بررسی کنید.",
                    ),
                    (
                        "در انتظار تأیید",
                        "نسخه، اختیار تصمیم و تعداد رأی‌های لازم را ببینید.",
                    ),
                    (
                        "پاسخ مدل ناقص است",
                        "پیش‌نویس اصلی را نگه دارید. علت توقف و ظرفیت مسیر را بررسی کنید.",
                    ),
                    (
                        "وضعیت نامشخص پس از تلاش مجدد",
                        "ابتدا تاریخچهٔ اجرا و پروندهٔ مقصد را بخوانید تا عملیات تکراری نشود.",
                    ),
                ]
                if fa
                else [
                    (
                        "Tool unavailable",
                        "Check installation, account, scope and consent in that order.",
                    ),
                    (
                        "Waiting for a decision",
                        "Inspect the revision, the eligible reviewer and required votes.",
                    ),
                    (
                        "Incomplete model response",
                        "Keep the original draft. Inspect the finish reason and route capacity.",
                    ),
                    (
                        "Unknown outcome after retry",
                        "Read the run history and target record before submitting another change.",
                    ),
                ],
            ),
            op["observe"][fa],
        ]
    )
    return prose(*parts)


def interfaces(d: dict, lang: str) -> str:
    fa = lang == "fa"
    rows = []
    yes, no = ("بله", "خیر") if fa else ("Yes", "No")
    for rule in rules(d):
        caption = rule.get("description") or {}
        desc = caption.get(lang) if isinstance(caption, dict) else str(caption)
        rows.append(
            [
                fmt(rule["name"]),
                desc or "—",
                yes if rule.get("agent") else "—",
                yes if rule.get("staff_only") else "—",
            ]
        )

    def link(text: str, slug: str) -> str:
        return f"[{text}](../../explore.html?lang={lang}#{slug})"

    return prose(
        d["book"]["connect"][fa],
        illustration(
            "connections", "اتصال و تبادل رویداد" if fa else "Service handoff and event delivery"
        ),
        (
            "برای هر درخواست از نشانی سرویس همان محیط و توکن مختص مخاطب آن استفاده کنید. "
            "الگوی مسیر را با شناسهٔ پروندهٔ مجاز پر کنید. روش، پارامترها و پاسخ را در مرجع تعاملی بخوانید."
            if fa
            else "Use the service base URL and audience-bound token for the target environment. "
            "Substitute identifiers from an authorized record. Inspect parameters, request fields and "
            "response types in the interactive reference before sending a request."
        ),
        f"[{'مرجع تعاملی' if fa else 'Interactive reference'}](../../../{reference_link(d)}) · "
        + link("اتصال‌ها" if fa else "Connections", "connections")
        + " · "
        + link("فیلتر ابزارها" if fa else "Filter tools", "tools"),
        "## دامنه‌های دسترسی" if fa else "## Declared scopes",
        (
            "خط تیره یعنی این ویژگی در شرح عمومی آن دامنه ثبت نشده است. مجوز مؤثر را در نشست جاری بررسی کنید."
            if fa
            else "A dash means the public entry does not assert that flag. Verify effective permissions for the current session."
        ),
        table(
            ["دامنه", "کاربرد", "دستیار", "فقط کارکنان"]
            if fa
            else ["Scope", "Purpose", "Assistant", "Staff only"],
            rows,
        ),
        "## ابزارهای MCP" if fa else "## MCP tools",
        illustration("tools", "گردش کار و ابزارها" if fa else "Workflow, tools and verification"),
        (
            "ردیف‌ها کلاس هر ابزار را نشان می‌دهند. برای هر تغییر ابتدا سیاست همان ابزار و مراحل تأیید را بخوانید."
            if fa
            else "Each row names a tool and its declared class. Read the tool policy and approval steps before a change."
        ),
        table(
            ["ابزار", "نوع", "نیاز به فعال‌سازی در مرجع"]
            if fa
            else ["Tool", "Class", "Activation indicated in the reference"],
            [
                (fmt(tool), fmt(kind), yes if activation else no)
                for kind, tool, activation in sorted(d["tools"])
            ],
        ),
        "## رویدادها" if fa else "## Events",
        table(
            ["مسیر", "نام‌های ثبت‌شده"] if fa else ["Direction", "Published contract names"],
            [
                ("انتشار" if fa else "Publishes", names(d["publishes"])),
                ("مصرف" if fa else "Consumes", names(d["consumes"])),
                ("وب‌هوک" if fa else "Webhooks", names(d["webhooks"])),
            ],
        ),
        (
            "پیش از تکرار تحویل، شناسهٔ رویداد و وضعیت مقصد را با هم ببینید. "
            "مشخصات یک رویداد به معنای وجود اتصال فعال در محیط شما نیست."
            if fa
            else "Match the event identifier to the receiving record before replaying a delivery. "
            "Confirm the connection separately for this installation."
        ),
        "## عملیات HTTP" if fa else "## HTTP operations",
        table(
            ["روش", "مسیر", "عنوان در قرارداد"] if fa else ["Method", "Path", "Operation"],
            [
                (fmt(method), fmt(path), caption or "—")
                for method, path, caption in sorted(d["api"], key=lambda it: (it[1], it[0]))
            ],
        ),
    )


def preview_inventory(op: dict, fa: bool, manual: str) -> str:
    base = op["cloud"]["baseline"]
    total = base["total"]
    version = fmt(base["kube_version"])
    kinds = [(fmt(kind), count) for kind, count in sorted(base["kinds"].items())]
    return prose(
        "### مقایسهٔ نتیجه با راهنما" if fa else "### Compare your result with the guide",
        (
            f"نسخهٔ {version} کوبرنتیز با مقادیر نمونه برای چارت {fmt(base['chart'])} "
            f"در مجموع {total} منبع می‌سازد. هر ابزار باید همین تعداد از هر نوع را در خروجی JSON نشان دهد. "
            "فقط همان خط خروجی را در بخش مقایسهٔ راهنمای تعاملی وارد کنید. "
            "مقادیر سفارشی می‌توانند این تعداد را تغییر دهند. یکسان بودن تعداد، آمادگی اجرا را تضمین نمی‌کند."
            if fa
            else f"With the sample values and Kubernetes {version}, the {fmt(base['chart'])} chart renders "
            f"{total} objects. Each preview prints one JSON line. Paste only that line in the guide to compare "
            "counts in your browser. Keep values files, credentials and the actual plan out of the form. "
            "Different settings can change these counts. A match says nothing about workload health."
        ),
        (
            f"[مقایسه با اوپن‌توفو]({manual}&engine=tofu#infrastructure) · "
            f"[مقایسه با ترافورم]({manual}&engine=terraform#infrastructure)"
            if fa
            else f"[Compare with OpenTofu]({manual}&engine=tofu#infrastructure) · "
            f"[Compare with Terraform]({manual}&engine=terraform#infrastructure)"
        ),
        table(["نوع منبع", "تعداد"] if fa else ["Kubernetes kind", "Objects"], kinds),
        (
            "اگر مقدارها یکسان نیستند، نسخهٔ کوبرنتیز و تغییرات چارت را مقایسه کنید. "
            "برای مقایسه با هلم، گزینه‌های `--include-crds --skip-tests` را به کار ببرید. "
            "در صورت خطای دریافت افزونه، دسترسی به رجیستری یا آینهٔ تأییدشده را بررسی کنید. "
            "قبل از هر تغییر، مالک انتشار و نسخهٔ پشتیبان وضعیت را مشخص کنید."
            if fa
            else "If counts differ, compare chart revisions, workload switches and the target Kubernetes version. "
            "Use `--include-crds --skip-tests` when comparing with Helm. If initialization fails, check registry "
            "access or your provider mirror before touching the lock file. Identify the current release owner and "
            "the state backup before making changes."
        ),
        "### انتخاب مقصد و نگهداری وضعیت" if fa else "### Choose the target and store state",
    )


def cloud_operations(op: dict, fa: bool) -> str:
    cloud = op["cloud"]
    chart = op["chart"]
    ready = [key for key, value in op["resources"].items() if value["enabled"]]
    manual = "../../explore.html?lang=" + ("fa" if fa else "en")
    return prose(
        deployment_topic(
            "infrastructure",
            fa,
            "## مسیر سوم، اوپن‌توفو یا ترافورم" if fa else "## Option C · OpenTofu or Terraform",
        ),
        (
            f"[آزمایش تعاملی]({manual}#infrastructure) · "
            "[برنامهٔ پیش‌نمایش](../../../deploy/cloud/preview/main.tf) · "
            "[برنامهٔ انتشار](../../../deploy/cloud/release/main.tf)"
            if fa
            else f"[Interactive walkthrough]({manual}#infrastructure) · "
            "[Preview root](../../../deploy/cloud/preview/main.tf) · "
            "[Release root](../../../deploy/cloud/release/main.tf)"
        ),
        (
            "با پایتون ۳٫۱۰ یا جدیدتر، هلم ۳ و نسخهٔ ۱٫۱۰ یا بالاتر از شاخهٔ یکِ ابزار انتخابی شروع کنید. "
            "بررسی از ریشهٔ مخزن، چارت را در پوشه‌ای موقت می‌سازد. پیش‌نمایش هر ابزار با خروجی هلم به تفکیک نوع منبع مقایسه می‌شود. "
            "نسخهٔ کوبرنتیز را مطابق مقصد تنظیم کنید. آزمون‌های داخلی هلم در شمارش نیستند. "
            "برای بار اول به مخزن افزونه یا آینهٔ تأییدشده دسترسی داشته باشید."
            if fa
            else "Install Python 3.10 or later, Helm 3 and either engine in the 1.x series from 1.10 onward. "
            "Run a preview from the repository root. It compares Helm with a read-only plan by resource kind, "
            "excluding test hooks. Supply the Kubernetes version you are targeting. First initialization "
            "needs access to the provider registry or a configured mirror. Both provider locks pin version 3.3.0."
        ),
        ("**اجزای فعال پیش‌فرض** " if fa else "**Enabled by default** ") + names(ready),
        snippet(
            cloud["engines"]["tofu"]["preview"] + "\n" + cloud["engines"]["terraform"]["preview"]
        ),
        preview_inventory(op, fa, manual),
        (
            "برای هر نصب فقط یک ابزار را مسئول انتشار کنید. جابه‌جایی میان ابزارها یا تحویل نصب قبلی به ابزار جدید "
            "نیازمند برنامهٔ انتقال و نسخهٔ پشتیبان از وضعیت قبلی است. هر ابزار برای افزونهٔ هلم قفل جدا دارد."
            if fa
            else "Choose one owner for this release. Plan an explicit migration with a state backup before switching "
            "engines or taking over a release managed by Helm, Ansible or Flux. Keep the same backend and default workspace "
            "across revisions. The name of the Helm release is " + fmt(chart) + "."
        ),
        table(
            ["متغیر", "تنظیم پیش از انتشار"] if fa else ["Input", "Choose before staging"],
            [
                (
                    fmt("CONTEXT"),
                    "نام دقیق زمینهٔ کوبرنتیز"
                    if fa
                    else "Exact context from the selected kubeconfig",
                ),
                (
                    fmt("KUBE_CONFIG"),
                    "فایل معتبر اتصال، بیرون مخزن"
                    if fa
                    else "Absolute path to a trusted kubeconfig outside this repository",
                ),
                (
                    fmt("NAMESPACE"),
                    "فضای نام موجود برنامه" if fa else "Existing application namespace",
                ),
                (
                    fmt("STATE_NAMESPACE"),
                    "فضای نام محدود برای وضعیت و قفل"
                    if fa
                    else "Restricted namespace for state Secrets and locking Leases",
                ),
                (
                    fmt("VALUES"),
                    "فایل کامل مقادیر با نسخهٔ تصویرها و ارجاع به سکرت‌ها"
                    if fa
                    else "Private YAML file with pinned images and references to existing Secrets, outside the checkout",
                ),
                (
                    fmt("STAGE"),
                    "مسیر تازه بیرون مخزن با پوشهٔ والد موجود"
                    if fa
                    else "New directory outside the checkout with an existing parent",
                ),
            ],
        ),
        (
            "آماده‌سازی تنظیمات و افزونه را بدون اتصال به خوشه بررسی می‌کند. پرونده‌های محلی، وضعیت و برنامهٔ ذخیره‌شده ممکن است "
            "محرمانه باشند. دسترسی به پوشه و فضای نام را محدود کنید. در اولین دستور متصل، ابزار به محل ذخیرهٔ وضعیت دسترسی دارد. "
            "درخواست‌های منابع، نشانی تصویرها، کارهای تغییر پایگاه داده و حذف‌های احتمالی را بازبینی کنید."
            if fa
            else "Preparation copies the chart and values into a new private stage and validates the configuration with "
            "the backend disabled. Review `target.json`, `state.hcl` and `values.yaml` there. The next block contacts the "
            "cluster for remote state and planning. Check storage, migration jobs, images and any proposed replacement. "
            "Protect the stage and remote state. Both the plan and its text output can contain confidential values."
        ),
        *[
            prose(
                f"### {label}",
                snippet(info["prepare"]),
                "**اتصال به خوشه و بررسی برنامه**" if fa else "**Connect and review the plan**",
                snippet(info["plan"]),
                (
                    "**فقط پس از تأیید.** دستور زیر برنامهٔ ذخیره‌شده را بلافاصله اجرا می‌کند."
                    if fa
                    else "**After approval only.** This command executes the saved plan immediately."
                ),
                snippet(info["apply"]),
            )
            for label, info in (
                ("OpenTofu", cloud["engines"]["tofu"]),
                ("Terraform", cloud["engines"]["terraform"]),
            )
        ],
        (
            "نصب از نام موجود استفاده نمی‌کند مگر آنکه پیش‌تر در همان وضعیت ثبت شده باشد. برای هر عملیات ۱۵ دقیقه انتظار در نظر گرفته شده است. "
            "شکست نصب ممکن است به بازیابی پایگاه داده نیاز داشته باشد."
            if fa
            else "The release disables automatic adoption, waits for jobs, limits history to ten revisions and uses a "
            "15-minute operation timeout. Helm recovery cannot reverse a database migration. Check the product data separately."
        ),
        deployment_topic("vagrant", fa, "## آزمایشگاه وگرنت" if fa else "## Vagrant lab"),
        (
            f"[راهنمای ماشین مجازی]({manual}#vagrant) · [تنظیمات](../../../deploy/cloud/Vagrantfile)"
            if fa
            else f"[Guest walkthrough]({manual}#vagrant) · [Vagrantfile](../../../deploy/cloud/Vagrantfile)"
        ),
        (
            "گیت، پوستهٔ سازگار با POSIX و وگرنت ۲٫۴ لازم است. در هر کادر از ریشهٔ مخزن شروع کنید. "
            "بسته از آخرین ثبت گیت ساخته می‌شود. تغییرهای ثبت‌نشده در ماشین مهمان دیده نمی‌شوند. "
            "پوشهٔ میزبان به مهمان متصل نیست. این آزمایش برای نصب و بررسی دو ابزار است و برنامه را در خوشه اجرا نمی‌کند."
            if fa
            else "Start each block at the repository root with Git, a POSIX shell and Vagrant 2.4. The package uses the committed "
            "chart, preview code and provider locks at HEAD. Inspect the archive and commit before boot. The guest gets no "
            "shared checkout or host kubeconfig. It checks both renderers without starting the application. Allow network "
            "access for the box, tools and provider downloads."
        ),
        snippet(cloud["lab"]),
        ("**یک میزبان را انتخاب کنید.**" if fa else "**Choose one provider.**")
        + " VirtualBox · Ubuntu 24.04 · 2 vCPU · 2 GiB",
        snippet(cloud["boot"]),
        (
            "در لینوکس x86-64 ابزارهای QEMU و qemu-img را نصب کنید. برای شبیه‌سازی نرم‌افزاری در صورت نیاز متغیر `RESANA_LAB_TCG=1` را صادر کنید."
            if fa
            else "For Linux x86-64 with Bash, QEMU and qemu-img, choose the Debian guest. The only forwarded guest port is SSH on host loopback. Export `RESANA_LAB_TCG=1` for slower software emulation if necessary."
        ),
        snippet(cloud["qemu"]),
        (
            "نام چارت و تعداد منابع را در دو خروجی تطبیق دهید. برای تغییر نسخه، بسته را دوباره بسازید "
            "و در پوشهٔ `deploy/cloud` دستور `vagrant up --provision` را اجرا کنید."
            if fa
            else "Check that both inventories identify the same chart and match the inspected workloads. Run the preview again, "
            "then halt the guest. After changing commits, repack and run `vagrant up --provision` from `deploy/cloud`."
        ),
        snippet(cloud["guest"] + "\n" + cloud["halt"]),
        deployment_topic(
            "flux", fa, "## مسیر چهارم، گیت‌آپس با فلاکس" if fa else "## Option D · GitOps with Flux"
        ),
        (
            f"در فضای نام مقصد، مخزن گیت `{chart}`، حساب سرویس `{chart}-release` و سکرت `{chart}-values` "
            f"با کلید `values.yaml` را آماده کنید. [راهنمای فلاکس]({manual}#flux) را برای بررسی نقش‌ها ببینید."
            if fa
            else f"Use Flux with the v2 HelmRelease API. In the target namespace, prepare a GitRepository named `{chart}` "
            f"pointing at this repository, a least-privilege `{chart}-release` service account and a Secret named "
            f"`{chart}-values` with the `values.yaml` key. [Check the handoff]({manual}#flux)."
        ),
        snippet(cloud["flux"]),
        (
            "این خروجی معلق است. پس از بررسی مسیر چارت، نسخه و مجوزها آن را به مخزن انتشار اضافه کنید. "
            "فعال‌سازی با تغییر جداگانهٔ `spec.suspend` به `false` انجام می‌شود. تغییر نسخهٔ گیت می‌تواند به ارتقا منجر شود."
            if fa
            else "The generated resource starts suspended. Review the chart path, source revision, namespace and values. "
            "Add it to your delivery repository. Activate it with a separate reviewed change to `spec.suspend`. "
            "Reconciliation follows Git revisions, even if the chart version has not changed. Compare the source revision "
            "and release conditions before replaying an upgrade."
        ),
        snippet(cloud["inspect"]),
        "[OpenTofu](https://opentofu.org/docs/language/settings/backends/kubernetes/) · "
        "[Terraform](https://developer.hashicorp.com/terraform/language/backend/kubernetes) · "
        "[Vagrant](https://developer.hashicorp.com/vagrant/docs/cli/validate) · "
        "[Flux](https://fluxcd.io/flux/components/helm/helmreleases/)",
    )


def deployment(d: dict, lang: str) -> str:
    fa = lang == "fa"
    op = d["ops"]
    chart = op["chart"]
    prep = op["prepare"][fa]
    entry = f"http://localhost:{d['port']}"
    return prose(
        chapter_links(fa),
        deployment_topic("docker", fa, "## داکر و محیط توسعه" if fa else "## Docker and Compose"),
        (
            "از ریشهٔ مخزن همان محصول شروع کنید. داکر، کامپوز نسخهٔ دو و میک در دسترس باشند. "
            "پوشه‌ای با پایگاه دادهٔ آزمایشی جدا انتخاب کنید. پیش از اتصال چند محصول، پورت‌های مشترک را جابه‌جا کنید "
            "و نشانی بازگشت ورود را با پورت تازه یکسان بگذارید."
            if fa
            else "Start at the product repository root with Docker, Compose v2 and Make. Use an isolated development "
            "database. If two products publish the same port, adjust their host mappings and update the sign-in "
            "callback to match the new origin before connecting them."
        ),
        prep,
        ("**پورت‌های میزبان** " if fa else "**Published host ports** ") + names(d["host_ports"]),
        startup(d),
        (
            f"در مرورگر [{entry}]({entry}) را باز کنید. پس از بالا آمدن سرویس‌ها، در پایانهٔ دیگری وضعیت و لاگ‌ها را ببینید."
            if fa
            else f"Open [{entry}]({entry}). Once the services start, use another shell in the same project to inspect "
            "state and recent logs. Apply the same environment and port overrides in that shell."
        ),
        snippet(
            "\n".join(
                [
                    *filter(lambda s: s.startswith("export "), d["run"].splitlines()),
                    op["config"],
                    op["inspect"],
                ]
            )
        ),
        "### یک مسیر را کامل کنید" if fa else "### Verify a complete path",
        d["book"]["example"][fa],
        d["book"]["checkpoint"][fa],
        op["observe"][fa],
        (
            "برای توقف بدون حذف داده‌ها این دستور را از همان پروژه اجرا کنید."
            if fa
            else "Stop this development project while retaining its volumes."
        ),
        snippet(op["stop"]),
        "## اتصال به هسته" if fa else "## Connect the installation",
        (
            "در هسته، شناسهٔ صادرکننده، آدرس عمومی و نشانی بازگشت برنامه را بررسی کنید. مرورگر باید به آدرس عمومی "
            "برسد و سرویس باید به نشانی داخلی درست وصل شود. مجوز ورود کاربر و دسترسی سرویس را جداگانه آزمایش کنید. "
            "کلیدهای سرور را در مخزن، فایل خروجی راهنما یا بستهٔ مرورگر نگذارید."
            if fa
            else "Check the issuer, public origin and registered browser callback in Core. Resolve the public "
            "address from the browser and the internal service URL from the workload. Exercise sign-in "
            "and service authorization independently. Keep service secrets in the environment’s secret "
            "store and outside browser builds or exported manuals."
        ),
        d["book"]["connect"][fa],
        deployment_topic("kubernetes", fa, "## کوبرنتیز و هلم" if fa else "## Kubernetes and Helm"),
        f"[Chart.yaml](../../../deploy/helm/{chart}/Chart.yaml) · "
        f"[values.yaml](../../../deploy/helm/{chart}/values.yaml) · "
        "[release.yml](../../../deploy/ansible/release.yml)",
        (
            "پیش از نصب، چارت را با مقادیر پیش‌فرض یا نمونهٔ آزمایشی مخزن رندر کنید. "
            "خروجی را مثل فایل خصوصی نگه دارید. این مرحله تنها پیش‌نمایش می‌سازد."
            if fa
            else "Render the chart against the repository defaults or its CI fixture. The preview is private "
            "because a rendered template may contain environment data. This step makes no cluster changes."
        ),
        snippet(op["render"]),
        (
            'فایل پیش‌نمایش را در همان پایانه بررسی و پس از کار با `rm -- "$preview"` حذف کنید. '
            "برای محیط واقعی، مقادیر بازبینی‌شده را به جای تنظیمات آزمایشی بگذارید."
            if fa
            else 'Inspect the preview file and remove it with `rm -- "$preview"` in that shell when done. '
            "Prepare a separate values file for the target environment."
        ),
        "### اجزای این محصول" if fa else "### Workloads in this chart",
        resource_table(d, lang),
        (
            "بازهٔ مقیاس‌دهی حداقل و حداکثر تعداد نمونهٔ تنظیم‌شده را نشان می‌دهد. برای HPA منبع سنجه و برای KEDA "
            "اپراتور و منبع رخداد را بررسی کنید. در محاسبهٔ اولیه فقط اجزای فعال را در نظر بگیرید."
            if fa
            else "Each scaling range shows the configured minimum and maximum. Check the metric source for HPA "
            "and the operator and event source for KEDA. Count only enabled workloads in the baseline."
        ),
        (
            "اعداد، درخواست هر نمونه در فایل تنظیمات هستند. خط تیره یعنی مقدار در این بخش مشخص نشده است. "
            "برای ظرفیت اولیه، تعداد نمونه‌های فعال را در درخواست هر نمونه ضرب کنید. "
            "ظرفیت پایگاه داده، سرویس‌های مشترک، کارهای ارتقا و زمان هم‌پوشانی نسخه‌ها را جداگانه در نظر بگیرید."
            if fa
            else "Requests apply to one replica. A dash indicates a missing value at that chart key. "
            "For a baseline, multiply each enabled component’s request by its replica count. Account "
            "separately for data services, shared infrastructure, migration jobs and overlapping replicas during rollout."
        ),
        capacity_summary(d, lang=lang),
        ("**بخش‌های فایل تنظیمات** " if fa else "**Values sections** ") + names(op["values"]),
        "### آماده‌سازی محیط" if fa else "### Prepare the target",
        (
            "۱. مرجع تصویر هر جزء و نسخهٔ مناسب پایگاه داده را ثبت کنید. نتیجهٔ بازیابی پشتیبان را پیش از مهاجرت بررسی کنید.\n"
            "۲. فضای نام، گواهی، نام میزبان، دسترسی به مخزن تصویر و ارجاع به کلیدهای سرور را با تنظیمات تطبیق دهید.\n"
            "۳. نام محیط را در `CONTEXT`، فضای نام موجود را در `NAMESPACE` و مسیر مطلق فایل تنظیمات را در `VALUES` قرار دهید. "
            "این فایل را وارد گیت نکنید."
            if fa
            else "1. Pin the component images. Record the database revision and verify a restore before migrations.\n"
            "2. Confirm the namespace, hostname, TLS certificate, registry access and secret references.\n"
            "3. Set `CONTEXT` to the intended kubeconfig context, `NAMESPACE` to the existing namespace and "
            "`VALUES` to an absolute path outside version control."
        ),
        snippet(
            'test -n "$CONTEXT" && test -n "$NAMESPACE" && test -f "$VALUES" || exit 1\n'
            'kubectl --context "$CONTEXT" get namespace "$NAMESPACE"\n'
            f'helm lint deploy/helm/{chart} -f "$VALUES"'
        ),
        "### مسیر اول، نصب با هلم" if fa else "### Option A · Install or upgrade with Helm",
        (
            "این فرمان محیط انتخاب‌شده را تغییر می‌دهد. فقط پس از بازبینی خروجی و تعیین راه بازگشت اجرا کنید."
            if fa
            else "This command changes the selected cluster. Run it after a review of the rendered values, "
            "the migration order and the recovery plan."
        ),
        snippet(op["upgrade"]),
        deployment_topic(
            "ansible",
            fa,
            "## مسیر دوم، انتشار با انسیبل"
            if fa
            else "## Option B · Manage the release with Ansible",
        ),
        (
            "در این روش انسیبل همان چارت را نصب می‌کند. از پایتون ۳.۱۳ و یک محیط مجازی تازه استفاده کنید. "
            "در حالت بررسی، پلی‌بوک چارت را موقتاً کپی می‌کند، وابستگی‌های محلی را آماده می‌کند و خروجی را می‌سنجد."
            if fa
            else "Ansible manages the same chart. Use Python 3.13 in a fresh virtual environment. "
            "Check mode stages a private chart copy, prepares local dependencies and validates the render."
        ),
        snippet(op["install"] + "\n" + op["check"]),
        (
            "یک بار دیگر با فایل تنظیمات محیط بررسی کنید. پیش از نصب نتیجه را با نسخهٔ فعلی بسنجید."
            if fa
            else "Repeat check mode with the reviewed environment file. Compare the proposed components with the current release."
        ),
        snippet(op["validate"]),
        (
            "مرحلهٔ بعدی با `resana_apply=true` نصب واقعی انجام می‌دهد. برای همان انتشار، روش اول را دوباره اجرا نکنید."
            if fa
            else "The next step opts into a real release using `resana_apply=true`. Use one release path for this revision."
        ),
        snippet(op["apply"]),
        cloud_operations(op, fa),
        "## بررسی نتیجه و بازگشت" if fa else "## Verify and recover",
        snippet(op["status"]),
        op["observe"][fa],
        (
            "ورود، بازکردن یک پروندهٔ مجاز و یک گردش کار دستیار را با دادهٔ آزمایشی انجام دهید. "
            "اگر انتشار متوقف شد، رویدادها و لاگ کار ناموفق را پیش از تکرار نگه دارید. "
            "بازگردانی نسخهٔ هلم پایگاه داده را به نسخهٔ قبلی برنمی‌گرداند. سازگاری طرح داده را جداگانه بررسی کنید."
            if fa
            else "Sign in, read one permitted record and exercise one assistant workflow with synthetic data. "
            "If rollout stalls, retain the relevant events and job logs before retrying. Helm rollback leaves "
            "database migrations in place. Confirm compatibility with the earlier application before reverting."
        ),
        "[Docker Compose](https://docs.docker.com/compose/) · "
        "[Kubernetes resources](https://kubernetes.io/docs/concepts/configuration/manage-resources-containers/) · "
        "[Helm](https://helm.sh/docs/helm/helm_upgrade/) · "
        "[Ansible](https://docs.ansible.com/projects/ansible/latest/collections/kubernetes/core/helm_module.html)",
    )


def catalogue(lang: str) -> str:
    fa = lang == "fa"
    parts = [
        (
            "این فهرست شامل هسته و ۱۷ محصول است. [بستهٔ کامل](../../Resana-guides.zip) را باز کنید و "
            "`Resana/index.html` را اجرا کنید. جست‌وجو به نام محصول، قابلیت و رابط‌ها دسترسی می‌دهد."
            if fa
            else "Start with the shared platform and follow a record across Hire, Shared and Talent. "
            "Extract the entire [offline package](../../Resana-guides.zip) and open `Resana/index.html`. "
            "From a Core checkout, the product headings below open suite guides in a browser."
        ),
        "## یک پرونده در چند محصول" if fa else "## Follow one record across products",
        (
            "۱. در کادر یک موقعیت تعریف کنید. در معرف منبع معرفی را بررسی کنید یا در فوری رضایت انتقال را ببینید.\n"
            "۲. برای متقاضی واجد شرایط از وقت زمان بگیرید. امتیاز توان و شواهد مصاحبهٔ صحبت را جداگانه بخوانید.\n"
            "۳. پس از تصمیم مسئول، ثبت استخدام را با پروندهٔ تازه در پذیرا تطبیق دهید. برای تصمیم‌های حساس، سابقهٔ تأیید را در هسته ببینید.\n"
            "۴. در سمت کارجو، آگهی ذخیره‌شده در جریان، نسخهٔ رزومه در ویترین و درخواست در جویا متعلق به حساب شخصی هستند."
            if fa
            else "1. Create an opening in Kadr. Inspect a Moaref referral or a consented Fori transfer.\n"
            "2. Coordinate an interview in Vaght. Read Tavan evidence and the Sohbat evaluation separately.\n"
            "3. After the hiring decision, match the selected applicant to the onboarding file in Pazira. "
            "Use the corresponding Core approval record when a workflow needs a decision.\n"
            "4. On the applicant side, saved jobs in Jaryan, résumé versions in Vitrin and drafts in Jooya "
            "belong to the personal account. Employer access stays separate."
        ),
    ]
    for family, fa_name in (
        ("Core", "هسته"),
        ("Hire", "استخدام"),
        ("Shared", "ابزارهای مشترک"),
        ("Talent", "کارجو"),
    ):
        parts.append("## " + (fa_name if fa else family))
        for code, spec in CONFIG.items():
            if spec["group"] != family:
                continue
            item = describe(code)
            url = f"../../../{viewer('core')}/guide-{code}.html?lang={lang}"
            parts.extend(
                [
                    f"### [{name(code, lang)}]({url})",
                    item["book"]["hook"][fa] + " " + item["book"]["connect"][fa],
                    " · ".join(f"[{r[lang][0]}]({url}#guide/{r['id']})" for r in item["tour"]),
                    " · ".join(
                        f"[{label}]({url}#{slug})"
                        for label, slug in zip(
                            [
                                "همهٔ امکانات",
                                "دستیار",
                                "داکر",
                                "کوبرنتیز",
                                "انسیبل",
                                "اوپن‌توفو و ترافورم",
                                "وگرنت",
                                "فلاکس",
                                "رابط‌ها",
                            ]
                            if fa
                            else [
                                "All features",
                                "AI agents",
                                "Docker",
                                "Kubernetes",
                                "Ansible",
                                "OpenTofu and Terraform",
                                "Vagrant",
                                "Flux",
                                "Interfaces",
                            ],
                            (
                                "features",
                                "ai",
                                "docker",
                                "kubernetes",
                                "ansible",
                                "infrastructure",
                                "vagrant",
                                "flux",
                                "connections",
                            ),
                            strict=True,
                        )
                    ),
                ]
            )
    return prose(*parts)


def render_locale(d: dict, section: str, lang: str) -> str:
    code = d["id"]
    labels = dict(zip(SECTIONS, titles(code, lang), strict=True))
    if code == "core":
        labels["products"] = "همهٔ محصولات" if lang == "fa" else "All products"
    nav = " · ".join(
        f"[{label}]({s}.md)" if s != section else f"**{label}**" for s, label in labels.items()
    )
    other = "fa" if lang == "en" else "en"
    switch = f"[{'فارسی' if other == 'fa' else 'English'}](../{other}/{section}.md)"
    reader = {
        "index": intro,
        "features": features,
        "agents": agents,
        "interfaces": interfaces,
        "deployment": deployment,
    }
    main = catalogue(lang) if section == "products" else reader[section](d, lang)
    return prose(
        f"# {d['name'][lang]} · {labels[section]}",
        nav + " · " + switch,
        main,
        nav,
    )


def suite_home() -> str:
    rows = []
    for code in CONFIG:
        d = describe(code)
        repo = repo_name(code)
        path = f"{repo}/docs/guide/en"
        rows.append(
            [
                d["group"],
                f"[{name(code)}]({repo}/README.md)",
                d["book"]["hook"][0],
                f"[{len(d['chapters'])} guides]({path}/features.md) · [AI]({path}/agents.md) · [Kubernetes]({path}/deployment.md)",
            ]
        )
    return prose(
        '<p align="center"><img src="brand/logo/resana-icon.svg" width="92" alt="Resana AI"></p>',
        '<h1 align="center">Resana AI</h1>',
        '<p align="center"><strong>A hiring team can follow every decision. A candidate can see what happens next.</strong></p>',
        counters(describe("core"), "resana-core-temp/"),
        "[Product directory](guides/Resana/index.html) · [Download the offline manuals](Resana-guides.zip) · "
        "[Installation map](docs/products.md) · [Verification status](reports/verification-26/Release-review.html)",
        journey(
            "Resana Core. Publish a job, review evidence and approve a request.",
            "docs/guide/en/features.md",
            "resana-core-temp/",
        ),
        "[Open the product home](resana-core-temp/docs/images/resana-dark.png) · "
        "[View a still illustration](resana-core-temp/docs/images/journey.png)",
        notice(
            "TIP",
            "Open the offline directory and select a product. Each guide has its own AI and deployment chapters.",
        ),
        "## Follow a hiring journey",
        "A candidate finds an opening in Jaryan, reviews their résumé in Vitrin and checks a draft in Jooya. "
        "A recruiter can match the application in Kadr, schedule a time with Vaght and collect interview evidence in Sohbat. "
        "After a hiring decision, Pazira organizes the first week. Core checks identity, access and approvals between products.",
        system_graph(describe("core")),
        "## Core and all 17 products",
        "[![How Core connects all three product families](resana-core-temp/docs/images/ecosystem.png)]"
        "(resana-core-temp/docs/images/ecosystem.svg)",
        "[Explore the architecture](resana-core-temp/docs/architecture/explore.html) · "
        "[Rebuild the platform map](resana-core-temp/docs/architecture/ecosystem.py)",
        table(["Family", "Product", "What you can do", "Learn and operate"], rows),
        "## AI agents and accountable decisions",
        "[![How Resana Core connects identity, approvals and products](resana-core-temp/docs/images/system-design.png)](resana-core-temp/docs/images/system-design.svg)",
        "[Architecture source](resana-core-temp/docs/architecture/system.py) · [How to rebuild it](resana-core-temp/docs/architecture/render.md)",
        "[Explore Core workflows](resana-core-temp/docs/guide/en/agents.md) · "
        "[Review delegated permissions](resana-core-temp/docs/production-access.md) · "
        "[Check the product catalogue](resana-core-temp/docs/guide/en/products.md)",
        "Choose a signed-in workspace and ask for evidence about one job. Compare each returned record with "
        "its source. A proposal can be declined. A successful tool result, an approved action and a delivered "
        "message each have their own evidence.",
        "![How to use a Core workflow](resana-core-temp/docs/images/assistant-guide.png)",
        "## Docker, Kubernetes and Ansible",
        "Start with the [Core deployment guide](resana-core-temp/docs/guide/en/deployment.md) and the product "
        "pages above. Each product has its own Compose project, chart and Ansible playbook. Review callback "
        "URLs and port collisions before sharing an issuer. Check service secrets, migrations and database "
        "recovery before a rollout.",
        "[Estimate application requests](resana-core-temp/docs/explore.html?lang=en#kubernetes) in the "
        "Core guide. Choose individual products or a product family and compare the minimum, maximum "
        "and single-replica scenarios.",
        "## Infrastructure and GitOps",
        "Choose [OpenTofu or Terraform](resana-core-temp/deploy/cloud/preview/main.tf) to compare the "
        "application charts with Helm. Each repository includes provider locks, a separate release configuration, "
        "a [Vagrant lab](resana-core-temp/deploy/cloud/Vagrantfile) and a generator for suspended Flux releases. "
        "Use one release manager for each product and namespace. "
        "[Read the deployment guide](resana-core-temp/docs/guide/en/deployment.md).",
        "## Read offline",
        "Extract [Resana-guides.zip](Resana-guides.zip) and open `Resana/index.html`. "
        "Search the feature list or select a product and follow the numbered illustration.",
        "![Interactive feature directory](resana-core-temp/docs/images/manual-dark.png)",
        "[English directory](resana-core-temp/docs/guide/en/products.md) · "
        "[Design sources](brand/README.md) · [Repository revisions](reports/verification-26/published29.md)",
    )


def generate(workspace: Path, check: bool, include_suite: bool = False) -> None:
    if set(CONFIG) != set(EXAMPLES) or len(CONFIG) != 18:
        raise ValueError("Keep the product descriptions in sync across all 18 repositories")
    files: dict[Path, str] = {}
    products = {code: describe(code) for code in CONFIG}
    drawings = render_guides(list(products.values()))
    for code, data in products.items():
        root = workspace / repo_name(code)
        for group, artifacts in (("figures", drawings[code]), ("badges", badges(data))):
            for image_name, image in artifacts.items():
                files[root / "docs/guide" / group / image_name] = image
        for path in (
            root / logo(code),
            root / "docs/explore.html",
            root / reference_link(data),
        ):
            if not path.is_file():
                raise FileNotFoundError(path)
        readme = root / "README.md"
        original = readme.read_text()
        notes = root / "DEVELOPMENT.md"
        if not notes.is_file():
            if START not in original:
                raise ValueError(f"{code} needs its existing DEVELOPMENT.md")
            files[notes] = maintenance(code, original)
        files[readme] = home(code, original)
        pages = SECTIONS + (("products",) if code == "core" else ())
        for lang in LANGUAGES:
            for page in pages:
                files[root / "docs/guide" / lang / (page + ".md")] = render_locale(data, page, lang)
    if include_suite:
        files[workspace / "README.md"] = suite_home()
    changed = [
        file for file, body in files.items() if not file.is_file() or file.read_text() != body
    ]
    if check and changed:
        raise ValueError(f"Rebuild repository pages. First change in {changed[0]}")
    for path in changed:
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_text(files[path])
    print(f"{len(files)} documents · {len(changed)} updated")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workspace", type=Path)
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--suite", action="store_true")
    opts = parser.parse_args()
    generate(opts.workspace.resolve(), opts.check, opts.suite)
