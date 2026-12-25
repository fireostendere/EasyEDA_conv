"""KiCad's files are s-expressions: read one as nested lists."""

from __future__ import annotations

import re

TOKEN = re.compile(r'\(|\)|"(?:[^"\\]|\\.)*"|[^\s()"]+')
_NUMBER = re.compile(r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?")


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
            stack[-1].append(re.sub(r"\\(.)", lambda m: "\n" if m[1] == "n" else m[1], token[1:-1]))
        else:
            stack[-1].append(float(token) if _NUMBER.fullmatch(token) else token)
    if len(stack) != 1 or len(stack[0]) != 1 or not isinstance(stack[0][0], list):
        raise ValueError("the file is not one balanced s-expression")
    return stack[0][0]
