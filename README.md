<p align="center"><img src="src/resana_core/web/static/img/resana-mark.svg" alt="Resana Core" width="64" height="64"></p>

<h1 align="center">Resana Core</h1>

<p align="center"><strong>One workspace for the decisions behind a hire</strong></p>

When an interviewer asks why a candidate moved forward, follow the role, the evidence and the approval in one place. Resana Core connects all 17 products, so your AI assistant works within the same account and permissions as your team.

<p align="center">
<a href="docs/guide/en/features.md"><img src="docs/guide/badges/features.svg" alt="32 Guides" height="28"></a>
<a href="docs/guide/en/interfaces.md#http-operations"><img src="docs/guide/badges/interfaces.svg" alt="252 API" height="28"></a>
<a href="docs/guide/en/agents.md#registered-workflows"><img src="docs/guide/badges/agents.svg" alt="38 Workflows" height="28"></a>
<a href="docs/guide/en/interfaces.md#mcp-tools"><img src="docs/guide/badges/tools.svg" alt="67 MCP tools" height="28"></a>
<a href="docs/guide/en/deployment.md#deploy-kubernetes"><img src="docs/guide/badges/kubernetes.svg" alt="4 Workloads" height="28"></a>
</p>

<p align="center">
<a href="DEVELOPMENT.md"><img src="docs/guide/badges/python.svg" alt="Python" height="28"></a>
<a href="docs/guide/en/interfaces.md"><img src="docs/guide/badges/fastapi.svg" alt="FastAPI" height="28"></a>
<a href="docs/architecture/system.json"><img src="docs/guide/badges/postgres.svg" alt="PostgreSQL" height="28"></a>
<a href="docs/guide/en/index.md"><img src="docs/guide/badges/web.svg" alt="Jinja2" height="28"></a>
</p>

<p align="center">
<a href="docs/guide/en/index.md">Start here</a> · <a href="docs/guide/en/features.md">Features</a> · <a href="docs/guide/en/agents.md">AI agents</a> · <a href="docs/guide/en/deployment.md#deploy-kubernetes">Kubernetes</a> · <a href="docs/guide/en/deployment.md#deploy-infrastructure">OpenTofu &amp; Terraform</a> · <a href="docs/guide/en/interfaces.md">API and MCP</a> · <a href="docs/explore.html">Interactive manual (open from checkout)</a>
</p>

<p align="center">
<a href="docs/guide/en/features.md">
<picture>
  <source media="(prefers-reduced-motion: reduce)" srcset="docs/images/journey.png">
  <img src="docs/images/journey.gif" alt="Resana Core workflow. Publish a job → Questions for applicants → Review an assistant&#x27;s request" width="100%">
</picture>
</a>
</p>

**1** [Publish a job](docs/guide/en/features.md#topic-publish) · **2** [Questions for applicants](docs/guide/en/features.md#topic-screening) · **3** [Review an assistant's request](docs/guide/en/features.md#topic-waiting)

### Inside Resana Core

Give every hiring decision a trail your team can follow. Manage accounts, organisations, hiring, delegated access and agents.

[![Resana Core home in dark mode](docs/images/resana-dark.png)](docs/guide/en/index.md)

## Start with a real task

### Who can approve the next offer?

A support team has one opening, applicants from two channels and an offer waiting for review. Open the organization, confirm which hiring products are connected and compare the channel report with the original applications before assigning the next step.

**[Check how the 12 applications received in the last 30 days are distributed across hiring stages.](docs/guide/en/features.md#topic-hiring-overview)**

![Check how the 12 applications received in the last 30 days are distributed across hiring stages.](docs/images/workspace.png)

### Follow the workflow

<p align="center"><img src="docs/guide/figures/guide-publish.svg" alt="Publish a job" width="624"></p>

| Step | Guide | How to check your work |
| --- | --- | --- |
| 1 | [Publish a job](docs/guide/en/features.md#topic-publish) | Open the listing as an applicant and confirm the title, location and closing date. |
| 2 | [Questions for applicants](docs/guide/en/features.md#topic-screening) | Leave a required answer blank, then complete it. Check the answer on the application. |
| 3 | [Review an assistant's request](docs/guide/en/features.md#topic-waiting) | Compare the proposed change with the saved record. A different person must decide your request. |

**[See five submissions and the applicant filters for the published Product Designer role.](docs/guide/en/features.md#topic-applicant-views)**

![See five submissions and the applicant filters for the published Product Designer role.](docs/images/workflow.png)

> [!TIP]
> **The member's role and audit entry agree.** Open the member in the correct organization. Compare their current role, the requested role and the person who can authorize the change. Decline a proposal if the member has changed roles in the meantime.

Before approving a role change, check the workspace, member, old role, new role and authorized decision maker. The assistant can propose the change. The server checks authority again when the decision is made.

**[Choose the first review step for the Product Designer hiring plan.](docs/guide/en/features.md#topic-pipeline)**

![Choose the first review step for the Product Designer hiring plan.](docs/images/detail.png)

### Where do recent applications stand now?

Choose 30 days in Hiring activity to see the current stages of applications received in that period. Open the Copilot conversation and check the time range and the two tools behind the results.

**[Inspect the hiring overview and product directory in a Copilot run that used two tools and made no AI requests.](docs/guide/en/features.md#topic-execution-history)**

![Inspect the hiring overview and product directory in a Copilot run that used two tools and made no AI requests.](docs/images/page.png)

## AI agents and human review

<p>
<a href="docs/guide/en/agents.md"><img src="docs/guide/badges/copilot.svg" alt="AI assistant" height="28"></a>
<a href="docs/guide/en/agents.md#access-and-effects"><img src="docs/guide/badges/permissions.svg" alt="Permissions" height="28"></a>
</p>

Open Copilot in the relevant account. Try this request against a record you can inspect.

<p align="center"><img src="docs/guide/figures/ai.svg" alt="Request, assistant and review in Resana Core" width="624"></p>

> [!NOTE]
> Compare the open roles, jobs accepting referrals and visible talent pools for a support role. Flag any source that did not respond. Make no changes.

Choose **Check job and referral channels** in the workflow guide. The registered agent is `resana.hire_copilot`. This sequence uses registered tools. Open a source row before trusting a total. A disconnected app produces a coverage gap. Reconnect it and run the report again before treating an empty result as zero.

<details>
<summary>Trace the agent’s tool calls</summary>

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

</details>

> [!IMPORTANT]
> Check the active account and workspace before confirming a proposal. If a tool stops at a permission or approval step, inspect the saved record before retrying.

[![The Resana Core AI guide and example request](docs/images/assistant-guide.png)](docs/guide/en/agents.md)

> [!CAUTION]
> A role change can grant access across several products. Verify the member, current role, proposed role and authorized approver in the organization before confirming.

**[Open Vaght from Integrations to manage Google Calendar and interview meeting links.](docs/guide/en/features.md#topic-meetings)**

![Open Vaght from Integrations to manage Google Calendar and interview meeting links.](docs/images/context.png)

## System design

Core records workspace membership, delegated permissions and approval decisions in PostgreSQL. Product records stay with their own services. Kadr owns applications, Moaref tracks referrals and Pazira runs onboarding. Core records identity, consent, approved tool use and the transfer between workspaces.

[![Resana Core system architecture, components and data flow](docs/images/system-design.png)](docs/images/system-design.svg)

Open the [architecture explorer](docs/architecture/explore.html) in your checkout. Select a service to follow the request, trace a Copilot review or change replica counts to see how Kubernetes resource requests change.

[Open the vector diagram](docs/images/system-design.svg) · [Diagram source](docs/architecture/system.py) · [Components and data paths](docs/architecture/system.json) · [Rendering instructions](docs/architecture/render.md)

[![Core and the 17 Resana products](docs/images/ecosystem.png)](docs/images/ecosystem.svg)

[Explore the products](docs/guide/en/products.md) · [Rebuild the platform map](docs/architecture/ecosystem.py)

<details>
<summary>Trace an individual request</summary>

```mermaid
flowchart LR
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
  E --> R["History and audit"]
```

</details>

**252 documented HTTP operations** · **67 MCP tools** · **38 guided workflows** · **32 feature guides**

Use the [interface inventory](docs/guide/en/interfaces.md) to identify the operation and its product. The [interactive reference](src/resana_core/web/static/reference/index.html) includes the exported request and response definitions. A registered tool still needs the relevant user's access and an enabled product.

## Install with Docker

<p>
<a href="docs/guide/en/deployment.md#deploy-docker"><img src="docs/guide/badges/docker.svg" alt="Docker Compose" height="28"></a>
</p>

Run these commands in a checkout of this repository with Docker, Compose v2 and Make available. Install OpenSSL for the development signing key. The Make target creates it once under var/. Preserve it between restarts. Start each connected product from its own checkout and align the public issuer with the browser address.

```bash
set -eu
make up
```

Open [the development site](http://localhost:8080). Reserve the published host ports `2525`, `5432`, `6379`, `8025`, `8080`, `9000`, `19092` when running the complete development stack. Use the same Compose project when reading the logs.

```bash
docker compose -p resana-core ps
docker compose -p resana-core logs --tail=60 core core-worker core-scheduler core-agents
```

[Deployment guide](docs/guide/en/deployment.md) · [First workflow](docs/guide/en/features.md) · [Developer setup](DEVELOPMENT.md)

## Kubernetes and Helm

<p>
<a href="docs/guide/en/deployment.md#deploy-kubernetes"><img src="docs/guide/badges/helm.svg" alt="Helm" height="28"></a>
</p>

<p align="center"><img src="docs/guide/figures/kubernetes.svg" alt="Resana Core Helm chart and 4 workloads" width="624"></p>

The [resana-core chart](deploy/helm/resana-core/Chart.yaml) describes 4 application components. Inspect its [values](deploy/helm/resana-core/values.yaml) and render a preview before selecting an environment.

```bash
set -eu
umask 077
chart=deploy/helm/resana-core
helm lint "$chart" -f "$chart/ci/minimal-values.yaml"
preview=$(mktemp)
helm template resana-core "$chart" --namespace resana -f "$chart/ci/minimal-values.yaml" > "$preview"
grep '^kind:' "$preview" | sort | uniq -c
printf 'Review %s locally\n' "$preview"
```

| Chart key | Enabled | Replicas | CPU request | Memory request | Autoscaling |
| --- | --- | --- | --- | --- | --- |
| `api` | Yes | 2 | 250m | 512Mi | HPA 2–6 |
| `worker` | Yes | 2 | 200m | 512Mi | Off |
| `scheduler` | Yes | 2 | 50m | 256Mi | Off |
| `agents` | Yes | 2 | 200m | 512Mi | Off |

At the chart minimum, 8 application pods request 1.4 CPU cores and 3,584 MiB of RAM. [Compare replica counts across the suite](docs/explore.html?lang=en#kubernetes) in the downloaded guide and export the estimate as JSON.

The table shows requests per replica and the chart’s autoscaling range. A dash means the value is unspecified. KEDA workloads require its operator and event sources.

> [!WARNING]
> Allow capacity for data services, system pods and overlapping replicas during a rollout. Keep cluster credentials and production values out of the checkout.

Verify the API can read memberships and the agents worker can resume a waiting request. A working sign-in page alone tells you little about background delivery. Keep one effective scheduler and compare queue lag with task completions before adding workers.

## Ansible release checks

<p>
<a href="docs/guide/en/deployment.md#deploy-ansible"><img src="docs/guide/badges/ansible.svg" alt="Ansible" height="28"></a>
</p>

Use [the release playbook](deploy/ansible/release.yml) from the product checkout. The initial check leaves the cluster unchanged. Prepare an absolute, private values file for your target environment.

```bash
python3.13 -m venv .release-venv
. .release-venv/bin/activate
python -m pip install ansible==13.8.0
ansible-galaxy collection list kubernetes.core
helm version --short
ansible-playbook -i localhost, deploy/ansible/release.yml --check
```

[Review values, rollout and recovery](docs/guide/en/deployment.md) before enabling an install. Choose a single owner for a release. Check the existing state before switching tools.

## OpenTofu, Terraform and GitOps

<p>
<a href="docs/guide/en/deployment.md#deploy-infrastructure"><img src="docs/guide/badges/tofu.svg" alt="OpenTofu" height="28"></a>
<a href="deploy/cloud/preview/main.tf"><img src="docs/guide/badges/terraform.svg" alt="Terraform" height="28"></a>
<a href="docs/guide/en/deployment.md#deploy-vagrant"><img src="docs/guide/badges/vagrant.svg" alt="Vagrant" height="28"></a>
<a href="docs/guide/en/deployment.md#deploy-flux"><img src="docs/guide/badges/flux.svg" alt="Flux GitOps" height="28"></a>
</p>

<p align="center"><img src="docs/guide/figures/infrastructure.svg" alt="OpenTofu, Helm and Terraform" width="624"></p>

Compare a local render of the resana-core chart with the Helm provider. Install Python 3.10+, Helm 3 and one of the two supported engines. Pick one command and set the preview Kubernetes version to match your target.

```bash
python3 deploy/cloud/run.py preview tofu --kube-version 1.35.0
python3 deploy/cloud/run.py preview terraform --kube-version 1.35.0
```

The sample chart renders **18 Kubernetes objects** without test hooks. Open the [OpenTofu guide](docs/explore.html?lang=en&engine=tofu#infrastructure) or [Terraform guide](docs/explore.html?lang=en&engine=terraform#infrastructure) in the checkout to compare the JSON counts, then review the plan with the release owner.

| Path | What it does |
| --- | --- |
| [OpenTofu and Terraform](deploy/cloud/preview/main.tf) | Compare resources by kind with a provider plan. The preview has no writable release. |
| [Remote state](deploy/cloud/release/main.tf) | Prepare a separate stage, review the Kubernetes namespace and lock state before applying a plan. |
| [Vagrant lab](deploy/cloud/Vagrantfile) | Package the chart at HEAD. Compare both engines in an isolated Ubuntu or Debian guest. |
| [Flux GitOps](deploy/cloud/run.py) | Generate a suspended HelmRelease for a reviewed Git source and a namespace-scoped values Secret. |

### Verify a release from GitHub and GHCR

<p>
<a href="docs/releases.md"><img src="docs/guide/badges/ghcr.svg" alt="GHCR" height="28"></a>
<a href=".github/workflows/release.yml"><img src="docs/guide/badges/signatures.svg" alt="Signatures" height="28"></a>
</p>

[Download the release package](https://github.com/resana-ai/resana-core/releases) · [Browse GitHub Packages](https://github.com/orgs/resana-ai/packages)

Before rolling out Resana Core, match the signed container images to the Helm chart and Git commit. The [release guide](docs/releases.md) lists the image paths, checksums and verification commands.

[Follow the release, VM and GitOps instructions](docs/guide/en/deployment.md) · [Explore the interactive guide](docs/explore.html#infrastructure)

## Explore the guides

[![Resana Core interactive manual in dark mode](docs/images/manual-dark.png)](docs/explore.html)

Open `docs/explore.html` from the checkout in your browser. Select a numbered part of the illustration, search for a feature with **Ctrl+K** and follow its links to the relevant API and agent tools. The Markdown editions work directly in the repository.

[English guides](docs/guide/en/index.md) · [Workflow steps](docs/guide/en/agents.md) · [API inventory](docs/guide/en/interfaces.md)

[All 17 products and Core](docs/guide/en/products.md) · [Download the offline guides](docs/Resana-guides.zip) · [Production permission decisions](docs/production-access.md)

[Docker Compose](docs/guide/en/deployment.md#deploy-docker) · [Helm](docs/guide/en/deployment.md#deploy-kubernetes) · [Ansible](docs/guide/en/deployment.md#deploy-ansible) · [OpenTofu and Terraform](docs/guide/en/deployment.md#deploy-infrastructure) · [Vagrant](docs/guide/en/deployment.md#deploy-vagrant) · [Flux](docs/guide/en/deployment.md#deploy-flux)
