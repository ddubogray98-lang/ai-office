"""Read-only supervision, evidence and dimensionless comparisons."""

import runpy
import json
from pathlib import Path
from decimal import Decimal as D

proof = runpy.run_path(str(Path(__file__).with_name("proof.py")))


def enforce(source):
    errors = proof["validate"](source, source["answer"])
    if len(json.dumps(source["answer"], ensure_ascii=False)) > 930:
        errors.append("redo:0:сократить ответ до 900 знаков")
    if errors:
        mark = "clarify" if any(e.startswith("clarify:") for e in errors) else "redo"
        return json.dumps(
            dict(
                marks=[mark] * len(source["checks"]),
                reason="Проверка оснований. " + " / ".join(errors)[:1450],
            ),
            ensure_ascii=False,
        )


def review_data(role, source):
    if not source["evidence"].get("office_proof"):
        return ""
    if "answer" in source:
        return " Дословность ссылок проверена. Перепроверь смысл, полноту, знак и арифметику каждого вывода по полному источнику. Уход от задачи, выдача гипотезы за факт, необоснованная цена или расширение границ требуют redo. Для незакрытых пробелов ставь clarify."
    extra = ""
    if source["evidence"].get("office_blocks"):
        extra = " Для строки N обязательно приведи ссылку PN из одноимённого блока."
    if role in {"03-01", "02-02", "07", "14-01"}:
        extra += " Для трудоёмкости нужны объём, норма, основание. Отделяй разовые работы от сопровождения и оборудования. Сначала обследование. Не умножай смету на коэффициенты сравнения. Высвобождённые часы не считай денежной экономией без снижения расходов. Не выдавай денежную цену без решения основателя."
    return proof["instructions"](source) + extra


def inspect_job(db, call, key):
    nodes = {}
    root = call(db, "get", key)

    def visit(job):
        spec = job["spec"]
        ident = spec["id"]
        if job["project"] != root["project"]:
            raise ValueError("wrong_project")
        if ident in nodes:
            return
        if len(nodes) >= 64:
            raise ValueError("trace_limit")
        data = spec["data"]
        result = job.get("result") or {}
        state = job["state"]
        nodes[ident] = dict(
            code=spec["code"],
            task=spec["task"],
            state=state,
            attempt=job.get("attempt"),
            returns=job.get("returns"),
            answers=result.get("answer"),
            marks=result.get("marks"),
            reason=result.get("reason"),
            feedback=job.get("feedback"),
            checks=spec["checks"],
            facts=data.get("facts", []),
            prior=spec["depends"],
            version=data.get("version"),
            brief=data.get("brief_sha256"),
            block=data.get("office_block"),
            method=data.get("office_method"),
            proof=data.get("office_proof", False),
        )
        for dep in spec["depends"]:
            if dep not in nodes:
                visit(call(db, "get", {"id": dep}))

    visit(root)
    alerts = [
        k
        for k, v in nodes.items()
        if v["state"] in {"paused", "blocked", "review"}
        or (v["returns"] and v["state"] != "accepted")
    ]
    return dict(project=root["project"], root=key["id"], attention=alerts, nodes=nodes)


def index(data):
    scale = {"pilot": D(1), "working": D("2.2"), "industrial": D("4.4")}
    pace = {"slow": D(".9"), "normal": D(1), "urgent": D("1.4")}
    if (
        not isinstance(data, dict)
        or set(data) != {"scale", "pace", "support"}
        or type(data["support"]) is not bool
        or not isinstance(data["scale"], str)
        or not isinstance(data["pace"], str)
        or data["scale"] not in scale
        or data["pace"] not in pace
    ):
        raise ValueError("index_fields")
    software = D(125) * scale[data["scale"]] * pace[data["pace"]]
    support = software * D(".18") if data["support"] else D(0)
    total = software + support
    return dict(
        basis="Нижняя граница пилота = 100. Внешний ориентир без оборудования и опций. Не ставка и не КП.",
        source="https://morana-labs.com/articles/stoimost-razrabotki-nejroseti",
        software=float(software),
        support_six_months=float(support),
        low=float(max(D(100), total * D(".8"))),
        high=float(total * D("1.3")),
    )


standards = {
    "05-06": " При проверке доступа зафиксируй область разрешения. Укажи, какие события допуска и отказа требуется записывать для аудита, без содержимого защищённых данных.",
    "08-04": " При дефекте выборки оцени влияние на уже выпущенные метрики. Обозначь недействительные результаты и условия независимого повторного измерения.",
    "09": " При сбое восстановления определи ответственного за затронутый компонент, укажи кому передать инцидент и как подтвердить исправление. Не заявляй о передаче без квитанции.",
}

standards.update(
    {
        "15": " При нарушении границ данных назначь повторную проверку специалисту по данным, укажи критерий закрытия. Не выдавай поручение за выполненное действие.",
        "10-01": " В диагностике различай подтверждённое состояние у получателя и статус ответа отправителю. Явно назови, что уже доказано точным ключом.",
        "10-03": " Для дефекта перехода версии укажи затронутую группу данных, условие воспроизведения и ответственного за выпуск, которому нужно вернуть замечание.",
        "11-02": " При разборе хранения запроси состав полей каждой копии, её место, доступ, срок и порядок работы с записями. Не запрашивай содержимое персональных полей.",
        "12-02": " Сопоставляя разные расчёты, обязательно продемонстрируй численный контрпример с ненулевой разницей. Учебные числа обозначай явно.",
    }
)
