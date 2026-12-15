(function () {
    const raw = document.getElementById("quiz-data");
    const bank = raw ? JSON.parse(raw.textContent || "[]") : [];
    const STORE = "conversation.quiz.generated";

    const start = document.getElementById("stage-start");
    const play = document.getElementById("stage-play");
    const end = document.getElementById("stage-end");
    const btnStart = document.getElementById("btn-start");
    const btnNext = document.getElementById("btn-next");
    const btnAgain = document.getElementById("btn-again");
    const btnCreate = document.getElementById("btn-create");
    const formCreate = document.getElementById("quiz-create");
    const countInput = document.getElementById("quiz-count");
    const createErr = document.getElementById("quiz-create-err");
    const subjectChips = document.getElementById("quiz-subject-chips");
    const levelField = document.getElementById("quiz-level-field");
    const levelChips = document.getElementById("quiz-level-chips");
    const tabsEl = document.getElementById("quiz-tabs");
    const startTitle = document.getElementById("start-title");
    const startCount = document.getElementById("start-count");
    const progress = document.getElementById("quiz-progress");
    const topic = document.getElementById("quiz-topic");
    const title = document.getElementById("quiz-q");
    const code = document.getElementById("quiz-code");
    const opts = document.getElementById("quiz-opts");
    const why = document.getElementById("quiz-why");
    const explainWrap = document.getElementById("quiz-explain");
    const btnExplainMore = document.getElementById("btn-explain-more");
    const btnExplainAlt = document.getElementById("btn-explain-alt");
    const explainDetail = document.getElementById("quiz-explain-detail");
    const endCard = document.getElementById("end-card");
    const endKicker = document.getElementById("end-kicker");
    const endTitle = document.getElementById("end-title");
    const endBody = document.getElementById("end-body");
    const endScore = document.getElementById("end-score");
    const missList = document.getElementById("miss-list");
    const btnDebrief = document.getElementById("btn-debrief");
    const maintEl = document.getElementById("quiz-maint");
    let maintenance = !!(maintEl && !maintEl.hidden);

    function markMaintenance() {
        maintenance = true;
        if (maintEl) maintEl.hidden = false;
        if (btnCreate) btnCreate.disabled = true;
        if (countInput) countInput.disabled = true;
    }

    function isMaintenance(r, data) {
        return r.status === 503 || (data && data.code === "maintenance");
    }

    function setTitleLines(el, first, second) {
        el.textContent = "";
        el.appendChild(document.createTextNode(first));
        el.appendChild(document.createElement("br"));
        el.appendChild(document.createTextNode(second));
    }

    const baseTest = {
        id: "base",
        title: "Базовый",
        subject: "python",
        questions: bank,
    };

    let generated = loadGenerated();
    let activeId = "base";
    let deck = [];
    let index = 0;
    let score = 0;
    let misses = [];
    let answers = [];
    let locked = false;
    let creating = false;
    let improvements = [];
    let hireVerdict = false;
    let explainText = "";
    let explainLoading = false;

    function loadGenerated() {
        try {
            const data = JSON.parse(localStorage.getItem(STORE) || "[]");
            if (!Array.isArray(data)) return [];
            return data.filter((row) => row && Array.isArray(row.questions) && row.questions.length);
        } catch (err) {
            return [];
        }
    }

    function saveGenerated() {
        try {
            localStorage.setItem(STORE, JSON.stringify(generated.slice(-20)));
        } catch (err) {}
    }

    function tests() {
        return [baseTest].concat(generated);
    }

    function currentTest() {
        return tests().find((row) => row.id === activeId) || baseTest;
    }

    function testSubject(test) {
        return (test && test.subject) || "python";
    }

    function testLevel(test) {
        return (test && test.level) || "B1";
    }

    function activeSubject() {
        if (!subjectChips) return "python";
        const on = subjectChips.querySelector(".chip.is-on");
        return (on && on.dataset.subject) || "python";
    }

    function activeLevel() {
        if (!levelChips) return "B1";
        const on = levelChips.querySelector(".chip.is-on");
        return (on && on.dataset.level) || "B1";
    }

    function bindChips(root, attr) {
        if (!root) return;
        root.querySelectorAll(".chip").forEach((chip) => {
            chip.addEventListener("click", () => {
                root.querySelectorAll(".chip").forEach((row) => row.classList.remove("is-on"));
                chip.classList.add("is-on");
                if (attr === "subject" && levelField) {
                    levelField.hidden = chip.dataset.subject !== "english";
                }
            });
        });
    }

    function resetExplain() {
        explainText = "";
        explainLoading = false;
        if (explainWrap) explainWrap.hidden = true;
        if (explainDetail) {
            explainDetail.hidden = true;
            explainDetail.textContent = "";
        }
        if (btnExplainMore) {
            btnExplainMore.hidden = false;
            btnExplainMore.disabled = false;
            btnExplainMore.textContent = "Подробнее";
        }
        if (btnExplainAlt) {
            btnExplainAlt.hidden = true;
            btnExplainAlt.disabled = false;
            btnExplainAlt.textContent = "Объяснить иначе";
        }
    }

    function showExplainControls(wrong) {
        resetExplain();
        if (wrong && explainWrap) explainWrap.hidden = false;
    }

    async function loadExplain(mode) {
        if (explainLoading || !deck[index]) return;
        const item = deck[index];
        const btn = mode === "alt" ? btnExplainAlt : btnExplainMore;
        const old = btn ? btn.textContent : "";
        explainLoading = true;
        if (btnExplainMore) btnExplainMore.disabled = true;
        if (btnExplainAlt) btnExplainAlt.disabled = true;
        if (btn) {
            btn.disabled = true;
            btn.textContent = "Собираем…";
        }
        try {
            const last = answers.length ? answers[answers.length - 1] : null;
            const r = await fetch("/conversation/api/quiz/explain", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                credentials: "same-origin",
                body: JSON.stringify({
                    mode: mode,
                    subject: testSubject(currentTest()),
                    level: testLevel(currentTest()),
                    previous: mode === "alt" ? explainText : "",
                    item: {
                        q: item.q,
                        topic: item.topic,
                        code: item.code || "",
                        why: item.why || "",
                        yours: last ? last.yours : "",
                        expected: item.choices[item.answer],
                        choices: item.choices,
                    },
                }),
            });
            const data = await r.json().catch(() => ({}));
            if (isMaintenance(r, data)) {
                markMaintenance();
                throw new Error("maintenance");
            }
            if (!r.ok) throw new Error(data.error || "fail");
            explainText = (data.text || "").trim();
            if (!explainText) throw new Error("empty");
            if (explainDetail) {
                explainDetail.textContent = explainText;
                explainDetail.hidden = false;
            }
            if (btnExplainMore) btnExplainMore.hidden = true;
            if (btnExplainAlt) {
                btnExplainAlt.hidden = false;
                btnExplainAlt.disabled = false;
                btnExplainAlt.textContent = "Объяснить иначе";
            }
        } catch (err) {
            if (explainDetail) {
                explainDetail.textContent = maintenance
                    ? "Технические работы: разбор от ИИ временно недоступен."
                    : "Не удалось собрать разбор. Попробуйте ещё раз.";
                explainDetail.hidden = false;
            }
            if (btnExplainMore) {
                btnExplainMore.hidden = false;
                btnExplainMore.disabled = false;
                btnExplainMore.textContent = "Подробнее";
            }
        } finally {
            explainLoading = false;
            if (btn && btn.textContent === "Собираем…") {
                btn.disabled = false;
                btn.textContent = old;
            }
        }
    }

    function countLabel(n) {
        const mod10 = n % 10;
        const mod100 = n % 100;
        if (mod10 === 1 && mod100 !== 11) return n + " вопрос";
        if (mod10 >= 2 && mod10 <= 4 && (mod100 < 12 || mod100 > 14)) return n + " вопроса";
        return n + " вопросов";
    }

    function usedQuestions() {
        const seen = [];
        tests().forEach((test) => {
            (test.questions || []).forEach((row) => {
                const q = (row && row.q) || "";
                if (q) seen.push(q);
            });
        });
        return seen;
    }

    function renderTabs() {
        tabsEl.replaceChildren();
        tests().forEach((test, i) => {
            const btn = document.createElement("button");
            btn.type = "button";
            btn.className = "quiz-tab" + (test.id === activeId ? " is-on" : "");
            btn.replaceChildren();
            const name = document.createElement("span");
            name.textContent = i === 0 ? test.title : test.title || "Тест " + (i + 1);
            const meta = document.createElement("small");
            meta.textContent = countLabel((test.questions || []).length);
            btn.appendChild(name);
            btn.appendChild(meta);
            btn.addEventListener("click", () => selectTest(test.id));
            tabsEl.appendChild(btn);
        });
    }

    function syncStart() {
        const test = currentTest();
        const n = (test.questions || []).length;
        startCount.textContent = countLabel(n);
        if (test.id === "base") {
            setTitleLines(startTitle, "Middle Python,", "в формате теста.");
        } else if (testSubject(test) === "english") {
            setTitleLines(startTitle, "English · " + testLevel(test) + ",", "в формате теста.");
        } else {
            startTitle.textContent = test.title;
        }
    }

    function selectTest(id) {
        activeId = id;
        renderTabs();
        syncStart();
        show("start");
    }

    function shuffle(list) {
        const arr = list.slice();
        for (let i = arr.length - 1; i > 0; i -= 1) {
            const j = Math.floor(Math.random() * (i + 1));
            const tmp = arr[i];
            arr[i] = arr[j];
            arr[j] = tmp;
        }
        return arr;
    }

    function normalizeQuestionCode(q, code) {
        q = (q || "").trim();
        code = (code || "").trim();
        if (!code) return { q, code };
        if (q.includes(code)) {
            q = q.replace(code, "").trim().replace(/[\s:––-]+$/, "");
        } else {
            const qLines = q.split("\n");
            const codeLines = code.split("\n");
            for (let start = 0; start <= qLines.length - codeLines.length; start += 1) {
                const chunk = qLines.slice(start, start + codeLines.length);
                const same = chunk.every((line, i) => line.trim() === codeLines[i].trim());
                if (same) {
                    q = qLines.slice(0, start).concat(qLines.slice(start + codeLines.length)).join("\n").trim();
                    break;
                }
            }
        }
        if (!q || q.length < 8) q = "Что вернёт этот код и почему?";
        return { q, code };
    }

    function prepare(item) {
        const order = shuffle(item.choices.map((_, i) => i));
        const normalized = normalizeQuestionCode(item.q, item.code || "");
        return {
            id: item.id,
            topic: item.topic,
            q: normalized.q,
            code: normalized.code,
            why: item.why,
            choices: order.map((i) => item.choices[i]),
            answer: order.indexOf(item.answer),
        };
    }

    function show(name) {
        start.hidden = name !== "start";
        play.hidden = name !== "play";
        end.hidden = name !== "end";
        window.scrollTo(0, 0);
    }

    function render() {
        const item = deck[index];
        locked = false;
        progress.textContent = "Вопрос " + (index + 1) + " из " + deck.length;
        topic.textContent = item.topic;
        title.textContent = item.q;
        if (item.code) {
            code.hidden = false;
            code.textContent = item.code;
        } else {
            code.hidden = true;
            code.textContent = "";
        }
        why.hidden = true;
        why.textContent = "";
        resetExplain();
        btnNext.hidden = true;
        btnNext.textContent = index + 1 === deck.length ? "Результат" : "Дальше";
        opts.replaceChildren();
        item.choices.forEach((text, i) => {
            const btn = document.createElement("button");
            btn.type = "button";
            btn.className = "quiz-opt";
            btn.textContent = text;
            btn.addEventListener("click", () => pick(i));
            opts.appendChild(btn);
        });
    }

    function pick(choice) {
        if (locked) return;
        locked = true;
        const item = deck[index];
        const buttons = Array.from(opts.querySelectorAll(".quiz-opt"));
        buttons.forEach((btn, i) => {
            btn.disabled = true;
            if (i === item.answer) btn.classList.add("is-on");
            else if (i === choice) btn.classList.add("is-bad");
        });
        const ok = choice === item.answer;
        if (ok) score += 1;
        else misses.push(item);
        answers.push({
            q: item.q,
            topic: item.topic,
            yours: item.choices[choice],
            expected: item.choices[item.answer],
            ok: ok,
        });
        why.hidden = false;
        why.textContent = (ok ? "Верно. " : "Не то. ") + item.why;
        showExplainControls(!ok);
        btnNext.hidden = false;
        btnNext.focus();
    }

    function finish() {
        const total = deck.length;
        const perfect = total > 0 && score === total;
        endCard.classList.remove("hire", "reject");
        endKicker.textContent = currentTest().title + " · тест";
        if (btnDebrief) {
            btnDebrief.hidden = true;
            btnDebrief.disabled = false;
            btnDebrief.textContent = "Где не так";
        }
        missList.hidden = true;
        missList.replaceChildren();
        improvements = [];
        hireVerdict = false;

        if (perfect) {
            endCard.classList.add("hire");
            endTitle.textContent = "Все ответы верны";
            endBody.textContent = "Тест пройден без ошибок – разбор не нужен.";
            if (endScore) {
                endScore.hidden = false;
                endScore.classList.remove("is-wait");
                endScore.textContent = score + " из " + total + " верно";
            }
            show("end");
            return;
        }

        const ratio = total ? score / total : 0;
        endCard.classList.add(ratio >= 0.7 ? "hire" : "reject");
        endTitle.textContent = "Считаем вердикт…";
        endBody.textContent = testSubject(currentTest()) === "english"
            ? "ИИ смотрит, насколько ответы соответствуют уровню " + testLevel(currentTest()) + "."
            : "ИИ смотрит, прошли бы вы живой скрининг Middle Python с такими ответами.";
        if (endScore) {
            endScore.hidden = false;
            endScore.classList.add("is-wait");
            endScore.textContent = score + " из " + total + " верно. Собираем резюме…";
        }
        show("end");
        loadVerdict();
    }

    function el(tag, className, text) {
        const node = document.createElement(tag);
        if (className) node.className = className;
        if (text != null) node.textContent = text;
        return node;
    }

    function fillMissList() {
        missList.replaceChildren();
        const hasImp = improvements.length > 0;
        const hasMiss = misses.length > 0;
        if (!hasImp && !hasMiss) {
            missList.appendChild(el("h3", "", "Где можно было сильнее"));
            const p = el("p", "", "На тесте всё сошлось, но на живом скрининге те же темы надо удержать своими словами, без вариантов.");
            missList.appendChild(p);
            missList.hidden = false;
            return;
        }
        if (hasImp) {
            missList.appendChild(el("h3", "", "Где можно было сильнее"));
            improvements.forEach((item) => {
                const art = document.createElement("article");
                art.appendChild(el("p", "miss-q", item.q || ""));
                if (item.better) art.appendChild(el("p", "", "Сильнее: " + item.better));
                if (item.why) art.appendChild(el("p", "", item.why));
                missList.appendChild(art);
            });
        }
        if (hasMiss) {
            missList.appendChild(el("h3", "", "Где промах"));
            misses.forEach((item) => {
                const art = document.createElement("article");
                art.appendChild(el("p", "miss-q", item.q));
                art.appendChild(el("p", "", "Надо: " + item.choices[item.answer]));
                art.appendChild(el("p", "", item.why));
                missList.appendChild(art);
            });
        }
        missList.hidden = false;
    }

    async function loadVerdict() {
        const total = deck.length;
        try {
            const r = await fetch("/conversation/api/quiz/verdict", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                credentials: "same-origin",
                body: JSON.stringify({
                    title: currentTest().title,
                    subject: testSubject(currentTest()),
                    level: testLevel(currentTest()),
                    items: answers,
                }),
            });
            const data = await r.json().catch(() => ({}));
            if (isMaintenance(r, data)) markMaintenance();
            if (!r.ok) throw new Error(data.error || "fail");
            const hire = data.verdict === "hire";
            hireVerdict = hire;
            improvements = Array.isArray(data.improvements) ? data.improvements : [];
            endCard.classList.remove("hire", "reject");
            endCard.classList.add(hire ? "hire" : "reject");
            endTitle.textContent = data.title || (hire ? "Скрининг пройден" : "Пока не пройден");
            endBody.textContent = data.summary || "";
            if (endScore) {
                endScore.classList.remove("is-wait");
                endScore.textContent = score + " из " + total + " верно";
            }
            if (hire && btnDebrief) {
                btnDebrief.hidden = false;
            } else {
                if (btnDebrief) btnDebrief.hidden = true;
                if (misses.length) fillMissList();
            }
        } catch (err) {
            const ratio = total ? score / total : 0;
            endCard.classList.remove("hire", "reject");
            endCard.classList.add(ratio >= 0.7 ? "hire" : "reject");
            endTitle.textContent = ratio >= 0.7 ? "Скрининг скорее пройден" : "Скрининг скорее не пройден";
            endBody.textContent = ratio >= 0.7
                ? "Вердикт ИИ не собрался. По числу ответов база тянет Middle, но на живом собесе это ещё надо удержать в диалоге."
                : "Вердикт ИИ не собрался. По числу ответов на живой Middle-скрининг этого мало.";
            if (endScore) {
                endScore.classList.remove("is-wait");
                endScore.textContent = score + " из " + total + " верно";
            }
            hireVerdict = ratio >= 0.7;
            improvements = [];
            if (hireVerdict && btnDebrief) {
                btnDebrief.hidden = false;
            } else if (misses.length) {
                fillMissList();
            }
        }
    }

    function begin() {
        const test = currentTest();
        deck = shuffle(test.questions || []).map(prepare);
        index = 0;
        score = 0;
        misses = [];
        answers = [];
        improvements = [];
        hireVerdict = false;
        if (btnDebrief) {
            btnDebrief.hidden = true;
            btnDebrief.disabled = false;
        }
        if (!deck.length) return;
        show("play");
        render();
    }

    function showCreateError(msg) {
        if (!msg) {
            createErr.hidden = true;
            createErr.textContent = "";
            return;
        }
        createErr.hidden = false;
        createErr.textContent = msg;
    }

    async function createTest(ev) {
        ev.preventDefault();
        if (creating || btnCreate.disabled) return;
        const count = Number(countInput.value || 10);
        creating = true;
        btnCreate.disabled = true;
        countInput.disabled = true;
        const old = btnCreate.textContent;
        btnCreate.textContent = "Собираем…";
        showCreateError("");
        try {
            const r = await fetch("/conversation/api/quiz/generate", {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                credentials: "same-origin",
                body: JSON.stringify({
                    count: count,
                    used: usedQuestions(),
                    subject: activeSubject(),
                    level: activeLevel(),
                }),
            });
            const data = await r.json().catch(() => ({}));
            if (isMaintenance(r, data)) {
                markMaintenance();
                throw new Error("");
            }
            if (!r.ok) {
                throw new Error(data.error || "Не удалось собрать тест.");
            }
            const questions = data.questions || [];
            if (!questions.length) throw new Error("Пустой набор. Попробуйте ещё раз.");
            const next = {
                id: "g-" + Date.now().toString(36),
                title: data.title || "Тест " + (generated.length + 2),
                subject: data.subject || activeSubject(),
                level: data.level || activeLevel(),
                questions: questions,
            };
            generated.push(next);
            saveGenerated();
            selectTest(next.id);
        } catch (err) {
            showCreateError(maintenance ? "" : (err.message || "Не удалось собрать тест."));
        } finally {
            creating = false;
            btnCreate.disabled = maintenance;
            countInput.disabled = maintenance;
            btnCreate.textContent = old;
        }
    }

    btnStart.addEventListener("click", begin);
    btnAgain.addEventListener("click", begin);
    if (btnDebrief) {
        btnDebrief.addEventListener("click", () => {
            fillMissList();
            btnDebrief.hidden = true;
        });
    }
    btnNext.addEventListener("click", () => {
        if (!locked) return;
        index += 1;
        if (index >= deck.length) finish();
        else render();
    });
    formCreate.addEventListener("submit", createTest);

    if (btnExplainMore) {
        btnExplainMore.addEventListener("click", () => loadExplain("detail"));
    }
    if (btnExplainAlt) {
        btnExplainAlt.addEventListener("click", () => loadExplain("alt"));
    }

    bindChips(subjectChips, "subject");
    bindChips(levelChips, "level");

    renderTabs();
    syncStart();
})();
