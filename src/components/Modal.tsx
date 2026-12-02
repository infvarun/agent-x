import { useEffect, useRef, type ReactNode } from "react";
import { Icon } from "./Icons";

export function Modal({
  title,
  subtitle,
  children,
  onClose,
  wide = false,
  extraWide = false,
}: {
  title: string;
  subtitle?: string;
  children: ReactNode;
  onClose: () => void;
  wide?: boolean;
  extraWide?: boolean;
}) {
  const ref = useRef<HTMLDialogElement>(null);

  useEffect(() => {
    const dialog = ref.current;
    if (!dialog) return;
    if (!dialog.open) dialog.showModal();
    return () => {
      if (dialog.open) dialog.close();
    };
  }, []);

  return (
    <dialog
      ref={ref}
      aria-label={title}
      className={`modal-dialog${extraWide ? " modal-xl" : wide ? " modal-wide" : ""}`}
      onCancel={(e) => {
        // Require explicit Close button click across all application modals
        e.preventDefault();
      }}
    >
      <div className="modal-header">
        <div>
          <h2>{title}</h2>
          {subtitle ? <p style={{ fontSize: 13, color: "var(--slate)", marginTop: 2 }}>{subtitle}</p> : null}
        </div>
        <button type="button" className="btn-icon" onClick={onClose} aria-label="Close dialog">
          <Icon name="close" size={16} />
        </button>
      </div>
      <div className="modal-body">{children}</div>
    </dialog>
  );
}
