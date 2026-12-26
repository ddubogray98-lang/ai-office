"""Verify checklist coverage and source anchors. The reviewer still checks meaning."""

import re

_CITE = re.compile(r"\[([FP])([1-9][0-9]{0,2}):([^\[\]\r\n]{1,100})\]")
_MISSING = "НЕТ ДАННЫХ:"
_NUMBER = re.compile(
    r"(?:[-+−][^\S\r\n]*)?\d+(?:[^\S\r\n]+\d+)*(?:[.,]\d+)*(?:[^\S\r\n]*[%‰])?"
)
_UNSAFE = re.compile(
    r"[\x00-\x08\x0b-\x1f\u200b-\u200f\u202a-\u202e\u2060-\u206f\ufeff]"
)


def instructions(source: dict) -> str:
    if source.get("evidence", {}).get("office_proof") is not True:
        return ""
    return (
        "\nРовно по строке на пункт checks, нумерация с 1 по порядку, без заголовков. "
        "Образец формы строки: 1. Краткий вывод [F1:точная цитата из первого факта] "
        "или 2. Вывод [P1:точная цитата из первого ответа]. "
        "F — номер в evidence.facts, P — номер в prior по порядку с 1, цитируй поле answer. "
        "Заверши каждый вывод одной или несколькими ссылками. Цитата — непрерывный фрагмент "
        "6–100 символов целыми словами, без квадратных скобок, дополнительных кавычек и многоточий. "
        "Для короткого факта приведи его целиком. Не меняй цифры и знаки. "
        "Когда фактов недостаточно, вместо вывода и ссылок напиши с номером пункта "
        "«1. НЕТ ДАННЫХ: чего конкретно не хватает». Не подменяй пробел предположением."
    )


def _matches(text: str, quote: str) -> bool:
    """Reject partial words, amounts and decimal fragments even if literal substrings."""
    if not isinstance(text, str) or not any(ch.isalnum() for ch in quote):
        return False
    if len(quote) < 6 and quote != text.strip():
        return False
    pattern = re.escape(quote)
    if quote[0].isalnum():
        pattern = r"(?<!\w)" + pattern
    if quote[-1].isalnum():
        pattern += r"(?!\w)"
    # A sign, grouped thousands, decimal digits and percent sign belong together.
    unsafe = set()
    for token in _NUMBER.finditer(text):
        unsafe.update(range(token.start() + 1, token.end()))
    return any(
        m.start() not in unsafe and m.end() not in unsafe
        for m in re.finditer(pattern, text)
    )


def _check_line(index: int, line: str, facts: list, prior: list) -> str:
    prefix = f"{index}. "
    if not line.startswith(prefix) or _UNSAFE.search(line):
        return "нужна строка с правильным номером без управляющих символов"
    body = line[len(prefix) :].strip()
    claim, bracket, tail = body.partition("[")
    if body.startswith(_MISSING):
        if (
            bracket
            or "]" in claim
            or not any(c.isalpha() for c in body[len(_MISSING) :])
        ):
            return "при нехватке данных нужен вопрос без ссылок"
        return "missing"
    if not bracket or "]" in claim or not any(c.isalnum() for c in claim):
        return "нужны вывод и ссылка на основание"
    rest = bracket + tail
    while rest:
        ref = _CITE.match(rest)
        if not ref:
            return "неверный формат ссылки"
        kind, number, snippet = ref.groups()
        pos = int(number) - 1
        items = facts if kind == "F" else prior
        if not isinstance(items, list) or pos >= len(items):
            return "нет такого основания"
        item = items[pos]
        if kind == "P":
            if (
                not isinstance(item, dict)
                or not isinstance(item.get("id"), str)
                or not item["id"].strip()
            ):
                return "нет идентификатора предшественника"
            item = item.get("answer")
        if not _matches(item, snippet.strip()):
            return "цитата не подтверждена источником"
        rest = rest[ref.end() :].strip()
    return ""


def validate(source: dict, answer: str) -> list[str]:
    """An empty result permits independent review, never automatic acceptance."""
    evidence = source.get("evidence", {})
    if not isinstance(evidence, dict) or not isinstance(
        evidence.get("office_proof", False), bool
    ):
        return ["redo:0:неверный тип признака проверки"]
    if evidence.get("office_proof") is not True:
        return []
    if isinstance(answer, str) and len(answer) > 900:
        return ["redo:0:превышен лимит 900 символов"]
    checks = source.get("checks")
    if not isinstance(checks, list) or not checks:
        return ["clarify:0:нет чек-листа"]
    lines = answer.splitlines() if isinstance(answer, str) else []
    if len(lines) != len(checks):
        return ["redo:0:число строк не совпало с числом пунктов"]
    errors = []
    for index, line in enumerate(lines, 1):
        issue = _check_line(
            index, line, evidence.get("facts", []), source.get("prior", [])
        )
        if not issue and evidence.get("office_blocks") and f"[P{index}:" not in line:
            issue = "нет ссылки на соответствующий блок"
        if issue == "missing":
            errors.append(f"clarify:{index}:исполнитель указал нехватку данных")
        elif issue:
            errors.append(f"redo:{index}:{issue}")
    return errors
