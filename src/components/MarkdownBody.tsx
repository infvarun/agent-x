import { Children, cloneElement, isValidElement, memo, useMemo, useRef, useState, type ReactElement, type ReactNode } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { getToken } from "../api";
import { Icon } from "./Icons";

const REMARK_PLUGINS = [remarkGfm];
const TABLE_MAX_VISIBLE_ROWS = 10;

/**
 * Repair glued bold markers (`**Check the Approvals Queue.**Have` or `**Command Center**works`)
 * outside fenced/inline code blocks so CommonMark renders bold text cleanly even on older saved messages.
 */
function normalizeMarkdownBold(raw: string): string {
  if (!raw || !raw.includes("**")) return raw;
  const lines = raw.split("\n");
  let inFence = false;
  const out = lines.map((line) => {
    if (line.trimStart().startsWith("```")) {
      inFence = !inFence;
      return line;
    }
    if (inFence || !line.includes("**")) return line;
    const segments = line.split(/(`[^`\n]+`)/);
    return segments
      .map((seg, idx) => {
        if (idx % 2 === 1 || !seg.includes("**")) return seg;
        let rebuilt = "";
        let pos = 0;
        while (pos < seg.length) {
          const openIdx = seg.indexOf("**", pos);
          if (openIdx === -1) {
            rebuilt += seg.slice(pos);
            break;
          }
          const closeIdx = seg.indexOf("**", openIdx + 2);
          if (closeIdx === -1) {
            rebuilt += seg.slice(pos);
            break;
          }
          const before = seg.slice(pos, openIdx);
          const inner = seg.slice(openIdx + 2, closeIdx).trim();
          const afterChar = seg[closeIdx + 2] ?? "";
          if (!inner) {
            rebuilt += before;
            pos = closeIdx + 2;
            continue;
          }
          rebuilt += before;
          if (before && /[A-Za-z0-9]$/.test(before)) {
            rebuilt += " ";
          }
          rebuilt += `**${inner}**`;
          if (afterChar && /^[A-Za-z0-9]/.test(afterChar)) {
            rebuilt += " ";
          }
          pos = closeIdx + 2;
        }
        return rebuilt;
      })
      .join("");
  });
  return out.join("\n");
}

function extractText(node: ReactNode): string {
  if (node === null || node === undefined || typeof node === "boolean") return "";
  if (typeof node === "string" || typeof node === "number") return String(node);
  if (Array.isArray(node)) return node.map(extractText).join("");
  if (isValidElement<{ children?: ReactNode }>(node)) {
    return extractText(node.props.children);
  }
  return "";
}

function extractRowCells(trNode: ReactNode): string[] {
  if (!isValidElement<{ children?: ReactNode }>(trNode)) return [];
  const cells: string[] = [];
  Children.forEach(trNode.props.children, (cell) => {
    if (isValidElement(cell)) {
      cells.push(extractText(cell).replace(/\s+/g, " ").trim());
    }
  });
  return cells;
}

function CopyableCodeBlock({ children }: { children?: ReactNode }) {
  const preRef = useRef<HTMLPreElement>(null);
  const [copied, setCopied] = useState(false);

  // Detect language from child `<code className="language-dql">`
  let lang = "CODE";
  if (children && typeof children === "object" && "props" in (children as { props?: { className?: string } })) {
    const cls = (children as { props?: { className?: string } }).props?.className ?? "";
    const m = cls.match(/language-([\w-]+)/i);
    if (m) lang = m[1].toUpperCase();
  }

  function handleCopy() {
    const text = preRef.current?.innerText ?? "";
    if (!text) return;
    void navigator.clipboard?.writeText(text);
    setCopied(true);
    window.setTimeout(() => setCopied(false), 1600);
  }

  return (
    <div className="fmt-code-card">
      <div className="fmt-block-head">
        <span className="fmt-lang-pill mono">{lang}</span>
        <button type="button" className="fmt-copy-btn" onClick={handleCopy}>
          <Icon name={copied ? "check" : "copy"} size={12} /> {copied ? "Copied" : "Copy"}
        </button>
      </div>
      <pre ref={preRef}>{children}</pre>
    </div>
  );
}

function ExportableTable({ children }: { children?: ReactNode }) {
  const [copied, setCopied] = useState(false);
  const [exportingXlsx, setExportingXlsx] = useState(false);

  const parsed = useMemo(() => {
    let headers: string[] = [];
    const bodyRows: string[][] = [];
    const renderedChildren: ReactNode[] = [];
    let totalBodyRows = 0;

    Children.forEach(children, (child) => {
      if (!isValidElement<{ children?: ReactNode }>(child)) {
        renderedChildren.push(child);
        return;
      }
      const tag = typeof child.type === "string" ? child.type.toLowerCase() : "";
      if (tag === "thead") {
        Children.forEach(child.props.children, (tr) => {
          const cells = extractRowCells(tr);
          if (cells.length && headers.length === 0) headers = cells;
        });
        renderedChildren.push(child);
      } else if (tag === "tbody") {
        const trList = Children.toArray(child.props.children).filter((tr) => isValidElement(tr));
        totalBodyRows = trList.length;
        for (const tr of trList) {
          const cells = extractRowCells(tr);
          if (cells.length) bodyRows.push(cells);
        }
        if (trList.length > TABLE_MAX_VISIBLE_ROWS) {
          renderedChildren.push(
            cloneElement(child as ReactElement<{ children?: ReactNode }>, {}, trList.slice(0, TABLE_MAX_VISIBLE_ROWS)),
          );
        } else {
          renderedChildren.push(child);
        }
      } else {
        renderedChildren.push(child);
      }
    });

    return {
      headers,
      bodyRows,
      totalBodyRows,
      isTruncated: totalBodyRows > TABLE_MAX_VISIBLE_ROWS,
      renderedChildren,
    };
  }, [children]);

  function fullMatrix(): string[][] {
    const matrix: string[][] = [];
    if (parsed.headers.length) matrix.push(parsed.headers);
    matrix.push(...parsed.bodyRows);
    return matrix;
  }

  function copyTable() {
    const tsv = fullMatrix()
      .map((r) => r.join("\t"))
      .join("\n");
    if (!tsv) return;
    void navigator.clipboard?.writeText(tsv);
    setCopied(true);
    window.setTimeout(() => setCopied(false), 1600);
  }

  function exportCsv() {
    const csv = fullMatrix()
      .map((r) => r.map((c) => `"${c.replace(/"/g, '""')}"`).join(","))
      .join("\n");
    if (!csv) return;
    const url = URL.createObjectURL(new Blob([csv], { type: "text/csv;charset=utf-8" }));
    const a = document.createElement("a");
    a.href = url;
    a.download = "prime-table-export.csv";
    a.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  async function exportXlsx() {
    if (exportingXlsx) return;
    setExportingXlsx(true);
    try {
      const token = getToken();
      const res = await fetch("/api/export/table-xlsx", {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          ...(token ? { Authorization: `Bearer ${token}` } : {}),
        },
        body: JSON.stringify({
          headers: parsed.headers,
          rows: parsed.bodyRows,
          filename: "prime-table-export.xlsx",
        }),
      });
      if (!res.ok) {
        exportCsv();
        return;
      }
      const blob = await res.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = "prime-table-export.xlsx";
      a.click();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch {
      exportCsv();
    } finally {
      setExportingXlsx(false);
    }
  }

  return (
    <div className="fmt-table-card">
      <div className="fmt-block-head">
        <span className="fmt-lang-pill">
          {parsed.isTruncated
            ? `Table · Showing ${TABLE_MAX_VISIBLE_ROWS} of ${parsed.totalBodyRows} rows`
            : parsed.totalBodyRows > 0
              ? `Structured Table (${parsed.totalBodyRows} rows)`
              : "Structured Table"}
        </span>
        <div style={{ display: "inline-flex", gap: 6, flexWrap: "wrap" }}>
          <button type="button" className="fmt-copy-btn" onClick={copyTable}>
            <Icon name={copied ? "check" : "copy"} size={12} /> {copied ? "Copied" : "Copy"}
          </button>
          <button type="button" className="fmt-copy-btn" onClick={exportCsv}>
            <Icon name="download" size={12} /> CSV
          </button>
          <button type="button" className="fmt-copy-btn" onClick={() => void exportXlsx()} disabled={exportingXlsx}>
            <Icon name="download" size={12} /> {exportingXlsx ? "XLSX…" : "XLSX"}
          </button>
        </div>
      </div>
      <div className="data-table-wrap">
        <table>{parsed.renderedChildren}</table>
      </div>
      {parsed.isTruncated ? (
        <div className="fmt-table-trunc-bar" role="status">
          <span>
            This table has <strong>{parsed.totalBodyRows}</strong> rows (showing first {TABLE_MAX_VISIBLE_ROWS}). Please
            download CSV or XLSX to view all rows.
          </span>
          <div className="fmt-table-trunc-actions">
            <button type="button" className="fmt-copy-btn fmt-copy-btn-primary" onClick={exportCsv}>
              <Icon name="download" size={12} /> Download CSV
            </button>
            <button
              type="button"
              className="fmt-copy-btn fmt-copy-btn-primary"
              onClick={() => void exportXlsx()}
              disabled={exportingXlsx}
            >
              <Icon name="download" size={12} /> {exportingXlsx ? "Preparing…" : "Download XLSX"}
            </button>
          </div>
        </div>
      ) : null}
    </div>
  );
}

const COMPONENTS = {
  pre: CopyableCodeBlock,
  table: ExportableTable,
};

export const MarkdownBody = memo(function MarkdownBody({ content }: { content: string }) {
  const normalized = useMemo(() => normalizeMarkdownBold(content), [content]);
  return (
    <div className="md-body">
      <ReactMarkdown remarkPlugins={REMARK_PLUGINS} components={COMPONENTS}>
        {normalized}
      </ReactMarkdown>
    </div>
  );
});

export default MarkdownBody;
