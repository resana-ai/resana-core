# Resana Core · Create an account

[README](../README.md) · [Interactive guide](explore.html) · [API and tools](../src/resana_core/web/static/reference/index.html) · [Agent permissions](agent-actions.md)

Sign in once, open the right workspace and decide what an assistant can do across 17 Resana products.

> **راهنمای فارسی**
> با یک حساب وارد شوید، فضای کاری را انتخاب کنید و درخواست‌های دستیار را پیش از اجرا بررسی کنید. فایل [راهنمای تعاملی](explore.html) را از پوشهٔ پروژه در مرورگر باز کنید و «فارسی» را انتخاب کنید.

## Install for development

Use a disposable development environment with Docker Compose v2, Make and OpenSSL. Run the commands in the Core repository. Check that port 8080 is available for the public issuer, 8025 for the local mailbox, 5432 for PostgreSQL, 6379 for Valkey and 19092 for the event broker.

```sh
make up
docker compose -p resana-core ps
```

Open [the signup form](http://localhost:8080/signup). Use [Mailpit](http://localhost:8025) to retrieve the confirmation code for your own test address. Create a workspace and check that it appears in the account menu. The Make target creates a private signing secret under `var/`. Keep it out of version control.

To stop for the day while retaining the data, use `docker compose -p resana-core stop`. To continue, use `make up` again. **The Make target `make down` deletes the development volumes.**

## Review a proposed action

1. Sign in with a test account and create a workspace. Choose it in the account switcher before opening Copilot.
2. Ask for a read-only summary of the open roles. Compare the linked records and counts with the hiring page. Missing product access can leave some sources unavailable.
3. Ask Copilot to propose a team invitation to an address in your private test mailbox. Inspect the workspace, address and role on the approval card. Reject the first proposal and confirm no invitation was sent.
4. For a separate proposal, confirm only if the recipient is yours. Open the run history and compare the approval and delivery status. A completed tool call and a delivered email are different receipts.

<details>
<summary>See the dark-mode interface</summary>

![Resana home with product navigation and an illustrated hiring journey](images/resana-dark.png)

</details>

## System design

```mermaid
flowchart LR
    Person["Member"] --> Web["Core web and sign-in"]
    Web --> Auth["OIDC and scoped access"]
    Auth --> Orgs["Workspaces and grants"]
    Auth --> Chat["Copilot run"]
    Chat --> Tools["MCP gateway"]
    Tools --> Read["Scoped product read"]
    Tools --> Review{"Review needed?"}
    Review -->|Decline| Log["Decision history"]
    Review -->|Approve| Product["Product API"]
    Product --> Outbox["Events and receipts"]
    Outbox --> Log
    Orgs --> Log
```

Core stores accounts, membership, grants, tasks and approval receipts. Product APIs remain responsible for their own records, authorization and writes. A registered product can still be offline. Before retrying an action, inspect its status and the receiving product’s receipt.

## Connect a product

1. Choose a [product manifest](../deploy/products) and compare it with the corresponding checkout’s `deploy/resana/product.yaml`. The public web URL and callback must match the browser origin. The API and MCP URLs must be reachable from the Core process.
2. Register the service client with a dedicated credential. Give it only the scopes and events used by that product. Keep client secrets out of public web builds. Review [the contract](contract.md) for the audience and token exchange.
3. Point the product at this same issuer. A second bundled development Core has a separate set of users and signing keys. When testing a connected workspace, disable conflicting launchers and select the product’s external configuration.
4. Sign in, choose the correct workspace and activate the product there. Create a private record with a unique title. Search for the title in Core, then follow the link to its owning product. A different workspace must not see a private result.
5. If the product consumes events, use a shared authorized broker and configure the declared topics. Separate local brokers do not exchange events automatically. Confirm that the receiving product records one outcome for a repeated event ID.

For a typical recruiting exercise, publish a test opening through Kadr and schedule the selected applicant through Vaght. Keep interview notes in Sohbat and send an accepted offer to Pazira only with the required consent. Verify each boundary independently, including the receiving account, time zone, approvals and receipt.

## Rebuild the offline guides

[Download the ready-to-use ZIP](Resana-guides.zip), [preview the full directory](product-guides.md) or [see the Persian phone layout](images/directory-fa-375.png).

### Choose your deployment path

[Docker Compose](guide/en/deployment.md#deploy-docker) starts the development stack. Use
[Helm](guide/en/deployment.md#deploy-kubernetes) for the workload inventory and
[Ansible](guide/en/deployment.md#deploy-ansible) for release checks.
[OpenTofu and Terraform](guide/en/deployment.md#deploy-infrastructure) share a preview.
[Vagrant](guide/en/deployment.md#deploy-vagrant) isolates the preview in a VM.
[Flux](guide/en/deployment.md#deploy-flux) reconciles a reviewed revision. Choose
one release owner per namespace and release name.

### Build the documentation

Install Node.js 22 or newer alongside Python and uv. The interactive reader and
the static guide illustrations share the drawing code in
[manual-art.js](../scripts/manual-art.js). The offline renderer uses Node.js
without a package install. It draws the task scenes and regenerates the four
inventory badges for each README from the published product data.

Use an isolated checkout containing Core, Hire and Shared directories named `<product>-temp`, and Talent directories named `<product>`. The root of the current Core checkout is detected automatically. The build uses the checked-in public references and dark screenshots. Regenerate those inputs from the product contracts before publishing changes to their public routes.

```sh
uv sync --locked
uv run python scripts/chart_profiles.py --check ..
uv run python scripts/product_guides.py ..
uv run python scripts/repository_guides.py .. --suite
uv run python scripts/repository_guides.py .. --suite --check
uv run python scripts/offline_guides.py docs/Resana-guides.zip --workspace ..
```

These commands install the locked dependencies, compare the Kubernetes profiles to the sibling charts and rebuild every product's interactive pages, README and English and Persian reference chapters. Review the working trees first. The suite flag also writes the workspace README. The final command builds the offline distribution. Extract the archive and open `Resana/index.html`. Use the product selector or open `core-en.html` directly. HTML, fonts, diagrams, screenshots and API data remain together. The installation links open only when selected.

## Follow a request

Open [the local walkthrough](explore.html) from the checkout. Choose **System design** to inspect the sign-in, API, storage and agent boundaries. In **Reference**, select a category, then press `/` to search. Follow a result to inspect its exact parameters and response. A listed operation can require an active installation, a particular role or separate provider configuration.

| Observation | First check |
| --- | --- |
| The app opens but sign-in returns to the wrong place | Compare the public issuer and exact callback with [the registration](../deploy/products). Check the port and scheme. |
| A record is missing | Check the owning account, workspace, date range, status filters and visibility. Confirm the same user can open the original record. |
| The assistant cannot perform a task | Check the [action policy](agent-actions.md), enabled tools and granted scopes. Preserve the draft if a provider is unavailable. |
| A response was interrupted | Reopen the record to check its status. Compare the action and receipt before repeating anything that can create a second request. |

## Related guides

- [Workspace actions](workspace-operations.md)
- [Platform contract](contract.md)
- [Product setup](runbooks/hire-shared.md)
