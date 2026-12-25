# Connect to your AI Office server

[Русский](https://github.com/ddubogray98-lang/ai-office/blob/v1.1.0/docs/CONNECT.md) · [Installation](https://github.com/ddubogray98-lang/ai-office/blob/v1.1.0/docs/INSTALL.en.md) · [Your first project](https://github.com/ddubogray98-lang/ai-office/blob/v1.1.0/docs/WORKFLOW.en.md)

Once your administrator has installed AI Office, each founder connects from their own computer. Both people can open the same project, see the same decisions, and pick up each other’s work. Each person keeps their own SSH key, Codex sign-in, and chat history.

This guide covers AI Office 1.1.0 on a dedicated amd64 VM with systemd. The client can run on Windows, Linux, or macOS. The server components depend on the distribution.

| Server OS | Python | PostgreSQL |
|---|---|---|
| Debian 13 | 3.13 | 17 |
| Ubuntu 24.04 LTS | 3.12 | 16 |
| Ubuntu 26.04 LTS | 3.14 | 18 |

Use the SSH route your administrator provides. For remote access, that may mean connecting to an approved VPN first. Step 2 also covers new servers that still need OpenSSH.

| Setting | First founder | Second founder |
|---|---|---|
| Linux user | `ai-first` | `ai-second` |
| Local SSH alias | `office-first` | `office-second` |
| Folder to open in Codex | `/srv/ai-office/Компания` | `/srv/ai-office/Компания` |
| Personal working copies | `/srv/ai-office/first/Работа` | `/srv/ai-office/second/Работа` |
| Remote Codex CLI | `/home/ai-first/.local/bin/codex` | `/home/ai-second/.local/bin/codex` |

The examples use the first account. For the second, replace `ai-first` with `ai-second` and `office-first` with `office-second` throughout. If you’re working alone, leave the second account without a key or a Codex sign-in.

The built-in skills and staff conversations are in Russian. Copy the Cyrillic folder names exactly as shown, even if your desktop is in English.

## 1. Ask your local agent to check the setup

Give the agent on your computer this guide and the following request.

> Help me connect to an existing AI Office installation. Check my operating system, OpenSSH, the approved route, and any existing profiles that might conflict. Keep my other SSH connections intact. Leave key generation, fingerprint confirmation, passphrase entry, and Codex sign-in to me. Never read private keys or authentication files. Check that SSH works without prompting. Then help me open the remote project. Do not submit jobs or change company data.

Verify SSH, Codex sign-in, and a model call separately. A working SSH session only proves that you can reach the server under your own account.

## 2. Get the server details from your administrator

Ask for the hostname, SSH port, connection route, and your assigned Linux username. The administrator should also give you the **server’s host key fingerprint** over a trusted channel. They can obtain it from the VM console.

```bash
sudo ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub
```

If the server uses a different host key algorithm, the administrator should provide its fingerprint and adapt the first-login command in step 5. Confirm the fingerprint before trusting the host.

### Choose a route to the VM

| Route | Settings for `office-first` |
|---|---|
| Local network | Use the VM’s internal hostname or address and SSH listening port. |
| Routed VPN | Connect the owner’s computer to the VPN, confirm a route to the VM, and use its internal address. Ask the administrator about overlapping subnets. |
| Approved NAT forwarding | Use the gateway hostname and the external port assigned by the administrator. The gateway must forward that port to this VM’s SSH listener and restrict inbound sources. Verify the destination VM’s fingerprint. |
| Bastion | Use the VM hostname and port reachable from the bastion. Add `ProxyJump office-bastion` to the destination profile in step 5. Configure and verify the separate `office-bastion` profile with the account you were issued. |

A VPN that gives you internet access may have no route to the VM. If the site is behind carrier-grade NAT, ask the administrator about a routed VPN or bastion. Keep inbound access restricted. For a bastion, verify both fingerprints and both sign-ins. Keep `ForwardAgent no`. Use a separate alias for each route if the settings differ. See [OpenSSH’s ProxyJump reference](https://man.openbsd.org/ssh_config#ProxyJump).

### If the new VM has no SSH server

Only an administrator with the owner’s permission should do this. If SSH already works, skip the installation.

1. Open a provider or hypervisor console **independently of SSH**. Test `sudo -v`, confirm access to network rules, and verify that you can reopen the console after a disconnect. Save the current settings and take a VM snapshot. Resolve any missing recovery access before proceeding.
2. Check `command -v sshd`, `systemctl status ssh.socket ssh.service --no-pager`, and `sudo ss -ltnp`. On Ubuntu, the socket may be listening even when the sshd process is inactive. A missing unit alone does not establish a fault.
3. Before installing, restrict inbound access at the network perimeter to the approved network or VPN. The package may automatically start a listener. Wait until that restriction is in place.

```bash
sudo apt-get update
sudo apt-get install -y openssh-server
sudo /usr/sbin/sshd -t
```

If validation fails, investigate from the console before starting anything. If validation succeeds and neither unit is active, a standard new installation can use `sudo systemctl enable --now ssh.service`. Keep existing socket activation when `ssh.socket` is active. Run `sudo ss -ltnp` again to confirm the actual port. Leave root SSH access and password authentication disabled where already disabled.

4. After steps 3–5, sign in from the owner’s computer in a new window. Repeat in a second independent session before closing the administrator’s console or the original session. If the test fails, restore the previous access rules and configuration from the console. See [Ubuntu’s OpenSSH documentation](https://documentation.ubuntu.com/server/how-to/security/openssh-server/).

For agent-assisted setup, see the [remote access guide](https://github.com/ddubogray98-lang/ai-office/blob/v1.1.0/docs/REMOTE.en.md).

## 3. Create your personal key on your computer

Use the block for your operating system. If the key path is taken, check what the existing key is for and choose an unused name. Enter a passphrase only at the local OpenSSH prompt.

### Windows PowerShell

```powershell
Get-Command ssh, ssh-keygen
$folder = Join-Path $HOME '.ssh'
$key = Join-Path $folder 'office-first'
if ((Test-Path -LiteralPath $key) -or (Test-Path -LiteralPath "$key.pub")) {
    throw 'Key path already in use'
}
New-Item -ItemType Directory -Force -Path $folder | Out-Null
ssh-keygen -t ed25519 -f "$key" -C "office-first"
if ($LASTEXITCODE -ne 0) { throw 'Key generation failed' }
ssh-keygen -lf "$key.pub"
Get-Content -LiteralPath "$key.pub"
Join-Path $folder 'config'
$key.Replace('\','/')
```

### Linux or macOS terminal

```bash
(
  set -eu
  umask 077
  mkdir -p "$HOME/.ssh"
  key="$HOME/.ssh/office-first"
  if [ -e "$key" ] || [ -e "$key.pub" ]; then
    echo 'Key path already in use' >&2
    exit 1
  fi
  ssh-keygen -t ed25519 -f "$key" -C office-first
  ssh-keygen -lf "$key.pub"
  cat "$key.pub"
  printf '%s\n' "$HOME/.ssh/config" "$key"
)
```

The last two paths are your SSH configuration file and the value for `IdentityFile`. Keep the private key on this computer. Send the administrator **only the public line beginning with `ssh-ed25519`**. Confirm its fingerprint independently. This fingerprint identifies your personal key. The server has its own fingerprint from step 2.

## 4. Administrator only — install the public key

1. Run `getent passwd ai-first` and confirm that the home directory is `/home/ai-first`.
2. Run `ssh-keygen -lf -` with the single public line on standard input. Compare the fingerprint with the owner over a trusted channel.
3. Preserve existing entries. Add the verified line once to `/home/ai-first/.ssh/authorized_keys`. The user `ai-first` should own both `/home/ai-first/.ssh` (mode 700) and the file (mode 600). Investigate unexpected symbolic links before writing.
4. Keep the administrative console open until the owner has logged in successfully. Each founder needs a separate key.

## 5. Test SSH from your computer

Back up the local configuration file shown in step 3. Inspect existing rules, then add a single profile. Replace each placeholder, including the angle brackets. The key path refers to the private key on **your computer**. On Windows, use forward slashes. Earlier wildcard rules can affect the final settings.

```sshconfig
Host office-first
    HostName <host>
    Port <port>
    User ai-first
    IdentityFile "<absolute-path-to-your-private-key>"
    IdentitiesOnly yes
    ForwardAgent no
    StrictHostKeyChecking ask
    ConnectTimeout 12
    ServerAliveInterval 30
```

Inspect the effective profile, then make an interactive connection. Compare the server fingerprint with the one from step 2. Stop and contact your administrator if they differ.

```text
ssh -G office-first
ssh -o HostKeyAlgorithms=ssh-ed25519 office-first "id -un && hostname && cd /srv/ai-office/Компания && pwd"
```

Expect your assigned Linux username, the VM’s hostname, and `/srv/ai-office/Компания`. Once the verified host key is saved, change the profile to `StrictHostKeyChecking yes`. Unlock your key in the local SSH agent that Codex can access. The following check should return your username and the remote CLI version without a password prompt.

```text
ssh -o BatchMode=yes office-first "id -un && /home/ai-first/.local/bin/codex --version"
```

## 6. Open the remote project in Codex

1. Open **Settings → Connections → SSH → Add** and select your alias. Labels may vary by version.
2. Sign in personally on the remote connection. If the client offers only a terminal sign-in, run `/home/ai-first/.local/bin/codex login` in your remote terminal and follow the prompts. Keep sign-in codes, temporary links, and tokens private. If the server has no browser and device-code sign-in is unavailable, follow [temporary SSH forwarding for browser sign-in](https://github.com/ddubogray98-lang/ai-office/blob/v1.1.0/docs/REMOTE.en.md#4-sign-in-to-codex-with-your-own-account).
3. Choose **`/srv/ai-office/Компания`** as the project folder. Review the project instructions, hook commands, and MCP servers before granting trust. Each owner makes that decision separately.
4. Start a new chat in the remote project. Ask the agent to report the current user, host, and working directory.

If the alias is missing, refresh the SSH list and compare it with `ssh -G office-first` on your computer. If the folder picker opens at `/home/ai-first`, replace that path with `/srv/ai-office/Компания`, press Enter, and choose **Use folder**. If the picker did not open, add a project under the connected SSH host. Check the remote host indicator before starting a chat. A local folder with the same name can look identical in the sidebar.

Run these checks in the remote terminal. They do not submit any jobs.

```bash
cd /srv/ai-office/Компания
id -un
hostname
pwd
/home/ai-first/.local/bin/codex login status
/home/ai-first/.local/bin/codex mcp list
/srv/ai-office/operations-v1/staff prepare 04-04
/srv/ai-office/operations-v1/office report
systemctl is-active office-background@ai-first.service office-models@ai-first.timer
```

Ask the remote agent to read the project register and your inbox without marking anything as read. On a new installation, expect an empty work queue and an analyst profile that loads without customer files. An active service shows that a process is running. To verify model access, use your own account for an approved model call after sign-in.

## 7. Troubleshoot the connection

| Symptom | What to check |
|---|---|
| Connection timed out | Confirm the hostname, port, and route with the administrator. |
| Host key changed | Stop. Ask the administrator to investigate from the VM console. |
| Permission denied (publickey) | Compare the username, public key fingerprint, ownership, and permissions on the server. |
| Interactive SSH works but batch mode fails | Check that the key is unlocked in the SSH agent available to Codex. |
| SSH works but the model fails | Check the remote Codex sign-in, account eligibility, and usage limits. |
| Company tools are missing | Check the remote folder, project trust, MCP list, and startup log. |
| Another founder cannot see a result | Compare the server, project registration, active revision, published documents, and queue history. |

For troubleshooting, share the time, operation, error code, and a redacted result. Keep personal files, authentication settings, and customer logs private.

**Next step** — [ask for a project briefing and preview your first assignment](https://github.com/ddubogray98-lang/ai-office/blob/v1.1.0/docs/WORKFLOW.en.md).
