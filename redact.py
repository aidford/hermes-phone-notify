"""Mask secrets in notification text before it is stored or sent to a model.

One-time codes, passwords and PINs are masked when the text says it carries one (код, code, OTP, пароль, PIN…);
card numbers are always cut to their last four digits. What is masked is gone: the plugin never keeps the original.
"""
from __future__ import annotations

import re

MASK = "•••"
# words that mean "this message carries a secret"; Ukrainian, Russian, English
HINT = re.compile(r"(?i)(код|коду|кода|code|otp|парол|password|passcode|\bpin\b|\bпін\b|\bпин\b|cvv|cvc|"
                  r"підтвердж|подтвержд|verif|одноразов|2fa|двофактор|двухфактор|token)")
# a secret right after a label: "пароль: Abc123", "PIN 1234", "code is G-482913"
LABELLED = re.compile(r"(?i)((?:парол[ья]?|password|passcode|pin|пін|пин|cvv|cvc|код|code|otp)"
                      r"(?:\s+(?:is|—|-|:|для\s+\S+|підтвердження|подтверждения|входу|входа))*\s*[:=]?\s*)"
                      r"([A-Za-z]{0,3}-?\d[\w-]{2,15}|[A-Za-z0-9!@#$%^&*_+=.-]{4,32}(?=\s*$|[\s,.;)]))")
DIGITS = re.compile(r"(?<![\d.,:/])(?:\d{3}[ -]\d{3}|\d{3,8})(?![\d.,:/]?\d)")
CARD = re.compile(r"(?<![\d+])(?:\d{4}[ -]){3}\d{1,7}(?!\d)|(?<![\d+])\d{13,19}(?!\d)")


def _luhn(d: str) -> bool:
    total = 0
    for i, c in enumerate(reversed(d)):
        n = int(c) * (2 if i % 2 else 1)
        total += n - 9 if n > 9 else n
    return total % 10 == 0


def _card(m: re.Match) -> str:
    """A card number keeps its last four digits; other long numbers (parcel numbers) stay."""
    d = re.sub(r"\D", "", m.group(0))
    return "•••• " + d[-4:] if 13 <= len(d) <= 19 and _luhn(d) else m.group(0)


def mask(text: str) -> tuple[str, bool]:
    """(masked text, whether anything changed)."""
    if not text:
        return text or "", False
    out = CARD.sub(_card, text)
    if HINT.search(out):
        out = LABELLED.sub(lambda m: m.group(1) + MASK if re.search(r"\d", m.group(2)) or
                           re.match(r"(?i)парол|password|passcode", m.group(1)) else m.group(0), out)
        out = DIGITS.sub(MASK, out)
    return out, out != text


def item(title: str, text: str) -> tuple[str, str, bool]:
    """Mask a notification. The title can carry the code too ("123456 — ваш код")."""
    hint = bool(HINT.search(f"{title} {text}"))
    t2, a = mask(title)
    x2, b = mask(text)
    if hint and not (a or b):  # the hint word is in the title, the code in the text (or the other way round)
        t2, a = mask(f"{title} ⁣code")
        t2 = t2.replace(" ⁣code", "")
        x2b, b = mask(f"{text} ⁣code")
        x2 = x2b.replace(" ⁣code", "")
    return t2, x2, a or b


def self_test() -> list[str]:
    cases = [
        ("Telegram", "Код входа: 48291. Не сообщайте его никому", "48291"),
        ("Приват24", "Ваш одноразовий пароль 123 456 для підтвердження", "123 456"),
        ("Google", "G-482913 is your Google verification code", "482913"),
        ("Банк", "Оплата 349.00 UAH, картка 4111 1111 1111 1111", "4111 1111"),
        ("Wi-Fi", "Пароль: Qwerty!2024", "Qwerty!2024"),
        ("Нова пошта", "Код отримання 1234 для посилки 20450012345678", "1234 "),
        ("123456", "Ваш код подтверждения", "123456"),
    ]
    bad = []
    for title, text, secret in cases:
        t, x, changed = item(title, text)
        if secret in f"{t} {x}" or not changed:
            bad.append(f"{title}: {text} -> {t} / {x}")
    for title, text in [("Оля", "купи хлеб к 19:30, 2 батона"), ("Оплата", "Оплата 349.00 UAH, SILPO, картка *9876"),
                        ("Свет", "нет света 07:30–09:00, 15:30–20:30"),
                        ("Нова пошта", "Посилка 20450012345678 прибула у відділення 12")]:
        t, x, changed = item(title, text)
        if changed:
            bad.append(f"changed without a secret: {text} -> {x}")
    return bad
