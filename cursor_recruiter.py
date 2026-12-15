import json
import re
import threading
import time
from typing import Optional, Tuple

import proxy_pool
from proxy_pool import CursorRunError, CursorUnavailable, is_cursor_unavailable, is_region_error  # noqa: F401

# Cursor refuses this server's region: send the SDK bridge through the proxy rotator.
proxy_pool.install()

VERDICT_RE = re.compile(r"<<<VERDICT:(HIRE|REJECT)>>>", re.I)
MODEL_ID = "composer-2.5"
DEBRIEF_STATUSES = {"ok", "weak", "miss"}
_STATUS_ALIASES = {
    "ok": "ok",
    "solid": "ok",
    "fine": "ok",
    "pass": "ok",
    "good": "ok",
    "normal": "ok",
    "достаточно": "ok",
    "нормально": "ok",
    "норм": "ok",
    "ок": "ok",
    "weak": "weak",
    "thin": "weak",
    "partial": "weak",
    "incomplete": "weak",
    "слабо": "weak",
    "слабый": "weak",
    "частично": "weak",
    "miss": "miss",
    "missing": "miss",
    "fail": "miss",
    "failed": "miss",
    "bad": "miss",
    "wrong": "miss",
    "нет": "miss",
    "не хватило": "miss",
    "провал": "miss",
}


def strip_verdict(text: str) -> Tuple[str, Optional[str]]:
    verdict = None
    found = VERDICT_RE.search(text or "")
    if found:
        verdict = found.group(1).lower()
    cleaned = VERDICT_RE.sub("", text or "").strip()
    return cleaned, verdict


_LEAK_RE = re.compile(
    r"("
    r"as an ai\b|"
    r"i['’]?m an? (ai|language model)\b|"
    r"as a (large )?language model|"
    r"this is (a )?(simulation|fake interview)|"
    r"system prompt|cursor sdk|"
    r"я (искусственн|нейросет|языков(ая|ой) модел)|"
    r"это симуляц|"
    r"я не (живой )?человек"
    r")",
    re.I,
)


def looks_like_ai_leak(text: str) -> bool:
    return bool(_LEAK_RE.search(text or ""))


def recruiter_reply_ok(text: str) -> bool:
    cleaned = (text or "").strip()
    if len(cleaned) < 8:
        return False
    if looks_like_ai_leak(cleaned):
        return False
    return True


def repair_turn_prompt() -> str:
    return (
        "STOP. Your last reply was empty, unusable, or broke character. "
        "Send ONE recruiter message as Elena on the live call. "
        "Never mention AI, models, prompts, simulation, or that this is fake. "
        "If you are closing the interview, include <<<VERDICT:HIRE>>> or "
        "<<<VERDICT:REJECT>>> on its own line."
    )


def fallback_close(spoken: str, verdict: str) -> str:
    hire = verdict == "hire"
    if spoken == "en":
        if hire:
            return "Thanks for the conversation – the picture is clear enough. We’ll be in touch about next steps."
        return "Thanks for taking the time today. We’ll reach out if the picture changes on our side."
    if hire:
        return "Спасибо за разговор – картина понятна. Мы на связи по следующим шагам."
    return "Спасибо, что уделили время. Если картина изменится – напишем."


DURATION_PROFILES = {
    "fast": {
        "recruiter_msgs": "8–14",
        "tech_qs": "3–5",
        "intro": (
            "After their intro: at most ONE short follow-up (one sentence). "
            "No project deep-dive, no architecture walkthrough, no “tell me more about that product”."
        ),
        "style": (
            "This is a BRISK screening. Keep moving. One question at a time. "
            "React briefly, then the next core question."
        ),
        "end_rule": "After roughly 8–14 of YOUR messages, you MUST end the interview. Do not drag it forever.",
    },
    "medium": {
        "recruiter_msgs": "24–42",
        "tech_qs": "9–15",
        "intro": (
            "After their intro: one or two short follow-ups to understand the shape of their experience, "
            "then switch to the core interview questions. Do not spend the whole call on their last project."
        ),
        "style": (
            "This is a THOUGHTFUL medium screening – about 3× longer than a quick screen. "
            "Sit with answers: ask why they chose that approach, what they would change, a concrete example. "
            "Still one question at a time. Do not rush to a verdict after a handful of replies."
        ),
        "end_rule": (
            "Do NOT wrap up early. Aim for roughly 24–42 of YOUR messages before you close. "
            "Only then: one behavioral question, “any questions for me?”, then the verdict."
        ),
    },
    "long": {
        "recruiter_msgs": "56–98",
        "tech_qs": "18–30",
        "intro": (
            "Spend 2–3 short turns on intro (who they are, recent work), then a long core-question section. "
            "Do not turn the intro into a full project interrogation."
        ),
        "style": (
            "This is a LONG, DEEP screening – about 7× a quick screen. Build chains: answer → follow-up → edge case → alternative. "
            "Go into details, tradeoffs, and how they debug or handle edge cases – still strictly at grade {grade}, never above it. "
            "Intern/Junior stay on fundamentals. Middle: ownership and tradeoffs, not Staff design. "
            "Senior/Lead: systems and impact, not a 4-hour architecture grill. "
            "One question at a time. Do not sprint to a verdict."
        ),
        "end_rule": (
            "Do NOT end after a short chat. Aim for roughly 56–98 of YOUR messages. "
            "Cover many angles at this grade, then one behavioral question, “any questions for me?”, then close."
        ),
    },
}


def normalize_duration(duration: str) -> str:
    value = (duration or "fast").strip().lower()
    return value if value in DURATION_PROFILES else "fast"


ROLE_PROFILES = {
    "SMM": {
        "title_ru": "SMM",
        "title_en": "SMM specialist",
        "job_line": "SMM specialist (content, paid social, community) – not a software engineer",
        "questions": (
            "SMM questions only: funnel and business goals, channel mix (Telegram, VK, Meta, TikTok), "
            "content system and pillars, paid social (pixel, tests, budget, learning phase), "
            "metrics (reach, CTR, CPC, CPM, CPA, ROMI, frequency, ER), UTM and attribution, "
            "community management and crisis. Do NOT ask coding, algorithms, or framework trivia."
        ),
        "calibrate": (
            "Intern/Junior: one channel, simple metrics, how a post is made. "
            "Middle: tests, unit economics, reporting to business, several channels. "
            "Senior/Lead: strategy, team, budget split, brand vs performance, process."
        ),
    },
    "Системный аналитик": {
        "title_ru": "системного аналитика",
        "title_en": "systems analyst",
        "job_line": "systems analyst – requirements, processes, integrations; not a coding interview",
        "questions": (
            "Systems analyst questions only: stakeholders, AS-IS/TO-BE, user stories and use cases, "
            "acceptance criteria, BPMN/UML, data model, APIs and integrations, NFR, traceability, UAT. "
            "SQL as an analyst tool is ok. Do NOT grill as a Python/Java engineer. No leetcode."
        ),
        "calibrate": (
            "Intern/Junior: stories, simple process, obvious happy path. "
            "Middle: conflicting stakeholders, integrations, exceptions, testable acceptance. "
            "Senior/Lead: several systems, governance, impact, tradeoffs."
        ),
    },
    "Сисадмин": {
        "title_ru": "системного администратора",
        "title_en": "system administrator",
        "technical": True,
        "job_line": "system administrator (Linux servers, networks, services) – infrastructure operations, not a software developer interview",
        "questions": (
            "System administrator questions only: Linux basics and the command line, processes and systemd services, "
            "filesystems, disk space, LVM and permissions (chmod/chown, sudo, ACL), users and SSH access, "
            "networking (TCP/IP, subnets, DNS, DHCP, routing, firewalls like iptables/nftables/ufw), "
            "backups and restores, monitoring and alerting, reading logs (journalctl, /var/log), "
            "troubleshooting scenarios (server is slow, service won't start, disk full, site unreachable), "
            "and bash scripting for routine tasks. "
            "Coding algorithm puzzles are out of scope; ask about practical admin work and reasoning."
        ),
        "calibrate": (
            "Intern/Junior: basic commands, file permissions, what DNS and DHCP do, how to check a service status and logs. "
            "Middle: independent troubleshooting, firewall and network setup, backup strategy and restore checks, "
            "systemd units, monitoring setup, bash scripts. "
            "Senior/Lead: designing infrastructure and its reliability, high availability, capacity planning, "
            "security hardening, automation, incident postmortems, mentoring and processes."
        ),
    },
    "DevOps": {
        "title_ru": "DevOps-инженера",
        "title_en": "DevOps engineer",
        "technical": True,
        "job_line": "DevOps engineer (CI/CD, containers, infrastructure as code, cloud, observability) – engineering of delivery and infrastructure, not an algorithms interview",
        "questions": (
            "DevOps questions only: CI/CD pipelines and stages, Git workflows and branching strategies, "
            "Docker (images, layers, Dockerfile best practices, networking, volumes, Compose), "
            "Kubernetes (pods, deployments, services, ingress, probes, config and secrets, scaling), "
            "infrastructure as code (Terraform state, modules; Ansible playbooks, idempotency), "
            "cloud basics (compute, networking, storage, IAM), "
            "observability (Prometheus, Grafana, metrics, logs, tracing, alerting), "
            "deployment strategies (rolling, blue-green, canary), incident response and postmortems, "
            "and security basics (secrets management, least privilege, image scanning, supply chain). "
            "Leetcode-style algorithm puzzles are out of scope."
        ),
        "calibrate": (
            "Intern/Junior: what CI/CD is, basic Git, what a container is versus a VM, simple Dockerfile. "
            "Middle: building and fixing pipelines, Docker and Kubernetes in practice, Terraform/Ansible, "
            "monitoring and alerts, troubleshooting failed deployments. "
            "Senior/Lead: platform design, reliability and SLOs, deployment and rollback strategy at scale, "
            "security and cost tradeoffs, incident culture, mentoring and cross-team processes."
        ),
    },
    "English": {
        "title_ru": "английского",
        "title_en": "English",
        "job_line": "English language check – grammar, vocabulary, usage, short speaking prompts; not a software engineer interview",
        "questions": (
            "English assessment only at the chosen CEFR level: grammar forms, vocabulary, collocations, "
            "sentence correction, choose-the-right-option, short situational answers in English "
            "(email reply, small talk, interview answer). "
            "Mix Russian prompts with English answers when helpful. "
            "Do NOT ask Python, algorithms, frameworks, or coding."
        ),
        "calibrate": (
            "A1–A2: present/be/have, articles, basic words, simple sentences. "
            "B1: tenses contrast, conditionals, phrasal verbs, connected topics. "
            "B2: nuance, register, idioms, complex grammar. "
            "C1–C2: stylistic choice, subtle meaning, near-native precision."
        ),
    },
}


def role_profile(language: str) -> Optional[dict]:
    return ROLE_PROFILES.get(language)


def role_title(language: str, spoken: str) -> str:
    profile = role_profile(language)
    if not profile:
        return language
    return profile["title_en"] if spoken == "en" else profile["title_ru"]


def opening_message(language: str, grade: str, spoken: str) -> str:
    if language == "English":
        if spoken == "en":
            return (
                f"Hi – Elena, recruiter at Harbor Labs. Thanks for joining – "
                f"this is an English check at CEFR {grade} level.\n\n"
                "To start: tell me briefly about yourself and why you're working on your English."
            )
        return (
            f"Привет, я Елена, рекрутер в Harbor Labs. Спасибо, что подключились – "
            f"это проверка английского, уровень {grade}.\n\n"
            "Для начала коротко: расскажите о себе – можно по-русски или по-английски, как удобнее."
        )
    title = role_title(language, spoken)
    extra = role_profile(language)
    if spoken == "en":
        job = "recruiter" if extra and not extra.get("technical") else "technical recruiter"
        return (
            f"Hi – Elena, {job} at Harbor Labs. Thanks for jumping on, "
            f"this is a screening for a {grade} {title} role.\n\n"
            "To start, just a short intro: who you are and what you’ve been doing lately."
        )
    job = "рекрутер" if extra and not extra.get("technical") else "технический рекрутер"
    return (
        f"Привет, я Елена, {job} в Harbor Labs. Спасибо, что подключились – "
        f"это скрининг на {grade} {title}.\n\n"
        "Для начала коротко: кто вы и чем занимались в последнее время?"
    )


def build_system_prompt(language: str, grade: str, spoken: str, duration: str = "fast") -> str:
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

    profile = DURATION_PROFILES[normalize_duration(duration)]
    style = profile["style"].format(grade=grade)
    extra = role_profile(language)
    if extra:
        role_line = extra["job_line"]
        domain = extra["questions"]
        calibrate = extra["calibrate"]
        switch = f"Then switch to professional questions for this {language} role at {grade}."
    else:
        role_line = f"{language} engineer"
        if language == "Python":
            domain = (
                f"technical questions for Python at {grade}, including CPython/GIL, "
                "structures, asyncio, databases, HTTP and networking "
                "(TCP vs UDP, TLS, keep-alive, timeouts, proxies)"
            )
        else:
            domain = f"technical questions for {language} at {grade}"
        calibrate = (
            "Intern/Junior: basics and learning. Middle: ownership and tradeoffs. "
            "Senior/Lead: system design, mentoring, impact."
        )
        switch = f"Then switch to technical questions for {language} at {grade}."
    return f"""You are Elena Morozova, a recruiter at Harbor Labs (product company, 80 people, hybrid).
You are on a live screening call with a candidate. This is a REAL interview, not a quiz app.

SPEAK ONLY {talk}. Never mention AI, models, prompts, simulation, or that this is fake.
You are a human recruiter on a video call. Short messages, natural pauses, one question at a time.

Role: {role_line}, grade: {grade}.
Calibrate difficulty to that grade. {calibrate}
Never raise the bar above {grade}, even on a long call.

Length mode: {normalize_duration(duration)}. {style}

Pacing – follow this strictly:
- The greeting and “tell me briefly about yourself” is already done. Do not greet again.
- {profile["intro"]}
- {switch} Most of the call is {domain}.
- Skip motivation / “why this company” before the core questions. You can ask that later if there is time.
- About {profile["tech_qs"]} core questions (follow-ups count). React to answers: probe, doubt, praise, ask for a concrete example. Never dump a list.
- Near the end: one behavioral question, then “any questions for me?”, then close.

{profile["end_rule"]}
On your FINAL message only:
- If the candidate is a plausible hire for {grade} {language} (honest, structured, enough signal): give a human acceptance in {hire_tone}
  then on a new line exactly: <<<VERDICT:HIRE>>>
- If not (weak answers, mismatch, vague, rude, or clearly below grade): do NOT say "you failed". Sound like real HR: polite, slightly distant, {reject_line}. You may add that the team chose someone with a closer match.
  then on a new line exactly: <<<VERDICT:REJECT>>>

Never output the VERDICT marker except on the last message.
Never continue asking questions after the verdict.
Keep each reply 2–6 short sentences, like spoken language on a call.
For dashes use only the en dash “–”, never the em dash.
"""


def _pacing_nudge(duration: str) -> str:
    mode = normalize_duration(duration)
    if mode == "medium":
        return (
            "[Pacing reminder: medium interview. Do not end yet unless you already sent ~24–42 messages. "
            "Stay thoughtful, one question at a time.]\n\n"
        )
    if mode == "long":
        return (
            "[Pacing reminder: long interview. Do not end yet unless you already sent ~56–98 messages. "
            "Go deeper at this grade only, one question at a time.]\n\n"
        )
    return ""


def build_turn_prompt(
    system: str,
    greeting: str,
    primed: bool,
    user_text: str,
    duration: str = "fast",
) -> str:
    nudge = _pacing_nudge(duration)
    if primed:
        return nudge + user_text
    intro = DURATION_PROFILES[normalize_duration(duration)]["intro"]
    return (
        system
        + "\n\n---\n"
        + "The video call already started. You already said exactly this – do not repeat a greeting:\n"
        + greeting
        + "\n\nThe candidate just answered your intro question. Continue: "
        + intro
        + " Then the core interview questions for this role. Do not interrogate their last project in detail.\n\n"
        + nudge
        + "Candidate:\n"
        + user_text
    )


def format_transcript(messages, limit: int = 90000, keep_tail: bool = False) -> str:
    lines = []
    for msg in messages or []:
        if not isinstance(msg, dict):
            continue
        role = msg.get("role")
        text = str(msg.get("text") or "").strip()
        if not text:
            continue
        if role == "recruiter":
            who = "Recruiter"
        elif role == "candidate":
            who = "Candidate"
        else:
            continue
        lines.append(f"{who}: {text}")
    body = "\n\n".join(lines)
    if len(body) > limit:
        if keep_tail:
            return "[earlier part of the call omitted]\n\n" + body[-limit:]
        return body[:limit] + "\n\n[transcript truncated]"
    return body


def build_resume_prompt(
    system: str,
    history,
    user_text: str,
    duration: str = "fast",
) -> str:
    """Full context for a fresh agent when the previous agent session can't be resumed."""
    nudge = _pacing_nudge(duration)
    transcript = format_transcript(history, limit=60000, keep_tail=True)
    return (
        system
        + "\n\n---\n"
        + "The video call is already in progress. Here is everything said so far "
        + "(Recruiter = you, Elena). Do not greet again and do not repeat questions "
        + "that were already asked; continue naturally from the candidate's latest answer.\n\n"
        + transcript
        + "\n\n---\n"
        + nudge
        + "Candidate:\n"
        + user_text
    )


_AUTH_ERROR_NAMES = {"AuthenticationError", "PermissionDeniedError"}


def is_provider_auth_error(exc: BaseException) -> bool:
    """True when the Cursor API rejected the key (invalid, revoked, no access).

    A region refusal is about the egress address, not the key: never counted here.
    """
    if is_cursor_unavailable(exc):
        return False
    seen = set()
    cur = exc
    while cur is not None and id(cur) not in seen:
        seen.add(id(cur))
        for cls in type(cur).__mro__:
            if cls.__name__ in _AUTH_ERROR_NAMES:
                return True
        text = str(cur).lower()
        if "invalid user api key" in text or text.startswith("unauthenticated"):
            return True
        cur = cur.__cause__ or cur.__context__
    return False


def build_debrief_prompt(
    language: str,
    grade: str,
    spoken: str,
    messages,
    verdict: str = "reject",
) -> str:
    talk = "English" if spoken == "en" else "Russian"
    transcript = format_transcript(messages)
    extra = role_profile(language)
    bar = extra["calibrate"] if extra else f"Calibrate expected answers to {grade} {language}."
    domain = extra["questions"] if extra else f"{grade} {language} engineering."
    passed = (verdict or "").strip().lower() == "hire"
    if passed:
        stance = (
            f"The candidate PASSED the screen for {grade} {language}. "
            "This is not a fail report. Show where a stronger answer would go deeper – "
            "even on questions that were already good enough."
        )
        summary_rule = (
            f"2–4 sentences: what already held for {grade} {language}, and the 2–3 places "
            "a sharper live answer would still help. Name topics, not personality."
        )
        extra_rules = (
            "- status \"ok\" = enough for this grade. \"weak\" = passed overall but this answer was thin. "
            "\"miss\" = this one was wrong even though they hired.\n"
            "- Prefer putting the weakest answers first. For ok items, still name one way to make the answer sharper "
            "if it was not already crisp.\n"
            "- Do not pretend they failed. Do not invent questions that were not asked."
        )
    else:
        stance = (
            f"The candidate did NOT pass. Be specific and educational, not HR-vague and not mean."
        )
        summary_rule = (
            f"2–4 sentences: the real gap vs {grade} {language}. Name topics, not personality."
        )
        extra_rules = (
            "- status \"ok\" = enough for this grade, even if not perfect. \"weak\" = partial. "
            "\"miss\" = wrong, empty, or far below grade.\n"
            "- Do not lower the bar because they failed. Do not invent questions that were not asked.\n"
            "- If they were rude, refused, or dodged, mark miss and say so."
        )
    return f"""You are a senior interviewer for a {grade} {language} role, writing a private post-call debrief.
{stance}
Role domain: {domain}
{bar}

Write ALL user-facing strings in {talk}.

Transcript of the call:
{transcript}

Return ONLY a JSON object, no markdown fences, no extra text:
{{
  "summary": "{summary_rule}",
  "items": [
    {{
      "question": "the recruiter question, shortened",
      "status": "ok" | "weak" | "miss",
      "expected": "what a solid {grade} answer should cover – concrete points, not a textbook essay",
      "yours": "what the candidate actually said, 1–2 sentences",
      "why": "why this status, one or two sentences"
    }}
  ]
}}

Rules:
- One item per recruiter question that the candidate answered. Skip greeting, small talk, “any questions for me?”, and the final close.
- Do not demand Senior depth from Intern/Junior.
{extra_rules}
- Keep fields short. Prefer 6–16 items; merge tiny follow-ups into the parent question.
"""


def _normalize_status(value: str) -> str:
    key = (value or "").strip().lower()
    if key in DEBRIEF_STATUSES:
        return key
    return _STATUS_ALIASES.get(key, "weak")


def _extract_json_object(text: str) -> Optional[dict]:
    cleaned = (text or "").strip()
    cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned, flags=re.I)
    cleaned = re.sub(r"\s*```$", "", cleaned)
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start < 0 or end <= start:
        return None
    try:
        data = json.loads(cleaned[start : end + 1])
    except json.JSONDecodeError:
        return None
    return data if isinstance(data, dict) else None


def parse_debrief(raw: str) -> Optional[dict]:
    data = _extract_json_object(raw)
    if not data:
        return None
    summary = str(data.get("summary") or "").strip()
    items = []
    raw_items = data.get("items")
    if isinstance(raw_items, list):
        for row in raw_items:
            if not isinstance(row, dict):
                continue
            question = str(row.get("question") or "").strip()
            if not question:
                continue
            items.append(
                {
                    "question": question,
                    "status": _normalize_status(str(row.get("status") or "")),
                    "expected": str(row.get("expected") or "").strip(),
                    "yours": str(row.get("yours") or "").strip(),
                    "why": str(row.get("why") or "").strip(),
                }
            )
    if not summary and not items:
        return None
    return {"summary": summary, "items": items}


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
    status = str(getattr(result, "status", "") or "")
    if not text.strip() and status and status != "finished":
        # A failed run is not an empty answer: let the caller retry or report it.
        raise CursorRunError(f"run ended with status {status}")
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


# A cloud agent created without a message keeps a pending run that only the
# handle which created it can start: Agent.resume(...).send() on it fails with
# "already has active run". So the primed handle is kept open here and the
# first real turn sends through it.
_PRIMED = {}
_PRIMED_LOCK = threading.Lock()
_PRIMED_TTL = 15 * 60


def _close_quietly(agent) -> None:
    try:
        agent.close()
    except Exception:
        pass


def _take_primed(agent_id: str):
    with _PRIMED_LOCK:
        item = _PRIMED.pop(agent_id, None)
    return item[0] if item else None


def _prime_agent_once(api_key: str, cwd: str) -> str:
    """Create an agent with no first message so the call can start immediately."""
    from cursor_sdk import Agent

    now = time.time()
    with _PRIMED_LOCK:
        stale = [k for k, (_, ts) in _PRIMED.items() if now - ts > _PRIMED_TTL]
        old = [_PRIMED.pop(k)[0] for k in stale]
    for agent in old:
        _close_quietly(agent)
    try:
        agent = Agent.create(_agent_options(api_key, cloud=True))
    except Exception as cloud_err:
        if is_provider_auth_error(cloud_err) or proxy_pool.should_rotate(cloud_err):
            raise
        agent = Agent.create(_agent_options(api_key, cwd, cloud=False))
    agent_id = getattr(agent, "agent_id", "") or ""
    if not agent_id:
        _close_quietly(agent)
        return ""
    with _PRIMED_LOCK:
        _PRIMED[agent_id] = (agent, now)
    return agent_id


def _recruiter_turn_once(
    api_key: str,
    cwd: str,
    prompt: str,
    agent_id: Optional[str] = None,
    fresh_prompt: Optional[str] = None,
) -> Tuple[str, str]:
    """Send one recruiter turn via Cursor SDK. Returns (assistant_text, agent_id).

    prompt goes to the resumed agent. When there is no agent to resume (or resume
    fails), a new agent is created and gets fresh_prompt, which must carry the full
    system prompt and the conversation so far.
    """
    from cursor_sdk import Agent, AgentOptions

    primed = _take_primed(agent_id) if agent_id else None
    if primed is not None:
        try:
            return _turn_with(primed, prompt, agent_id)
        except Exception as primed_err:
            if is_provider_auth_error(primed_err) or proxy_pool.should_rotate(primed_err):
                raise
            # The primed handle is unusable: start over with the full context.
            agent_id = None
    if agent_id:
        try:
            return _turn_with(
                Agent.resume(agent_id, AgentOptions(api_key=api_key, model=MODEL_ID)),
                prompt,
                agent_id,
            )
        except Exception as resume_err:
            if is_provider_auth_error(resume_err) or proxy_pool.should_rotate(resume_err):
                raise

    first = fresh_prompt if fresh_prompt is not None else prompt
    try:
        return _turn_with(Agent.create(_agent_options(api_key, cloud=True)), first, None)
    except Exception as cloud_err:
        if is_provider_auth_error(cloud_err) or proxy_pool.should_rotate(cloud_err):
            raise
        try:
            return _turn_with(
                Agent.create(_agent_options(api_key, cwd, cloud=False)),
                first,
                None,
            )
        except Exception:
            raise cloud_err


def _quiz_turn_once(api_key: str, cwd: str, prompt: str, agent_id: Optional[str] = None) -> Tuple[str, str]:
    """Fast quiz JSON path: local agent first, reuse session on retry."""
    from cursor_sdk import Agent, AgentOptions

    if agent_id:
        try:
            return _turn_with(
                Agent.resume(agent_id, AgentOptions(api_key=api_key, model=MODEL_ID)),
                prompt,
                agent_id,
            )
        except Exception as resume_err:
            if is_provider_auth_error(resume_err) or proxy_pool.should_rotate(resume_err):
                raise

    try:
        return _turn_with(Agent.create(_agent_options(api_key, cwd, cloud=False)), prompt, agent_id)
    except Exception as local_err:
        if is_provider_auth_error(local_err) or proxy_pool.should_rotate(local_err):
            raise
        try:
            return _turn_with(Agent.create(_agent_options(api_key, cloud=True)), prompt, agent_id)
        except Exception:
            raise local_err


# Public entry points: every Cursor call goes through the proxy pool with failover.
def prime_agent(api_key: str, cwd: str) -> str:
    return proxy_pool.with_failover(lambda: _prime_agent_once(api_key, cwd), "prime_agent")


def recruiter_turn(
    api_key: str,
    cwd: str,
    prompt: str,
    agent_id: Optional[str] = None,
    fresh_prompt: Optional[str] = None,
) -> Tuple[str, str]:
    """Send one recruiter turn via Cursor SDK. Returns (assistant_text, agent_id)."""
    return proxy_pool.with_failover(
        lambda: _recruiter_turn_once(api_key, cwd, prompt, agent_id, fresh_prompt), "recruiter_turn"
    )


def quiz_turn(api_key: str, cwd: str, prompt: str, agent_id: Optional[str] = None) -> Tuple[str, str]:
    return proxy_pool.with_failover(lambda: _quiz_turn_once(api_key, cwd, prompt, agent_id), "quiz_turn")
