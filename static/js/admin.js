(function () {
    const listEl = document.getElementById("session-list");
    const listKicker = document.getElementById("list-kicker");
    const listTitle = document.getElementById("list-title");
    const listCount = document.getElementById("list-count");
    const searchEl = document.getElementById("history-search");
    const panelWatch = document.getElementById("panel-watch");
    const panelKey = document.getElementById("panel-key");
    const panelBans = document.getElementById("panel-bans");
    const bansList = document.getElementById("bans-list");
    const viewer = document.getElementById("viewer");
    const viewerEmpty = document.getElementById("viewer-empty");
    const viewerThread = document.getElementById("viewer-thread");
    const viewerTitle = document.getElementById("viewer-title");
    const viewerSub = document.getElementById("viewer-sub");
    const viewerLive = document.getElementById("viewer-live");
    const viewerStatus = document.getElementById("viewer-status");
    const btnBan = document.getElementById("btn-ban");
    const keyStatus = document.getElementById("admin-status");
    const keyInput = document.getElementById("api-key");
    const keyBtn = document.getElementById("btn-save-key");
    const sheetBox = document.getElementById("show-sheet");
    const sheetStatus = document.getElementById("sheet-status");

    let tab = "live";
    let selectedSid = null;
    let selectedSession = null;
    let live = [];
    let all = [];
    let bans = [];
    let renderedSig = "";

    function relTime(ts) {
        if (!ts) return "";
        const delta = Date.now() / 1000 - ts;
        if (delta < 8) return "только что";
        if (delta < 60) return Math.floor(delta) + " с назад";
        if (delta < 3600) return Math.floor(delta / 60) + " мин назад";
        if (delta < 86400) return Math.floor(delta / 3600) + " ч назад";
        const days = Math.floor(delta / 86400);
        return days + (days === 1 ? " день назад" : " дн. назад");
    }

    const DURATION_LABEL = {
        fast: "быстрый",
        medium: "средний",
        long: "долгий",
    };

    function durationLabel(row) {
        const key = row && row.duration;
        return DURATION_LABEL[key] || "";
    }

    function formatTrack(row) {
        return [row.language || "–", row.grade || "–", durationLabel(row)]
            .filter(Boolean)
            .join(" · ");
    }

    function statusLabel(row) {
        if (row.live && row.status === "thinking") return "Думает";
        if (row.live && row.client_stage === "end") return "Экран решения";
        if (row.live) return "В эфире";
        if (row.verdict === "hire") return "Hire";
        if (row.verdict === "reject") return "Reject";
        return "Не завершено";
    }

    function matchesSearch(row, q) {
        if (!q) return true;
        const hay = [
            row.language,
            row.grade,
            row.spoken,
            row.duration,
            row.verdict,
            row.preview,
            row.ip,
            row.sid,
        ]
            .join(" ")
            .toLowerCase();
        return hay.includes(q);
    }

    const csrfMeta = document.querySelector('meta[name="csrf-token"]');
    const csrf = csrfMeta ? csrfMeta.getAttribute("content") : "";

    async function api(path, opts) {
        const r = await fetch("/conversation/admin/api" + path, {
            credentials: "same-origin",
            ...(opts || {}),
            headers: { "Content-Type": "application/json", "X-CSRF-Token": csrf },
        });
        const data = await r.json().catch(() => ({}));
        if (r.status === 403 && data.code === "csrf") {
            window.location.reload();
            throw new Error("auth");
        }
        if (r.status === 401 || r.status === 403 || r.status === 503) {
            window.location.href = "/conversation/admin";
            throw new Error("auth");
        }
        if (!r.ok) throw new Error(data.error || "Ошибка");
        return data;
    }

    function node(tag, className, text) {
        const el = document.createElement(tag);
        if (className) el.className = className;
        if (text != null) el.textContent = text;
        return el;
    }

    function emptyNote(text) {
        return node("p", "session-empty", text);
    }

    function currentRows() {
        const q = (searchEl.value || "").trim().toLowerCase();
        if (tab === "live") return live;
        return all.filter((row) => matchesSearch(row, q));
    }

    function renderList() {
        const rows = currentRows();
        if (tab === "live") {
            listKicker.textContent = "Эфир";
            listTitle.textContent = "Открытые окна";
            listCount.textContent = rows.length
                ? rows.length + " сейчас на линии"
                : "Никто не на линии";
            searchEl.hidden = true;
        } else {
            listKicker.textContent = "Архив";
            listTitle.textContent = "Все диалоги";
            listCount.textContent = rows.length + " из " + all.length;
            searchEl.hidden = false;
        }

        listEl.replaceChildren();
        if (!rows.length) {
            listEl.appendChild(
                emptyNote(
                    tab === "live"
                        ? "Откройте собеседование на сайте – оно появится здесь сразу."
                        : "Пока нет сохранённых диалогов."
                )
            );
            return;
        }

        rows.forEach((row) => {
            const btn = node("button", "session-item" + (row.sid === selectedSid ? " is-on" : ""));
            btn.type = "button";
            btn.dataset.sid = String(row.sid || "");
            const strong = node("strong");
            if (row.live) strong.appendChild(node("span", "dot"));
            strong.appendChild(document.createTextNode(formatTrack(row) + (row.banned ? " · бан" : "")));
            btn.appendChild(strong);
            btn.appendChild(
                node(
                    "span",
                    null,
                    statusLabel(row) + " · " + (row.message_count || 0) + " сообщ. · " +
                        relTime(row.updated_at || row.last_seen)
                )
            );
            btn.appendChild(node("em", null, row.preview || "Диалог только начался"));
            listEl.appendChild(btn);
        });
    }

    function renderThread(session) {
        const stick =
            viewerThread.scrollHeight - viewerThread.scrollTop - viewerThread.clientHeight < 80;
        viewerEmpty.hidden = true;
        viewer.hidden = false;
        viewerTitle.textContent = formatTrack(session);
        viewerLive.textContent = session.live ? "В эфире" : "Запись";
        viewerStatus.textContent = statusLabel(session);
        viewerSub.textContent = [
            session.spoken === "en" ? "English" : "Русский",
            session.ip || "IP неизвестен",
            session.banned ? "заблокирован" : "",
            relTime(session.updated_at),
        ]
            .filter(Boolean)
            .join(" · ");
        selectedSession = session;
        if (session.ip) {
            btnBan.hidden = false;
            btnBan.disabled = false;
            btnBan.textContent = session.banned ? "Разблокировать" : "Заблокировать";
            btnBan.classList.toggle("is-on", !!session.banned);
        } else {
            btnBan.hidden = false;
            btnBan.disabled = true;
            btnBan.textContent = "Нет IP";
        }

        const sig = JSON.stringify(session.messages || []);
        if (sig !== renderedSig) {
            renderedSig = sig;
            viewerThread.replaceChildren();
            (session.messages || []).forEach((msg) => {
                const div = document.createElement("div");
                div.className = "bubble " + (msg.role === "candidate" ? "candidate" : "recruiter");
                div.textContent = msg.text || "";
                viewerThread.appendChild(div);
            });
        }
        if (stick || !viewerThread.dataset.ready) {
            viewerThread.scrollTop = viewerThread.scrollHeight;
            viewerThread.dataset.ready = "1";
        }
    }

    async function loadList() {
        const data = await api("/sessions");
        live = data.live || [];
        all = data.all || [];
        renderList();
        if (selectedSid) {
            const still = (tab === "live" ? live : all).some((row) => row.sid === selectedSid);
            if (!still && tab === "live") {
                const inAll = all.find((row) => row.sid === selectedSid);
                if (!inAll) {
                    selectedSid = null;
                    viewer.hidden = true;
                    viewerEmpty.hidden = false;
                    renderedSig = "";
                }
            }
        }
    }

    async function loadSelected() {
        if (!selectedSid) return;
        const data = await api("/sessions/" + selectedSid);
        if (data.session) renderThread(data.session);
    }

    async function loadBans() {
        const data = await api("/bans");
        bans = data.bans || [];
        renderBans();
    }

    function renderBans() {
        bansList.replaceChildren();
        if (!bans.length) {
            bansList.appendChild(emptyNote("Пока никого не блокировали. Откройте диалог и нажмите «Заблокировать»."));
            return;
        }
        bans.forEach((row) => {
            const who = [row.language, row.grade].filter(Boolean).join(" · ") || "Участник";
            const when = relTime(row.blocked_at);
            const item = node("div", "session-item ban-item");
            const info = node("div");
            info.appendChild(node("strong", null, who));
            info.appendChild(node("span", null, when ? "с " + when : "заблокирован"));
            item.appendChild(info);
            const btn = node("button", "chip", "Разблокировать");
            btn.type = "button";
            btn.dataset.unban = String(row.ip || "");
            item.appendChild(btn);
            bansList.appendChild(item);
        });
    }

    document.querySelector(".admin-tabs").addEventListener("click", (e) => {
        const btn = e.target.closest("[data-tab]");
        if (!btn) return;
        tab = btn.dataset.tab;
        document.querySelectorAll(".admin-tabs .chip").forEach((el) => {
            el.classList.toggle("is-on", el === btn);
        });
        panelWatch.hidden = tab !== "live" && tab !== "history";
        panelBans.hidden = tab !== "bans";
        panelKey.hidden = tab !== "key";
        if (tab === "live" || tab === "history") renderList();
        if (tab === "bans") loadBans().catch(() => {});
    });

    listEl.addEventListener("click", (e) => {
        const btn = e.target.closest("[data-sid]");
        if (!btn) return;
        selectedSid = btn.dataset.sid;
        renderedSig = "";
        delete viewerThread.dataset.ready;
        renderList();
        loadSelected().catch(() => {});
    });

    searchEl.addEventListener("input", renderList);

    btnBan.addEventListener("click", async () => {
        if (!selectedSid || !selectedSession || btnBan.disabled) return;
        if (selectedSession.banned) {
            if (!selectedSession.ip) return;
            await api("/bans/unblock", {
                method: "POST",
                body: JSON.stringify({ ip: selectedSession.ip }),
            });
        } else {
            if (!confirm("Заблокировать этого участника? Он больше не сможет зайти на собеседование.")) {
                return;
            }
            await api("/sessions/" + selectedSid + "/block", { method: "POST" });
        }
        await Promise.all([loadSelected(), loadBans().catch(() => {}), loadList()]);
    });

    bansList.addEventListener("click", async (e) => {
        const btn = e.target.closest("[data-unban]");
        if (!btn) return;
        await api("/bans/unblock", {
            method: "POST",
            body: JSON.stringify({ ip: btn.dataset.unban }),
        });
        await Promise.all([loadBans(), loadList()]);
        if (selectedSid) await loadSelected();
    });

    keyBtn.addEventListener("click", async () => {
        keyStatus.textContent = "Сохраняем…";
        try {
            const data = await api("/key", {
                method: "POST",
                body: JSON.stringify({ cursor_api_key: keyInput.value.trim() }),
            });
            keyStatus.textContent = data.has_key ? "Ключ сохранён." : "Ключ очищен.";
            keyInput.value = "";
        } catch (err) {
            keyStatus.textContent = String(err.message || err);
        }
    });

    if (sheetBox) {
        sheetBox.addEventListener("change", async () => {
            if (sheetStatus) sheetStatus.textContent = "Сохраняем…";
            try {
                const data = await api("/key", {
                    method: "POST",
                    body: JSON.stringify({ show_sheet: sheetBox.checked }),
                });
                if (sheetStatus) {
                    sheetStatus.textContent = data.show_sheet
                        ? "Шпаргалка снова на сайте."
                        : "Шпаргалка скрыта.";
                }
            } catch (err) {
                sheetBox.checked = !sheetBox.checked;
                if (sheetStatus) sheetStatus.textContent = String(err.message || err);
            }
        });
    }

    async function tick() {
        try {
            if (tab === "bans") {
                await loadBans();
                return;
            }
            await loadList();
            if (selectedSid && (tab === "live" || tab === "history")) await loadSelected();
        } catch (err) {
            if (String(err.message) !== "auth") console.warn(err);
        }
    }

    tick();
    setInterval(tick, 2000);
})();
