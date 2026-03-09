"use strict";

// ---- Tool metadata ----
const TOOL_META = {
    "Tape Measure": { emoji: "📏" },
    "Screwdriver":  { emoji: "🔧" },
    "Hammer":       { emoji: "🔨" },
    "Wrench":       { emoji: "🔩" },
    "Saw":          { emoji: "🪚" },
    "Pliers":       { emoji: "🦾" },
    "Ruler":        { emoji: "📐" },
    "Clamp":        { emoji: "🗜️" },
};

// ---- Module state ----
let latestTools = [];

// ---- Polling ----

function startPolling() {
    pollState(); // Immediate first poll
    setInterval(pollState, 1500);
}

async function pollState() {
    try {
        const [stateRes, toolsRes] = await Promise.all([
            fetch("/api/state"),
            fetch("/api/tools")
        ]);
        const state = await stateRes.json();
        const toolsData = await toolsRes.json();
        latestTools = toolsData.tools;
        onStateUpdate(state, latestTools);
    } catch (e) {
        console.error("Poll error:", e);
    }
}

function onStateUpdate(state, tools) {
    const page = document.body.dataset.page;
    if (page === "home")     updateHomePage(state, tools);
    else if (page === "checkout") updateCheckoutPage(state, tools);
    else if (page === "checkin")  updateCheckinPage(state, tools);
}

// ---- Icon creation ----

function createToolIcon(tool, clickHandler, selectable) {
    const meta = TOOL_META[tool.name] || { emoji: "🔧" };
    const div = document.createElement("div");
    div.className = "tool-card status-" + tool.status.toLowerCase() +
                    (selectable ? " selectable" : "");

    if (selectable && clickHandler) {
        div.setAttribute("role", "button");
        div.setAttribute("tabindex", "0");
        div.addEventListener("click", () => clickHandler(tool.name));
        div.addEventListener("keydown", e => {
            if (e.key === "Enter" || e.key === " ") {
                e.preventDefault();
                clickHandler(tool.name);
            }
        });
    }

    const iconBox = document.createElement("div");
    iconBox.className = "icon-box";
    iconBox.textContent = meta.emoji;

    const nameEl = document.createElement("div");
    nameEl.className = "tool-name";
    nameEl.textContent = tool.name;

    div.appendChild(iconBox);
    div.appendChild(nameEl);

    if (tool.holder) {
        const holderEl = document.createElement("div");
        holderEl.className = "tool-holder";
        holderEl.textContent = tool.holder;
        div.appendChild(holderEl);
    }

    return div;
}

// ---- Home page ----

function updateHomePage(state, tools) {
    const toolsIn  = document.getElementById("tools-in");
    const toolsOut = document.getElementById("tools-out");
    if (!toolsIn || !toolsOut) return;

    const inTools  = tools.filter(t => t.status === "IN");
    const outTools = tools.filter(t => t.status === "OUT");

    toolsIn.innerHTML = "";
    if (inTools.length === 0) {
        toolsIn.innerHTML = '<p class="empty-msg">No tools available</p>';
    } else {
        inTools.forEach(t => toolsIn.appendChild(createToolIcon(t, null, false)));
    }

    toolsOut.innerHTML = "";
    if (outTools.length === 0) {
        toolsOut.innerHTML = '<p class="empty-msg">All tools in</p>';
    } else {
        outTools.forEach(t => toolsOut.appendChild(createToolIcon(t, null, false)));
    }

    // Warning overlay
    const overlay     = document.getElementById("warning-overlay");
    const warningText = document.getElementById("warning-text");
    if (!overlay || !warningText) return;

    if (state.warning) {
        let msg = state.warning;
        if (msg.startsWith("UNAUTHORIZED_OUT:")) {
            const tool = msg.replace("UNAUTHORIZED_OUT:", "");
            msg = "\u26a0\ufe0f " + tool + " was removed without checking out!";
        } else if (msg.startsWith("UNAUTHORIZED_IN:")) {
            const tool = msg.replace("UNAUTHORIZED_IN:", "");
            msg = "\u26a0\ufe0f " + tool + " was returned without checking in!";
        }
        warningText.textContent = msg;
        overlay.classList.remove("hidden");
    } else {
        overlay.classList.add("hidden");
    }
}

// ---- Checkout page ----

function updateCheckoutPage(state, tools) {
    const toolList = document.getElementById("tool-list");
    if (!toolList) return;

    if (state.pending_tool) {
        showFlowPopup(state, "checkout");
    } else {
        closePopup();
        toolList.innerHTML = "";
        const inTools = tools.filter(t => t.status === "IN");
        if (inTools.length === 0) {
            toolList.innerHTML = '<p class="empty-msg">No tools available</p>';
        } else {
            inTools.forEach(t => toolList.appendChild(
                createToolIcon(t, selectToolForCheckout, true)
            ));
        }
    }
}

// ---- Checkin page ----

function updateCheckinPage(state, tools) {
    const toolList = document.getElementById("tool-list");
    if (!toolList) return;

    if (state.pending_tool) {
        showFlowPopup(state, "checkin");
    } else {
        closePopup();
        toolList.innerHTML = "";
        const outTools = tools.filter(t => t.status === "OUT");
        if (outTools.length === 0) {
            toolList.innerHTML = '<p class="empty-msg">No tools checked out</p>';
        } else {
            outTools.forEach(t => toolList.appendChild(
                createToolIcon(t, selectToolForCheckin, true)
            ));
        }
    }
}

// ---- Popup ----

function showFlowPopup(state, pageType) {
    const popup = document.getElementById("flow-popup");
    if (!popup) return;
    popup.classList.remove("hidden");

    // Tool name
    const nameEl = document.getElementById("popup-tool-name");
    if (nameEl) nameEl.textContent = state.pending_tool;

    // Step 2 label
    const stepToolLabel = document.getElementById("step-tool-label");
    if (stepToolLabel) {
        stepToolLabel.textContent = pageType === "checkout"
            ? "Remove tool from shelf"
            : "Place tool on shelf";
    }

    // Step 1: RFID
    const stepRfid  = document.getElementById("step-rfid");
    const checkRfid = document.getElementById("check-rfid");
    if (state.rfid_done) {
        stepRfid  && stepRfid.classList.add("done");
        checkRfid && (checkRfid.textContent = "\u2713");
    } else {
        stepRfid  && stepRfid.classList.remove("done");
        checkRfid && (checkRfid.textContent = "");
    }

    // Step 2: Tool (sensor vs sensor-less)
    const stepTool   = document.getElementById("step-tool");
    const checkTool  = document.getElementById("check-tool");
    const confirmBtn = document.getElementById("confirm-physical-btn");

    const toolData  = latestTools.find(t => t.name === state.pending_tool);
    const hasSensor = toolData ? toolData.has_sensor : true;

    if (hasSensor) {
        // Auto-detected: hide manual button, show checkbox
        if (confirmBtn) confirmBtn.classList.add("hidden");
        if (state.tool_done) {
            stepTool  && stepTool.classList.add("done");
            checkTool && (checkTool.textContent = "\u2713");
        } else {
            stepTool  && stepTool.classList.remove("done");
            checkTool && (checkTool.textContent = "");
        }
    } else {
        // Manual confirm: show button, disable until RFID done
        if (confirmBtn) {
            confirmBtn.classList.remove("hidden");
            confirmBtn.textContent = pageType === "checkout"
                ? "Done \u2014 I removed the tool"
                : "Done \u2014 I placed the tool";
            confirmBtn.disabled = !state.rfid_done;
        }
        if (state.manual_confirm) {
            stepTool  && stepTool.classList.add("done");
            checkTool && (checkTool.textContent = "\u2713");
        } else {
            stepTool  && stepTool.classList.remove("done");
            checkTool && (checkTool.textContent = "");
        }
    }

    // Name form: show if unknown card scanned and RFID not yet confirmed
    const nameForm = document.getElementById("name-form");
    if (nameForm) {
        if (state.pending_card_id && !state.rfid_done) {
            nameForm.classList.remove("hidden");
            const input = document.getElementById("name-input");
            if (input && document.activeElement !== input) input.focus();
        } else {
            nameForm.classList.add("hidden");
        }
    }
}

function closePopup() {
    const popup = document.getElementById("flow-popup");
    if (popup) popup.classList.add("hidden");
}

// ---- Action handlers ----

async function selectToolForCheckout(name) {
    await fetch("/api/select_tool", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ tool: name, action: "OUT" })
    });
    await pollState();
}

async function selectToolForCheckin(name) {
    await fetch("/api/select_tool", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ tool: name, action: "IN" })
    });
    await pollState();
}

async function submitName() {
    const input = document.getElementById("name-input");
    const name  = input ? input.value.trim() : "";
    if (!name) return;
    await fetch("/api/register_card", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name })
    });
    if (input) input.value = "";
    await pollState();
}

async function confirmPhysical() {
    await fetch("/api/confirm_physical", { method: "POST" });
    await pollState();
}

async function cancelFlow() {
    await fetch("/api/cancel", { method: "POST" });
    closePopup();
    await pollState();
}

async function backToHome(e) {
    if (e) e.preventDefault();
    await fetch("/api/cancel", { method: "POST" });
    window.location.href = "/";
}

async function dismissWarning() {
    await fetch("/api/dismiss_warning", { method: "POST" });
    await pollState();
}

// ---- Init ----

document.addEventListener("DOMContentLoaded", () => {
    const backBtn = document.getElementById("back-btn");
    if (backBtn) {
        backBtn.addEventListener("click", backToHome);
    }
    startPolling();
});
