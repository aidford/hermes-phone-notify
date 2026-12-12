"""bank_ua: card operations from Ukrainian bank notifications and SMS (Privat24, monobank, PUMB, Raiffeisen,
O.Bank, izibank and others with the usual "amount currency, merchant, card, balance" wording).
Returns amount (negative = spent), currency, card tail, merchant, balance, hold; None for ads and other texts."""
from __future__ import annotations

import re

CUR = {"UAH": "₴", "ГРН": "₴", "₴": "₴", "USD": "$", "$": "$", "EUR": "€", "€": "€", "PLN": "PLN", "GBP": "£"}
CUR_RE = r"(UAH|USD|EUR|PLN|GBP|грн\.?|₴|\$|€)"
NUM_RE = r"(\d{1,3}(?:[   ]\d{3})+(?:[.,]\d{1,2})?|\d+(?:[.,]\d{1,2})?)"
AMOUNT_RE = re.compile(rf"([+\-−–]\s?)?{NUM_RE}\s?{CUR_RE}|{CUR_RE}\s?([+\-−–]\s?)?{NUM_RE}", re.I)
BAL_RE = re.compile(r"(Бал(?:анс)?|Доступно|Залишок|Остаток|Доступний залишок|Bal)\.?:?\s*", re.I)
CARD_RE = re.compile(r"(?:\d{0,6}\*{1,4}|\d\*|картк[аиі]\s*\*?|card\s*\*?)(\d{2,4})\b", re.I)
INCOME = re.compile(r"зарахуван|надходжен|поповненн|повернен|отримано|отримали|переказ від|від:|зачислен|пополнен"
                    r"|возврат|кешбек|cashback|відсотк", re.I)
EXPENSE = re.compile(r"списан|оплат|покупк|переказ на|зняття|снятие|платіж|платеж|комісі", re.I)
HOLD = re.compile(r"блокуван|холд|hold|заблоковано", re.I)
NOISE = re.compile(r"(Бал(?:анс)?|Доступно|Залишок|Остаток|Кред\.? ?л[iі]м[iі]т|Bal)\.?:?.*$", re.I | re.S)
BANK_WORDS = re.compile(r"(?i)\b(Приват24|monobank|izibank|Райффайзен|O\.Bank|ПУМБ|картк[аиі]|карта|рахун\w*)\b")


def _num(s: str) -> float:
    return float(re.sub(r"[   ]", "", s).replace(",", "."))


def _cur(s: str) -> str:
    return CUR.get(s.upper().rstrip("."), s)


def _amounts(text: str):
    for m in AMOUNT_RE.finditer(text):
        sign, num, cur = (m.group(1), m.group(2), m.group(3)) if m.group(2) else (m.group(5), m.group(6), m.group(4))
        yield m, (sign or "").strip(), _num(num), _cur(cur)


def parse(title: str, text: str):
    full = f"{title}\n{text}".strip()
    bal_m = BAL_RE.search(full)
    head = full[:bal_m.start()] if bal_m else full
    found = list(_amounts(head))
    if not found:
        return None
    _, sign, amount, cur = found[0]
    balance = None
    if bal_m:
        b = list(_amounts(full[bal_m.end():bal_m.end() + 40]))
        if b:
            balance = [-b[0][2] if b[0][1] in ("-", "−", "–") else b[0][2], b[0][3]]
    if sign in ("-", "−", "–"):
        amount = -amount
    elif sign != "+":
        if INCOME.search(full) and not re.search(r"списан|оплат|покупк", full, re.I):
            pass
        elif EXPENSE.search(full) or not INCOME.search(full):
            amount = -amount
    card = CARD_RE.search(full)
    desc = NOISE.sub("", full)
    desc = AMOUNT_RE.sub(" ", desc)
    desc = CARD_RE.sub(" ", desc)
    desc = re.sub(r"\b\d{1,2}[:.]\d{2}(?:[:.]\d{2,4})?\b", " ", desc)
    desc = BANK_WORDS.sub(" ", desc)
    desc = re.sub(r"\(\s*\)", " ", desc)
    desc = re.sub(r"[\s,;.:\-–—|·•]+", " ", desc).strip(" ,.:")
    words = desc.split()
    desc = " ".join(w for i, w in enumerate(words) if i == 0 or w.lower() != words[i - 1].lower())
    return {"amount": round(amount, 2), "cur": cur, "card": card.group(1) if card else "",
            "desc": desc[:120], "balance": balance, "hold": bool(HOLD.search(full))}


SAMPLES = [
    ("", "12.50UAH 5*67 12:34 Продукти: ATB-Market Бал. 1 234.56UAH Кред. лiмiт 0.00UAH", -12.5, "₴", "67", 1234.56),
    ("Приват24", "Зарахування 500.00UAH на картку 4*12 від Іван П. Бал. 2000.00UAH", 500, "₴", "12", 2000),
    ("Списання", "−250,00 ₴ · Сільпо · картка *1234. Баланс: 3 100,50 ₴", -250, "₴", "1234", 3100.5),
    ("Покупка", "Покупка 120.00 UAH, Rozetka, картка *5678. Доступно: 9 880.00 UAH", -120, "₴", "5678", 9880),
    ("Райффайзен", "Оплата 15.99 USD, NETFLIX.COM, 5168****4321. Доступно: 1000.00 UAH", -15.99, "$", "4321", 1000),
    ("O.Bank", "Поповнення рахунку +3 000,00 грн. Залишок 5 000,00 грн", 3000, "₴", "", 5000),
    ("ПУМБ", "Оплата 349.00 UAH, SILPO, картка *9876. Доступно 4 651.00 UAH", -349, "₴", "9876", 4651),
    ("izibank", "Отримуй кешбек до 10% у грудні! Деталі в застосунку", None, "", "", None),
]


def self_test() -> int:
    bad = 0
    for title, text, amt, cur, card, bal in SAMPLES:
        p = parse(title, text)
        ok = (p is None) if amt is None else (p is not None and p["amount"] == amt and p["cur"] == cur
                                               and p["card"] == card and (p["balance"] or [None])[0] == bal)
        bad += not ok
        print("OK " if ok else "BAD", text[:60], "->", p)
    return bad
