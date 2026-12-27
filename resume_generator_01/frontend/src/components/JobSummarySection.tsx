import { useState } from "react";
import { Loader2, Sparkles } from "lucide-react";
import { api } from "../api/client";
import type { JobSummaryData } from "../types";

interface JobSummarySectionProps {
  jobId: string;
  summary: JobSummaryData | null | undefined;
  canGenerate?: boolean;
  onSummaryGenerated?: (summary: JobSummaryData) => void;
}

export function JobSummarySection({
  jobId,
  summary,
  canGenerate = true,
  onSummaryGenerated,
}: JobSummarySectionProps) {
  const [generating, setGenerating] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function handleGenerate() {
    setError(null);
    setGenerating(true);
    try {
      const res = await api.summarizeJob(jobId);
      if (res.job_summary) {
        onSummaryGenerated?.(res.job_summary);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to summarize job description");
    } finally {
      setGenerating(false);
    }
  }

  return (
    <div className="re-note-section">
      <h3 className="re-note-heading">
        <span style={{ display: "inline-flex", alignItems: "center", gap: 6 }}>
          <Sparkles size={15} /> AI Job Summary :
        </span>
        {!summary && canGenerate && (
          <button
            type="button"
            className="re-note-btn re-note-btn-primary"
            disabled={generating}
            onClick={handleGenerate}
          >
            {generating ? <Loader2 size={13} className="spin" /> : <Sparkles size={13} />}
            {generating ? "Summarizing..." : "Generate Summary"}
          </button>
        )}
      </h3>

      {error && (
        <div className="alert alert-error" style={{ marginBottom: 10 }}>
          {error}
        </div>
      )}

      {!summary ? (
        <p className="re-note-text" style={{ opacity: 0.75 }}>
          No AI summary recorded on file yet.
        </p>
      ) : (
        <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
          {summary.short_description && <p className="re-note-text">{summary.short_description}</p>}

          <div className="row-actions">
            {summary.wfo_type && (
              <span className="re-note-pill re-note-pill-accent">Work Mode: {summary.wfo_type}</span>
            )}
            {summary.location && <span className="re-note-pill">Location: {summary.location}</span>}
            {summary.experience && summary.experience.length > 0 && (
              <span className="re-note-pill">
                Experience: {summary.experience.join("–")} yrs
              </span>
            )}
          </div>

          {summary.primary_technologies_skills && summary.primary_technologies_skills.length > 0 && (
            <div>
              <div style={{ fontSize: 12, fontWeight: 700, marginBottom: 5 }}>
                Primary Skills :
              </div>
              <div className="row-actions">
                {summary.primary_technologies_skills.map((skill, idx) => (
                  <span className="re-note-pill" key={`${skill}-${idx}`}>
                    {skill}
                  </span>
                ))}
              </div>
            </div>
          )}

          {summary.preferred_skills && summary.preferred_skills.length > 0 && (
            <div>
              <div style={{ fontSize: 12, fontWeight: 700, marginBottom: 5 }}>
                Preferred Skills :
              </div>
              <div className="row-actions">
                {summary.preferred_skills.map((skill, idx) => (
                  <span className="re-note-pill" key={`${skill}-${idx}`}>
                    {skill}
                  </span>
                ))}
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
