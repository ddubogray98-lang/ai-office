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


def _validate_blocks(blocks, profiles, methods):
    if not isinstance(blocks, dict) or set(blocks) - {"leader"} != {
        "code",
        "method",
        "items",
    }:
        raise ValueError("block_fields")
    code = blocks["code"]
    leader = blocks.get("leader", "04")
    if (
        not isinstance(code, str)
        or not re.fullmatch(r"[0-9]{2}-[0-9]{2}", code)
        or leader != code[:2]
        or leader not in profiles
        or leader not in methods["library"]
        or code not in profiles
        or code not in methods["library"]
    ):
        raise ValueError("block_analyst")
    methods["select"](code, blocks["method"])
    items = blocks["items"]
    if not isinstance(items, list) or not 1 <= len(items) <= 5:
        raise ValueError("block_count")
    seen = set()
    for item in items:
        if (
            not isinstance(item, dict)
            or set(item) != {"task", "checks", "criterion"}
            or not _text(item["task"], 180)
            or not _text(item["criterion"], 140)
            or not _strings(item["checks"], 3)
            or not item["checks"]
            or any(len(text) > 140 for text in item["checks"])
        ):
            raise ValueError("block_scope")
        task = " ".join(item["task"].casefold().split())
        checks = [*item["checks"], item["criterion"]]
        if task in seen or len({" ".join(v.casefold().split()) for v in checks}) != len(
            checks
        ):
            raise ValueError("duplicate_block_or_check")
        seen.add(task)


def plan(brief: dict, profiles: dict, revision: str) -> list[dict]:
    required = {"project", "kind", "goal", "due", "facts"}
    optional = {
        "methods",
        "blocks",
        "configuration",
        "procurement",
        "routing",
        "priority",
        "version",
        "change",
        "template",
        "rates",
        "rates_decision",
    }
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
    if kind == "internal" and {"template", "rates", "rates_decision"} & brief.keys():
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
    enhanced = brief.get("methods", False)
    procurement = brief.get(
        "procurement", bool(re.search(r"\bзакуп\w*", brief["goal"], re.I))
    )
    if (
        type(enhanced) is not bool
        or type(procurement) is not bool
        or (("procurement" in brief or "blocks" in brief) and not enhanced)
    ):
        raise ValueError("method_options")
    methods = runpy.run_path(str(Path(__file__).with_name("methods.py")))
    if "blocks" in brief:
        _validate_blocks(brief["blocks"], profiles, methods)
    decision = brief.get("rates_decision")
    if "rates_decision" in brief and (
        not brief.get("rates")
        or not isinstance(decision, dict)
        or set(decision) != {"approved", "reference"}
        or decision["approved"] is not True
        or not _text(decision["reference"], 200)
    ):
        raise ValueError("rate_decision")
    if decision:
        common["rates_decision"] = decision
    jobs = []

    def step(tag, code, task, checks, deps=(), *, operation="", **extra):
        if code not in profiles:
            raise ValueError("unknown_profile:" + code)
        key = str(uuid.uuid5(uuid.NAMESPACE_URL, identity + tag))
        data = {
            **common,
            "facts": brief["facts"],
            "appendix": "Исходные записи автоматически прилагаются к каждому заключению. Не переписывай их. Проверяй вывод по своему пункту, не повторяй паспорт.",
            **extra,
        }
        if enhanced:
            data["office_proof"] = True
            # A null operation keeps the general profile for a non-procurement lead.
            if operation is not None:
                data["office_method"] = methods["select"](code, operation or tag)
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
    products = {
        "ut": "04-04",
        "erp": "04-05",
        "ka": "04-05",
        "bp": "04-06",
        "zup": "04-06",
        "unknown": "04-03",
    }
    if "configuration" in brief:
        config = brief["configuration"]
        if not isinstance(config, str) or config not in products:
            raise ValueError("configuration")
    else:
        text = "\n".join([brief["goal"], *facts])
        matches = set()
        for line in text.splitlines():
            if not re.search(r"\b1[СC]\b", line, re.I):
                continue
            if re.search(
                r"\b(нет|не|вместо|ранее|переход|планируется)\b.{0,22}\b1[СC]\b",
                line,
                re.I,
            ):
                matches.add("unknown")
            for match in re.finditer(
                r"\b(УТ|ERP|ЕРП|КА|БП|ЗУП|Управление торговлей|Комплексная автоматизация|Бухгалтерия|Зарплата и управление персоналом)(?![а-яa-z_])",
                line,
                re.I,
            ):
                matches.add(
                    {
                        "ут": "ut",
                        "управление торговлей": "ut",
                        "erp": "erp",
                        "ерп": "erp",
                        "ка": "ka",
                        "комплексная автоматизация": "ka",
                        "бп": "bp",
                        "бухгалтерия": "bp",
                        "зуп": "zup",
                        "зарплата и управление персоналом": "zup",
                    }[match[1].lower()]
                )
        config = next(iter(matches)) if len(matches) == 1 else "unknown"
    system = step(
        "system",
        products[config],
        "Проверь данные и ограничения системы только по выданным материалам.",
        ["Версия, источники и их применимость", "Противоречия и вопросы владельцу"],
        [intake],
        facts=facts,
    )
    inputs = [process, system]
    if enhanced and procurement:
        inputs.append(
            step(
                "open-orders",
                "04-08",
                "Сверь открытые заказы на дату среза по строкам.",
                [
                    "Документы, ключи и единицы",
                    "Расчёт и исключения, недостаток данных",
                ],
                [system, process],
            )
        )
    if "blocks" in brief:
        group = brief["blocks"]
        leader = group.get("leader", "04")
        rows = []
        for index, item in enumerate(group["items"], start=1):
            key = step(
                f"block-{index}",
                group["code"],
                item["task"],
                [*item["checks"], "Критерий приёмки — " + item["criterion"]],
                [intake],
                operation=group["method"],
                office_block=dict(
                    index=index, total=len(group["items"]), leader=leader
                ),
            )
            rows.append(dict(id=key, **item))
        lead = step(
            "consolidation",
            leader,
            "Сверь результаты prior с заданиями office_blocks по id. Дай по строке на блок. "
            "Проверь границы, отметь противоречия и укажи, что вернуть исполнителю. "
            "Новые исследования только предложи постановщику.",
            [
                f"Блок {i} — основание, выполнение критерия, отклонения и действие"
                for i in range(1, len(rows) + 1)
            ],
            [row["id"] for row in rows],
            operation="extension" if procurement and leader == "04" else None,
            office_blocks=rows,
        )
        inputs.append(lead)
        inputs.extend(row["id"] for row in rows)
    design = step(
        "design",
        "05-01",
        "Подготовь проект решения по принятым обследованиям.",
        ["Покрытие требований и исключения", "Интеграции, риски и критерии приёмки"],
        inputs,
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
            "Ставки переданы для проверки. До независимой сверки решения оставь суммы открытыми. Покажи формулу и пробелы.",
            ["Объём и ставки с основанием", "Допущения и пробелы без вымышленных сумм"],
            [work],
            rates=[],
            rates_for_review=rates,
            rates_confirmed=False,
        )
        template = brief.get("template")
        final = step(
            "proposal",
            "02-02",
            "Подготовь черновик КП по утверждённому бланку. Без бланка дай только карту полей. Не отправляй.",
            [
                "Границы, этапы, условия приёмки",
                "Цена открыта до проверки решения по ставкам",
                "Укажи вопросы и необходимые решения основателя",
            ],
            [design, estimate],
            template=template,
            rates_confirmed=False,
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
    if enhanced:
        # Keep primary conclusions available to the estimator and final reviewer.
        for i, job in enumerate(jobs):
            if (
                job["code"] in {"03-01", "02-02", "14-01"}
                and "office_block" not in job["data"]
            ):
                job["depends"] = [prev["id"] for prev in jobs[:i]]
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
    if enhanced:
        for j in jobs:
            _budget(j)
    return jobs


def _budget(j):
    overhead = len(
        json.dumps(
            dict(task=j["task"], checks=j["checks"], evidence=j["data"]),
            ensure_ascii=False,
        )
    )
    if overhead + 1000 * len(j["depends"]) + 5400 > 30000:
        raise ValueError("split_context_before_start:" + j["code"])
