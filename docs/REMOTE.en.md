# Set up a remote Codex workspace

[Русский](https://github.com/ddubogray98-lang/ai-office/blob/v1.1.0/docs/REMOTE.md) · [Detailed setup for Windows, Linux, and macOS](https://github.com/ddubogray98-lang/ai-office/blob/v1.1.0/docs/CONNECT.en.md)

AI Office is installed, but Codex on your laptop still shows only local folders. This guide takes you from that point to opening the remote project, signing in with your own account, and reading the company’s project record. The agent on your laptop and the agent with administrative access to the server can be different.

**Copy this into a local chat**

> Help me connect Codex to my AI Office server. Read https://github.com/ddubogray98-lang/ai-office/blob/v1.1.0/docs/REMOTE.en.md. Check the network route, OpenSSH, and existing profile names. Help me set up a dedicated key and SSH profile on this computer. If you have no administrative access, prepare exact instructions for the administrator. Check the fingerprints, test the connection, and help me open the company project in Codex. I’ll sign in to ChatGPT myself. Leave network rules and company assignments unchanged.

### 1. Decide where to run each step

| On the owner’s laptop | On the Office server |
|---|---|
| Check the address, port, and route. Create a personal key pair. | Confirm the address, assigned login, and host key fingerprint over a trusted channel. |
| Share only the public key and verify its fingerprint. | Add the verified public key to the assigned account. |
| Create the connection profile and open the browser to sign in. | Run the CLI as the owner. |
| Select the remote project in Codex. | Confirm the working directory and access to company memory. |

For the first owner, use the SSH alias `office-first`, Linux login `ai-first`, and helper argument `first`. For the second, substitute `office-second`, `ai-second`, and `second` throughout, including in file paths. Both owners open `/srv/ai-office/Компания`. If SSH is missing, start with the [server setup guide](https://github.com/ddubogray98-lang/ai-office/blob/v1.1.0/docs/CONNECT.en.md#if-the-new-vm-has-no-ssh-server). Keep the administrative console open until you have tested a second independent login.

On the same network, use the verified DNS name or address. From another network, use an approved route such as a corporate VPN or a dedicated bastion. If the server is behind NAT, ask the administrator which endpoint you can reach. Keep PostgreSQL, MCP, Codex App Server, and the browser sign-in callback port off the public internet.

### 2. Add the owner’s public key

Follow the [key generation instructions](https://github.com/ddubogray98-lang/ai-office/blob/v1.1.0/docs/CONNECT.en.md#3-create-your-personal-key-on-your-computer) on the laptop. The owner keeps the private key and passphrase. The administrator checks two fingerprints. The server’s host key fingerprint identifies the machine. The owner’s public key fingerprint identifies the key to authorise. Confirm the latter through a trusted channel independent of the file transfer.

In a root shell, the administrator creates `/root/office-enrollment` with mode 700 and saves the public line in a new file at `/root/office-enrollment/office-owner.pub`. The root shell handles input redirection in both commands below. The helper itself runs as the selected owner without root privileges. Back up the existing access list first. The input file must contain one Ed25519 public key. Replace the fingerprint placeholder with the verified value.

```bash
sudo -u ai-first python3 -I /opt/ai-office-1.1.0/remote.py enroll 'SHA256:REPLACE_WITH_OWNER_FINGERPRINT' --owner first < /root/office-enrollment/office-owner.pub
```

Review the result. To add the key, repeat the check with the explicit apply flag.

```bash
sudo -u ai-first python3 -I /opt/ai-office-1.1.0/remote.py enroll 'SHA256:REPLACE_WITH_OWNER_FINGERPRINT' --owner first --apply < /root/office-enrollment/office-owner.pub
```

The helper adds a single line without a comment. Running it again with the same key leaves the existing entry in place. If that key already has access restrictions, review the conflict manually. If your agent cannot reach the server, give the administrator the assigned login, public key line, confirmed fingerprint, and both commands. Keep tokens private. The administrator does not need the owner’s password.

### 3. Prepare the SSH profile on the laptop

If you have a local copy of the release at `/opt/ai-office-1.1.0`, use the following command to print a profile. Substitute your actual hostname and port. On Windows, use the absolute path to the downloaded script with your local Python 3 interpreter, or [write the profile by hand](https://github.com/ddubogray98-lang/ai-office/blob/v1.1.0/docs/CONNECT.en.md#5-test-ssh-from-your-computer). The `profile` command only prints text.

```bash
python3 /opt/ai-office-1.1.0/remote.py profile office.example.org --port 22 --owner first
```

For an assigned bastion, verify its profile first, then add `--jump office-bastion`. Back up your SSH client configuration and add the block once, taking existing `Host` and `Match` rules into account. Confirm that `IdentityFile` points to your local key. Inspect the output of `ssh -G` and compare the server fingerprint on first login against the value received through an independent channel. Once verified, set `StrictHostKeyChecking yes`. If the key has a passphrase, unlock it in the local SSH agent available to Codex.

```bash
ssh -G office-first
ssh office-first "id -un && hostname && cd /srv/ai-office/Компания && pwd"
ssh -o BatchMode=yes office-first "/home/ai-first/.local/bin/codex --version"
```

### 4. Sign in to Codex with your own account

On the laptop, open **Settings → Connections → SSH → Add** in Codex. Select `office-first` and enable it. If the built-in sign-in succeeds, check the status and skip to the project. If the server has no browser and device-code sign-in is unavailable, use [browser sign-in over SSH](https://learn.chatgpt.com/docs/auth). Run one sign-in attempt at a time. Close any unfinished attempt holding the local port.

**On the laptop**, open an interactive terminal as the owner. This command temporarily binds a port to the laptop’s loopback interface. Leave the firewall unchanged.

```bash
ssh -o ExitOnForwardFailure=yes -L 127.0.0.1:1455:127.0.0.1:1455 office-first
```

**In the remote shell that opens**, confirm you are `ai-first`. If the status already shows that the intended account is signed in, skip the last command.

```bash
id -un
/home/ai-first/.local/bin/codex login status
/home/ai-first/.local/bin/codex login
```

Open the link printed by the CLI in a browser on the same laptop. Sign in to your own ChatGPT account and approve access. Keep the link and redirect URL out of chats and logs. Leave SSH open until the remote terminal confirms success. If the CLI reports a different callback port, stop the attempt and replace both port numbers in the tunnel command with the reported value.

```bash
/home/ai-first/.local/bin/codex login status
exit
```

Exiting the shell closes the temporary tunnel. If the server prohibits port forwarding, ask the administrator which sign-in method is permitted. A 403 response needs a separate check of service availability and account access. The tunnel only delivers the browser callback.

### 5. Verify the remote session

Choose `/srv/ai-office/Компания` as the project folder in the connection panel. If the folder picker shows your home directory, enter the full path and press Enter. Confirm **Use folder**. Open a new remote chat and ask the following.

> Read-only check. Report your hostname, Linux username, and working directory. Check that company_memory is available, open the ai-office project record, and show its title. Do not create or change anything, including read receipts.

Check the host, account, directory, and project record against the expected values. Review trust for the project and its hooks separately. If the owner has authorised model usage, test a model response and a training assignment. Report SSH connectivity, Codex sign-in, register access, model execution, and assignment completion as separate results.
