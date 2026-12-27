import { useState } from "react";
import { Check, Copy, Download, ExternalLink, FileJson, FileText, Loader2 } from "lucide-react";
import { api } from "../api/client";
import { getLinkedInJobUrl, type JobFullDetails, type PdfMetadataItem } from "../types";
import { JobSummarySection } from "./JobSummarySection";
import { ReNoteModal } from "./ReNoteModal";

interface JobHistoryDetailsModalProps {
  jobId: string;
  details: JobFullDetails | null;
  loading: boolean;
  error: string | null;
  onClose: () => void;
  onPreviewPdf: (pdf: PdfMetadataItem) => void;
  onSummaryGenerated: (summary: JobFullDetails["job_summary"]) => void;
}

export function JobHistoryDetailsModal({
  jobId,
  details,
  loading,
  error,
  onClose,
  onPreviewPdf,
  onSummaryGenerated,
}: JobHistoryDetailsModalProps) {
  const [selectedAtsIdx, setSelectedAtsIdx] = useState(0);
  const [copied, setCopied] = useState(false);

  const job = details?.job;
  const atsRecords = details?.ats_records ?? [];
  const activeAts = atsRecords[selectedAtsIdx] ?? atsRecords[0] ?? null;
  const pdfs = details?.pdfs ?? [];
  const linkedInUrl = getLinkedInJobUrl(jobId, job?.job_url);

  async function handleCopyJson() {
    if (!activeAts) return;
    try {
      await navigator.clipboard.writeText(JSON.stringify(activeAts.ats_json, null, 2));
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1800);
    } catch {
      // Clipboard unavailable
    }
  }

  return (
    <ReNoteModal
      large
      title={job?.title || `Job #${jobId}`}
      subtitle={`File ID: ${jobId}${job?.company_name ? ` · ${job.company_name}` : ""}${job?.location ? ` · ${job.location}` : ""}`}
      headerActions={
        linkedInUrl ? (
          <a className="re-note-btn" href={linkedInUrl} target="_blank" rel="noreferrer">
            <ExternalLink size={13} /> View on LinkedIn
          </a>
        ) : undefined
      }
      onClose={onClose}
    >
      {loading ? (
        <div className="row-actions" style={{ padding: "24px 0" }}>
          <Loader2 size={18} className="spin" />
          <span className="re-note-text">Loading dossier file, summary, ATS JSON, and PDFs...</span>
        </div>
      ) : error ? (
        <div className="alert alert-error">{error}</div>
      ) : details ? (
        <div>
          <JobSummarySection
            jobId={jobId}
            summary={details.job_summary}
            canGenerate={Boolean(job?.raw_description)}
            onSummaryGenerated={(summary) => onSummaryGenerated(summary)}
          />

          <div className="re-note-section">
            <h3 className="re-note-heading">
              <span>Job Description :</span>
              <div className="row-actions">
                {job?.seniority_level && <span className="re-note-pill">{job.seniority_level}</span>}
                {job?.employment_type && <span className="re-note-pill">{job.employment_type}</span>}
              </div>
            </h3>
            <pre className="re-note-text">
              {job?.raw_description || "No job description stored."}
            </pre>
          </div>

          <div className="re-note-section">
            <h3 className="re-note-heading">
              <span style={{ display: "inline-flex", alignItems: "center", gap: 6 }}>
                <FileJson size={15} /> ATS Generated (JSON View) :
              </span>
              <div className="row-actions">
                {atsRecords.length > 1 && (
                  <select
                    className="select"
                    style={{ width: "auto", padding: "4px 8px", fontSize: 12 }}
                    value={selectedAtsIdx}
                    onChange={(e) => setSelectedAtsIdx(Number(e.target.value))}
                  >
                    {atsRecords.map((rec, idx) => (
                      <option key={rec.id} value={idx}>
                        Profile: {rec.user_id} ({rec.id.slice(0, 8)})
                      </option>
                    ))}
                  </select>
                )}
                {activeAts && (
                  <button type="button" className="re-note-btn" onClick={handleCopyJson}>
                    {copied ? <Check size={13} /> : <Copy size={13} />}
                    {copied ? "Copied" : "Copy JSON"}
                  </button>
                )}
              </div>
            </h3>

            {!activeAts ? (
              <p className="re-note-text" style={{ opacity: 0.75 }}>
                No ATS JSON generated for this job yet.
              </p>
            ) : (
              <div>
                <div style={{ fontSize: 12, marginBottom: 8, opacity: 0.85 }}>
                  Profile: <strong>{activeAts.user_id}</strong> · ATS Record ID: {activeAts.id}
                  {activeAts.created_at
                    ? ` · Created: ${new Date(activeAts.created_at).toLocaleString()}`
                    : ""}
                </div>
                <pre className="re-note-json">{JSON.stringify(activeAts.ats_json, null, 2)}</pre>
              </div>
            )}
          </div>

          <div className="re-note-section">
            <h3 className="re-note-heading">
              <span>Generated PDFs ({pdfs.length}) :</span>
            </h3>
            {pdfs.length === 0 ? (
              <p className="re-note-text" style={{ opacity: 0.75 }}>
                No PDFs generated for this job yet.
              </p>
            ) : (
              <div className="template-grid">
                {pdfs.map((pdf) => (
                  <div className="re-note-template-card" key={pdf.id}>
                    <div>
                      <div className="row-actions" style={{ marginBottom: 5 }}>
                        <FileText size={15} />
                        <strong style={{ fontSize: 13 }}>
                          {pdf.template_name.replace(/_/g, " ")}
                        </strong>
                      </div>
                      <div style={{ fontSize: 11.5, opacity: 0.8, wordBreak: "break-all" }}>
                        {pdf.file_name}
                      </div>
                      <div style={{ fontSize: 11, opacity: 0.75, marginTop: 3 }}>
                        Profile: {pdf.user_id}
                      </div>
                    </div>
                    <div className="row-actions">
                      <button
                        type="button"
                        className="re-note-btn"
                        onClick={() => onPreviewPdf(pdf)}
                      >
                        Preview
                      </button>
                      <a
                        className="re-note-btn re-note-btn-primary"
                        href={api.pdfUrl(pdf.id, false)}
                        download={pdf.file_name}
                      >
                        <Download size={13} /> Download
                      </a>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      ) : null}
    </ReNoteModal>
  );
}
