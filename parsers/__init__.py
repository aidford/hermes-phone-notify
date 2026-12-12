"""Parsers turn one notification (title, text) into a structured record, or None if it is not one."""
import importlib

REGISTRY = {"raw": ".raw", "bank_ua": ".bank_ua"}


def get_parser(name: str):
    if name not in REGISTRY:
        raise ValueError(f"unknown parser {name!r}; known: {', '.join(REGISTRY)}")
    return importlib.import_module(REGISTRY[name], __name__)
