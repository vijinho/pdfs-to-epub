"""Frontmatter pins for the repo's Agent Skills (roadmap 101).

Every skills/<name>/SKILL.md is validated against the Agent Skills
specification (https://agentskills.io/specification): the directory
structure (SKILL.md required), the frontmatter (``name`` + ``description``
required; name 1–64 characters, lowercase letters/numbers/hyphens only, no
leading/trailing/consecutive hyphens, matching the parent directory name;
description 1–1024 characters, non-empty), and the body-length recommendation
(under 500 lines — progressive disclosure). Drift fails the suite instead
of waiting for a later audit (the docs-sync pin pattern, AGENTS.md
§Conventions).
"""

import re
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parents[1]
SKILLS_DIR = REPO_ROOT / "skills"

#: The spec's name grammar: 1–64 chars, lowercase alphanumerics and
#: single hyphens (no leading/trailing/consecutive hyphens).
_NAME_RE = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")


def _skill_dirs() -> list[Path]:
    """Every skill directory under skills/ (each must hold a SKILL.md)."""
    return sorted(p for p in SKILLS_DIR.iterdir() if p.is_dir())


def test_skills_dir_exists_and_has_skills():
    """The skills/ directory exists and carries at least one skill."""
    assert SKILLS_DIR.is_dir()
    assert _skill_dirs()


def test_skill_frontmatter_valid():
    """Every SKILL.md carries spec-valid frontmatter: name matches the
    directory name and obeys the character/length rules; description is
    present and within 1024 characters."""
    for skill in _skill_dirs():
        md = skill / "SKILL.md"
        assert md.is_file(), f"{skill.name}: missing SKILL.md"
        text = md.read_text(encoding="utf-8")
        m = re.match(r"\A---\n(.*?)\n---\n", text, re.DOTALL)
        assert m, f"{skill.name}: SKILL.md lacks YAML frontmatter"
        meta = yaml.safe_load(m.group(1))
        assert isinstance(meta, dict), f"{skill.name}: frontmatter is not a mapping"
        name = meta.get("name")
        desc = meta.get("description")
        assert isinstance(name, str) and 1 <= len(name) <= 64, \
            f"{skill.name}: name must be 1-64 characters"
        assert _NAME_RE.match(name), \
            f"{skill.name}: name {name!r} violates the character rules"
        assert name == skill.name, \
            f"{skill.name}: name must match the parent directory name"
        assert isinstance(desc, str) and 1 <= len(desc) <= 1024, \
            f"{skill.name}: description must be 1-1024 characters"


def test_skill_body_under_500_lines():
    """Progressive disclosure: every SKILL.md body stays under the spec's
    500-line recommendation — detail lives in the canonical docs, not in
    the skill body."""
    for skill in _skill_dirs():
        text = (skill / "SKILL.md").read_text(encoding="utf-8")
        body = text.split("---", 2)[2]
        assert len(body.splitlines()) < 500, f"{skill.name}: body too long"