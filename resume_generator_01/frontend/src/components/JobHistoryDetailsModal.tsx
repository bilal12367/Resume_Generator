import { useEffect, useState } from "react";
import { Check, Copy, Download, ExternalLink, FileJson, FileText, Loader2, Pencil, RefreshCw, Save, X } from "lucide-react";
import { api } from "../api/client";
import { getLinkedInJobUrl, type AtsRecordItem, type JobFullDetails, type PdfMetadataItem } from "../types";
import { JobSummarySection } from "./JobSummarySection";
import { ReNoteModal } from "./ReNoteModal";

interface JobHistoryDetailsModalProps {
  jobId: string;
  details: JobFullDetails | null;
  loading: boolean;
  error: string | null;
  togglingApplied?: boolean;
  onToggleApplied?: (applied: boolean) => void;
  onAtsUpdated?: (updatedRecord: AtsRecordItem, regeneratedPdfs: PdfMetadataItem[] | null) => void;
  onClose: () => void;
  onPreviewPdf: (pdf: PdfMetadataItem) => void;
  onSummaryGenerated: (summary: JobFullDetails["job_summary"]) => void;
}

export function JobHistoryDetailsModal({
  jobId,
  details,
  loading,
  error,
  togglingApplied = false,
  onToggleApplied,
  onAtsUpdated,
  onClose,
  onPreviewPdf,
  onSummaryGenerated,
}: JobHistoryDetailsModalProps) {
  const [selectedAtsIdx, setSelectedAtsIdx] = useState(0);
  const [copied, setCopied] = useState(false);
  const [isEditingAts, setIsEditingAts] = useState(false);
  const [atsDraft, setAtsDraft] = useState("");
  const [atsSaving, setAtsSaving] = useState(false);
  const [regeneratingPdfs, setRegeneratingPdfs] = useState(false);
  const [atsError, setAtsError] = useState<string | null>(null);
  const [atsNotice, setAtsNotice] = useState<string | null>(null);

  const job = details?.job;
  const atsRecords = details?.ats_records ?? [];
  const activeAts = atsRecords[selectedAtsIdx] ?? atsRecords[0] ?? null;
  const pdfs = details?.pdfs ?? [];
  const canMarkApplied = atsRecords.length > 0 && pdfs.length > 0;
  const isApplied = Boolean(details?.applied);
  const linkedInUrl = getLinkedInJobUrl(jobId, job?.job_url);

  useEffect(() => {
    setIsEditingAts(false);
    setAtsError(null);
    setAtsNotice(null);
    if (activeAts) {
      setAtsDraft(JSON.stringify(activeAts.ats_json, null, 2));
    } else {
      setAtsDraft("");
    }
  }, [jobId, activeAts?.id]);

  function startEditingAts() {
    if (!activeAts) return;
    setAtsDraft(JSON.stringify(activeAts.ats_json, null, 2));
    setAtsError(null);
    setAtsNotice(null);
    setIsEditingAts(true);
  }

  function cancelEditingAts() {
    setIsEditingAts(false);
    setAtsError(null);
    if (activeAts) {
      setAtsDraft(JSON.stringify(activeAts.ats_json, null, 2));
    }
  }

  async function handleSaveAts(regeneratePdfs: boolean) {
    if (!activeAts) return;
    setAtsError(null);
    setAtsNotice(null);

    let parsed: unknown;
    try {
      parsed = JSON.parse(atsDraft);
    } catch (err) {
      setAtsError(`Invalid JSON syntax: ${err instanceof Error ? err.message : "Parse error"}`);
      return;
    }
    if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) {
      setAtsError("ATS JSON must be a JSON object.");
      return;
    }

    setAtsSaving(true);
    try {
      const res = await api.updateAtsJson(
        activeAts.id,
        parsed as Record<string, unknown>,
        regeneratePdfs
      );
      onAtsUpdated?.(res.ats_record, res.pdfs);
      setIsEditingAts(false);
      setAtsDraft(JSON.stringify(res.ats_record.ats_json, null, 2));
      setAtsNotice(
        regeneratePdfs
          ? `Saved ATS JSON and regenerated ${res.pdfs?.length ?? 0} PDF(s).`
          : "Saved ATS JSON."
      );
    } catch (err) {
      setAtsError(err instanceof Error ? err.message : "Failed to save ATS JSON");
    } finally {
      setAtsSaving(false);
    }
  }

  async function handleRegenerateOnly() {
    if (!activeAts) return;
    setAtsError(null);
    setAtsNotice(null);
    setRegeneratingPdfs(true);
    try {
      const res = await api.regenerateAtsPdfs(activeAts.id);
      onAtsUpdated?.(activeAts, res.pdfs);
      setAtsNotice(`Regenerated ${res.pdfs.length} PDF(s) from current ATS JSON.`);
    } catch (err) {
      setAtsError(err instanceof Error ? err.message : "Failed to regenerate PDFs");
    } finally {
      setRegeneratingPdfs(false);
    }
  }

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
        <div className="row-actions">
          {canMarkApplied && onToggleApplied && (
            <label
              className={`applied-toggle ${isApplied ? "is-applied" : ""}`}
              title="Mark whether you have applied to this job"
            >
              <input
                type="checkbox"
                checked={isApplied}
                disabled={togglingApplied}
                onChange={(e) => onToggleApplied(e.target.checked)}
              />
              <span>{isApplied ? "Applied" : "Applied?"}</span>
            </label>
          )}
          {linkedInUrl && (
            <a className="re-note-btn" href={linkedInUrl} target="_blank" rel="noreferrer">
              <ExternalLink size={13} /> View on LinkedIn
            </a>
          )}
        </div>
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
                {activeAts && !isEditingAts && (
                  <>
                    <button
                      type="button"
                      className="re-note-btn"
                      onClick={startEditingAts}
                      disabled={regeneratingPdfs}
                    >
                      <Pencil size={13} /> Edit JSON
                    </button>
                    <button
                      type="button"
                      className="re-note-btn re-note-btn-primary"
                      onClick={handleRegenerateOnly}
                      disabled={regeneratingPdfs}
                    >
                      {regeneratingPdfs ? (
                        <Loader2 size={13} className="spin" />
                      ) : (
                        <RefreshCw size={13} />
                      )}
                      {regeneratingPdfs ? "Regenerating..." : "Regenerate PDFs"}
                    </button>
                    <button type="button" className="re-note-btn" onClick={handleCopyJson}>
                      {copied ? <Check size={13} /> : <Copy size={13} />}
                      {copied ? "Copied" : "Copy JSON"}
                    </button>
                  </>
                )}
                {activeAts && isEditingAts && (
                  <>
                    <button
                      type="button"
                      className="re-note-btn"
                      onClick={cancelEditingAts}
                      disabled={atsSaving}
                    >
                      <X size={13} /> Cancel
                    </button>
                    <button
                      type="button"
                      className="re-note-btn"
                      onClick={() => handleSaveAts(false)}
                      disabled={atsSaving}
                    >
                      <Save size={13} /> {atsSaving ? "Saving..." : "Save JSON"}
                    </button>
                    <button
                      type="button"
                      className="re-note-btn re-note-btn-primary"
                      onClick={() => handleSaveAts(true)}
                      disabled={atsSaving}
                    >
                      {atsSaving ? (
                        <Loader2 size={13} className="spin" />
                      ) : (
                        <RefreshCw size={13} />
                      )}
                      {atsSaving ? "Saving & Rendering..." : "Save & Regenerate PDFs"}
                    </button>
                  </>
                )}
              </div>
            </h3>

            {atsError && (
              <div className="alert alert-error" style={{ marginBottom: 10 }}>
                {atsError}
              </div>
            )}
            {atsNotice && (
              <div className="alert alert-success" style={{ marginBottom: 10 }}>
                {atsNotice}
              </div>
            )}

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
                {isEditingAts ? (
                  <textarea
                    className="re-note-json re-note-json-editor"
                    value={atsDraft}
                    onChange={(e) => setAtsDraft(e.target.value)}
                    spellCheck={false}
                    aria-label="Edit ATS generated JSON"
                  />
                ) : (
                  <pre className="re-note-json">{JSON.stringify(activeAts.ats_json, null, 2)}</pre>
                )}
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
