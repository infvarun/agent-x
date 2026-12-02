import { memo, useRef, useState, type ReactNode } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { Icon } from "./Icons";

const REMARK_PLUGINS = [remarkGfm];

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
  const tableRef = useRef<HTMLTableElement>(null);
  const [copied, setCopied] = useState(false);

  function extractMatrix(): string[][] {
    const table = tableRef.current;
    if (!table) return [];
    const rows: string[][] = [];
    table.querySelectorAll("tr").forEach((tr) => {
      const cells: string[] = [];
      tr.querySelectorAll("th, td").forEach((cell) => {
        cells.push((cell.textContent ?? "").replace(/\s+/g, " ").trim());
      });
      if (cells.length) rows.push(cells);
    });
    return rows;
  }

  function copyTable() {
    const tsv = extractMatrix()
      .map((r) => r.join("\t"))
      .join("\n");
    if (!tsv) return;
    void navigator.clipboard?.writeText(tsv);
    setCopied(true);
    window.setTimeout(() => setCopied(false), 1600);
  }

  function exportCsv() {
    const csv = extractMatrix()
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

  return (
    <div className="fmt-table-card">
      <div className="fmt-block-head">
        <span className="fmt-lang-pill">Structured Table</span>
        <div style={{ display: "inline-flex", gap: 6 }}>
          <button type="button" className="fmt-copy-btn" onClick={copyTable}>
            <Icon name={copied ? "check" : "copy"} size={12} /> {copied ? "Copied" : "Copy table"}
          </button>
          <button type="button" className="fmt-copy-btn" onClick={exportCsv}>
            <Icon name="download" size={12} /> CSV
          </button>
        </div>
      </div>
      <div className="data-table-wrap">
        <table ref={tableRef}>{children}</table>
      </div>
    </div>
  );
}

const COMPONENTS = {
  pre: CopyableCodeBlock,
  table: ExportableTable,
};

export const MarkdownBody = memo(function MarkdownBody({ content }: { content: string }) {
  return (
    <div className="md-body">
      <ReactMarkdown remarkPlugins={REMARK_PLUGINS} components={COMPONENTS}>
        {content}
      </ReactMarkdown>
    </div>
  );
});

export default MarkdownBody;
