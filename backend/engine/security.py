"""Static code guardrails (C++ and Python) plus a Linux resource-limit helper.

check_code() returns (ok, message). A rejected program is reported as a CE
(compile error) verdict by the runner and is never compiled or executed.
"""
from __future__ import annotations

import ast
import math
import platform
import re
from typing import Callable, Optional, Tuple

MAX_CODE_BYTES = 32 * 1024

CPP_ALLOWED_HEADERS = {
    "bits/stdc++.h", "iostream", "vector", "algorithm", "queue", "stack", "map",
    "unordered_map", "set", "unordered_set", "string", "cmath", "climits",
    "limits", "numeric", "cstring", "tuple", "utility", "cstdint", "deque",
    "functional", "iomanip",
}

CPP_BLOCKED_HEADERS = ("fstream", "filesystem", "unistd.h", "sys/", "thread", "csignal")

# (regex, label). Whitespace tolerant so that "system (" is caught as well.
CPP_BLOCKED_TOKENS = (
    (re.compile(r"\bsystem\s*\("), "system("),
    (re.compile(r"\bpopen\s*\("), "popen("),
    (re.compile(r"\bfork\s*\("), "fork("),
    (re.compile(r"\bexec[a-z_]*\s*\("), "exec*("),
    (re.compile(r"\basm\s*\("), "asm("),
    (re.compile(r"\basm\b\s*(volatile\b)?\s*\("), "asm("),
    (re.compile(r"__asm__"), "__asm__"),
    (re.compile(r"\bfreopen\s*\("), "freopen("),
)

PY_ALLOWED_IMPORTS = {
    "sys", "math", "collections", "heapq", "bisect", "itertools", "functools",
    "typing", "decimal", "fractions", "random", "re", "string", "array",
}

PY_BLOCKED_NAMES = {
    "open", "eval", "exec", "compile", "__import__", "getattr", "setattr",
    "globals", "locals", "breakpoint", "vars", "delattr", "__builtins__",
}

PY_ALLOWED_SYS_ATTRS = {"stdin", "stdout", "maxsize", "setrecursionlimit"}

PY_BLOCKED_ATTRS = {
    "__subclasses__", "__globals__", "__builtins__", "__import__", "__code__",
    "__class__", "__bases__", "__mro__", "__dict__", "__getattribute__",
    "__loader__", "__spec__",
}


def _check_cpp(code: str) -> Tuple[bool, str]:
    for m in re.finditer(r'^\s*#\s*include\s*([<"])([^>"\n]*)[>"]', code, flags=re.M):
        header = m.group(2).strip()
        if ".." in header or ("/" in header and header != "bits/stdc++.h"):
            return False, f"Blocked #include '{header}': path traversal or system header"
        if any(header == b or header.startswith(b) for b in CPP_BLOCKED_HEADERS):
            return False, f"Blocked #include <{header}>"
        if header not in CPP_ALLOWED_HEADERS:
            return False, f"#include <{header}> is not in the allowed header list"
    if re.search(r"^[ \t]*#[ \t]*include[ \t]*(?![ \t]|<|\")", code, flags=re.M):
        return False, "Malformed or macro-expanded #include is not allowed"
    stripped = _strip_cpp_comments_and_strings(code)
    for rx, label in CPP_BLOCKED_TOKENS:
        if rx.search(stripped):
            return False, f"Blocked token '{label}' in C++ source"
    return True, "OK"


def _strip_cpp_comments_and_strings(code: str) -> str:
    out = []
    i, n = 0, len(code)
    while i < n:
        c = code[i]
        nxt = code[i + 1] if i + 1 < n else ""
        if c == "/" and nxt == "/":
            while i < n and code[i] != "\n":
                i += 1
        elif c == "/" and nxt == "*":
            i += 2
            while i + 1 < n and not (code[i] == "*" and code[i + 1] == "/"):
                i += 1
            i += 2
        elif c == '"' or c == "'":
            quote = c
            i += 1
            while i < n and code[i] != quote:
                if code[i] == "\\":
                    i += 1
                i += 1
            i += 1
            out.append(" ")
        else:
            out.append(c)
            i += 1
    return "".join(out)


def _check_python(code: str) -> Tuple[bool, str]:
    try:
        tree = ast.parse(code)
    except SyntaxError as e:
        return False, f"SyntaxError: {e.msg} (line {e.lineno})"
    except (ValueError, RecursionError) as e:
        return False, f"Unparseable source: {e}"
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                root = alias.name.split(".")[0]
                if root not in PY_ALLOWED_IMPORTS:
                    return False, f"Import of '{alias.name}' is not allowed"
        elif isinstance(node, ast.ImportFrom):
            if node.level and node.level > 0:
                return False, "Relative imports are not allowed"
            root = (node.module or "").split(".")[0]
            if root not in PY_ALLOWED_IMPORTS:
                return False, f"Import from '{node.module}' is not allowed"
            if root == "sys":
                for alias in node.names:
                    if alias.name not in PY_ALLOWED_SYS_ATTRS:
                        return False, f"'from sys import {alias.name}' is not allowed"
        elif isinstance(node, ast.Name):
            if node.id in PY_BLOCKED_NAMES:
                return False, f"Use of '{node.id}' is not allowed"
        elif isinstance(node, ast.Attribute):
            if node.attr in PY_BLOCKED_ATTRS or node.attr in PY_BLOCKED_NAMES:
                return False, f"Access to attribute '{node.attr}' is not allowed"
            if isinstance(node.value, ast.Name) and node.value.id == "sys":
                if node.attr not in PY_ALLOWED_SYS_ATTRS:
                    return False, f"'sys.{node.attr}' is not allowed"
        elif isinstance(node, (ast.Global, ast.Nonlocal)):
            continue
    return True, "OK"


def check_code(language: str, code: str) -> Tuple[bool, str]:
    """Static pre-execution check. Returns (ok, message)."""
    if not isinstance(code, str) or not code.strip():
        return False, "Empty source code"
    if len(code.encode("utf-8", errors="replace")) > MAX_CODE_BYTES:
        return False, f"Source exceeds {MAX_CODE_BYTES // 1024} KB limit"
    if "\x00" in code:
        return False, "NUL byte in source"
    if language == "cpp":
        return _check_cpp(code)
    if language == "python":
        return _check_python(code)
    return False, f"Unsupported language '{language}'"


def make_preexec(timeout_s: float) -> Optional[Callable[[], None]]:
    """Return a preexec_fn applying execution-only rlimits (Linux), else None.

    Deliberately NOT applied to g++ (it must write its output binary) and
    deliberately without RLIMIT_NPROC (it is per-UID and would break the server).
    """
    if platform.system() != "Linux":
        return None
    cpu = max(2, math.ceil(timeout_s) + 1)

    def _apply() -> None:
        import resource
        import signal

        # Let a blocked write return EFBIG instead of killing us with SIGXFSZ.
        try:
            signal.signal(signal.SIGXFSZ, signal.SIG_IGN)
        except Exception:
            pass
        resource.setrlimit(resource.RLIMIT_CPU, (cpu, cpu))
        resource.setrlimit(resource.RLIMIT_AS, (256 * 1024 * 1024, 256 * 1024 * 1024))
        resource.setrlimit(resource.RLIMIT_FSIZE, (0, 0))
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))

    return _apply
