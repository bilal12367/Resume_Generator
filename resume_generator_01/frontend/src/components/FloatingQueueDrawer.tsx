import { useState } from "react";
import { ArrowRight, ChevronDown, ChevronUp, ExternalLink, ListChecks, Trash2, X } from "lucide-react";
import { getLinkedInJobUrl, type JobCard } from "../types";

interface FloatingQueueDrawerProps {
  queuedJobs: JobCard[];
  onRemoveJob: (jobId: string) => void;
  onClear: () => void;
  onProceedToProcess: () => void;
}

export function FloatingQueueDrawer({
  queuedJobs,
  onRemoveJob,
  onClear,
  onProceedToProcess,
}: FloatingQueueDrawerProps) {
  const [collapsed, setCollapsed] = useState(false);

  if (queuedJobs.length === 0) {
    return null;
  }

  return (
    <aside className="floating-queue" aria-label="Selected jobs queue">
      <div className="floating-queue-header" onClick={() => setCollapsed((c) => !c)}>
        <div className="row-actions">
          <ListChecks size={17} />
          <strong style={{ fontSize: 13.5 }}>
            Shortlisted Jobs ({queuedJobs.length})
          </strong>
        </div>
        {collapsed ? <ChevronUp size={16} /> : <ChevronDown size={16} />}
      </div>

      {!collapsed && (
        <div className="floating-queue-list">
          {queuedJobs.map((job) => (
            <div className="floating-queue-item" key={job.job_id}>
              <div style={{ minWidth: 0 }}>
                <div
                  style={{
                    fontWeight: 600,
                    overflow: "hidden",
                    textOverflow: "ellipsis",
                    whiteSpace: "nowrap",
                  }}
                >
                  {job.title || `Job #${job.job_id}`}
                </div>
                <div style={{ fontSize: 11, color: "#94a3b8" }}>
                  {job.company_name ? `${job.company_name} · ` : ""}#{job.job_id}
                </div>
              </div>
              <div className="row-actions" style={{ flexWrap: "nowrap", gap: 4 }}>
                {(() => {
                  const url = getLinkedInJobUrl(job.job_id, job.job_url);
                  return url ? (
                    <a
                      className="btn btn-sm"
                      href={url}
                      target="_blank"
                      rel="noreferrer"
                      style={{
                        background: "transparent",
                        borderColor: "rgba(255,255,255,0.2)",
                        color: "#93c5fd",
                        padding: "3px 6px",
                        textDecoration: "none",
                      }}
                      title="View on LinkedIn"
                    >
                      <ExternalLink size={12} />
                    </a>
                  ) : null;
                })()}
                <button
                  type="button"
                  className="btn btn-sm"
                  style={{
                    background: "transparent",
                    borderColor: "rgba(255,255,255,0.2)",
                    color: "#f8fafc",
                    padding: "3px 6px",
                  }}
                  onClick={() => onRemoveJob(job.job_id)}
                  title="Remove job"
                >
                  <X size={13} />
                </button>
              </div>
            </div>
          ))}
        </div>
      )}

      <div className="floating-queue-footer">
        <button
          type="button"
          className="btn btn-sm"
          style={{
            background: "transparent",
            borderColor: "rgba(255,255,255,0.22)",
            color: "#cbd5e1",
          }}
          onClick={onClear}
        >
          <Trash2 size={13} /> Clear
        </button>
        <button type="button" className="btn btn-sm btn-primary" onClick={onProceedToProcess}>
          Process ({queuedJobs.length}) <ArrowRight size={14} />
        </button>
      </div>
    </aside>
  );
}
