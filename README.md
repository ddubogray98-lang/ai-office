# AI Office

**English** · [Русский](https://github.com/ddubogray98-lang/ai-office/blob/v1.1.0/README.ru.md) &nbsp; / &nbsp; [Install](https://github.com/ddubogray98-lang/ai-office/blob/v1.1.0/docs/INSTALL.en.md) · [First project](https://github.com/ddubogray98-lang/ai-office/blob/v1.1.0/docs/WORKFLOW.en.md) · [Release 1.1.0](https://github.com/ddubogray98-lang/ai-office/releases/tag/v1.1.0)

AI Office is a self-hosted workspace for people who run projects with Codex agents. Give an analyst a task, have another agent check the result, and leave a record your teammate can pick up from their own chat.

**You share the work. Each person keeps their own Codex account, keys, and conversations.**

## Why it matters

When a decision lives in one person's chat, the next person has to reconstruct it. We built AI Office so a small team can hand off a project between people and agents without forwarding private conversations. PostgreSQL keeps the decision history, and Git keeps the documents behind it. A reviewer can check the source, flag a missing fact and send the task back. A teammate opening a fresh chat can then see what changed and what still needs a decision. You can try that handoff with the [training project](docs/WORKFLOW.en.md) before bringing in any client data.

## Choose a version

| Version | Where to start |
|---|---|
| [1.1.0 · stable](https://github.com/ddubogray98-lang/ai-office/releases/tag/v1.1.0) | Start here for the installation guide and walkthrough below. |
| [2.0.0-rc.1 · preview](https://github.com/ddubogray98-lang/ai-office/releases/tag/v2.0.0-rc.1) | Try role-specific methods and compare alternative solutions on a test VM. Check the [upgrade rehearsals and remaining gaps](https://github.com/ddubogray98-lang/ai-office/blob/v2.0.0-rc.1/docs/TESTS.en.md). |

## “We’re three units short. Has anyone checked what’s already on order?”

Imagine you and a business partner are helping a warehouse automate purchasing. You spend the evening working through a stock report with an AI analyst. In the morning, your partner opens a fresh chat and asks the operations lead what’s ready to approve.

Here’s what a useful handoff looks like.

| Question | What the next person needs to see |
|---|---|
| Where did three come from? | The stock report shows 2 units on hand and a minimum of 5. The gap is 3. |
| Can we place an order? | The reviewer verified the arithmetic. The report says nothing about open purchase orders. |
| Who picks it up? | The analyst needs to match open orders by product and warehouse before recommending a quantity. |

Your partner can go straight to the analyst with that question. Once the answer and its source are recorded, you can both find them in the project history. Neither of you needs to forward a transcript.

The [first project walkthrough](https://github.com/ddubogray98-lang/ai-office/blob/v1.1.0/docs/WORKFLOW.en.md) uses fictional inventory data so you can try this before connecting any business systems.

## Give your agent the link

Copy this into a coding agent that has terminal access and permission to administer a **fresh, dedicated Linux VM**.

> Install AI Office v1.1.0 from https://github.com/ddubogray98-lang/ai-office on my dedicated VM. Read the deployment guide, check the host, and run the installation plan first. If the checks pass, install and verify both workspaces. Help me sign in and try the sample project. Tell me which checks still need my input.

| Server | Starting point |
|---|---|
| OS | Debian 13, Ubuntu 24.04 LTS, or Ubuntu 26.04 LTS · amd64 · systemd |
| Capacity | 2 vCPUs, 4 GB RAM, 25 GB disk |
| Access | SSH, administrative privileges for setup, outbound internet access |

You can start alone. The second account stays unused until your teammate connects. Each owner signs in to Codex with their own account. The [connection guide](https://github.com/ddubogray98-lang/ai-office/blob/v1.1.0/docs/CONNECT.en.md) covers SSH keys and opening the remote workspace.

**Already have a server?** Give your agent the [SSH setup guide for Codex](https://github.com/ddubogray98-lang/ai-office/blob/v1.1.0/docs/REMOTE.en.md) to connect this computer to your existing workspace.

**Already running the public 1.0.0 release on Debian 13?** Use the [upgrade and rollback instructions](https://github.com/ddubogray98-lang/ai-office/blob/v1.1.0/docs/INSTALL.en.md). Start with the update plan and review local changes before applying it.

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
| Codex integration | 7 Model Context Protocol (MCP) servers, 4 skills, and 6 hook events. The bundled roles and operating procedures are written in Russian. |

### Before you bring in client data

Project records live on your server. When an agent calls a model, the provider processes the submitted material. Use data you’re authorized to share. A reviewed draft still needs the appropriate business approval before anyone sends a proposal, places an order, or changes a client system.

## Maintenance and license

Maintained by [@ddubogray98-lang](https://github.com/ddubogray98-lang). To [report a problem](https://github.com/ddubogray98-lang/ai-office/issues), include the release, OS, steps to reproduce, expected result and observed result. Use synthetic examples and remove secrets and customer details.

AI Office is available under the [MIT License](LICENSE). Third-party software and linked publications retain their own terms.

[Installation and upgrades](https://github.com/ddubogray98-lang/ai-office/blob/v1.1.0/docs/INSTALL.en.md) · [Connection guide](https://github.com/ddubogray98-lang/ai-office/blob/v1.1.0/docs/CONNECT.en.md) · [Test results and limits](https://github.com/ddubogray98-lang/ai-office/blob/v1.1.0/docs/TESTS.en.md)
