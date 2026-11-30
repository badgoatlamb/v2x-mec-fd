(function (global) {
    "use strict";

    const STATUS_URL = "../fd/b/status";
    const SELECT_URL = "../fd/b/model/select";
    const REQUEST_TIMEOUT = 10000;

    function identifyModel(weights) {
        switch (weights) {
            case "current":
                return {
                    weights,
                    round: 5,
                    kind: "federated",
                    label: "\u5354\u540c\u8a13\u7df4\u6a21\u578b\uff08\u9810\u8a2d\uff09",
                    color: "#4ade80"
                };

            case "round_0":
                return {
                    weights,
                    round: 0,
                    kind: "standalone",
                    label: "\u55ae\u7368\u8a13\u7df4\u6a21\u578b",
                    color: "#facc15"
                };

            case "round_5":
                return {
                    weights,
                    round: 5,
                    kind: "federated",
                    label: "\u5354\u540c\u8a13\u7df4\u6a21\u578b",
                    color: "#4ade80"
                };

            case null:
                return {
                    weights: null,
                    round: null,
                    kind: "unloaded",
                    label: "\u5c1a\u672a\u8f09\u5165\u6709\u6548\u6b0a\u91cd",
                    color: "#f87171"
                };

            default:
                return {
                    weights,
                    round: null,
                    kind: "unknown",
                    label: "\u672a\u77e5\u6a21\u578b\u7248\u672c",
                    color: "#94a3b8"
                };
        }
    }

    function normalizeStatus(data) {
        if (
            !data ||
            typeof data !== "object" ||
            Array.isArray(data)
        ) {
            throw new Error("Invalid model status");
        }

        if (
            !Object.prototype.hasOwnProperty.call(
                data, "model_weights"
            )
        ) {
            throw new Error("Missing model_weights");
        }

        if (
            data.model_weights !== null &&
            typeof data.model_weights !== "string"
        ) {
            throw new Error("Invalid model_weights");
        }

        if (typeof data.ready !== "boolean") {
            throw new Error("Invalid ready field");
        }

        const model = identifyModel(data.model_weights);

        // MEC 回傳兩段式門檻 {caution, danger}（舊版為單一數字），兩種都接受
        const validTau = (v) => (
            typeof v === "number" &&
            Number.isFinite(v) && v >= 0 && v <= 1
        );
        const rawTau = data.danger_threshold;
        let threshold = null;
        if (validTau(rawTau)) {
            threshold = { caution: null, danger: rawTau };
        } else if (
            rawTau && typeof rawTau === "object" &&
            (validTau(rawTau.caution) || validTau(rawTau.danger))
        ) {
            threshold = {
                caution: validTau(rawTau.caution) ? rawTau.caution : null,
                danger: validTau(rawTau.danger) ? rawTau.danger : null
            };
        }

        return {
            nodeId: data.node_id ?? null,
            reportedRound: data.round ?? null,
            weights: data.model_weights,
            model,
            ready: data.ready,
            usable: data.ready === true &&
                model.round !== null,
            dangerThreshold: threshold,
            modelPath: data.model_path ?? null
        };
    }

    function isMecDashboard(location) {
        return Boolean(
            location &&
            ["http:", "https:"].includes(
                location.protocol
            ) &&
            location.pathname === "/mec/dash/"
        );
    }

    function createController(options = {}) {
        const mock = options.mock === true;

        if (
            mock &&
            typeof options.fetchImpl !== "function"
        ) {
            throw new Error(
                "Mock mode requires injected fetch"
            );
        }

        if (
            !mock &&
            options.fetchImpl !== undefined
        ) {
            throw new Error(
                "Custom fetch is only allowed in mock mode"
            );
        }

        const fetchImpl = mock
            ? options.fetchImpl
            : global.fetch.bind(global);

        let busy = false;
        let lastStatus = null;
        let lastError = null;

        function ensureAllowed() {
            if (
                !mock &&
                !isMecDashboard(global.location)
            ) {
                throw new Error(
                    "MEC API disabled outside /mec/dash/"
                );
            }
        }

        async function requestJson(url, method) {
            ensureAllowed();

            const abortController =
                new AbortController();

            const timer = setTimeout(
                () => abortController.abort(),
                REQUEST_TIMEOUT
            );

            try {
                const response = await fetchImpl(url, {
                    method,
                    cache: "no-store",
                    credentials: "same-origin",
                    redirect: "error",
                    signal: abortController.signal
                });

                if (!response || !response.ok) {
                    throw new Error(
                        "HTTP " +
                        (response?.status ?? "unknown")
                    );
                }

                return await response.json();

            } finally {
                clearTimeout(timer);
            }
        }

        async function readStatus() {
            const data = await requestJson(
                STATUS_URL, "GET"
            );

            const status = normalizeStatus(data);

            lastStatus = status;

            return status;
        }

        async function getModelStatus() {
            if (busy) {
                throw new Error(
                    "Model operation in progress"
                );
            }

            busy = true;
            lastError = null;

            try {
                return await readStatus();

            } catch (error) {
                lastStatus = null;
                lastError = error.message;
                throw error;

            } finally {
                busy = false;
            }
        }

        function verifyModel(status, round) {
            if (!status || !status.usable) {
                return false;
            }

            if (round === 0) {
                return status.weights === "round_0";
            }

            if (round === 5) {
                return status.weights === "round_5";
            }

            return false;
        }

        async function selectModel(round) {
            if (round !== 0 && round !== 5) {
                throw new Error(
                    "Only round 0 and round 5 are allowed"
                );
            }

            if (busy) {
                throw new Error(
                    "Model operation in progress"
                );
            }

            ensureAllowed();

            busy = true;
            lastError = null;
            lastStatus = null;

            try {
                await requestJson(
                    SELECT_URL + "?round=" + round,
                    "POST"
                );

                const status = await readStatus();

                if (!verifyModel(status, round)) {
                    throw new Error(
                        "Model switch verification failed"
                    );
                }

                return status;

            } catch (error) {
                lastError = error.message;

                // A failed response does not prove that
                // the server kept its previous model.
                try {
                    await readStatus();
                } catch (_) {
                    lastStatus = null;
                }

                throw error;

            } finally {
                busy = false;
            }
        }

        function getState() {
            return {
                mock,
                busy,
                lastStatus,
                lastError
            };
        }

        return Object.freeze({
            getModelStatus,
            selectModel,
            getState
        });
    }

    global.V2XFederationControl = Object.freeze({
        identifyModel,
        normalizeStatus,
        isMecDashboard,
        createController
    });

})(window);
