import { useEffect, type ReactNode } from "react";
import { X } from "lucide-react";
import { playPageTurnSound } from "../utils/sound";

interface ReNoteModalProps {
  title: string;
  subtitle?: string;
  headerActions?: ReactNode;
  footer?: ReactNode;
  large?: boolean;
  onClose: () => void;
  children: ReactNode;
}

export function ReNoteModal({
  title,
  subtitle,
  headerActions,
  footer,
  large = false,
  onClose,
  children,
}: ReNoteModalProps) {
  useEffect(() => {
    playPageTurnSound("open");
  }, []);

  function handleClose() {
    playPageTurnSound("close");
    onClose();
  }

  return (
    <div className="re-note-backdrop" onClick={handleClose}>
      <div
        className={`re-note-stage ${large ? "re-note-stage-lg" : ""}`}
        onClick={(e) => e.stopPropagation()}
      >
        <div className="re-note-backsheet-1" aria-hidden="true" />
        <div className="re-note-backsheet-2" aria-hidden="true" />

        <div className="re-note-sheet" role="dialog" aria-modal="true">
          <div className="re-note-holes" aria-hidden="true" />

          <svg
            className="re-paperclip"
            viewBox="0 0 48 84"
            fill="none"
            aria-hidden="true"
          >
            <path
              d="M31 10 L17 48 C14 56 18 65 25 68 C32 70 39 65 42 56 L46 43 M31 10 C34 4 41 2 45 6 C49 10 49 17 46 25 L32 64 C28 75 18 80 10 76 C2 72 -1 62 4 50 L17 16"
              stroke="#2e2b27"
              strokeWidth="2.8"
              strokeLinecap="round"
              strokeLinejoin="round"
            />
            <path
              d="M30.5 9.5 L16.5 47.5 C13.5 55.5 17.5 64.5 24.5 67.5 C31.5 69.5 38.5 64.5 41.5 55.5 L45.5 42.5"
              stroke="#8c877e"
              strokeWidth="1"
              strokeLinecap="round"
            />
          </svg>

          <div className="re-note-header">
            <div style={{ minWidth: 0 }}>
              <h2 className="re-note-title">{title}</h2>
              {subtitle && <div className="re-note-meta">{subtitle}</div>}
            </div>
            <div className="row-actions" style={{ paddingRight: 28 }}>
              {headerActions}
              <button type="button" className="re-note-btn" onClick={handleClose} title="Close">
                <X size={15} />
              </button>
            </div>
          </div>

          <div className="re-note-body">{children}</div>

          {footer && <div className="re-note-footer">{footer}</div>}
        </div>
      </div>
    </div>
  );
}
