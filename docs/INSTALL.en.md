# Install or upgrade AI Office · 2.1.0

For a new installation, use a dedicated x86-64 VM running systemd. You or your agent will need terminal access and permission to administer that specific machine. The host must be able to reach the OS package repositories, PyPI, npm, and Codex. We recommend starting with 2 vCPUs, 4 GB of RAM, and 25 GB of disk space. The installer detects the server's operating system.

| OS | Python | PostgreSQL |
|---|---|---|
| Ubuntu 24.04 LTS | 3.12 | 16 |
| Debian 13 | 3.13 | 17 |
| Ubuntu 26.04 LTS | 3.14 | 18 |

**Worker isolation on Ubuntu 24.04.** The systemd version shipped with this release (255) lacks support for `PrivatePIDs`. Workers still have restrictions on network access, filesystem access, and which processes they can see. If your deployment requires a separate PID namespace for each worker, use Debian 13 or Ubuntu 26.04.

## 1. Get the release

Confirm the host address and console access, then take a VM snapshot. Run the following commands on the target VM. Use a new directory owned by root. If you already have the source, verify the release tag and skip cloning it again.

```bash
sudo apt-get update
sudo apt-get install -y git ca-certificates
sudo git clone --no-checkout https://github.com/ddubogray98-lang/ai-office.git /opt/ai-office-2.1.0
sudo git -C /opt/ai-office-2.1.0 checkout --detach refs/tags/v2.1.0-rc.1
sudo git -C /opt/ai-office-2.1.0 rev-parse HEAD
sudo git -C /opt/ai-office-2.1.0 status --short
```

Check [acceptance status](TESTS.en.md) first. If the tag has not been published, stop before installation. For isolated evaluation only, substitute a reviewed full commit ID for the tag. Confirm the checkout matches the intended revision and has no local changes.

## 2. Install on a fresh VM

If `/srv/ai-office/.office-ready` exists, skip to section 3. If you find a partial installation, stop and investigate. Keep existing directories and users intact. Check for conflicts with other services and database clusters before proceeding.

```bash
sudo bash /opt/ai-office-2.1.0/install.sh plan
```

Review the plan. If the server is ready and the checks pass, install AI Office and verify the result.

```bash
sudo bash /opt/ai-office-2.1.0/install.sh install
sudo bash /opt/ai-office-2.1.0/install.sh verify
```

The installer creates user accounts, workspaces, 13 Git repositories with 26 working copies, and a local PostgreSQL cluster with three databases. It also sets up the MCP servers, sockets, background services, and timers. You supply your own credentials, keys, and project data.

If the installation fails before it writes the readiness marker, record the cause and get the owner's permission before restoring the clean VM snapshot. After a successful installation, go to section 4.

## 3. Upgrade a public installation

Use the updater from the reviewed 2.1.0 package for each step. Preserve the old source and a recoverable VM snapshot. Close chats, drain active jobs and agree on a maintenance window. Keep OS and PostgreSQL major versions unchanged. Custom installations require a separate migration plan.

| Current version | Next step |
|---|---|
| 1.0.0 on Debian 13 with PostgreSQL 17 | First apply upgrades two worker scripts to 1.1.0. Confirm the version, then run a second plan and apply. |
| 1.1.0 / 2.0.0 (RC) | Apply installs the managed files for 2.1.0 and restarts both background workers. |
| 2.1.0 | The updater checks the managed files. No upgrade is needed. |

Upgrades preserve personal Git worktrees. Check the installed skills under the shared company directory before reconciling local edits. Rollback restores managed files and retains the new flow tables, history and role registration. Stop manual or scheduled flow ticks before a rollback.

Run the local plan. The optional update.sh check command queries GitHub for the latest public tag.

```bash
sudo bash /opt/ai-office-2.1.0/update.sh plan
```

Review the plan for this step. If a local file differs, preserve the change and reconcile it before proceeding. After approval, apply one step and check the resulting version.

```bash
sudo bash /opt/ai-office-2.1.0/update.sh apply
sudo cat /srv/ai-office/.office-version
```

Once the version reads 2.1.0, verify the installation.

```bash
sudo bash /opt/ai-office-2.1.0/install.sh verify
```

### Recovery

Protect the verified copies and three database dumps under /var/backups/ai-office. These sequential dumps exclude cluster-wide roles. If the updater reports an interrupted step or rollback is needed, keep the same package and check available space. Use the recorded recovery point for that step.

```bash
sudo bash /opt/ai-office-2.1.0/update.sh rollback
```

A rollback of the 2.1 step restores the previous application files and restarts the workers. Database contents stay in place. Check service logs and the version marker. A full disaster recovery requires an independently tested backup.

## 4. Sign in for the first time

Follow the [remote access guide](REMOTE.en.md), then try the [first assignment](WORKFLOW.en.md). Check the server name, your username, and the project directory `/srv/ai-office/Компания`. Each user controls their Codex sign-in, project trust, and paid model calls. To test startup after a reboot, restart the VM during an agreed maintenance window and run `verify` again.
