# Release 1.1.0 test report

[Русский](https://github.com/ddubogray98-lang/ai-office/blob/v1.1.0/docs/TESTS.md)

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
