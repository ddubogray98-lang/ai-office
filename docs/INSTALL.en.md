# Install or upgrade AI Office · 1.1.0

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
sudo git clone --depth 1 --branch v1.1.0 https://github.com/ddubogray98-lang/ai-office.git /opt/ai-office-1.1.0
sudo git -C /opt/ai-office-1.1.0 status --short
```

**Prefer an archive?** Download the attached package from the [release page](https://github.com/ddubogray98-lang/ai-office/releases/tag/v1.1.0). The checksum applies only to the attached archive. GitHub packages its automatic “Source code” downloads differently. Verify the source and inspect the contents before running anything with elevated privileges.

```bash
sudo apt-get update
sudo apt-get install -y curl ca-certificates
sudo mkdir /opt/office-download-1.1.0
cd /opt/office-download-1.1.0
sudo curl -fLO https://github.com/ddubogray98-lang/ai-office/releases/download/v1.1.0/ai-office-v1.1.0.tar.gz
sudo curl -fLO https://github.com/ddubogray98-lang/ai-office/releases/download/v1.1.0/SHA256SUMS
sha256sum -c SHA256SUMS && sudo mkdir /opt/ai-office-1.1.0 && sudo tar --no-same-owner --strip-components=1 -xzf /opt/office-download-1.1.0/ai-office-v1.1.0.tar.gz -C /opt/ai-office-1.1.0
```

## 2. Install on a fresh VM

If `/srv/ai-office/.office-ready` exists, skip to section 3. If you find a partial installation, stop and investigate. Keep existing directories and users intact. Check for conflicts with other services and database clusters before proceeding.

```bash
sudo bash /opt/ai-office-1.1.0/install.sh plan
```

Review the plan. If the server is ready and the checks pass, install AI Office and verify the result.

```bash
sudo bash /opt/ai-office-1.1.0/install.sh install
sudo bash /opt/ai-office-1.1.0/install.sh verify
```

The installer creates user accounts, workspaces, 13 Git repositories with 26 working copies, and a local PostgreSQL cluster with three databases. It also sets up the MCP servers, sockets, background services, and timers. You supply your own credentials, keys, and project data.

If the installation fails before it writes the readiness marker, record the cause and get the owner's permission before restoring the clean VM snapshot. After a successful installation, go to section 4.

## 3. Upgrade an existing public installation

This release supports upgrades from **the public 1.0.0 release on Debian 13**. Keep the old source directory. Run the commands below from the new release on the existing server. Close active chats with agents, wait for the queue to drain, and take a VM snapshot before making changes. Keep the same OS and PostgreSQL major version throughout the upgrade.

```bash
sudo bash /opt/ai-office-1.1.0/update.sh check
sudo bash /opt/ai-office-1.1.0/update.sh plan
```

The first command asks GitHub for the latest public release number. The second builds a local plan and works offline. Review the plan before applying it.

```bash
sudo bash /opt/ai-office-1.1.0/update.sh apply
sudo bash /opt/ai-office-1.1.0/install.sh verify
```

The upgrade replaces only the two isolated worker scripts and updates the version marker. Each worker picks up the new code on its next launch. Services keep running, databases stay in place, and the updater leaves user documents untouched. The guides, updater, and SSH helper stay in the new release directory.

If either target file contains local edits, the updater stops before replacing it. Compare the local changes with both release versions and ask the owner how to handle them. Running `apply` again on 1.1.0 leaves the installation in place.

### Backups and rollback

The updater keeps verified file copies and logical backups of all three databases in `/var/backups/ai-office`. These backups contain private data. Restrict access and transfer them to the owner's approved backup storage.

If verification fails, the updater restores the previous files. To roll back a successful upgrade, run the following command.

```bash
sudo bash /opt/ai-office-1.1.0/update.sh rollback
```

Rollback restores the 1.0.0 code and keeps events recorded after the upgrade. It leaves the databases untouched. If an interruption leaves the upgrade unfinished, run `plan` again and follow the recovery instructions it prints. For serious damage, recover to a separate copy first. This release does not migrate custom installations, database schemas, or operating systems.

Check free disk space before recovering an interrupted update. The three sequential database dumps do not include cluster-wide roles. Keep a VM snapshot for complete recovery.

## 4. Sign in for the first time

Follow the [remote access guide](https://github.com/ddubogray98-lang/ai-office/blob/v1.1.0/docs/REMOTE.en.md), then try the [first assignment](https://github.com/ddubogray98-lang/ai-office/blob/v1.1.0/docs/WORKFLOW.en.md). Check the server name, your username, and the project directory `/srv/ai-office/Компания`. Each user controls their Codex sign-in, project trust, and paid model calls. To test startup after a reboot, restart the VM during an agreed maintenance window and run `verify` again.
