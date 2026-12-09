import { memo, useState } from "react";
import {
  BaseEdge,
  EdgeLabelRenderer,
  getBezierPath,
  getSmoothStepPath,
  type Edge,
  type EdgeProps,
} from "@xyflow/react";
import { Icon } from "../Icons";

export interface StudioEdgeData extends Record<string, unknown> {
  variant?: "workflow" | "spoke";
  branch?: "true" | "false";
  execState?: "idle" | "running" | "done" | "approval" | "skipped";
  onDisconnect?: (edgeId: string) => void;
}

export const StudioEdge = memo(function StudioEdge({
  id,
  sourceX,
  sourceY,
  targetX,
  targetY,
  sourcePosition,
  targetPosition,
  label,
  selected,
  markerEnd,
  data,
}: EdgeProps<Edge<StudioEdgeData>>) {
  const [hovered, setHovered] = useState(false);

  const variant = data?.variant ?? "workflow";
  const branch = data?.branch;
  const execState = data?.execState ?? "idle";
  const isSkipped = execState === "skipped";
  const isRunning = execState === "running";
  const isDone = execState === "done";
  const isApproval = execState === "approval";

  // Pull endpoints 2px outside the handle center for crisp visual joining
  const [edgePath, labelX, labelY] =
    variant === "spoke"
      ? getBezierPath({
          sourceX,
          sourceY,
          sourcePosition,
          targetX,
          targetY,
          targetPosition,
          curvature: 0.36,
        })
      : getSmoothStepPath({
          sourceX,
          sourceY,
          sourcePosition,
          targetX: targetX - 2,
          targetY,
          targetPosition,
          borderRadius: 18,
          offset: 28,
        });

  const baseStroke = isSkipped
    ? "#d1d5e3"
    : isRunning
      ? "#0000c9"
      : isApproval
        ? "#d97706"
        : isDone
          ? "#059669"
          : hovered || selected
            ? "#0000c9"
            : branch === "true"
              ? "#0f766e"
              : branch === "false"
                ? "#4f46e5"
                : "#94a3b8";

  const strokeWidth = isRunning ? 2.5 : hovered || selected ? 2.4 : isDone ? 2.1 : 1.75;
  const showDisconnect = variant === "workflow" && Boolean(data?.onDisconnect) && (hovered || selected);
  const labelStr = typeof label === "string" ? label : "";

  return (
    <g
      className={`studio-edge-group${isRunning ? " is-running" : ""}${isSkipped ? " is-skipped" : ""}${hovered ? " is-hovered" : ""}`}
      onMouseEnter={() => setHovered(true)}
      onMouseLeave={() => setHovered(false)}
    >
      {/* Subtle outer glow on hover/active */}
      {(hovered || selected || isRunning) && !isSkipped ? (
        <path
          d={edgePath}
          fill="none"
          stroke={isRunning ? "rgba(0, 0, 201, 0.16)" : "rgba(0, 0, 201, 0.12)"}
          strokeWidth={strokeWidth + 5}
          strokeLinecap="round"
          strokeLinejoin="round"
          style={{ pointerEvents: "none" }}
        />
      ) : null}

      {/* Main refined connector path */}
      <BaseEdge
        id={id}
        path={edgePath}
        markerEnd={markerEnd}
        style={{
          stroke: baseStroke,
          strokeWidth,
          strokeLinecap: "round",
          strokeLinejoin: "round",
          strokeDasharray: isSkipped ? "5 5" : isRunning ? "7 5" : undefined,
          opacity: isSkipped ? 0.52 : 1,
          transition: "stroke 160ms ease, stroke-width 160ms ease, opacity 160ms ease",
        }}
      />

      {/* Generous invisible hit area so hovering/clicking an edge feels effortless */}
      <path
        d={edgePath}
        fill="none"
        stroke="transparent"
        strokeWidth={20}
        className="react-flow__edge-interaction"
        style={{ cursor: variant === "workflow" ? "pointer" : "default" }}
      />

      {/* Crisp pill label (True/False) and hover disconnect control */}
      {(labelStr || showDisconnect) ? (
        <EdgeLabelRenderer>
          <div
            className="studio-edge-label-wrap nodrag nopan"
            style={{
              transform: `translate(-50%, -50%) translate(${labelX}px, ${labelY}px)`,
            }}
            onMouseEnter={() => setHovered(true)}
            onMouseLeave={() => setHovered(false)}
          >
            {labelStr ? (
              <span
                className={`studio-edge-pill${
                  branch === "true" ? " is-true" : branch === "false" ? " is-false" : ""
                }${isDone ? " is-done" : ""}${isSkipped ? " is-skipped" : ""}`}
              >
                {labelStr}
              </span>
            ) : null}
            {showDisconnect ? (
              <button
                type="button"
                className="studio-edge-del"
                title="Disconnect edge"
                aria-label="Disconnect edge"
                onClick={(e) => {
                  e.stopPropagation();
                  data?.onDisconnect?.(id);
                }}
              >
                <Icon name="close" size={10} />
              </button>
            ) : null}
          </div>
        </EdgeLabelRenderer>
      ) : null}
    </g>
  );
});
