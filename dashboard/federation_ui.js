(function () {
    "use strict";

    const api = window.V2XFederationControl;

    const elements = {
        source: document.getElementById("federation-source"),
        name: document.getElementById("federation-model-name"),
        weights: document.getElementById("federation-weights"),
        threshold: document.getElementById("federation-threshold"),
        ready: document.getElementById("federation-ready"),
        round0: document.getElementById("federation-round0"),
        round5: document.getElementById("federation-round5"),
        refresh: document.getElementById("federation-refresh"),
        status: document.getElementById("federation-operation-status")
    };

    if (Object.values(elements).some(el => !el)) {
        console.error("Federation UI elements missing");
        return;
    }

    let controller = null;
    let enabled = false;
    let busy = false;

    function setMessage(message, color = "#94a3b8") {
        elements.status.textContent = message;
        elements.status.style.color = color;
    }

    function updateButtons() {
        for (const button of [
            elements.round0,
            elements.round5,
            elements.refresh
        ]) {
            button.disabled = !enabled || busy;
            button.style.opacity =
                button.disabled ? "0.5" : "1";
        }
    }

    function renderModelStatus(status) {
        if (!status) {
            elements.name.textContent =
                "\u5c1a\u672a\u78ba\u8a8d";

            elements.name.style.color = "#94a3b8";
            elements.weights.textContent = "\u2014";
            elements.threshold.textContent = "\u2014";
            elements.ready.textContent = "\u2014";
            elements.ready.style.color = "#94a3b8";

            return;
        }

        elements.name.textContent = status.model.label;
        elements.name.style.color = status.model.color;

        elements.weights.textContent =
            status.weights ?? "\u2014";

        elements.threshold.textContent =
            status.dangerThreshold === null
                ? "\u2014"
                : [
                    status.dangerThreshold.caution === null
                        ? null
                        : "\u6ce8\u610f " + status.dangerThreshold.caution,
                    status.dangerThreshold.danger === null
                        ? null
                        : "\u5371\u96aa " + status.dangerThreshold.danger
                ].filter(Boolean).join("\uff5c");

        elements.ready.textContent =
            status.usable
                ? "\u5df2\u5c31\u7dd2"
                : "\u672a\u5c31\u7dd2";

        elements.ready.style.color =
            status.usable ? "#4ade80" : "#f87171";
    }

    async function refreshModelStatus() {
        if (!enabled || busy || !controller) {
            return false;
        }

        busy = true;
        updateButtons();

        setMessage(
            "\u6b63\u5728\u67e5\u8a62\u6a21\u578b\u72c0\u614b..."
        );

        try {
            const status =
                await controller.getModelStatus();

            renderModelStatus(status);

            setMessage(
                status.usable
                    ? "\u6a21\u578b\u72c0\u614b\uff1a\u5df2\u78ba\u8a8d"
                    : "\u6a21\u578b\u72c0\u614b\uff1a\u672a\u5c31\u7dd2\u6216\u672a\u77e5\u7248\u672c",
                status.usable ? "#4ade80" : "#facc15"
            );

            return true;

        } catch (error) {
            renderModelStatus(null);

            setMessage(
                "\u6a21\u578b\u67e5\u8a62\u5931\u6557\uff0c\u8acb\u91cd\u8a66",
                "#f87171"
            );

            console.warn("Model status error:", error);

            return false;

        } finally {
            busy = false;
            updateButtons();
        }
    }

    async function switchModel(round) {
        if (
            !enabled ||
            busy ||
            !controller ||
            (round !== 0 && round !== 5)
        ) {
            return false;
        }

        busy = true;
        updateButtons();
        renderModelStatus(null);

        setMessage(
            "\u6b63\u5728\u5207\u63db Round " + round +
            "\uff0c\u7b49\u5f85\u5f8c\u7aef\u78ba\u8a8d..."
        );

        try {
            const status =
                await controller.selectModel(round);

            renderModelStatus(status);

            setMessage(
                "Round " + round +
                " \u5207\u63db\u6210\u529f\uff0c\u6b0a\u91cd\u5df2\u78ba\u8a8d",
                "#4ade80"
            );

            return true;

        } catch (error) {
            renderModelStatus(
                controller.getState().lastStatus
            );

            setMessage(
                "\u5207\u63db\u5931\u6557\u6216\u7121\u6cd5\u78ba\u8a8d\uff0c\u8acb\u67e5\u8a62\u76ee\u524d\u6a21\u578b",
                "#f87171"
            );

            console.warn("Model switch error:", error);

            return false;

        } finally {
            busy = false;
            updateButtons();
        }
    }

    async function initialize(options = {}) {
        if (busy) {
            return false;
        }

        enabled = false;
        controller = null;

        updateButtons();
        renderModelStatus(null);

        if (!api) {
            setMessage(
                "\u5354\u540c\u63a7\u5236\u6a21\u7d44\u8f09\u5165\u5931\u6557",
                "#f87171"
            );

            return false;
        }

        const mock = options.mock === true;

        if (!mock && !api.isMecDashboard(window.location)) {
            elements.source.textContent =
                "\u672c\u6a5f\u74b0\u5883\uff5c\u7dda\u4e0a\u6a21\u578b\u63a7\u5236\u5df2\u505c\u7528";

            setMessage(
                "\u672a\u9023\u63a5 MEC\uff0c\u4e0d\u6703\u767c\u9001\u6a21\u578b\u5207\u63db\u8acb\u6c42"
            );

            return false;
        }

        try {
            controller = api.createController(
                mock
                    ? {
                        mock: true,
                        fetchImpl: options.fetchImpl
                    }
                    : {}
            );

            elements.source.textContent = mock
                ? "\u672c\u6a5f\u6a21\u64ec API\uff5c\u975e\u7dda\u4e0a MEC"
                : "MEC B \u8def\u53e3\uff5c\u5be6\u969b\u6a21\u578b\u63a7\u5236";

            enabled = true;

            return await refreshModelStatus();

        } catch (error) {
            enabled = false;
            controller = null;

            renderModelStatus(null);

            setMessage(
                "\u5354\u540c\u63a7\u5236\u521d\u59cb\u5316\u5931\u6557",
                "#f87171"
            );

            console.warn(
                "Federation initialization error:", error
            );

            return false;

        } finally {
            updateButtons();
        }
    }

    elements.round0.addEventListener(
        "click", () => switchModel(0)
    );

    elements.round5.addEventListener(
        "click", () => switchModel(5)
    );

    elements.refresh.addEventListener(
        "click", refreshModelStatus
    );

    window.V2XFederationUI = Object.freeze({
        initialize,
        refreshModelStatus,
        switchModel,
        getState: () => ({
            enabled,
            busy,
            controllerState:
                controller?.getState() ?? null
        })
    });

    initialize();

})();
