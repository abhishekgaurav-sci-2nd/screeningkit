"""The programming languages candidates can code in, and how the code sandbox runs each one.

A coding task is written for ONE language (a Java role is given Java tasks). JavaScript tasks call a function and are
checked through a small harness. Every other language, and any JavaScript task written this way, reads the test input
from standard input and prints the answer to standard output, which works the same in every language and needs no
language-specific test code. The expected output is never sent to the sandbox, only the input.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Tuple


@dataclass(frozen=True)
class Language:
    id: str
    label: str
    piston_language: str  # the name the code sandbox (Piston) knows it by
    piston_package: str  # the package that has to be installed in the sandbox
    filename: str  # the file the code is saved as (Java needs the class name in the file name)
    extension: str
    preamble: str = ""  # added in front of the candidate's code before it is compiled (see TypeScript)


LANGUAGES: Dict[str, Language] = {l.id: l for l in (
    Language("javascript", "JavaScript", "javascript", "node", "main.js", "js"),
    # The sandbox compiles TypeScript for an old target without Map, Set or Promise, so ask for a modern standard library.
    Language("typescript", "TypeScript", "typescript", "typescript", "main.ts", "ts", '/// <reference lib="es2020" />\n'),
    Language("python", "Python", "python", "python", "main.py", "py"),
    Language("java", "Java", "java", "java", "Main.java", "java"),
    Language("csharp", "C#", "csharp", "mono", "Main.cs", "cs"),
    Language("cpp", "C++", "c++", "gcc", "main.cpp", "cpp"),
    Language("go", "Go", "go", "go", "main.go", "go"),
)}
LANGUAGE_IDS: Tuple[str, ...] = tuple(LANGUAGES)


def language(language_id: str) -> Language:
    try:
        return LANGUAGES[language_id]
    except KeyError:
        raise ValueError("unknown language %r (choose from %s)" % (language_id, ", ".join(LANGUAGE_IDS)))
