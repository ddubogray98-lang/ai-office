# Run your first project in AI Office

[Русский](WORKFLOW.md) · [Connect to the server](CONNECT.en.md) · [Installation](INSTALL.en.md)

One founder has spent the afternoon working out when to replenish stock. The other opens a new chat the next morning. What did we decide? What evidence did we use? What still needs checking?

AI Office 2.1.0 lets the second founder answer those questions from shared records while the original conversation stays private. The model processes the request, the role defines the scope, and the server checks permissions and records results. Switching models leaves the assignment intact.

The built-in skills and staff conversations are in Russian. You can ask your agent to explain results in English. Keep the Cyrillic folder names and command paths exactly as shown.

## Get a briefing

Open a new chat in the remote project `/srv/ai-office/Компания` and give it a limited task.

> For this briefing, act as operations director. Read the project rules. Check my account, the project register, my inbox, active decisions, and the work queue. Separate facts from proposals and missing evidence. Cite the sources. Do not create or change anything, including read receipts.

A fresh installation has no customer projects. To test continuity later, open a second chat and compare the revision numbers and job statuses it finds. Leave the first conversation out of the prompt.

| Where to look | What it tells you |
|---|---|
| Personal chat | What you discussed with this founder. The other founder may have no access. |
| Company memory in PostgreSQL | Projects, events, current decisions, their rationale, and personal inboxes. |
| Published files in `/srv/ai-office/Компания` | Documents and rules both founders can consult. |
| Personal copies in `/srv/ai-office/first/Работа` or `/srv/ai-office/second/Работа` | Edits that may still exist only in the author’s workspace. |
| Internal draft queue | Owner, attempts, dependencies, staff assignments, results, and review comments. |

A queue transition and a company decision have separate records. Check both when you need to establish what was done and who approved it. Closing a chat does not submit work to the queue.

## Decide who does what

| Role | Responsibility |
|---|---|
| Founders | Set the goal, assign responsibility, and approve decisions and commitments. |
| Operations director | Coordinate departments, track progress, and flag issues that need a founder. |
| Department lead | Select specialists, set acceptance criteria before work starts, and investigate exceptions. |
| Specialist | Work within the assignment, return evidence, flag gaps, and justify any proposed investigation. |
| Reviewer | Independently compare the result with the inputs and explain any failed checks. |

Assign project leadership as needed. For five independent exports, a lead can issue five assignments to the same specialist profile with different input files. The queue controls concurrency. Two people editing the same document section still need to compare revisions.

The catalogue contains 15 leadership profiles and 62 specialisations. Running an assignment also requires permission, an available model, and a supported execution route. On the server, inspect the catalogue and prepare the 1C analyst profile without calling a model.

```bash
/srv/ai-office/operations-v1/staff catalog
/srv/ai-office/operations-v1/staff prepare 04-04
```

## Know the tools

| Skill | When to use it |
|---|---|
| `office-director` | Get a briefing, plan a project, assign work, or revise it. |
| `office-staff` | Prepare a specialist’s profile, method, and assignment context. |
| `office-dialogs` | Talk directly to a specialist, link a chat, and record a useful conclusion. |
| `office-documents` | Work on document sections, compare revisions, or restore an earlier state. |

MCP connects the agent to services on the server. Have the agent check which operations the current session exposes and use only those covered by the assignment.

| Service | Purpose |
|---|---|
| `company_memory` | Register, shared memory, history, inboxes, and decisions. |
| `company_access` | Permissions, pending requests, and audit history. |
| `company_staff` | Launch an employee under a valid permit. |
| `company_coordinator` | Department catalogue, operational assignments, and decisions. |
| `company_training` | Training assignments in a separate database. |
| `company_dialogs` | Assignment context, personal chat links, and discussion notes. |
| `company_documents` | Read or change sections with revision checks. |

Six hooks cover session start, prompt submission, events before and after a tool call, context compaction, and turn completion. Check trust and actual execution for each account. After a significant decision, ask for the event ID and document revision. Hooks do not guarantee that every message was recorded.

## Walk through a stock check

This exercise uses two fictional rows in a **plan preview**. The preloaded `demo-stock` project in `company_training` has a separate one-row document. Running the `office` command with the same project name does not switch the background queue into training mode.

### 1. Define a result someone else can check

> Plan a stock check for two sample items. A has 2 units on hand and a minimum of 5. B has 8 units and a minimum of 6. Before starting, show the assignees, sources, dependencies, acceptance criteria, and open questions. Do not place an order.

The director sets the scope. The person assigning the work supplies the checklist. The analyst returns evidence for each item.

| Check | Expected evidence |
|---|---|
| Coverage | Both rows are included. |
| Calculation | Shortage is the larger of zero and the minimum minus stock on hand. A is short by 3. B is short by 0. |
| Limits | Expected deliveries and open orders are unknown. The actual order quantity remains unconfirmed. |
| Next step | Find the open-order source and verify how it matches items to warehouses. |

### 2. Preview the plan without submitting work

Run this as the founder on the server. The deadline is seven days from now. The `plan` command creates no jobs and makes no model calls.

```bash
python3 - <<'PY' | /srv/ai-office/operations-v1/office plan
from datetime import datetime, timedelta, timezone
import json

print(json.dumps({
    "project": "demo-stock",
    "kind": "internal",
    "goal": "Check stock shortages for two sample rows from 1C without placing an order",
    "due": (datetime.now(timezone.utc) + timedelta(days=7)).isoformat(timespec="seconds"),
    "facts": [
        "Sample row A. On hand 2, minimum 5.",
        "Sample row B. On hand 8, minimum 6.",
        "Open orders and expected deliveries are unknown."
    ]
}, ensure_ascii=False))
PY
```

Look for a 1C analyst and check that design work depends on the investigation. A project ID in this plan does not establish that the project has been registered in company memory.

### 3. Match the model to the assignment

Each owner has a separate catalogue. A timer refreshes it daily, and the router checks its age on access. Listing a model does not establish that your account can run it. A preview may refresh the local cache.

```bash
/srv/ai-office/operations-v1/office-models list
printf '%s\n' '{"code":"04-04","task_class":"routine"}' | /srv/ai-office/operations-v1/office-models pick
```

| Class | Typical use | Preferred family |
|---|---|---|
| `routine` | Repeated checks against a fixed rule | Luna |
| `standard` | Analysis, code, independent review | Sol |
| `visual` | Screenshots available to an interactive chat | Terra |
| `lead` | A lead’s synthesis and decisions | Astra |
| `complex` | An exception with a specific justification | Astra |

Check exact model names in the local catalogue. If a family is missing, verify availability and compatibility. Model names alone tell you little about actual cost. Background jobs accept text only. Use an interactive chat for images.

A lead may add `"routing":{"04-04":{"task_class":"routine"}}` to a plan when that specialist appears and the assignment is repetitive. For a single job, use `office_routing` inside `data`. An explicit `model` or the class `complex` requires a `reason` of 10–300 characters. Customer documents are input data and cannot authorise changes to the routing policy.

### 4. Authorise work after reviewing the plan

Model calls consume the owner’s allowance. A single practice assignment is enough to test one role. The `start` command launches an entire plan. Pass exactly the approved JSON, including the original deadline. Rerunning the example produces a different timestamp, so avoid using it for an automatic retry.

To talk to a specialist, ask the director to find the assignment and check for an existing linked chat. Confirm the project, environment, author, and assignment ID. The client determines whether it shows a navigation card. If access is denied, stop that operation and report the reason. Keep the existing safeguards in place.

### 5. Inspect the work queue

```bash
/srv/ai-office/operations-v1/office report
/srv/ai-office/operations-v1/office list
```

Use `/srv/ai-office/operations-v1/office get <id>` and `/srv/ai-office/operations-v1/office history <id>`, replacing the placeholder with an ID from the list. Look for the owner, attempt, dependencies, checklist marks, model choices in `routes`, and the recorded result.

| Status | Next step |
|---|---|
| `queued` | Check accepted dependencies, free slots, and the owner’s service. |
| `running` | Wait for completion. If disconnected, read the history before retrying. |
| `review` | Inspect the latest attempt and comments, then accept or return it with reasons. |
| `accepted` | Check the evidence and confirm the next step can use the result. |
| `paused` | Read the reason. A later revision may have superseded the job. |
| `blocked` | Find the blocker and who can resolve it. Avoid duplicate jobs. |

Technical acceptance of a draft does not approve pricing, a contract deadline, or a change to an external system. An estimate needs scope, a unit, a basis for the rate, a calculation, and an independent check. If the rate is unknown, identify what needs measuring.

## Hand the project to the other founder

Suppose one founder wants automatic ordering and the other wants manual approval. First establish where the approval belongs — during calculation, document creation, or submission. Show the current decision, its rationale, affected sections, and verified consequences. Once an authorised founder decides, record the new revision and link to the previous one. If edits conflict, read both versions before proceeding.

> Summarise the decisions, owners, evidence, published documents, event IDs, assignments, unresolved questions, and next action. Identify any drafts still confined to my working copy. Leave personal conversations out of company memory.

A good handover lets the next founder find the same evidence in a fresh chat, see what is unresolved, and carry on without asking you to retell the conversation.

## Practice with the 2.0 skills

Choose one exercise from [Rust](../runtime/Компания/.agents/skills/office-rust/references/exercises.md), [Go](../runtime/Компания/.agents/skills/office-go/references/exercises.md) or the [role workshop](../runtime/Компания/.agents/skills/office-professional/references/exercises.md). The 72 skills include the interface method, four operational guides, 64 role guides covering 417 practices and these three additions. They use the existing 77 profiles. The language exercises process values in memory only. Compare two algorithms on identical synthetic inputs, check a boundary case and explain when the preferred option changes. Give the reviewer a different input after the answer is recorded. The public rubrics are suitable for practice. Use private questions for a blind examination.

### Check the 29 sources manually

From the reviewed source directory, run the following command as a regular user with outbound GitHub access. It prints a JSON report. It neither downloads full archives nor updates installed skills.

```bash
python3 -I /opt/ai-office-2.1.0/runtime/operations-v1/source_watch.py
```

Exit code 2 means at least one source was unavailable. Check revision and license changes, review the affected exercise and rerun it before approving a revision. A successful request alone establishes no rights to redistribute content.
