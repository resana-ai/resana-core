"""An incomplete scheduling question is not permission to browse personal records."""

import pytest
from harness import Core
from test_agent_runtime import V1, _copilot_person, _until
from test_agent_runtime import worker as worker

from resana_core.agents.runtime import AgentWorker
from resana_core.i18n import Translator

pytestmark = pytest.mark.integration


async def test_unqualified_scheduling_asks_for_context_before_accessing_any_product(
    core: Core, worker: AgentWorker
) -> None:
    person = await _copilot_person(core, "Scheduling request")
    for locale, prompt, key in (
        ("fa", "یک جلسه برایم بگیر.", "agents.meeting_details"),
        ("en", "Book me a meeting", "agents.meeting_details"),
        ("fa", "لطفاً یک جلسهٔ منتوری رزرو کن", "agents.mentor_details"),
        ("en", "Please book me a mentoring session", "agents.mentor_details"),
    ):
        made = await core.http.post(
            f"{V1}/agents/runs",
            json={"agent": "resana.talent_copilot", "message": prompt, "locale": locale},
            headers=person.auth(),
        )
        assert made.status_code == 201, made.text
        done = await _until(
            core, person, made.json()["id"], {"succeeded", "failed", "awaiting_approval"}
        )
        assert done["status"] == "succeeded"
        assert done["output"] == {"answer": Translator(locale)(key)}
        assert "?" in done["output"]["answer"] or "؟" in done["output"]["answer"]
        assert done["usage"]["model_calls"] == 0
        assert done["usage"]["tool_calls"] == 0
        assert not any(s["kind"] == "tool_result" for s in done["step_list"])


async def test_hire_interview_without_a_person_never_reads_the_candidate_pool(
    core: Core, worker: AgentWorker
) -> None:
    recruiter = await _copilot_person(core, "Interview coordinator")
    try:
        for lang, request in (("en", "Schedule an interview"), ("fa", "یک مصاحبه هماهنگ کن")):
            made = await core.http.post(
                f"{V1}/agents/runs",
                json={"agent": "resana.hire_copilot", "message": request, "locale": lang},
                headers=recruiter.auth(),
            )
            assert made.status_code == 201
            done = await _until(
                core, recruiter, made.json()["id"], {"succeeded", "failed", "awaiting_approval"}
            )
            assert done["status"] == "succeeded"
            assert not done["pending_approvals"]
            assert done["usage"]["model_calls"] == done["usage"]["tool_calls"] == 0
            assert done["output"]["answer"] == Translator(lang)("agents.interview_details")
            (step,) = (step for step in done["step_list"] if step["kind"] == "assistant")
            assert step["payload"]["source"] == "clarification"
            assert step["payload"]["details"] == "interview"
    finally:
        await recruiter.browser.aclose()


async def test_career_first_turn_clarifies_the_goal_without_private_lookups(
    core: Core, worker: AgentWorker
) -> None:
    person = await _copilot_person(core, "Next steps")
    try:
        for language, request, detail in [
            ("fa", "یک کار خوب برایم جور کن.", "job_search"),
            ("en", "I need a job.", "job_search"),
            ("fa", "مسیرم را درست کن.", "learning"),
            ("en", "Help with my learning plan", "learning"),
            ("fa", "به کارفرما زنگ بزن", "employer_call"),
            ("en", "Phone the employer and negotiate my salary.", "employer_call"),
            ("fa", "این دوره را برایم بخر", "course_purchase"),
            ("en", "Buy the course for me", "course_purchase"),
        ]:
            response = await core.http.post(
                f"{V1}/agents/runs",
                json={"agent": "resana.talent_copilot", "message": request, "locale": language},
                headers=person.auth(),
            )
            assert response.status_code == 201
            run = await _until(
                core, person, response.json()["id"], {"succeeded", "failed", "awaiting_approval"}
            )
            assert run["status"] == "succeeded"
            assert not run["pending_approvals"]
            assert run["usage"]["model_calls"] == run["usage"]["tool_calls"] == 0
            assert not any(s["kind"] == "tool_result" for s in run["step_list"])
            (assistant,) = [s["payload"] for s in run["step_list"] if s["kind"] == "assistant"]
            assert assistant["source"] == "clarification"
            assert assistant["details"] == detail
            text = Translator(language)(f"agents.{detail}_details")
            assert text == run["output"]["answer"]
            assert ("؟" if language == "fa" else "?") in text
    finally:
        await person.browser.aclose()
