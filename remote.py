"""SSH enrollment helpers. No network calls, private key reads, or sshd edits."""
import argparse
import os
from pathlib import Path
import re
import subprocess
import sys


def require(test, reason):
    if not test:
        raise SystemExit(reason)


def profile(args):
    # Host / jump fields are data, never shell commands or arbitrary config.
    require(re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9.-]{0,252}", args.host),
            "Use a DNS name or IPv4 address")
    require(1 <= args.port <= 65535, "Invalid TCP port")
    if args.jump:
        require(re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,79}", args.jump),
                "Specify a preconfigured SSH alias for the jump host")
    key = Path.home() / ".ssh" / ("office-" + args.owner)
    require(not re.search(r'[\r\n"$%]', str(key)), "Review your key path manually")
    print(f"""Host office-{args.owner}
    HostName {args.host}
    Port {args.port}
    User ai-{args.owner}
    IdentityFile "{key.as_posix()}"
    IdentitiesOnly yes
    StrictHostKeyChecking ask
    ForwardAgent no
    ServerAliveInterval 30
    ConnectTimeout 12""")
    if args.jump:
        print("    ProxyJump " + args.jump)


def enroll(args):
    import fcntl
    import pwd
    import stat

    account = pwd.getpwuid(os.getuid())
    user = "ai-" + args.owner
    home = Path("/home") / user
    require(account.pw_name == user and Path(account.pw_dir) == home and
            os.getuid() == os.geteuid(), "Run as the selected Office account, never root")
    raw = sys.stdin.buffer.read(4097)
    fields = raw.strip().split()
    require(len(raw) <= 4096 and len(raw.splitlines()) == 1 and len(fields) >= 2
            and fields[0] == b"ssh-ed25519"
            and re.fullmatch(rb"[A-Za-z0-9+/]+={0,2}", fields[1]), "One Ed25519 public key required")
    key = b" ".join(fields[:2]) + b"\n"
    check = subprocess.run(["/usr/bin/ssh-keygen", "-l", "-E", "sha256", "-f", "-"],
                           input=key, capture_output=True, check=True)
    require(check.stdout.decode().split()[1] == args.fingerprint, "Public key fingerprint mismatch")
    ssh = home / ".ssh"
    for folder in (home, ssh):
        st = folder.lstat()
        require(stat.S_ISDIR(st.st_mode) and st.st_uid == os.getuid() and
                not st.st_mode & 0o077, "Unsafe home or .ssh permissions")
    path = ssh / "authorized_keys"
    flags = os.O_RDWR | os.O_APPEND | os.O_NOFOLLOW | os.O_NONBLOCK
    if args.apply:
        flags |= os.O_CREAT
    elif not os.path.lexists(path):
        print("Would create authorized_keys and enroll", args.fingerprint)
        return
    with os.fdopen(os.open(path, flags, 0o600), "a+b") as file:
        fcntl.flock(file, fcntl.LOCK_EX)
        st = os.fstat(file.fileno())
        require(stat.S_ISREG(st.st_mode) and st.st_uid == os.getuid() and
                st.st_nlink == 1 and st.st_size <= 1024*1024 and not st.st_mode & 0o077,
                "Unexpected authorized_keys type, size or permissions")
        file.seek(0)
        existing = file.read()
        for line in existing.splitlines():
            if fields[1] in line.split():
                require(line.split()[:2] == fields[:2],
                        "Key appears in a restricted entry or comment. Review it manually.")
                print("Public key already present")
                return
        if not args.apply:
            print("Would append", args.fingerprint)
            return
        file.write((b"\n" if existing and not existing.endswith(b"\n") else b"") + key)
        file.flush()
        os.fsync(file.fileno())
        print("Public key added. Test from another session before closing the administrator console.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    client = commands.add_parser("profile", help="Print one SSH stanza. Does not edit files.")
    client.add_argument("host")
    client.add_argument("--port", type=int, default=22)
    client.add_argument("--jump", help="Existing local jump host alias")
    server = commands.add_parser("enroll", help="Read one public key from stdin. Default is dry run.")
    server.add_argument("fingerprint", help="Trusted owner key SHA256 fingerprint")
    server.add_argument("--apply", action="store_true")
    for command in (client, server):
        command.add_argument("--owner", choices=("first", "second"), required=True)
    options = parser.parse_args()
    (profile if options.command == "profile" else enroll)(options)
