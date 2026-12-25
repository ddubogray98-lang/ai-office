"""Materialize identities and systemd units on a clean Debian or Ubuntu host."""
import json
import pwd
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path("/srv/ai-office")
COMPANY = ROOT / "Компания"
UNITS = Path("/etc/systemd/system")
OPS = ROOT / "operations-v1"
AREAS = ("Управление", "Регламенты", "Ядро", "Инструменты", "ИИ-агенты",
         "Навыки", "База знаний", "Исследования", "Коммерция", "Контроль качества",
         "Разработка", "Внедрение и сопровождение", "Аналитика и проектирование")


def uid(user):
    return pwd.getpwnam(user).pw_uid


def render_worker(body: str) -> str:
    """Never assume uid allocation order, even inside the isolated root."""
    people = {uid(x): x for x in ("ai-first", "ai-second")}
    body = body.replace('PEOPLE = {1002: "ai-first", 1003: "ai-second"}',
                        'PEOPLE = ' + repr(people))
    body = body.replace('"ai-analyst": (994,', f'"ai-analyst": ({uid("ai-analyst")},')
    return body.replace('"ai-lead": (995,', f'"ai-lead": ({uid("ai-lead")},')


def workers(major: str):
    if major not in {"16", "17", "18"}:
        raise ValueError("Unsupported PostgreSQL version")
    python = Path(sys.executable).resolve()
    systemd = int(subprocess.check_output(
        ["systemctl", "--version"], text=True).split()[1])
    for src in ("departments-v1/specialist.py", "launch-v1/worker.py"):
        file = ROOT / src
        file.write_text(render_worker(file.read_text()))
    catalog = ROOT / "departments-v1/catalog.json"
    departments = json.loads(catalog.read_text())
    for entry in departments.values():
        entry.update(uid=uid(entry["worker"]), lead_uid=uid(entry["lead"]))
    catalog.write_text(json.dumps(departments, ensure_ascii=False, indent=2))
    jail = ROOT / "launch-v1/jail"
    for folder in ("usr/lib", "usr/lib64", "usr/bin", "opt/runner", "opt/venv", "work",
                   "tmp", "run/ai-office-db", "etc", "dev", "proc", "sys", "root", "var"):
        (jail / folder).mkdir(parents=True, exist_ok=True)
    for name in ("bin", "lib", "lib64"):
        (jail / name).symlink_to("usr/" + name)
    (jail / "usr/bin/python3").symlink_to(python)
    for name in (python.relative_to("/"), "opt/runner/worker.py", "opt/runner/catalog.json"):
        (jail / name).touch()
    shutil.copyfile("/etc/ld.so.cache", jail / "etc/ld.so.cache")
    sockets = ["vault6.socket"]
    for entry in departments.values():
        for user in (entry["lead"], entry["worker"]):
            modes = {"depart": "departments-v1/specialist.py",
                     "practice": "departments-v1/specialist.py"}
            if user in ("ai-analyst", "ai-lead"):
                modes.update(live="launch-v1/worker.py", test="launch-v1/worker.py")
            for mode, script in modes.items():
                stem = f"office-{user}-{mode}"
                for suffix in (".socket", "@.service"):
                    template = Path("units/worker" + suffix + ".in").read_text()
                    template = template.replace("@PYTHON@", str(python))
                    if systemd < 257:
                        # Ubuntu 24.04 lacks PrivatePIDs. Retain ProtectProc and the jail.
                        template = template.replace("PrivatePIDs=yes\n", "")
                    text = template.replace("@ROLE@", user).replace("@UID@", str(uid(user)))
                    (UNITS / (stem + suffix)).write_text(
                        text.replace("@MODE@", mode).replace("@SCRIPT@", script))
                sockets.append(stem + ".socket")
    for source in (Path("units"), OPS, ROOT / "documents-v1"):
        for path in source.iterdir():
            if path.suffix in (".timer", ".socket", ".service"):
                if path.name == "ai-office-db.service":
                    (UNITS / path.name).write_text(path.read_text().replace("@PG@", major))
                else:
                    shutil.copyfile(path, UNITS / path.name)
    (ROOT / "sockets.list").write_text("\n".join(sockets)+"\n")


def git(*args):
    subprocess.run(["git", *map(str, args)], check=True, stdout=subprocess.DEVNULL)


def repos():
    for category in ("Заказчики", "Собственные продукты", "Внутренние проекты"):
        (COMPANY / "Проекты" / category).mkdir(parents=True, exist_ok=True)
    (COMPANY / "Испытания").mkdir(exist_ok=True)
    (ROOT / "Репозитории").mkdir()
    shutil.copytree(COMPANY/".agents/skills", COMPANY/"Навыки")
    shutil.copyfile("docs/INSTALL.md", COMPANY/"Управление/Установка.md")
    shutil.copytree("docs", COMPANY/"Управление/Руководства")
    for name in AREAS:
        published = COMPANY / name
        published.mkdir(exist_ok=True)
        (published / "AGENTS.md").write_text(
            f"# {name}\n\nСоблюдай /srv/ai-office/Компания/AGENTS.md. "
            "Перед работой проверь поручение, владельца и редакцию. "
            "Сохраняй основания и результаты отдельно по проектам. "
            "Публикация требует решения владельца.\n")
        if name == "Инструменты":
            shutil.copytree("runtime/operations-v1", published/"Операции")
        repo = ROOT / "Репозитории" / (name + ".git")
        git("init", "--bare", "--initial-branch=main", repo)
        git("--git-dir",repo,"--work-tree",published,"add","-A")
        git("-c","user.name=Office","-c","user.email=office@localhost",
            "--git-dir",repo,"--work-tree",published,"commit","-m","Initial publication")
        for who in ("first", "second"):
            work = ROOT / who / "Работа" / name
            git("clone", "--no-local", repo, work)
            git("-C",work,"config","user.name","ai-"+who)
            git("-C",work,"config","user.email","ai-"+who+"@localhost")


if __name__ == "__main__":
    workers(sys.argv[1])
    repos()
