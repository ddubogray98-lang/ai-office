"""Materialize identities and systemd units on a clean Debian 13 host."""
import json
import pwd
import shutil
import subprocess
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


def workers():
    """Never assume uid allocation order, even inside the isolated root."""
    for src in ("departments-v1/specialist.py", "launch-v1/worker.py"):
        file = ROOT / src
        body = file.read_text()
        body = body.replace('PEOPLE = {1002: "ai-first", 1003: "ai-second"}',
                            'PEOPLE = '+repr({uid(x):x for x in ("ai-first","ai-second")}))
        body = body.replace('"ai-analyst": (994,', '"ai-analyst": ('+str(uid("ai-analyst"))+',')
        body = body.replace('"ai-lead": (995,', '"ai-lead": ('+str(uid("ai-lead"))+',')
        file.write_text(body)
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
    (jail / "usr/bin/python3").symlink_to("/usr/bin/python3.13")
    for name in ("usr/bin/python3.13", "opt/runner/worker.py", "opt/runner/catalog.json"):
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
                    text = template.replace("@ROLE@", user).replace("@UID@", str(uid(user)))
                    (UNITS / (stem + suffix)).write_text(
                        text.replace("@MODE@", mode).replace("@SCRIPT@", script))
                sockets.append(stem + ".socket")
    for source in (Path("units"), OPS, ROOT / "documents-v1"):
        for path in source.iterdir():
            if path.suffix in (".timer", ".socket", ".service"):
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
    shutil.copyfile("README.md", COMPANY/"Управление/Установка.md")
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
    workers()
    repos()
