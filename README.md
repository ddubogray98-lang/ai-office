# AI Office 2.0

**English** · [Русский](README.ru.md) &nbsp; / &nbsp; [Install](docs/INSTALL.en.md) · [First project](docs/WORKFLOW.en.md)

AI Office is a self-hosted workspace for people who run projects with Codex agents. Give an analyst a task, have another agent check the result, and leave a record your teammate can pick up from their own chat.

**You share the work. Each person keeps their own Codex account, keys, and conversations.**

## What changes in 2.0

**Release candidate.** See [acceptance status](docs/TESTS.en.md) before choosing a build. Use a published tag or a reviewed commit on an isolated test VM.

An analyst can now look up a method, compare alternatives and explain which new fact would change the recommendation. In the example below, an incoming shipment may close the gap before you place another order.

The 76 profiles share 71 skills. Four cover daily operations and 64 organize 417 practices by role. Three additions cover Rust, Go and exercises for existing staff. Rust and Go focus on calculations over values already in memory. They add no services or externally callable modules.

The [practice guide](docs/WORKFLOW.en.md) covers 29 pinned repositories. You can manually check for changes. Full upstream archives are excluded. Each proposed revision needs review before use.

## “We’re three units short. Has anyone checked what’s already on order?”

Imagine you and a business partner are helping a warehouse automate purchasing. You spend the evening working through a stock report with an AI analyst. In the morning, your partner opens a fresh chat and asks the operations lead what’s ready to approve.

Here’s what a useful handoff looks like.

| Question | What the next person needs to see |
|---|---|
| Where did three come from? | The stock report shows 2 units on hand and a minimum of 5. The gap is 3. |
| Can we place an order? | The reviewer verified the arithmetic. The report says nothing about open purchase orders. |
| Who picks it up? | The analyst needs to match open orders by product and warehouse before recommending a quantity. |

Your partner can go straight to the analyst with that question. Once the answer and its source are recorded, you can both find them in the project history. Neither of you needs to forward a transcript.

The [first project walkthrough](docs/WORKFLOW.en.md) uses fictional inventory data so you can try this before connecting any business systems.

## Give your agent the link

Copy this into a coding agent that has terminal access and permission to administer a **fresh, dedicated Linux VM**.

> Install AI Office v2.0.0-rc.1 from https://github.com/ddubogray98-lang/ai-office on my dedicated VM. Read the deployment guide, check the host, and run the installation plan first. If the checks pass, install and verify both workspaces. Help me sign in and try the sample project. Tell me which checks still need my input.

| Server | Starting point |
|---|---|
| OS | Debian 13, Ubuntu 24.04 LTS, or Ubuntu 26.04 LTS · amd64 · systemd |
| Capacity | 2 vCPUs, 4 GB RAM, 25 GB disk |
| Access | SSH, administrative privileges for setup, outbound internet access |

You can start alone. The second account stays unused until your teammate connects. Each owner signs in to Codex with their own account. The [connection guide](docs/CONNECT.en.md) covers SSH keys and opening the remote workspace.

**Already have a server?** Give your agent the [SSH setup guide for Codex](docs/REMOTE.en.md) to connect this computer to your existing workspace.

**Upgrading?** Follow the [upgrade guide](docs/INSTALL.en.md). The path is 1.0.0 → 1.1.0 → 2.0.0. The last step restarts both workers.

## How the team works

- **Ask the operations lead for the big picture.** It checks current decisions, published documents, and the task queue. For a new project, you can inspect the proposed roles, dependencies, and acceptance criteria before starting work.
- **Talk directly to a specialist.** A role defines what the agent should know and deliver. The person assigning the work sets the checklist. Several agents can use the same role on different inputs, with a separate record for each assignment.
- **Choose a model for the task.** A lead can assign routine extraction and complex analysis to different models. Office refreshes each account’s catalog daily. Actual access depends on the account.
- **Leave queued work on the server.** Two background tasks can run at once across both owners. A separate session checks the draft against the original criteria. You can inspect the evidence, return it for revision, or resolve an open question.

## What’s in the release

| Component | What you get |
|---|---|
| Project memory | PostgreSQL for decisions, revisions, personal inboxes, and task history. A separate training database holds the sample project. |
| Documents | 13 shared Git repositories, a working copy of each for both owners, and versioned document snapshots. |
| Roles | 15 lead profiles and 61 specialist profiles. Analysis, architecture, and finance each have a lead and a specialist with isolated execution. Other profiles are available for drafting. |
| Codex integration | 7 Model Context Protocol (MCP) servers, 71 skills, and 6 hook events. The bundled roles and operating procedures are written in Russian. |

### Before you bring in client data

Project records live on your server. When an agent calls a model, the provider processes the submitted material. Use data you’re authorized to share. A reviewed draft still needs the appropriate business approval before anyone sends a proposal, places an order, or changes a client system.

[Installation and upgrades](docs/INSTALL.en.md) · [Connection guide](docs/CONNECT.en.md) · [Test results and limits](docs/TESTS.en.md)
