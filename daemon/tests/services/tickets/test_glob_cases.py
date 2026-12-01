"""The shared ``shared/glob-cases.json``: the daemon's ``glob_problem`` gives every case
its expected outcome. The draft form's ``globProblem`` reads the same file
(``desktop/src/features/ticket-edit/model/globCases.test.ts``), so a rule changed on
one side alone fails one of the two."""

import json

from spoolhq.services.tickets import glob_problem
from tests.conftest import TESTS_DIR

CASES = TESTS_DIR.parent.parent / "shared" / "glob-cases.json"
CODES = {
    "has no directory": "no_directory",
    "must be a relative path": "not_relative",
    "must start with a directory name": "wildcard_first",
}


def code(glob: str, problem: str | None) -> str | None:
    if problem is None:
        return None
    if glob == "" and "has no directory" in problem:
        return "empty"  # the form words an empty entry its own way; both refuse it
    return next(name for phrase, name in CODES.items() if phrase in problem)


def test_every_shared_glob_case_gets_its_outcome() -> None:
    cases = json.loads(CASES.read_text(encoding="utf-8"))["cases"]
    assert cases, f"{CASES} has no cases"
    for case in cases:
        problem = glob_problem(case["glob"])
        assert (problem is None) == case["valid"], (case, problem)
        assert code(case["glob"], problem) == case["problem"], (case, problem)
