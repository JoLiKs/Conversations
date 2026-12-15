(function () {
    const setup = document.getElementById("stage-setup");
    const call = document.getElementById("stage-call");
    const end = document.getElementById("stage-end");
    const thread = document.getElementById("thread");
    const form = document.getElementById("reply-form");
    const reply = document.getElementById("reply");
    const btnStart = document.getElementById("btn-start");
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

    const DURATION_COPY = {
        fast: {
            label: "быстрый",
            time: "15–20 минут",
            depth: "Короткий скрининг",
            hint: "Как сейчас: короткий скрининг, 15–20 минут",
        },
        medium: {
            label: "средний",
            time: "45–60 минут",
            depth: "Вдумчивые вопросы",
            hint: "Втрое дольше: больше уточнений, около 45–60 минут",
        },
        long: {
            label: "долгий",
            time: "1.5–2 часа",
            depth: "Глубокий разбор",
            hint: "В семь раз дольше: глубокие цепочки вопросов, около 1.5–2 часов. Сложность всё равно на выбранном грейде",
        },
    };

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
    let interviewSid = null;
    let debriefSeq = 0;
    let lastVerdict = null;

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
        spoken = btn.dataset.spoken;
        selectChip(e.currentTarget, "spoken", spoken);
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

    function syncDurationCopy() {
        const copy = DURATION_COPY[duration] || DURATION_COPY.fast;
        const timeEl = document.getElementById("setup-time");
        const depthEl = document.getElementById("setup-depth");
        const hintEl = document.getElementById("duration-hint");
        if (timeEl) timeEl.textContent = copy.time;
        if (depthEl) depthEl.textContent = copy.depth;
        if (hintEl) hintEl.textContent = copy.hint;
    }

    function payload(body) {
        const out = Object.assign({}, body || {});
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

    const DEBRIEF_STATUS = {
        ru: { ok: "Нормально", weak: "Слабо", miss: "Не хватило" },
        en: { ok: "Solid", weak: "Thin", miss: "Missed" },
    };

    function debriefButtonLabel(hire) {
        if (hire) return spoken === "en" ? "Where it could be better" : "Где не так";
        return spoken === "en" ? "What was missing" : "Чего не хватило";
    }

    function resetDebrief() {
        debriefSeq += 1;
        busy = false;
        debriefPanel.hidden = true;
        debriefSummary.textContent = "";
        debriefItems.innerHTML = "";
        debriefError.hidden = true;
        debriefError.textContent = "";
        btnDebrief.hidden = true;
        btnDebrief.disabled = false;
        btnDebrief.textContent = debriefButtonLabel(lastVerdict === "hire");
    }

    function renderDebriefItem(item) {
        const status = item.status === "ok" || item.status === "miss" ? item.status : "weak";
        const labels = DEBRIEF_STATUS[spoken] || DEBRIEF_STATUS.ru;
        const article = el("article", "debrief-item " + status);
        const head = el("div", "debrief-head");
        head.appendChild(el("span", "debrief-badge", labels[status] || status));
        head.appendChild(el("p", "debrief-q", item.question || ""));
        article.appendChild(head);
        if (item.yours) {
            article.appendChild(el("p", "debrief-label", spoken === "en" ? "Your answer" : "Ваш ответ"));
            article.appendChild(el("p", "debrief-text", item.yours));
        }
        if (item.expected) {
            article.appendChild(el("p", "debrief-label", spoken === "en" ? "Expected" : "Ожидалось"));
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
        debriefItems.innerHTML = "";
        const items = data && Array.isArray(data.items) ? data.items : [];
        const hire = lastVerdict === "hire";
        const missed = items.filter((row) => row.status !== "ok");
        const ok = items.filter((row) => row.status === "ok");
        if (missed.length) {
            debriefItems.appendChild(
                el(
                    "h3",
                    "debrief-h",
                    hire
                        ? (spoken === "en" ? "Where it could be stronger" : "Где можно было сильнее")
                        : (spoken === "en" ? "What fell short" : "Чего не хватило")
                )
            );
            missed.forEach((row) => debriefItems.appendChild(renderDebriefItem(row)));
        }
        if (ok.length) {
            debriefItems.appendChild(
                el(
                    "h3",
                    "debrief-h",
                    hire
                        ? (spoken === "en" ? "These already held" : "Эти ответы уже тянули")
                        : (spoken === "en" ? "These answers were fine" : "Эти ответы были нормальными")
                )
            );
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
        }
    }

    function stopHeartbeat() {
        if (heartbeatTimer) {
            clearInterval(heartbeatTimer);
            heartbeatTimer = null;
        }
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
                if (r.status === 403) {
                    const box = document.getElementById("stage-banned");
                    if (box) box.hidden = false;
                }
            }).catch(() => {});
        };
        beat();
        heartbeatTimer = setInterval(beat, 4000);
    }

    function finish(verdict, lastText) {
        show("end");
        syncHeartbeat();
        const hire = verdict === "hire";
        endCard.classList.toggle("hire", hire);
        endCard.classList.toggle("reject", !hire);
        if (hire) {
            endKicker.textContent = spoken === "en" ? "Offer track" : "Офферный трек";
            endTitle.textContent = spoken === "en" ? "We’d like to move forward" : "Нам отклик зашёл";
        } else {
            endKicker.textContent = spoken === "en" ? "Hiring decision" : "Решение по вакансии";
            endTitle.textContent = spoken === "en" ? "Not this time" : "Пока не в этот раз";
        }
        endBody.textContent = lastText || "";
        lastVerdict = hire ? "hire" : "reject";
        resetDebrief();
        btnDebrief.hidden = false;
        btnDebrief.textContent = debriefButtonLabel(hire);
    }

    async function api(path, body) {
        const r = await fetch("/conversation" + path, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            credentials: "same-origin",
            body: JSON.stringify(payload(body)),
        });
        const data = await r.json().catch(() => ({}));
        if (r.status === 503 && path !== "/api/debrief") {
            const box = document.getElementById("stage-maintenance");
            if (box) box.hidden = false;
        }
        if (r.status === 403) {
            const box = document.getElementById("stage-banned");
            if (box) box.hidden = false;
        }
        if (!r.ok) {
            let msg = data.error;
            if (!msg) {
                if (r.status === 502) {
                    msg = path === "/api/debrief"
                        ? (spoken === "en" ? "Couldn’t build the review. Try again." : "Не удалось собрать разбор. Попробуйте ещё раз.")
                        : "Связь оборвалась. Обновите страницу и начните собеседование заново.";
                } else if (r.status === 409 && path === "/api/debrief") {
                    msg = spoken === "en" ? "Still putting the review together." : "Разбор ещё собирается. Подождите немного.";
                } else {
                    msg = "Не удалось отправить сообщение. Попробуйте ещё раз.";
                }
            }
            throw new Error(msg);
        }
        return data;
    }

    btnStart.addEventListener("click", async () => {
        setupError.hidden = true;
        btnStart.disabled = true;
        thread.innerHTML = "";
        const copy = DURATION_COPY[duration] || DURATION_COPY.fast;
        const roleLabel = language === "English" ? ("English · " + englishLevel) : (language + " · " + grade);
        callMeta.textContent = roleLabel + " · " + copy.label;
        if (recruiterRole) {
            const nonDev = language === "SMM" || language === "Системный аналитик" || language === "English";
            recruiterRole.textContent = nonDev
                ? "Recruiter · Harbor Labs"
                : "Technical Recruiter · Harbor Labs";
        }
        show("call");
        callStatus.textContent = spoken === "en" ? "Connecting…" : "Соединяем…";
        const typing = addBubble(
            "typing",
            spoken === "en" ? "Elena is joining…" : "Елена подключается…"
        );
        form.querySelector("button").disabled = true;
        try {
            const startPayload = { language, spoken, duration };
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
            callStatus.textContent = spoken === "en" ? "Listening" : "Слушает";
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
            btnStart.textContent = "Войти в звонок";
            form.querySelector("button").disabled = false;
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
        callStatus.textContent = spoken === "en" ? "Thinking…" : "Думает…";
        const typing = addBubble("typing", spoken === "en" ? "Elena is typing…" : "Елена печатает…");
        form.querySelector("button").disabled = true;
        try {
            const data = await api("/api/message", { text });
            typing.remove();
            const message = (data.message || "").trim();
            if (!message) {
                throw new Error(
                    spoken === "en"
                        ? "Elena didn’t answer. Send the same reply again."
                        : "Рекрутер не ответил. Отправьте тот же ответ ещё раз."
                );
            }
            addBubble("recruiter", message);
            if (data.verdict) {
                finish(data.verdict, message);
            } else {
                callStatus.textContent = spoken === "en" ? "Listening" : "Слушает";
            }
        } catch (err) {
            typing.remove();
            if (candidateBubble) candidateBubble.remove();
            reply.value = text;
            callStatus.textContent = err.message;
        } finally {
            busy = false;
            form.querySelector("button").disabled = false;
            reply.focus();
        }
    });

    btnDebrief.addEventListener("click", async () => {
        if (busy) return;
        const seq = ++debriefSeq;
        debriefError.hidden = true;
        debriefError.textContent = "";
        debriefPanel.hidden = false;
        debriefSummary.textContent =
            spoken === "en" ? "Reviewing your answers…" : "Разбираем ответы по вопросам…";
        debriefItems.innerHTML = "";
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
            btnDebrief.textContent = spoken === "en" ? "Try again" : "Попробовать ещё раз";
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

    document.getElementById("btn-again").addEventListener("click", async () => {
        lastVerdict = null;
        resetDebrief();
        stopHeartbeat();
        interviewSid = null;
        show("setup");
        try {
            await api("/api/reset", {});
        } catch (_) {}
    });

    document.addEventListener("visibilitychange", () => {
        if (!document.hidden && (stageName === "call" || stageName === "end")) {
            syncHeartbeat();
        }
    });

    syncRoleField();
})();
