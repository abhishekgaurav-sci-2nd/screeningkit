"""ai/pyproject.toml lists the packages to install by hand. This keeps that list and the folders in agreement.

A package that is listed but missing stops every install (`package directory './tts' does not exist`: CI, Docker and
setup.sh all fail), and a folder that is not listed would be left out of the installed package. Adding a feature folder?
Add its package to the list in the same pull request.
"""
import os
import re
import unittest

AI_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def listed_packages():
    text = open(os.path.join(AI_DIR, "pyproject.toml"), encoding="utf-8").read()
    block = re.search(r"packages = \[(.*?)\]", text, re.S).group(1)
    return set(re.findall(r'"(ai[A-Za-z0-9_.]*)"', block))


def packages_on_disk():
    found = set()
    for root, dirs, files in os.walk(AI_DIR):
        dirs[:] = [d for d in dirs if not d.startswith(".") and d not in ("__pycache__", "tests")]
        if "__init__.py" in files:
            rel = os.path.relpath(root, AI_DIR)
            found.add("ai" if rel == "." else "ai." + rel.replace(os.sep, "."))
    return found


class PackagingTests(unittest.TestCase):
    def test_every_listed_package_exists(self):
        self.assertEqual(sorted(listed_packages() - packages_on_disk()), [], "listed in pyproject.toml but the folder is missing")

    def test_every_package_folder_is_listed(self):
        self.assertEqual(sorted(packages_on_disk() - listed_packages()), [], "a folder with __init__.py that pyproject.toml does not list")


if __name__ == "__main__":
    unittest.main()
