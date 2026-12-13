"""Platform settings: central defaults with per-role overrides (feature F57, F58).

Every value here is an Admin-tunable default. Values marked PLACEHOLDER are open
questions in docs/candidate-screening-architecture.md (Section 1.2 and 15.4).
"""
from __future__ import annotations

from dataclasses import dataclass, fields, replace
from typing import Any, Dict, Optional, Tuple

from .languages import LANGUAGE_IDS

PLAN_VERSION = 2  # 1: 5 multiple choice + 3 theory in 16 minutes, 2 scenario questions of 7 minutes. 2: 3 + 5 in 15 minutes, 3 scenario questions of 5 minutes.
PLAN_FIELDS = ("mcq_count", "theory_count", "mcq_seconds", "mcq_warning_seconds", "scenario_count", "scenario_window_seconds")  # a role saved under an older plan version gets the current values


BAND_NOTES = {"Average": "Cannot be shared with the client", "Weak": "Reject"}  # what a band means for the candidate

# Platform settings the Admin screen can change, with the lowest and highest value allowed (times are in seconds). Every new test uses the
# current value unless its role set its own. More are added here as they become editable.
ADMIN_EDITABLE: Dict[str, Tuple[float, float]] = {
    "looking_away_limit": (1, 20),            # warnings before the session ends
    "looking_away_min_seconds": (0, 30),      # a look away shorter than this is logged, not counted
    "tab_switch_limit": (1, 20),              # times the candidate may leave the test window
    "tab_away_seconds": (1, 120),             # staying away this long ends the test
    "join_early_seconds": (0, 7200),          # a scheduled link opens this long before the slot
    "join_late_seconds": (60, 14400),         # a scheduled link closes this long after the slot
    "open_link_seconds": (3600, 259200),      # a test link works for this long from when it is sent
}
ADMIN_TOGGLES: Tuple[str, ...] = ("reinstate_allowed",)  # yes or no settings the Admin screen can change
ADMIN_KEYS: Tuple[str, ...] = tuple(ADMIN_EDITABLE) + ADMIN_TOGGLES


@dataclass(frozen=True)
class Settings:
    # Standard 60-minute plan (decided with the product team): 8 knowledge questions (3 multiple choice and 5 typed theory) in 15 minutes, 3 scenario
    # questions answered by voice in 5 minutes each, and 3 coding questions of which the candidate marks 2 as final,
    # sharing one 30-minute clock. The same plan runs in both interview modes.
    plan_version: int = PLAN_VERSION
    mcq_count: int = 3  # first round: 3 multiple-choice + 5 typed theory questions = 8 questions in 15 minutes
    theory_count: int = 5
    mcq_seconds: int = 900
    mcq_warning_seconds: int = 120
    scenario_count: int = 3
    scenario_window_seconds: int = 300
    coding_task_count: int = 3
    coding_pick: int = 2
    # Languages the candidate may choose from on each coding question (those the code sandbox has installed). One entry fixes the language.
    coding_languages: Tuple[str, ...] = LANGUAGE_IDS
    coding_round_seconds: int = 1800
    coding_round_warning_seconds: int = 300
    answer_window_seconds: int = 120  # PLACEHOLDER: length is an Admin default
    warning_seconds: int = 15  # F24: warning at 15 seconds
    pause_max_seconds: int = 0  # candidates cannot pause: no pause button, and a lost connection does not stop the clock
    looking_away_limit: int = 5  # decided: 5 warnings, then the session ends and a person reviews it. Editable on the Admin screen.
    looking_away_min_seconds: float = 3.0  # shorter glances are logged, not counted. Editable on the Admin screen.
    tab_switch_limit: int = 5
    tab_away_seconds: int = 10  # staying away from the test window this long ends the session
    reinstate_allowed: bool = True  # decided: a reviewer can reinstate a session that ended
    camera_required: bool = True  # F35: video is mandatory. A role can switch it off for testing without a camera.
    join_early_seconds: int = 300  # link opens 5 minutes before the slot
    open_link_seconds: int = 86400  # a 24-hour test link works from the moment it is made until this long after
    join_late_seconds: int = 900  # link closes 15 minutes after the slot (so a 5 pm slot works from 4:55 pm until 5:15 pm)
    clip_padding_seconds: int = 10  # F42: 10 seconds either side
    # The six dimensions and the result bands are decided and apply to every role (see BAND_NOTES for what each band means).
    dimensions: Tuple[str, ...] = (
        "Problem solving",
        "Technical depth",
        "Communication",
        "Code quality",
        "Debugging",
        "System design",
    )
    bands: Tuple[Tuple[int, str], ...] = (
        (90, "Strong"),   # 90 and above
        (70, "Good"),     # 70 to 89
        (50, "Average"),  # 50 to 69
        (0, "Weak"),      # below 50
    )

    def validate(self) -> "Settings":
        if not 0 <= self.mcq_count <= 30 or not 0 <= self.theory_count <= 30 or not 1 <= self.scenario_count <= 6:
            raise ValueError("mcq_count and theory_count must be 0 to 30 and scenario_count 1 to 6")
        if not (0 < self.mcq_warning_seconds < self.mcq_seconds):
            raise ValueError("mcq_warning_seconds must be positive and below mcq_seconds")
        if not self.coding_languages or len(set(self.coding_languages)) != len(self.coding_languages) \
                or any(l not in LANGUAGE_IDS for l in self.coding_languages):
            raise ValueError("coding_languages must be a non-empty list of different languages from %s" % (LANGUAGE_IDS,))
        if not 1 <= self.coding_pick <= self.coding_task_count <= 6:
            raise ValueError("coding_pick must be at least 1 and no more than coding_task_count (at most 6)")
        if not (0 < self.coding_round_warning_seconds < self.coding_round_seconds) or not (0 < self.warning_seconds < self.scenario_window_seconds):
            raise ValueError("warning times must be positive and below the matching round length")
        if not (0 < self.warning_seconds < self.answer_window_seconds):
            raise ValueError("warning_seconds must be positive and below answer_window_seconds")
        if self.pause_max_seconds < 0:
            raise ValueError("pause_max_seconds cannot be negative")
        if self.looking_away_limit < 1 or self.tab_switch_limit < 1:
            raise ValueError("limits must be at least 1")
        if self.tab_away_seconds < 1:
            raise ValueError("tab_away_seconds must be at least 1")
        if self.looking_away_min_seconds < 0:
            raise ValueError("looking_away_min_seconds cannot be negative")
        if not self.dimensions or len(set(self.dimensions)) != len(self.dimensions):
            raise ValueError("dimensions must be non-empty and unique")
        thresholds = [t for t, _ in self.bands]
        if thresholds != sorted(thresholds, reverse=True) or thresholds[-1] != 0:
            raise ValueError("bands must be sorted high to low and end at 0")
        return self


def resolve(defaults: Settings, overrides: Optional[Dict[str, Any]] = None) -> Settings:
    """Apply per-role overrides on top of the Admin defaults, validating the result."""
    if not overrides:
        return defaults
    known = {f.name for f in fields(Settings)}
    unknown = set(overrides) - known
    if unknown:
        raise ValueError("unknown settings: %s" % ", ".join(sorted(unknown)))
    overrides = dict(overrides)
    if isinstance(overrides.get("coding_languages"), list):
        overrides["coding_languages"] = tuple(overrides["coding_languages"])
    return replace(defaults, **overrides).validate()
