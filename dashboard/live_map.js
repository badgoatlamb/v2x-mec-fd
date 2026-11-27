"use strict";

window.V2XLiveMap = (() => {

    const SVG_NS = "http://www.w3.org/2000/svg";

    const DEFAULT_WIDTH = 640;
    const DEFAULT_HEIGHT = 480;
    const DEFAULT_PADDING = 24;

    let geometryPromise = null;


    function svgElement(tag, attributes = {}) {
        const element = document.createElementNS(
            SVG_NS, tag
        );

        for (const [key, value] of Object.entries(attributes)) {
            element.setAttribute(key, String(value));
        }

        return element;
    }


    function createTransform(
        bounds,
        width = DEFAULT_WIDTH,
        height = DEFAULT_HEIGHT,
        padding = DEFAULT_PADDING
    ) {
        if (
            !Array.isArray(bounds) ||
            bounds.length !== 4 ||
            !bounds.every(Number.isFinite)
        ) {
            throw new Error("Invalid geometry bounds");
        }

        const [xmin, ymin, xmax, ymax] = bounds;

        const worldWidth = xmax - xmin;
        const worldHeight = ymax - ymin;

        if (
            worldWidth <= 0 ||
            worldHeight <= 0 ||
            padding < 0 ||
            width <= padding * 2 ||
            height <= padding * 2
        ) {
            throw new Error("Invalid map dimensions");
        }

        const scale = Math.min(
            (width - padding * 2) / worldWidth,
            (height - padding * 2) / worldHeight
        );

        const offsetX = (
            width - worldWidth * scale
        ) / 2;

        const offsetY = (
            height - worldHeight * scale
        ) / 2;

        function point(x, y) {
            return {
                x: offsetX + (x - xmin) * scale,
                y: offsetY + (ymax - y) * scale
            };
        }

        return {
            scale,
            width,
            height,
            point
        };
    }


    function validateGeometry(data) {
        for (const node of ["A", "B"]) {
            const item = data?.[node];

            if (
                !item ||
                !Array.isArray(item.lanes) ||
                item.lanes.length === 0
            ) {
                throw new Error(
                    `Missing geometry for ${node}`
                );
            }

            createTransform(item.bounds);

            for (const lane of item.lanes) {
                if (
                    typeof lane.id !== "string" ||
                    typeof lane.internal !== "boolean" ||
                    !Number.isFinite(lane.width) ||
                    lane.width <= 0 ||
                    !Array.isArray(lane.shape) ||
                    lane.shape.length < 2 ||
                    !lane.shape.every(
                        p => Array.isArray(p) &&
                        p.length === 2 &&
                        p.every(Number.isFinite)
                    )
                ) {
                    throw new Error(
                        `Invalid lane: ${lane.id}`
                    );
                }
            }
        }

        return data;
    }


    async function loadGeometry() {
        if (!geometryPromise) {
            geometryPromise = fetch("./geometry.json", {
                cache: "no-cache"
            })
            .then(response => {
                if (!response.ok) {
                    throw new Error(
                        `Geometry HTTP ${response.status}`
                    );
                }

                return response.json();
            })
            .then(validateGeometry)
            .catch(error => {
                geometryPromise = null;
                throw error;
            });
        }

        return geometryPromise;
    }


    function lanePoints(lane, transform) {
        return lane.shape.map(([x, y]) => {
            const p = transform.point(x, y);

            return `${p.x},${p.y}`;
        }).join(" ");
    }


    function createRoadMap(
        container,
        geometry,
        options = {}
    ) {
        if (!container) {
            throw new Error("Map container not found");
        }

        const width = options.width ?? DEFAULT_WIDTH;
        const height = options.height ?? DEFAULT_HEIGHT;
        const padding = options.padding ?? DEFAULT_PADDING;

        const transform = createTransform(
            geometry.bounds,
            width,
            height,
            padding
        );

        const svg = svgElement("svg", {
            viewBox: `0 0 ${width} ${height}`,
            width: "100%",
            role: "img",
            "aria-label": "SUMO road network",
            preserveAspectRatio: "xMidYMid meet"
        });

        svg.style.display = "block";

        const background = svgElement("rect", {
            x: 0,
            y: 0,
            width,
            height,
            rx: 12,
            fill: "#17252e"
        });

        const roadLayer = svgElement("g", {
            "data-layer": "roads"
        });

        const laneLayer = svgElement("g", {
            "data-layer": "lanes"
        });

        const conflictLayer = svgElement("g", {
            "data-layer": "conflicts"
        });

        const vehicleLayer = svgElement("g", {
            "data-layer": "vehicles"
        });

        for (const lane of geometry.lanes) {
            const points = lanePoints(
                lane, transform
            );

            const road = svgElement("polyline", {
                points,
                fill: "none",
                stroke: "#475569",
                "stroke-width":
                    lane.width * transform.scale,
                "stroke-linejoin": "round",
                "stroke-linecap": "butt",
                "data-lane-id": lane.id
            });

            roadLayer.appendChild(road);
        }

        for (const lane of geometry.lanes) {
            const guide = svgElement("polyline", {
                points: lanePoints(lane, transform),
                fill: "none",
                stroke: lane.internal
                    ? "#64748b"
                    : "#94a3b8",
                "stroke-width": 0.7,
                "stroke-dasharray": lane.internal
                    ? "2 4"
                    : "5 5",
                opacity: 0.55,
                "data-lane-id": lane.id
            });

            laneLayer.appendChild(guide);
        }

        const north = svgElement("text", {
            x: width - 20,
            y: 22,
            fill: "#cbd5e1",
            "font-size": 13,
            "text-anchor": "end"
        });

        north.textContent = "N";

        const northArrow = svgElement("path", {
            d: `M${width-25} 42 V28
                M${width-30} 33
                L${width-25} 28
                L${width-20} 33`,
            fill: "none",
            stroke: "#cbd5e1",
            "stroke-width": 1.5
        });

        svg.append(
            background,
            roadLayer,
            laneLayer,
            conflictLayer,
            vehicleLayer,
            north,
            northArrow
        );

        container.replaceChildren(svg);

        return {
            svg,
            transform,
            roadLayer,
            laneLayer,
            conflictLayer,
            vehicleLayer,
            laneCount: geometry.lanes.length
        };
    }



    const RISK_STYLES = {
        "-1": {
            color: "#94a3b8",
            label: "\u5c1a\u672a\u5224\u5b9a"
        },
        "0": {
            color: "#22c55e",
            label: "\u5b89\u5168"
        },
        "1": {
            color: "#facc15",
            label: "\u6ce8\u610f"
        },
        "2": {
            color: "#ef4444",
            label: "\u5371\u96aa"
        }
    };


    function getRiskStyle(risk) {
        if (
            Number.isInteger(risk) &&
            Object.prototype.hasOwnProperty.call(
                RISK_STYLES, risk
            )
        ) {
            return RISK_STYLES[risk];
        }

        return {
            color: "#64748b",
            label: "\u672a\u77e5"
        };
    }


    function isValidVehicle(record) {
        return (
            record !== null &&
            typeof record === "object" &&
            typeof record.vehicle_id === "string" &&
            record.vehicle_id.length > 0 &&
            Number.isFinite(record.x) &&
            Number.isFinite(record.y) &&
            Number.isFinite(record.heading)
        );
    }


    function createVehicleElement(record, transform) {
        const position = transform.point(
            record.x,
            record.y
        );

        const heading = (
            (record.heading % 360) + 360
        ) % 360;

        const risk = getRiskStyle(record.risk_pred);

        const group = svgElement("g", {
            transform:
                `translate(${position.x} ${position.y}) ` +
                `rotate(${heading})`,
            "data-vehicle-id": record.vehicle_id,
            "data-risk": record.risk_pred ?? "unknown",
            "data-heading": heading
        });

        const tooltip = svgElement("title");

        tooltip.textContent = [
            `Vehicle: ${record.vehicle_id}`,
            `Risk: ${risk.label}`,
            `Position: ${record.x}, ${record.y}`,
            `Heading: ${heading} deg`,
            `Speed: ${record.speed ?? "--"} m/s`,
            `Lane: ${record.lane_id ?? "--"}`,
            `Model ready: ${record.model_ready ?? "--"}`,
            `Model: ${record.model_weights ?? "--"}`
        ].join("\n");

        group.appendChild(tooltip);

        if (
            record.risk_pred === 1 ||
            record.risk_pred === 2
        ) {
            const halo = svgElement("circle", {
                cx: 0,
                cy: 0,
                r: 9,
                fill: risk.color,
                "fill-opacity": 0.15,
                stroke: risk.color,
                "stroke-width": 1.2,
                "data-role": "risk-halo"
            });

            group.appendChild(halo);
        }

        const body = svgElement("rect", {
            x: -2.5,
            y: -5,
            width: 5,
            height: 10,
            rx: 1.4,
            fill: risk.color,
            stroke: "#17252e",
            "stroke-width": 0.5,
            "data-role": "vehicle-body"
        });

        const windshield = svgElement("rect", {
            x: -1.7,
            y: -3.5,
            width: 3.4,
            height: 2,
            rx: 0.5,
            fill: "#17252e",
            "data-role": "windshield"
        });

        const direction = svgElement("path", {
            d: "M-2 -6 L0 -8 L2 -6",
            fill: "none",
            stroke: risk.color,
            "stroke-width": 1,
            "data-role": "heading-arrow"
        });

        group.append(
            body,
            windshield,
            direction
        );

        return group;
    }


    function renderVehicles(map, records) {
        if (
            !map ||
            !map.vehicleLayer ||
            !map.transform
        ) {
            throw new Error("Invalid map");
        }

        if (!Array.isArray(records)) {
            throw new Error("Invalid vehicle records");
        }

        const fragment =
            document.createDocumentFragment();

        const positions = new Map();

        let rendered = 0;
        let skipped = 0;

        for (const record of records) {
            if (
                !isValidVehicle(record) ||
                positions.has(record.vehicle_id)
            ) {
                skipped++;
                continue;
            }

            const element = createVehicleElement(
                record,
                map.transform
            );

            fragment.appendChild(element);

            positions.set(
                record.vehicle_id,
                {
                    record,
                    point: map.transform.point(
                        record.x,
                        record.y
                    )
                }
            );

            rendered++;
        }

        map.vehicleLayer.replaceChildren(fragment);

        map.vehiclePositions = positions;

        return {
            rendered,
            skipped
        };
    }



    function renderConflicts(map) {
        if (
            !map ||
            !map.conflictLayer ||
            !(map.vehiclePositions instanceof Map)
        ) {
            throw new Error("Invalid conflict map");
        }

        const fragment =
            document.createDocumentFragment();

        let rendered = 0;
        let skipped = 0;

        for (
            const [sourceId, source]
            of map.vehiclePositions
        ) {
            const record = source.record;

            if (
                record.risk_pred !== 1 &&
                record.risk_pred !== 2
            ) {
                continue;
            }

            const targetId = record.conflict_with;

            if (
                typeof targetId !== "string" ||
                targetId.length === 0 ||
                targetId === sourceId
            ) {
                skipped++;
                continue;
            }

            const target =
                map.vehiclePositions.get(targetId);

            if (!target) {
                skipped++;
                continue;
            }

            const start = source.point;
            const end = target.point;

            const dx = end.x - start.x;
            const dy = end.y - start.y;

            const distance = Math.hypot(dx, dy);

            if (
                !Number.isFinite(distance) ||
                distance < 0.001
            ) {
                skipped++;
                continue;
            }

            const risk = getRiskStyle(
                record.risk_pred
            );

            const group = svgElement("g", {
                "data-role": "conflict",
                "data-source-id": sourceId,
                "data-target-id": targetId,
                "data-risk": record.risk_pred
            });

            const tooltip = svgElement("title");

            tooltip.textContent = [
                `Source: ${sourceId}`,
                `Target: ${targetId}`,
                `Risk: ${risk.label}`,
                `Distance: ${record.rel_dist ?? "--"} m`
            ].join("\n");

            group.appendChild(tooltip);

            const line = svgElement("line", {
                x1: start.x,
                y1: start.y,
                x2: end.x,
                y2: end.y,
                stroke: risk.color,
                "stroke-width":
                    record.risk_pred === 2 ? 2 : 1.5,
                "stroke-dasharray": "5 4",
                "stroke-linecap": "round",
                opacity: 0.9,
                "data-role": "conflict-line"
            });

            group.appendChild(line);

            const targetRing = svgElement("circle", {
                cx: end.x,
                cy: end.y,
                r: 7,
                fill: "none",
                stroke: risk.color,
                "stroke-width": 1.2,
                "stroke-dasharray": "2 3",
                "data-role": "conflict-target"
            });

            group.appendChild(targetRing);

            if (distance > 18) {
                const ux = dx / distance;
                const uy = dy / distance;

                const tipX = end.x - ux * 8;
                const tipY = end.y - uy * 8;

                const baseX = tipX - ux * 6;
                const baseY = tipY - uy * 6;

                const leftX = baseX - uy * 3;
                const leftY = baseY + ux * 3;

                const rightX = baseX + uy * 3;
                const rightY = baseY - ux * 3;

                const arrow = svgElement("polygon", {
                    points:
                        `${tipX},${tipY} ` +
                        `${leftX},${leftY} ` +
                        `${rightX},${rightY}`,
                    fill: risk.color,
                    "data-role": "conflict-arrow"
                });

                group.appendChild(arrow);
            }

            fragment.appendChild(group);

            rendered++;
        }

        map.conflictLayer.replaceChildren(fragment);

        return {
            rendered,
            skipped
        };
    }


    function renderSnapshot(map, records) {
        const vehicles = renderVehicles(
            map, records
        );

        const conflicts = renderConflicts(map);

        return {
            vehicles,
            conflicts
        };
    }


    return {
        createTransform,
        validateGeometry,
        loadGeometry,
        createRoadMap,
        getRiskStyle,
        isValidVehicle,
        renderVehicles,
        renderConflicts,
        renderSnapshot
    };

})();
