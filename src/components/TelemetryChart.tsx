import { memo } from "react";
import type { MetricSeries } from "../types";

const METRIC_OPTIONS = [
  { id: "response_time", label: "Response time" },
  { id: "failure_rate", label: "Failure rate" },
  { id: "throughput", label: "Throughput" },
  { id: "cpu", label: "Host CPU" },
] as const;

export const TelemetryChart = memo(function TelemetryChart({
  series,
  onSelectMetric,
  compact = false,
}: {
  series: MetricSeries;
  onSelectMetric?: (metric: string) => void;
  compact?: boolean;
}) {
  const points = series.points || [];
  const vals = points.map((p) => p.v);
  let maxVal = series.baseline ?? 1;
  let minVal = series.baseline ?? 0;
  for (const v of vals) {
    if (v > maxVal) maxVal = v;
    if (v < minVal) minVal = v;
  }
  const ceiling = Math.max(maxVal * 1.15, 1);
  const latest = vals.length ? vals[vals.length - 1] : null;
  const peak = vals.length ? maxVal : null;
  const avg = vals.length ? Math.round((vals.reduce((a, b) => a + b, 0) / vals.length) * 10) / 10 : null;

  const w = 520;
  const h = compact ? 120 : 164;
  const padL = 36;
  const padR = 14;
  const padT = 14;
  const padB = 22;
  const innerW = w - padL - padR;
  const innerH = h - padT - padB;

  const coords = points.map((p, i) => {
    const x = padL + (points.length > 1 ? (i / (points.length - 1)) * innerW : 0);
    const y = padT + innerH - (p.v / ceiling) * innerH;
    return `${x.toFixed(1)},${y.toFixed(1)}`;
  });

  const baselineY =
    series.baseline != null ? padT + innerH - (series.baseline / ceiling) * innerH : null;

  const isElevated =
    latest != null && series.baseline != null && series.metric !== "throughput" && latest > series.baseline * 1.45;
  const strokeColor = isElevated ? "#d92d20" : "#0000c9";
  const gradId = `dt-grad-${series.metric}-${compact ? "c" : "f"}`;

  const formatTime = (iso?: string) => {
    if (!iso) return "";
    return new Date(iso).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  };

  return (
    <div className="chart-card">
      <div className="chart-head">
        <div>
          <strong style={{ fontSize: compact ? 13 : 15, color: "var(--ink-deep)" }}>
            {series.label}
          </strong>
          <span style={{ fontSize: 12, color: "var(--steel)", marginLeft: 8 }} className="mono">
            {series.entity}
          </span>
        </div>
        {onSelectMetric ? (
          <div className="pill-tabs">
            {METRIC_OPTIONS.map((opt) => (
              <button
                key={opt.id}
                type="button"
                className="pill-tab"
                style={{ height: 28, padding: "0 10px", fontSize: 12 }}
                aria-pressed={series.metric === opt.id}
                onClick={() => onSelectMetric(opt.id)}
              >
                {opt.label}
              </button>
            ))}
          </div>
        ) : null}
      </div>

      <div className="chart-stats">
        <span>
          Latest:{" "}
          <strong style={{ color: isElevated ? "var(--coral-dark)" : "var(--pfizer)" }}>
            {latest != null ? `${latest} ${series.unit}` : "—"}
          </strong>
        </span>
        <span>
          Baseline: <strong>{series.baseline != null ? `${series.baseline} ${series.unit}` : "—"}</strong>
        </span>
        <span>
          Peak: <strong>{peak != null ? `${peak} ${series.unit}` : "—"}</strong>
        </span>
        <span>
          Avg: <strong>{avg != null ? `${avg} ${series.unit}` : "—"}</strong>
        </span>
      </div>

      {points.length > 1 ? (
        <svg viewBox={`0 0 ${w} ${h}`} className="chart-svg" role="img" aria-label={`${series.label} telemetry chart`}>
          <defs>
            <linearGradient id={gradId} x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stopColor={strokeColor} stopOpacity="0.22" />
              <stop offset="100%" stopColor={strokeColor} stopOpacity="0.01" />
            </linearGradient>
          </defs>
          {[0, 0.5, 1].map((frac) => {
            const y = padT + innerH * frac;
            const label = Math.round(ceiling * (1 - frac));
            return (
              <g key={frac}>
                <line x1={padL} y1={y} x2={w - padR} y2={y} stroke="#eef0f3" strokeWidth="1" />
                <text x={padL - 6} y={y + 4} textAnchor="end" fontSize="10" fill="#8b93a8">
                  {label}
                </text>
              </g>
            );
          })}
          {baselineY != null ? (
            <line
              x1={padL}
              y1={baselineY}
              x2={w - padR}
              y2={baselineY}
              stroke="#0fbcb0"
              strokeWidth="1.5"
              strokeDasharray="5 4"
            />
          ) : null}
          <polygon
            points={`${padL},${padT + innerH} ${coords.join(" ")} ${w - padR},${padT + innerH}`}
            fill={`url(#${gradId})`}
          />
          <polyline
            points={coords.join(" ")}
            fill="none"
            stroke={strokeColor}
            strokeWidth="2.4"
            strokeLinejoin="round"
            strokeLinecap="round"
          />
          <text x={padL} y={h - 4} fontSize="10" fill="#8b93a8">
            {formatTime(points[0]?.t)}
          </text>
          <text x={padL + innerW / 2} y={h - 4} textAnchor="middle" fontSize="10" fill="#8b93a8">
            {formatTime(points[Math.floor(points.length / 2)]?.t)}
          </text>
          <text x={w - padR} y={h - 4} textAnchor="end" fontSize="10" fill="#8b93a8">
            {formatTime(points[points.length - 1]?.t)}
          </text>
        </svg>
      ) : (
        <p style={{ fontSize: 13, color: "var(--steel)" }}>No metric samples returned for this entity.</p>
      )}
    </div>
  );
});
