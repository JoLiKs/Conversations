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
    const endCard = document.getElementById("end-card");
    const endKicker = document.getElementById("end-kicker");
    const endTitle = document.getElementById("end-title");
    const endBody = document.getElementById("end-body");

    let spoken = "ru";
    let language = document.querySelector("#lang-chips .chip.is-on")?.dataset.lang || "Python";
    let grade = document.querySelector("#grade-chips .chip.is-on")?.dataset.grade || "Middle";
    let busy = false;
    let stageName = "setup";
    let heartbeatTimer = null;

    function selectChip(root, attr, value) {
        root.querySelectorAll(".chip").forEach((el) => {
            el.classList.toggle("is-on", el.dataset[attr] === value);
        });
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
    });
    document.getElementById("grade-chips").addEventListener("click", (e) => {
        const btn = e.target.closest("[data-grade]");
        if (!btn) return;
        grade = btn.dataset.grade;
        selectChip(e.currentTarget, "grade", grade);
    });

    function addBubble(role, text) {
        const div = document.createElement("div");
        div.className = "bubble " + role;
        div.textContent = text;
        thread.appendChild(div);
        thread.scrollTop = thread.scrollHeight;
        return div;
    }

    function show(stage) {
        stageName = stage;
        setup.hidden = stage !== "setup";
        call.hidden = stage !== "call";
        end.hidden = stage !== "end";
        document.body.classList.toggle("is-call", stage === "call");
        syncHeartbeat();
    }

    function syncHeartbeat() {
        if (heartbeatTimer) {
            clearInterval(heartbeatTimer);
            heartbeatTimer = null;
        }
        if (stageName !== "call" && stageName !== "end") return;
        const beat = () => {
            fetch("/conversation/api/heartbeat", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                credentials: "same-origin",
                body: JSON.stringify({ stage: stageName }),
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
    }

    async function api(path, body) {
        const r = await fetch("/conversation" + path, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            credentials: "same-origin",
            body: JSON.stringify(body || {}),
        });
        const data = await r.json().catch(() => ({}));
        if (r.status === 503) {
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
                    msg = "Связь оборвалась. Обновите страницу и начните собеседование заново.";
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
        callMeta.textContent = language + " · " + grade;
        show("call");
        callStatus.textContent = spoken === "en" ? "Connecting…" : "Соединяем…";
        const typing = addBubble(
            "typing",
            spoken === "en" ? "Elena is joining…" : "Елена подключается…"
        );
        form.querySelector("button").disabled = true;
        try {
            const data = await api("/api/start", { language, grade, spoken });
            typing.remove();
            addBubble("recruiter", data.message);
            callStatus.textContent = spoken === "en" ? "Listening" : "Слушает";
            syncHeartbeat();
            reply.focus();
            if (data.verdict) finish(data.verdict, data.message);
        } catch (err) {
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
        addBubble("candidate", text);
        busy = true;
        callStatus.textContent = spoken === "en" ? "Thinking…" : "Думает…";
        const typing = addBubble("typing", spoken === "en" ? "Elena is typing…" : "Елена печатает…");
        form.querySelector("button").disabled = true;
        try {
            const data = await api("/api/message", { text });
            typing.remove();
            addBubble("recruiter", data.message);
            if (data.verdict) {
                finish(data.verdict, data.message);
            } else {
                callStatus.textContent = spoken === "en" ? "Listening" : "Слушает";
            }
        } catch (err) {
            typing.textContent = err.message;
            typing.classList.remove("typing");
        } finally {
            busy = false;
            form.querySelector("button").disabled = false;
            reply.focus();
        }
    });

    reply.addEventListener("keydown", (e) => {
        if (e.key === "Enter" && !e.shiftKey) {
            e.preventDefault();
            form.requestSubmit();
        }
    });

    document.getElementById("btn-again").addEventListener("click", async () => {
        await api("/api/reset", {});
        show("setup");
    });

    document.addEventListener("visibilitychange", () => {
        if (!document.hidden && (stageName === "call" || stageName === "end")) {
            syncHeartbeat();
        }
    });
})();
