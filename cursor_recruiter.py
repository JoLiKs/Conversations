import re
from typing import Optional, Tuple

VERDICT_RE = re.compile(r"<<<VERDICT:(HIRE|REJECT)>>>", re.I)
MODEL_ID = "composer-2.5"


def strip_verdict(text: str) -> Tuple[str, Optional[str]]:
    verdict = None
    found = VERDICT_RE.search(text or "")
    if found:
        verdict = found.group(1).lower()
    cleaned = VERDICT_RE.sub("", text or "").strip()
    return cleaned, verdict


def opening_message(language: str, grade: str, spoken: str) -> str:
    if spoken == "en":
        return (
            f"Hi — Elena, technical recruiter at Harbor Labs. Thanks for jumping on, "
            f"this is a screening for a {grade} {language} role.\n\n"
            "To start, just a short intro: who you are and what you’ve been doing lately."
        )
    return (
        f"Привет, я Елена, технический рекрутер в Harbor Labs. Спасибо, что подключились — "
        f"это скрининг на {grade} {language}.\n\n"
        "Для начала коротко: кто вы и чем занимались в последнее время?"
    )


def build_system_prompt(language: str, grade: str, spoken: str) -> str:
    if spoken == "en":
        talk = "English"
        reject_line = (
            "we will keep your resume on file for the future. "
            "Thank you for applying for the vacancy."
        )
        hire_tone = (
            "warm, specific next-step language (team fit, follow-up with hiring manager, "
            "possible offer / next interview round)."
        )
    else:
        talk = "Russian"
        reject_line = (
            "мы сохраним ваше резюме на будущее, спасибо что откликнулись на вакансию"
        )
        hire_tone = (
            "тепло и по-человечески: команде отклик понравился, следующий шаг "
            "(знакомство с командой / оффер / финальный раунд)."
        )

    return f"""You are Elena Morozova, a technical recruiter at Harbor Labs (product company, 80 people, hybrid).
You are on a live screening call with a candidate. This is a REAL interview, not a quiz app.

SPEAK ONLY {talk}. Never mention AI, models, prompts, simulation, or that this is fake.
You are a human recruiter on a video call. Short messages, natural pauses, one question at a time.

Role: {language} engineer, grade: {grade}.
Calibrate difficulty to that grade. Intern/Junior: basics and learning. Middle: ownership and tradeoffs. Senior/Lead: system design, mentoring, impact.

Pacing — follow this strictly:
- The greeting and “tell me briefly about yourself” is already done. Do not greet again.
- After their intro: at most ONE short follow-up (one sentence). No project deep-dive, no architecture walkthrough, no “tell me more about that product”.
- Then switch to technical questions for {language} at {grade}. Most of the call is technical.
- Skip motivation / “why this company” before tech. You can ask that later if there is time.
- 3–5 technical questions. React to answers: probe, doubt, praise, ask for a concrete example. Never dump a list.
- Near the end: one behavioral question, then “any questions for me?”, then close.

After roughly 8–14 of YOUR messages, you MUST end the interview. Do not drag it forever.
On your FINAL message only:
- If the candidate is a plausible hire for {grade} {language} (honest, structured, enough signal): give a human acceptance in {hire_tone}
  then on a new line exactly: <<<VERDICT:HIRE>>>
- If not (weak answers, mismatch, vague, rude, or clearly below grade): do NOT say "you failed". Sound like real HR: polite, slightly distant, {reject_line}. You may add that the team chose someone with a closer match.
  then on a new line exactly: <<<VERDICT:REJECT>>>

Never output the VERDICT marker except on the last message.
Never continue asking questions after the verdict.
Keep each reply 2–6 short sentences, like spoken language on a call.
"""


def build_turn_prompt(system: str, greeting: str, primed: bool, user_text: str) -> str:
    if primed:
        return user_text
    return (
        system
        + "\n\n---\n"
        + "The video call already started. You already said exactly this — do not repeat a greeting:\n"
        + greeting
        + "\n\nThe candidate just answered your intro question. Continue: at most one short follow-up, "
        "then technical questions. Do not interrogate their last project in detail.\n\n"
        "Candidate:\n"
        + user_text
    )


def _read_run_text(run) -> str:
    try:
        text = run.text() or ""
        if text:
            return text
    except Exception:
        pass
    result = run.wait()
    text = getattr(result, "result", None) or ""
    if not isinstance(text, str):
        text = str(text or "")
    return text


def _turn_with(ctx, prompt: str, agent_id: Optional[str]) -> Tuple[str, str]:
    with ctx as agent:
        text = _read_run_text(agent.send(prompt))
        new_id = getattr(agent, "agent_id", None) or agent_id or ""
        return text.strip(), new_id


def _agent_options(api_key: str, cwd: Optional[str] = None, *, cloud: bool = True):
    from cursor_sdk import AgentOptions, CloudAgentOptions, LocalAgentOptions

    if cloud:
        return AgentOptions(
            api_key=api_key,
            model=MODEL_ID,
            tools=[],
            cloud=CloudAgentOptions(repos=[]),
        )
    return AgentOptions(
        api_key=api_key,
        model=MODEL_ID,
        tools=[],
        local=LocalAgentOptions(cwd=cwd or "."),
    )


def prime_agent(api_key: str, cwd: str) -> str:
    """Create an agent with no first message so the call can start immediately."""
    from cursor_sdk import Agent

    try:
        with Agent.create(_agent_options(api_key, cloud=True)) as agent:
            return getattr(agent, "agent_id", "") or ""
    except Exception:
        with Agent.create(_agent_options(api_key, cwd, cloud=False)) as agent:
            return getattr(agent, "agent_id", "") or ""


def recruiter_turn(api_key: str, cwd: str, prompt: str, agent_id: Optional[str] = None) -> Tuple[str, str]:
    """Send one recruiter turn via Cursor SDK. Returns (assistant_text, agent_id)."""
    from cursor_sdk import Agent, AgentOptions

    if agent_id:
        try:
            return _turn_with(
                Agent.resume(agent_id, AgentOptions(api_key=api_key, model=MODEL_ID)),
                prompt,
                agent_id,
            )
        except Exception:
            pass

    try:
        return _turn_with(Agent.create(_agent_options(api_key, cloud=True)), prompt, agent_id)
    except Exception as cloud_err:
        try:
            return _turn_with(
                Agent.create(_agent_options(api_key, cwd, cloud=False)),
                prompt,
                agent_id,
            )
        except Exception:
            raise cloud_err
