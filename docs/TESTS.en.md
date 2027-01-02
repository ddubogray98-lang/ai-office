# AI Office 2.1 release candidate

- 27 tests passed on Windows and Debian. Six additional checks covered the leading memory directive, including a phrase inside a longer assignment.
- Debian 13 / PostgreSQL 17 passed a fresh container installation of the initial candidate. The final review then tightened manual review, registry ownership, passport validation and checkpoint retries. A clean boot of the final revision on a full VM remains untested.
- Ubuntu 24.04 / PostgreSQL 16 upgraded from 1.1.0, rolled back and reapplied. On this intermediate build the synthetic job reached completion. A missing project caused a checkpoint retry. After registration the checkpoint received a receipt.
- Ubuntu 26.04 / PostgreSQL 18 upgraded from 2.0.0-rc.1, rolled back and reapplied with the final passport check. Both owners passed verification. The [example portfolio](flow/portfolio.json) rejected a missing passport before dispatch. After registration it reached complete with a verified sum of 15 and a memory receipt.
- Queue and PostgreSQL operations used disposable containers. Model responses were test doubles. The optional scheduler units passed static validation. Live model authentication, timer execution under a running systemd, VM reboot and disaster recovery remain outside these tests.

[Run the example](FLOWS.en.md)

# AI Office 2.0 · acceptance status

On 27 December 2026, the candidate installed in clean amd64 containers with system packages preinstalled on Debian 13, Ubuntu 24.04 and Ubuntu 26.04. Checks covered both accounts, 164 profile and operation combinations per account, 76 roles, MCP connectivity and reading queue status.

For the upgrade rehearsal we restored the two application trees from 1.1.0 while keeping the test databases. Each system passed plan, apply, repeat plan, rollback to 1.1.0 and reapply. On Debian we also restored the two differing 1.0.0 files and tested the two-step upgrade through 1.1.0. Nine test groups passed after upgrade. Unit tests covered interruption and error handling.

A full VM reboot, owner sign-in, live inference on a fresh install and full VM recovery remain unverified. The public library includes notes and references. Private archives are excluded. Handoff acknowledgement and evidence checks run in the CLI. Trusted founders have database access outside that interface.

## Release 1.1.0 test report

[Русский](TESTS.md)

Each distribution ran in a separate clean amd64 container. We provisioned OS packages first and used the installer’s container-test mode. A fourth container started with the public v1.0.0 tag to exercise the upgrade. No live company data was mounted.

| Scenario | Python | PostgreSQL | Local checks |
|---|---|---|---|
| Ubuntu 24.04 LTS, fresh | 3.12 | 16 | Passed |
| Debian 13, fresh | 3.13 | 17 | Passed |
| Ubuntu 26.04 LTS, fresh | 3.14 | 18 | Passed |
| Debian 13, 1.0.0 → 1.1.0 | 3.13 | 17 | Passed |

## What ran

- Both local owners on each system had 13 work areas, 76 profiles, four bundled skills and six configured hook events. We invoked SessionStart manually. All seven MCP servers initialized. Checks read the company record, department catalogs and queue report. Generated units passed systemd-analyze verify.
- On all four systems the first owner ran office-chat check standard. The temporary session selected Sol with workspaceWrite and on-request. No task was sent to a model.
- On Ubuntu 24.04 we enrolled a disposable SSH public key after a dry run. A second enrollment left one entry. A real OpenSSH connection inside the test environment verified the profile, server fingerprint, noninteractive login, local port 1455 binding, remote directory and CLI version. This did not test an external network or a personal browser login.
- We added an event and a local note to 1.0.0. The planner refused to overwrite a modified worker. After restoring the original we applied the update twice, rolled back, compared the worker byte for byte and upgraded again. The note survived and the second owner could read the event. An extra local skill also survived.
- Both backup files were checked and pg_restore read all three archives. An injected verification failure triggered automatic file recovery. No database was restored from a dump.

## What to verify on the target VM

The container harness uses pg_ctl. A production installation uses apt and a booted systemd host. Verify cold boot, socket activation, isolation, the real SSH path, client trust and personal sign-in. With permission to consume model quota, run a training assignment and inspect its independent review. Test full snapshot recovery separately before using client data.
