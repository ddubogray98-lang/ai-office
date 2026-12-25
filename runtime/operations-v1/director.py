"""Pure Office work breakdown. Scheduling and founder approval live in the queue."""

import hashlib
import runpy
from pathlib import Path
import json
import re
import uuid
from datetime import datetime


def _text(value, limit=900):
    return (
        isinstance(value, str)
        and 0 < len(value) <= limit
        and bool(value.strip())
        and "\x00" not in value
    )


def _strings(items, count):
    return (
        isinstance(items, list) and len(items) <= count and all(_text(v) for v in items)
    )


def plan(brief: dict, profiles: dict, revision: str) -> list[dict]:
    required = {"project", "kind", "goal", "due", "facts"}
    optional = {"routing", "priority", "version", "change", "template", "rates"}
    if (
        not isinstance(brief, dict)
        or not required <= brief.keys() <= required | optional
    ):
        raise ValueError("brief_fields")
    project, kind = brief["project"], brief["kind"]
    if not _text(project, 80) or not re.fullmatch(r"[a-z0-9][a-z0-9_-]*", project):
        raise ValueError("project_slug")
    if (
        kind not in ("client", "internal")
        or not _text(brief["goal"])
        or not _strings(brief["facts"], 12)
    ):
        raise ValueError("brief_data")
    if (
        not _text(brief["due"], 40)
        or not re.fullmatch(
            r"[0-9]{4}-[0-9]{2}-[0-9]{2}[T ][0-9]{2}:[0-9]{2}(:[0-9]{2}([.][0-9]+)?)?(Z|[+-][0-9]{2}:[0-9]{2})",
            brief["due"],
        )
        or datetime.fromisoformat(brief["due"]).utcoffset() is None
    ):
        raise ValueError("due_with_timezone")
    version, priority = brief.get("version", 1), brief.get("priority", 3)
    if type(priority) is not int or not 1 <= priority <= 5:
        raise ValueError("priority")
    if type(version) is not int or version < 1:
        raise ValueError("version")
    if (version > 1 or "change" in brief) and not _text(brief.get("change")):
        raise ValueError("change_reason")
    if kind == "internal" and {"template", "rates"} & brief.keys():
        raise ValueError("commercial_input_for_internal")
    if "template" in brief and not _text(brief["template"], 1600):
        raise ValueError("approved_template")
    if not _strings(brief.get("rates", []), 6) or not _text(revision, 128):
        raise ValueError("rates_or_revision")

    # Reusing a version with changed inputs must conflict even for the first job.
    identity = f"office/plan/{project}/{version}/"
    body = json.dumps(brief, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    common = dict(
        goal=brief["goal"],
        kind=kind,
        version=version,
        brief_sha256=hashlib.sha256(body.encode()).hexdigest(),
    )
    if "change" in brief:
        common["change"] = brief["change"]
    jobs = []

    def step(tag, code, task, checks, deps=(), **extra):
        if code not in profiles:
            raise ValueError("unknown_profile:" + code)
        key = str(uuid.uuid5(uuid.NAMESPACE_URL, identity + tag))
        data = {
            **common,
            "facts": brief["facts"],
            "appendix": "Исходные записи автоматически прилагаются к каждому заключению. Не переписывай их. Проверяй вывод по своему пункту, не повторяй паспорт.",
            **extra,
        }
        jobs.append(
            dict(
                id=key,
                project=project,
                code=code,
                task=task,
                checks=checks,
                data=data,
                priority=priority,
                depends=list(deps),
                due=brief["due"],
                depth=1 if len(code) == 2 else 2,
                revision=revision,
            )
        )
        return key

    facts = brief["facts"]
    intake = step(
        "intake",
        "04",
        "Подготовь вывод к приложению фактов. Сформулируй границы пилота, риск и главный вопрос владельцу. Для спорного факта укажи источник или его отсутствие.",
        [
            "Цель, границы и критерий успеха",
            "Главный риск, основание и вопрос владельцу",
            "Изменения и затронутые решения",
        ],
        facts=facts,
    )
    process = step(
        "process",
        "04-02",
        "Сопоставь исходный и целевой процессы.",
        ["Операции и ответственные", "Исключения и проверяемый эффект"],
        [intake],
        facts=facts,
    )
    in_1c = re.search(r"(?<!\w)1[СC](?!\w)", "\n".join([brief["goal"], *facts]), re.I)
    system = step(
        "system",
        "04-04" if in_1c else "04-03",
        "Проверь данные и ограничения системы только по выданным материалам.",
        ["Версия, источники и их применимость", "Противоречия и вопросы владельцу"],
        [intake],
        facts=facts,
    )
    design = step(
        "design",
        "05-01",
        "Подготовь проект решения по принятым обследованиям.",
        ["Покрытие требований и исключения", "Интеграции, риски и критерии приёмки"],
        [process, system],
    )
    work = step(
        "work",
        "07",
        "Разложи проект решения на этапы и оцени трудоёмкость.",
        ["Зависимости и результат этапов", "Диапазон часов, основания и неизвестные"],
        [design],
    )
    final = work
    if kind == "client":
        rates = brief.get("rates", [])
        estimate = step(
            "estimate",
            "03-01",
            "Составь расчёт по подтверждённым ставкам. Без ставок оставь суммы открытыми.",
            ["Объём и ставки с основанием", "Допущения и пробелы без вымышленных сумм"],
            [work],
            rates=rates,
        )
        template = brief.get("template")
        final = step(
            "proposal",
            "02-02",
            "Подготовь черновик КП по утверждённому бланку. Без бланка дай только карту полей. Не отправляй.",
            [
                "Границы, этапы, условия приёмки",
                "Цена только по расчёту с согласованными ставками",
                "Укажи вопросы и необходимые решения основателя",
            ],
            [design, estimate],
            template=template,
            rates_confirmed=bool(rates),
        )
    step(
        "audit",
        "14-01",
        "Сверь итог с целями и решениями. Передай замечания и вопросы основателям.",
        [
            "Связь цели, обследования и результата",
            "Обоснованность обещаний и пробелы",
            "Что вернуть на доработку и кому",
        ],
        [intake, final],
    )
    mapping = brief.get("routing", {})
    if not isinstance(mapping, dict) or mapping.keys() - {job["code"] for job in jobs}:
        raise ValueError("routing_codes")
    if mapping:
        pick = runpy.run_path(str(Path(__file__).with_name("office-models")))["pick"]
        for job in jobs:
            code = job["code"]
            if code in mapping:
                choice = mapping[code]
                if not isinstance(choice, dict) or "code" in choice:
                    raise ValueError("routing_fields")
                if pick(dict(code=code, **choice))["task_class"] == "visual":
                    raise ValueError("visual_requires_chat")
                job["data"]["office_routing"] = choice
    return jobs
