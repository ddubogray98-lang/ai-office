# From assignment to evidence

[Русский](FLOWS.md) · [Install](INSTALL.en.md) · [First project](WORKFLOW.en.md)

An analyst (04-07) checks a sum. The dispatcher (12) advances the plan, the portfolio controller (13) checks a numeric criterion and the role station (14) verifies the underlying snapshot. For a user interface project, see the [05-08 method](../runtime/Компания/.agents/skills/office-05-08/SKILL.md).

## 1. Try it offline

After installation, sign in as ai-first. This exercise runs eight role checks on synthetic data in a temporary registry. It needs no model and creates no queue entries.

```bash
cd /opt/ai-office-2.1.0
d=/srv/ai-office/operations-v1
python3 -IB "$d/demo14.py" --verify
```

## 2. Validate both sample plans

Use a fresh test VM with no existing registry. Have the administrator perform the privileged installation steps, then run Office commands as ai-first. Do not grant the owner additional privileges for these steps. On existing installations, back up and reconcile registered projects first. Snapshots contain source data. Use inputs the model provider is allowed to process.

```bash
set -euo pipefail
cd /opt/ai-office-2.1.0
d=/srv/ai-office/operations-v1
tmp=$(mktemp -d)
python3 -IB "$d/demo14.py" | sed 's/"demo":/"sample-series":/' | python3 -IB "$d/stations14.py" seal > "$tmp/sealed.json"
sudo install -d -o root -g ai-office -m 0750 /etc/ai-office
sudo test ! -e /etc/ai-office/products14.json
sudo install -o root -g ai-office -m 0640 "$tmp/sealed.json" /etc/ai-office/products14.json
python3 -IB "$d/stations14.py" check
"$d/office-flow" observe sample-series 04-07 statistics
"$d/office-flow" check < docs/flow/plan.json
"$d/office-flow" check13 < docs/flow/portfolio.json
```

Expect three values, total 15 and median 4. Neither plan check dispatches work. Source snapshots expire. Use a new revision and repeat validation after changing a snapshot. Replace expired example deadlines before use.

## 3. Dispatch one example

Register sample-series in the main ai_office memory via company_memory. Training records in office_training are separate. A missing project causes project_passport_required. The next steps may use paid models and require owner authentication and running workers.

```bash
"$d/office-flow" approve13 < docs/flow/portfolio.json
"$d/office-flow" tick
"$d/office-flow" watch13
"$d/office-flow" list
```

Repeat tick as work progresses. Use history with the run ID to check for accepted13 with statistics.total = 15 and a memory event with a receipt number. Verify the journal if a complete run has no receipt. After resolving a memory_retry, run tick again. To run a standalone plan instead of the portfolio, use start with the [plan](flow/plan.json). Managed decisions use decide or decide13. Trusted owners with direct SQL access are outside the CLI checks.

## 4. Optional scheduling

On an authorized systemd VM, have the administrator install the [timer](flow/office-flow@.timer) and [service](flow/office-flow@.service) after checking for existing units. Each cycle processes that owner's active plans. Configure ai-second separately if needed.

```bash
sudo install -o root -g root -m 0644 docs/flow/office-flow@.{service,timer} /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now office-flow@ai-first.timer
systemctl list-timers office-flow@ai-first.timer
```

Before upgrading or rolling back, run sudo systemctl disable --now office-flow@ai-first.timer and wait for the service to finish. The public package uses fixed snapshot checks. It excludes private infrastructure adapters and execution of arbitrary model-generated code.

## Memory modes

Use [read-only] or [без памяти] at the start of the first line for one turn. Mentioning a mode later in a task does not silence the hook. This controls memory capture only and grants no system permissions.
