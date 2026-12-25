"""KiCad's files are s-expressions: read one as nested lists."""

from __future__ import annotations

import re
from collections.abc import Iterator
from typing import Any

TOKEN = re.compile(r'\(|\)|"(?:[^"\\]|\\.)*"|[^\s()"]+')
_NUMBER = re.compile(r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?")


def unquoted(text: str) -> str:
    """What stands between the quotes of a file, as it is meant."""
    return re.sub(r"\\(.)", lambda m: "\n" if m[1] == "n" else m[1], text)


def parse(text: str) -> list:
    """One s-expression as nested lists; quoted text stays str, bare numbers become float."""
    stack: list[list] = [[]]
    for token in TOKEN.findall(text):
        if token == "(":
            stack.append([])
        elif token == ")":
            if len(stack) < 2:
                raise ValueError("unbalanced ')' in the file")
            node = stack.pop()
            stack[-1].append(node)
        elif token[0] == '"':
            stack[-1].append(unquoted(token[1:-1]))
        else:
            stack[-1].append(float(token) if _NUMBER.fullmatch(token) else token)
    if len(stack) != 1 or len(stack[0]) != 1 or not isinstance(stack[0][0], list):
        raise ValueError("the file is not one balanced s-expression")
    return stack[0][0]


def _all(node: list[Any], *names: str) -> Iterator[list[Any]]:
    return (c for c in node if isinstance(c, list) and c and c[0] in names)


def _one(node: list[Any], name: str) -> list[Any]:
    """What stands behind `name` in its first record; [] without one."""
    return next((c[1:] for c in _all(node, name)), [])


def _children(text: str) -> Iterator[tuple[str, int, int]]:
    """Name and place of each list directly inside the list `text` is."""
    depth = begin = 0
    for token in TOKEN.finditer(text):
        if token[0] == "(":
            depth += 1
            if depth == 2:
                begin = token.start()
        elif token[0] == ")":
            depth -= 1
            if depth == 1:
                yield re.split(r"[\s()]", text[begin + 1:begin + 60], maxsplit=1)[0], begin, token.end()
