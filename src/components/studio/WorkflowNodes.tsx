import { memo } from "react";
import { Handle, Position, type Node, type NodeProps } from "@xyflow/react";
import { Icon, type Glyph } from "../Icons";
import type { WorkflowNodeData, WorkflowNodeType } from "../../types";
import { FRIENDLY_BY_ID, summarizeCapabilityConfig } from "./capabilityCatalog";

export interface WorkflowRFNodeData extends WorkflowNodeData {
  wfType: WorkflowNodeType;
  execState?: "idle" | "running" | "done" | "approval" | "skipped" | "error";
  durationMs?: number;
  branchTaken?: string;
  onRemoveNode?: (nodeId: string) => void;
}

function nodeIcon(wfType: WorkflowNodeType, data: WorkflowRFNodeData): Glyph {
  if (wfType === "trigger") return "play";
  if (wfType === "parallel") return "layers";
  if (wfType === "merge") return "layers";
  if (wfType === "condition") return "sliders";
  if (wfType === "approval") return "shield";
  if (wfType === "output") return "fileOutput";
  if (wfType === "agent") return "bot";
  if (data.capability_id && FRIENDLY_BY_ID[data.capability_id]) {
    return FRIENDLY_BY_ID[data.capability_id].icon;
  }
  return wfType === "connector" ? "plug" : "wrench";
}

function nodeKicker(wfType: WorkflowNodeType): string {
  if (wfType === "trigger") return "Trigger";
  if (wfType === "connector") return "Connector";
  if (wfType === "tool") return "Tool";
  if (wfType === "agent") return "Specialist Agent";
  if (wfType === "condition") return "If / Else Router";
  if (wfType === "approval") return "Approval / Input Gate";
  if (wfType === "parallel") return "Parallel Fan-Out";
  if (wfType === "merge") return "Merge Branches";
  return "Output Delivery";
}

function nodeSubtitle(wfType: WorkflowNodeType, data: WorkflowRFNodeData): string {
  if (wfType === "trigger") {
    const t = data.trigger_type || "prompt";
    if (t === "csv_batch") return "Uploaded CSV / Excel Batch";
    if (t === "app_context") return "Active App Context";
    if (t === "slash") return data.slash_command ? `Slash: ${data.slash_command}` : "Slash Command";
    return "On-Demand Chat Prompt";
  }
  if ((wfType === "connector" || wfType === "tool") && data.capability_id) {
    return summarizeCapabilityConfig(data.capability_id, data.capability_config);
  }
  if (wfType === "agent") {
    return data.agent_slug ? `Agent: ${data.agent_slug}` : "Select specialist agent";
  }
  if (wfType === "condition") {
    if (data.condition_mode === "ai" && data.ai_question) return data.ai_question;
    if (data.operator === "priority_p1") return "Rule: P1 / Critical detected";
    return `Rule: ${data.operator || "contains"} "${data.expected_value || ""}"`;
  }
  if (wfType === "approval") {
    return data.gate_mode === "input" ? "Pauses for User Input" : "Pauses for Human Sign-Off";
  }
  if (wfType === "parallel") return "Runs connected branches concurrently";
  if (wfType === "merge") return "Combines parallel branch outputs";
  return data.output_format || "Markdown Report";
}

export const WorkflowStepNode = memo(function WorkflowStepNode({
  id,
  data,
  selected,
}: NodeProps<Node<WorkflowRFNodeData>>) {
  const wfType = data.wfType;
  const exec = data.execState || "idle";
  const sub = nodeSubtitle(wfType, data);
  const canDelete = wfType !== "trigger";

  return (
    <div className={`wf-node tone-${wfType} is-exec-${exec}${selected ? " is-selected" : ""}`}>
      {wfType !== "trigger" ? (
        <Handle
          type="target"
          position={Position.Left}
          className={`studio-handle is-target${wfType === "output" ? " is-on-dark" : ""}`}
        />
      ) : null}

      <div className="wf-node-head">
        <span className={`wf-node-kicker tone-${wfType}`}>
          <Icon name={nodeIcon(wfType, data)} size={11} />
          <span>{nodeKicker(wfType)}</span>
        </span>

        <div className="wf-node-right">
          {exec === "running" ? (
            <span className="wf-exec-pill is-running">
              <Icon name="loader" size={10} className="spin" />
            </span>
          ) : exec === "done" ? (
            <span className="wf-exec-pill is-done">
              <Icon name="check" size={10} />
              {typeof data.durationMs === "number" && data.durationMs > 0 ? (
                <span>{(data.durationMs / 1000).toFixed(1)}s</span>
              ) : null}
            </span>
          ) : exec === "approval" ? (
            <span className="wf-exec-pill is-approval">
              <Icon name="shield" size={10} />
              <span>Paused</span>
            </span>
          ) : exec === "skipped" ? (
            <span className="wf-exec-pill is-skipped">Skipped</span>
          ) : canDelete && data.onRemoveNode ? (
            <button
              type="button"
              className="studio-spoke-remove"
              title="Remove step"
              aria-label={`Remove ${data.label}`}
              onClick={(e) => {
                e.stopPropagation();
                data.onRemoveNode?.(id);
              }}
            >
              <Icon name="close" size={11} />
            </button>
          ) : null}
        </div>
      </div>

      <div className="wf-node-title" title={data.label}>
        {data.label}
      </div>
      <div className="wf-node-sub" title={sub}>
        {sub}
      </div>

      {wfType === "condition" ? (
        <div className="wf-cond-rows">
          <div className="wf-cond-row">
            <span className={`wf-port-tag is-true${data.branchTaken === "true" ? " is-taken" : ""}`}>
              <span className="wf-port-dot is-true" />
              <span>True</span>
            </span>
            <Handle
              type="source"
              id="true"
              position={Position.Right}
              className="studio-handle is-source is-true-handle wf-cond-row-handle"
            />
          </div>
          <div className="wf-cond-row">
            <span className={`wf-port-tag is-false${data.branchTaken === "false" ? " is-taken" : ""}`}>
              <span className="wf-port-dot is-false" />
              <span>False</span>
            </span>
            <Handle
              type="source"
              id="false"
              position={Position.Right}
              className="studio-handle is-source is-false-handle wf-cond-row-handle"
            />
          </div>
        </div>
      ) : wfType !== "output" ? (
        <Handle type="source" position={Position.Right} className="studio-handle is-source" />
      ) : null}
    </div>
  );
});
