(function () {
    const setup = document.getElementById("stage-setup");
    const call = document.getElementById("stage-call");
    const end = document.getElementById("stage-end");
    const thread = document.getElementById("thread");
    const form = document.getElementById("reply-form");
    const reply = document.getElementById("reply");
    const btnSend = document.getElementById("btn-send");
    const btnStart = document.getElementById("btn-start");
    const btnLeave = document.getElementById("btn-leave");
    const setupError = document.getElementById("setup-error");
    const callMeta = document.getElementById("call-meta");
    const callStatus = document.getElementById("call-status");
    const recruiterRole = document.getElementById("recruiter-role");
    const endCard = document.getElementById("end-card");
    const endKicker = document.getElementById("end-kicker");
    const endTitle = document.getElementById("end-title");
    const endBody = document.getElementById("end-body");
    const btnDebrief = document.getElementById("btn-debrief");
    const debriefPanel = document.getElementById("debrief-panel");
    const debriefSummary = document.getElementById("debrief-summary");
    const debriefItems = document.getElementById("debrief-items");
    const debriefError = document.getElementById("debrief-error");

    const STRINGS = {
        ru: {
            title: "Conversation – симулятор технического собеседования",
            eyebrow: "Harbor Labs · live screening",
            h1a: "Собеседование,",
            h1b: "как в жизни.",
            lede: "Выберите направление, грейд и длительность. Рекрутер подключится к звонку, будет задавать вопросы, реагировать на ответы и в конце скажет, берём мы вас или нет.",
            verdictPoint: "Вердикт в конце",
            spokenLabel: "Язык общения",
            trackLabel: "Направление",
            gradeLabel: "Грейд",
            levelLabel: "Уровень",
            durationLabel: "Длительность",
            durFast: "Быстрый",
            durMedium: "Средний",
            durLong: "Долгий",
            start: "Войти в звонок",
            navInterview: "Собес",
            navSheet: "Шпаргалка",
            navQuiz: "Тесты",
            live: "в эфире",
            placeholder: "Ваше сообщение...",
            send: "Отправить",
            leave: "Завершить",
            leaveConfirm: "Завершить звонок? Этот разговор не продолжится, можно будет начать новый.",
            again: "Новое собеседование",
            maintTitle: "Технические работы",
            maintBody: "Сейчас идут работы на линии. Загляните чуть позже – собеседования скоро снова откроются.",
            bannedTitle: "Доступ закрыт",
            bannedBody: "Этот адрес больше не может проходить собеседования.",
            recruiter: "Recruiter · Harbor Labs",
            techRecruiter: "Technical Recruiter · Harbor Labs",
            connecting: "Соединяем…",
            listening: "Слушает",
            thinking: "Думает…",
            joining: "Елена подключается…",
            typing: "Елена печатает…",
            noReply: "Рекрутер не ответил. Отправьте тот же ответ ещё раз.",
            offerKicker: "Офферный трек",
            offerTitle: "Нам отклик зашёл",
            rejectKicker: "Решение по вакансии",
            rejectTitle: "Пока не в этот раз",
            debriefHire: "Где не так",
            debriefReject: "Чего не хватило",
            reviewing: "Разбираем ответы по вопросам…",
            tryAgain: "Попробовать ещё раз",
            stronger: "Где можно было сильнее",
            fellShort: "Чего не хватило",
            held: "Эти ответы уже тянули",
            fine: "Эти ответы были нормальными",
            yourAnswer: "Ваш ответ",
            expected: "Ожидалось",
            reviewFail: "Не удалось собрать разбор. Попробуйте ещё раз.",
            reviewBusy: "Разбор ещё собирается. Подождите немного.",
            dropped: "Связь оборвалась. Попробуйте отправить ответ ещё раз.",
            sendFail: "Не удалось отправить сообщение. Попробуйте ещё раз.",
            status: { ok: "Нормально", weak: "Слабо", miss: "Не хватило" },
            duration: {
                fast: { label: "быстрый", time: "15–20 минут", depth: "Короткий скрининг", hint: "Как сейчас: короткий скрининг, 15–20 минут" },
                medium: { label: "средний", time: "45–60 минут", depth: "Вдумчивые вопросы", hint: "Втрое дольше: больше уточнений, около 45–60 минут" },
                long: { label: "долгий", time: "1,5–2 часа", depth: "Глубокий разбор", hint: "В семь раз дольше: глубокие цепочки вопросов, около 1,5–2 часов. Сложность всё равно на выбранном грейде" },
            },
            tracks: {},
        },
        en: {
            title: "Conversation – technical interview simulator",
            eyebrow: "Harbor Labs · live screening",
            h1a: "An interview,",
            h1b: "just like the real one.",
            lede: "Pick a track, a grade and a length. The recruiter joins the call, asks questions, reacts to your answers and tells you at the end whether we’d hire you.",
            verdictPoint: "Verdict at the end",
            spokenLabel: "Interview language",
            trackLabel: "Track",
            gradeLabel: "Grade",
            levelLabel: "Level",
            durationLabel: "Length",
            durFast: "Quick",
            durMedium: "Medium",
            durLong: "Long",
            start: "Join the call",
            navInterview: "Interview",
            navSheet: "Cheat sheet",
            navQuiz: "Tests",
            live: "live",
            placeholder: "Your message...",
            send: "Send",
            leave: "End call",
            leaveConfirm: "End the call? This conversation won’t continue; you can start a new one.",
            again: "New interview",
            maintTitle: "Maintenance",
            maintBody: "We’re doing some work on the line. Please come back a bit later – interviews will reopen soon.",
            bannedTitle: "Access closed",
            bannedBody: "This address can no longer take interviews.",
            recruiter: "Recruiter · Harbor Labs",
            techRecruiter: "Technical Recruiter · Harbor Labs",
            connecting: "Connecting…",
            listening: "Listening",
            thinking: "Thinking…",
            joining: "Elena is joining…",
            typing: "Elena is typing…",
            noReply: "Elena didn’t answer. Send the same reply again.",
            offerKicker: "Offer track",
            offerTitle: "We’d like to move forward",
            rejectKicker: "Hiring decision",
            rejectTitle: "Not this time",
            debriefHire: "Where it could be better",
            debriefReject: "What was missing",
            reviewing: "Reviewing your answers…",
            tryAgain: "Try again",
            stronger: "Where it could be stronger",
            fellShort: "What fell short",
            held: "These already held",
            fine: "These answers were fine",
            yourAnswer: "Your answer",
            expected: "Expected",
            reviewFail: "Couldn’t build the review. Try again.",
            reviewBusy: "Still putting the review together.",
            dropped: "The connection dropped. Try sending your answer again.",
            sendFail: "Couldn’t send the message. Try again.",
            status: { ok: "Solid", weak: "Thin", miss: "Missed" },
            duration: {
                fast: { label: "quick", time: "15–20 minutes", depth: "Short screening", hint: "Default: a short screening, 15–20 minutes" },
                medium: { label: "medium", time: "45–60 minutes", depth: "Thoughtful questions", hint: "Three times longer: more follow-ups, about 45–60 minutes" },
                long: { label: "long", time: "1.5–2 hours", depth: "Deep dive", hint: "Seven times longer: deep chains of questions, about 1.5–2 hours. Difficulty still stays at the chosen grade" },
            },
            tracks: { "Системный аналитик": "Systems analyst", "Сисадмин": "SysAdmin" },
        },
    };
    const NON_TECH = ["SMM", "Системный аналитик", "English"];

    let spoken = "ru";
    let language = document.querySelector("#lang-chips .chip.is-on")?.dataset.lang || "Python";
    let grade = document.querySelector("#grade-chips .chip.is-on")?.dataset.grade || "Middle";
    let englishLevel = document.querySelector("#level-chips .chip.is-on")?.dataset.level || "B1";
    let duration = document.querySelector("#duration-chips .chip.is-on")?.dataset.duration || "fast";
    const gradeField = document.getElementById("grade-field");
    const levelField = document.getElementById("level-field");
    let busy = false;
    let stageName = "setup";
    let heartbeatTimer = null;
    let pollTimer = null;
    let interviewSid = null;
    let debriefSeq = 0;
    let lastVerdict = null;

    function S() {
        return STRINGS[spoken] || STRINGS.ru;
    }

    function trackLabel(value) {
        return S().tracks[value] || value;
    }

    function applyStrings() {
        const s = S();
        document.documentElement.lang = spoken;
        document.title = s.title;
        document.querySelectorAll("[data-i18n]").forEach((el) => {
            const key = el.dataset.i18n;
            if (typeof s[key] === "string") el.textContent = s[key];
        });
        document.querySelectorAll("#lang-chips .chip").forEach((el) => {
            el.textContent = trackLabel(el.dataset.lang);
        });
        reply.placeholder = s.placeholder;
        syncDurationCopy();
        if (stageName === "call" && !busy) callStatus.textContent = s.listening;
        if (stageName === "end" && lastVerdict) {
            btnDebrief.textContent = debriefButtonLabel(lastVerdict === "hire");
        }
    }

    function selectChip(root, attr, value) {
        root.querySelectorAll(".chip").forEach((el) => {
            el.classList.toggle("is-on", el.dataset[attr] === value);
        });
    }

    function syncRoleField() {
        const isEnglish = language === "English";
        if (gradeField) gradeField.hidden = isEnglish;
        if (levelField) levelField.hidden = !isEnglish;
    }

    document.getElementById("spoken-chips").addEventListener("click", (e) => {
        const btn = e.target.closest("[data-spoken]");
        if (!btn) return;
        spoken = btn.dataset.spoken === "en" ? "en" : "ru";
        selectChip(e.currentTarget, "spoken", spoken);
        applyStrings();
    });
    document.getElementById("lang-chips").addEventListener("click", (e) => {
        const btn = e.target.closest("[data-lang]");
        if (!btn) return;
        language = btn.dataset.lang;
        selectChip(e.currentTarget, "lang", language);
        syncRoleField();
    });
    document.getElementById("grade-chips").addEventListener("click", (e) => {
        const btn = e.target.closest("[data-grade]");
        if (!btn) return;
        grade = btn.dataset.grade;
        selectChip(e.currentTarget, "grade", grade);
    });
    document.getElementById("level-chips").addEventListener("click", (e) => {
        const btn = e.target.closest("[data-level]");
        if (!btn) return;
        englishLevel = btn.dataset.level;
        selectChip(e.currentTarget, "level", englishLevel);
    });
    document.getElementById("duration-chips").addEventListener("click", (e) => {
        const btn = e.target.closest("[data-duration]");
        if (!btn) return;
        duration = btn.dataset.duration;
        selectChip(e.currentTarget, "duration", duration);
        syncDurationCopy();
    });

    function durationCopy(value) {
        return S().duration[value] || S().duration.fast;
    }

    function syncDurationCopy() {
        const copy = durationCopy(duration);
        const timeEl = document.getElementById("setup-time");
        const depthEl = document.getElementById("setup-depth");
        const hintEl = document.getElementById("duration-hint");
        if (timeEl) timeEl.textContent = copy.time;
        if (depthEl) depthEl.textContent = copy.depth;
        if (hintEl) hintEl.textContent = copy.hint;
    }

    function payload(body) {
        const out = Object.assign({ spoken: spoken }, body || {});
        if (interviewSid) out.sid = interviewSid;
        return out;
    }

    function addBubble(role, text) {
        const div = document.createElement("div");
        div.className = "bubble " + role;
        div.textContent = text;
        thread.appendChild(div);
        thread.scrollTop = thread.scrollHeight;
        return div;
    }

    function el(tag, className, text) {
        const node = document.createElement(tag);
        if (className) node.className = className;
        if (text != null) node.textContent = text;
        return node;
    }

    function debriefButtonLabel(hire) {
        return hire ? S().debriefHire : S().debriefReject;
    }

    function resetDebrief() {
        debriefSeq += 1;
        busy = false;
        debriefPanel.hidden = true;
        debriefSummary.textContent = "";
        debriefItems.replaceChildren();
        debriefError.hidden = true;
        debriefError.textContent = "";
        btnDebrief.hidden = true;
        btnDebrief.disabled = false;
        btnDebrief.textContent = debriefButtonLabel(lastVerdict === "hire");
    }

    function renderDebriefItem(item) {
        const status = item.status === "ok" || item.status === "miss" ? item.status : "weak";
        const labels = S().status;
        const article = el("article", "debrief-item " + status);
        const head = el("div", "debrief-head");
        head.appendChild(el("span", "debrief-badge", labels[status] || status));
        head.appendChild(el("p", "debrief-q", item.question || ""));
        article.appendChild(head);
        if (item.yours) {
            article.appendChild(el("p", "debrief-label", S().yourAnswer));
            article.appendChild(el("p", "debrief-text", item.yours));
        }
        if (item.expected) {
            article.appendChild(el("p", "debrief-label", S().expected));
            article.appendChild(el("p", "debrief-text", item.expected));
        }
        if (item.why) {
            article.appendChild(el("p", "debrief-why", item.why));
        }
        return article;
    }

    function renderDebrief(data) {
        debriefError.hidden = true;
        debriefPanel.hidden = false;
        debriefSummary.textContent = (data && data.summary) || "";
        debriefItems.replaceChildren();
        const items = data && Array.isArray(data.items) ? data.items : [];
        const hire = lastVerdict === "hire";
        const missed = items.filter((row) => row.status !== "ok");
        const ok = items.filter((row) => row.status === "ok");
        if (missed.length) {
            debriefItems.appendChild(el("h3", "debrief-h", hire ? S().stronger : S().fellShort));
            missed.forEach((row) => debriefItems.appendChild(renderDebriefItem(row)));
        }
        if (ok.length) {
            debriefItems.appendChild(el("h3", "debrief-h", hire ? S().held : S().fine));
            ok.forEach((row) => debriefItems.appendChild(renderDebriefItem(row)));
        }
        btnDebrief.hidden = true;
    }

    function show(stage) {
        stageName = stage;
        setup.hidden = stage !== "setup";
        call.hidden = stage !== "call";
        end.hidden = stage !== "end";
        document.body.classList.toggle("is-call", stage === "call");
        if (stage !== "call" && stage !== "end") {
            stopHeartbeat();
            stopPoll();
        }
    }

    function stopHeartbeat() {
        if (heartbeatTimer) {
            clearInterval(heartbeatTimer);
            heartbeatTimer = null;
        }
    }

    function stopPoll() {
        if (pollTimer) {
            clearTimeout(pollTimer);
            pollTimer = null;
        }
    }

    function showMaintenance() {
        const box = document.getElementById("stage-maintenance");
        if (box) box.hidden = false;
    }

    function showBanned() {
        const box = document.getElementById("stage-banned");
        if (box) box.hidden = false;
    }

    function syncHeartbeat() {
        stopHeartbeat();
        if (!interviewSid) return;
        if (stageName !== "call" && stageName !== "end") return;
        const beat = () => {
            if (!interviewSid) return;
            fetch("/conversation/api/heartbeat", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                credentials: "same-origin",
                body: JSON.stringify({ stage: stageName, sid: interviewSid }),
                keepalive: true,
            }).then((r) => {
                if (r.status === 403) showBanned();
            }).catch(() => {});
        };
        beat();
        heartbeatTimer = setInterval(beat, 4000);
    }

    function setRecruiterRole() {
        if (recruiterRole) {
            recruiterRole.textContent = NON_TECH.includes(language) ? S().recruiter : S().techRecruiter;
        }
    }

    function setCallMeta(lang, gr, dur) {
        const roleLabel = lang === "English" ? "English · " + gr : trackLabel(lang) + " · " + gr;
        callMeta.textContent = roleLabel + " · " + durationCopy(dur).label;
    }

    function finish(verdict, lastText) {
        show("end");
        syncHeartbeat();
        const hire = verdict === "hire";
        endCard.classList.toggle("hire", hire);
        endCard.classList.toggle("reject", !hire);
        endKicker.textContent = hire ? S().offerKicker : S().rejectKicker;
        endTitle.textContent = hire ? S().offerTitle : S().rejectTitle;
        endBody.textContent = lastText || "";
        lastVerdict = hire ? "hire" : "reject";
        resetDebrief();
        btnDebrief.hidden = false;
        btnDebrief.textContent = debriefButtonLabel(hire);
    }

    class ApiError extends Error {
        constructor(message, status, data) {
            super(message);
            this.status = status;
            this.data = data || {};
        }
    }

    async function api(path, body) {
        const r = await fetch("/conversation" + path, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            credentials: "same-origin",
            body: JSON.stringify(payload(body)),
        });
        const data = await r.json().catch(() => ({}));
        if (r.status === 503 || data.code === "maintenance") showMaintenance();
        if (r.status === 403) showBanned();
        if (!r.ok) {
            let msg = data.error;
            if (!msg) {
                if (r.status === 502) {
                    msg = path === "/api/debrief" ? S().reviewFail : S().dropped;
                } else if (r.status === 409 && path === "/api/debrief") {
                    msg = S().reviewBusy;
                } else {
                    msg = S().sendFail;
                }
            }
            throw new ApiError(msg, r.status, data);
        }
        return data;
    }

    function setComposerEnabled(on) {
        btnSend.disabled = !on;
    }

    function enterCall(lang, gr, dur) {
        language = lang;
        setRecruiterRole();
        setCallMeta(lang, gr, dur);
        show("call");
    }

    btnStart.addEventListener("click", async () => {
        setupError.hidden = true;
        btnStart.disabled = true;
        thread.replaceChildren();
        const gr = language === "English" ? englishLevel : grade;
        enterCall(language, gr, duration);
        callStatus.textContent = S().connecting;
        const typing = addBubble("typing", S().joining);
        setComposerEnabled(false);
        try {
            const startPayload = { language, duration };
            if (language === "English") {
                startPayload.level = englishLevel;
                startPayload.grade = englishLevel;
            } else {
                startPayload.grade = grade;
            }
            const data = await api("/api/start", startPayload);
            interviewSid = data.sid || interviewSid;
            typing.remove();
            addBubble("recruiter", data.message);
            callStatus.textContent = S().listening;
            syncHeartbeat();
            reply.focus();
            if (data.verdict) finish(data.verdict, data.message);
        } catch (err) {
            interviewSid = null;
            stopHeartbeat();
            typing.remove();
            show("setup");
            setupError.textContent = err.message;
            setupError.hidden = false;
        } finally {
            btnStart.disabled = false;
            setComposerEnabled(true);
        }
    });

    form.addEventListener("submit", async (e) => {
        e.preventDefault();
        if (busy) return;
        const text = reply.value.trim();
        if (!text) return;
        reply.value = "";
        const candidateBubble = addBubble("candidate", text);
        busy = true;
        callStatus.textContent = S().thinking;
        const typing = addBubble("typing", S().typing);
        setComposerEnabled(false);
        try {
            const data = await api("/api/message", { text });
            typing.remove();
            const message = (data.message || "").trim();
            if (!message) throw new ApiError(S().noReply, 200, {});
            addBubble("recruiter", message);
            if (data.verdict) {
                finish(data.verdict, message);
            } else {
                callStatus.textContent = S().listening;
            }
        } catch (err) {
            typing.remove();
            const data = (err && err.data) || {};
            if (data.code === "ended" && data.verdict) {
                if (candidateBubble) candidateBubble.remove();
                finish(data.verdict, data.message || "");
            } else if (data.code === "busy") {
                if (candidateBubble) candidateBubble.remove();
                reply.value = text;
                callStatus.textContent = err.message;
                waitForReply();
            } else {
                if (candidateBubble) candidateBubble.remove();
                reply.value = text;
                callStatus.textContent = data.code === "maintenance" ? S().maintTitle : err.message;
            }
        } finally {
            if (!pollTimer) {
                busy = false;
                setComposerEnabled(true);
            }
            if (stageName === "call") reply.focus();
        }
    });

    btnDebrief.addEventListener("click", async () => {
        if (busy) return;
        const seq = ++debriefSeq;
        debriefError.hidden = true;
        debriefError.textContent = "";
        debriefPanel.hidden = false;
        debriefSummary.textContent = S().reviewing;
        debriefItems.replaceChildren();
        btnDebrief.hidden = true;
        btnDebrief.disabled = true;
        busy = true;
        try {
            const data = await api("/api/debrief", {});
            if (seq !== debriefSeq) return;
            renderDebrief(data.debrief || {});
        } catch (err) {
            if (seq !== debriefSeq) return;
            debriefSummary.textContent = "";
            debriefError.textContent = err.message;
            debriefError.hidden = false;
            btnDebrief.hidden = false;
            btnDebrief.disabled = false;
            btnDebrief.textContent = S().tryAgain;
        } finally {
            if (seq === debriefSeq) busy = false;
        }
    });

    reply.addEventListener("keydown", (e) => {
        if (e.key === "Enter" && !e.shiftKey) {
            e.preventDefault();
            form.requestSubmit();
        }
    });

    async function leaveToSetup() {
        const sid = interviewSid;
        lastVerdict = null;
        resetDebrief();
        stopHeartbeat();
        stopPoll();
        interviewSid = null;
        busy = false;
        thread.replaceChildren();
        reply.value = "";
        show("setup");
        try {
            await fetch("/conversation/api/reset", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                credentials: "same-origin",
                body: JSON.stringify({ sid: sid }),
            });
        } catch (_) {}
    }

    document.getElementById("btn-again").addEventListener("click", leaveToSetup);
    if (btnLeave) {
        btnLeave.addEventListener("click", () => {
            if (!window.confirm(S().leaveConfirm)) return;
            leaveToSetup();
        });
    }

    function renderThread(messages) {
        thread.replaceChildren();
        (messages || []).forEach((m) => addBubble(m.role === "candidate" ? "candidate" : "recruiter", m.text || ""));
    }

    // While the server is still answering (e.g. after a reload), poll until the reply lands.
    function waitForReply(started) {
        stopPoll();
        const t0 = started || Date.now();
        busy = true;
        setComposerEnabled(false);
        callStatus.textContent = S().thinking;
        let typing = thread.querySelector(".bubble.typing");
        if (!typing) typing = addBubble("typing", S().typing);
        pollTimer = setTimeout(async () => {
            try {
                const data = await api("/api/current", {});
                const it = data.interview;
                if (!it || it.sid !== interviewSid) {
                    busy = false;
                    setComposerEnabled(true);
                    return;
                }
                if (it.thinking && Date.now() - t0 < 200000) {
                    waitForReply(t0);
                    return;
                }
                busy = false;
                setComposerEnabled(true);
                renderThread(it.messages);
                callStatus.textContent = S().listening;
                if (it.verdict) finish(it.verdict, lastRecruiter(it.messages));
            } catch (_) {
                busy = false;
                setComposerEnabled(true);
                const t = thread.querySelector(".bubble.typing");
                if (t) t.remove();
                callStatus.textContent = S().dropped;
            }
        }, 3000);
    }

    function lastRecruiter(messages) {
        for (let i = (messages || []).length - 1; i >= 0; i -= 1) {
            if (messages[i].role === "recruiter") return messages[i].text || "";
        }
        return "";
    }

    async function restore() {
        let data;
        try {
            data = await api("/api/current", {});
        } catch (_) {
            return;
        }
        const it = data && data.interview;
        if (!it || !it.sid || stageName !== "setup") return;
        interviewSid = it.sid;
        spoken = it.spoken === "en" ? "en" : "ru";
        selectChip(document.getElementById("spoken-chips"), "spoken", spoken);
        applyStrings();
        enterCall(it.language, it.grade, it.duration);
        renderThread(it.messages);
        callStatus.textContent = S().listening;
        syncHeartbeat();
        if (it.verdict) {
            finish(it.verdict, lastRecruiter(it.messages));
            if (it.debrief && (it.debrief.summary || (it.debrief.items || []).length)) renderDebrief(it.debrief);
            return;
        }
        if (it.thinking) waitForReply();
    }

    document.addEventListener("visibilitychange", () => {
        if (!document.hidden && (stageName === "call" || stageName === "end")) {
            syncHeartbeat();
        }
    });

    syncRoleField();
    applyStrings();
    restore();
})();
