(function () {
    const q = document.getElementById("sheet-q");
    const hint = document.getElementById("sheet-hint");
    const blocks = Array.from(document.querySelectorAll(".block"));

    function setOpen(block, open) {
        block.classList.toggle("is-on", open);
        const btn = block.querySelector(".block-head");
        const panel = block.querySelector(".block-panel");
        if (btn) btn.setAttribute("aria-expanded", open ? "true" : "false");
        if (panel) panel.hidden = !open;
    }

    blocks.forEach((block) => {
        const btn = block.querySelector(".block-head");
        if (!btn) return;
        btn.addEventListener("click", () => {
            const open = !block.classList.contains("is-on");
            setOpen(block, open);
            if (open && block.id) {
                history.replaceState(null, "", "#" + block.id);
            }
        });
    });

    function filter() {
        const needle = (q.value || "").trim().toLowerCase();
        let visible = 0;
        blocks.forEach((block) => {
            const hay = block.getAttribute("data-search") || "";
            const on = !needle || hay.indexOf(needle) !== -1;
            block.classList.toggle("is-hidden", !on);
            if (on) visible += 1;
        });
        document.querySelectorAll(".sheet-group").forEach((group) => {
            const any = group.querySelector(".block:not(.is-hidden)");
            group.hidden = !any;
        });
        if (!needle) {
            hint.textContent = "";
        } else if (visible === 0) {
            hint.textContent = "Ничего не нашлось — попробуйте «GIL», «SMM», «BPMN» или «изоляция».";
        } else {
            hint.textContent = "Показано тем: " + visible;
        }
    }

    if (q) {
        q.addEventListener("input", filter);
    }

    const hash = (location.hash || "").replace("#", "");
    if (hash) {
        const target = document.getElementById(hash);
        if (target && target.classList.contains("block")) {
            setOpen(target, true);
            target.scrollIntoView({ block: "start" });
        }
    }
})();
