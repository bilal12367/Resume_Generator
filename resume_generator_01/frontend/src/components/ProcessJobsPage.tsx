import { useEffect, useState } from "react";
import {
  CheckCircle2,
  Download,
  ExternalLink,
  Eye,
  FileText,
  History,
  Loader2,
  Play,
  Plus,
  RefreshCw,
  UserCheck,
  X,
  XCircle,
} from "lucide-react";
import { api } from "../api/client";
import {
  getLinkedInJobUrl,
  type JobCard,
  type JobFullDetails,
  type JobHistoryItem,
  type PdfMetadataItem,
  type UserProfileRecord,
  type WorkflowJobStatus,
  type WorkflowRun,
} from "../types";
import { JobHistoryDetailsModal } from "./JobHistoryDetailsModal";
import { ManualJobModal } from "./ManualJobModal";
import { UserDataManager } from "./UserDataManager";

interface ProcessJobsPageProps {
  profiles: UserProfileRecord[];
  onRefreshProfiles: () => Promise<void>;
  selectedProfileName: string;
  onSelectProfileName: (name: string) => void;
  queuedJobs: JobCard[];
  onAddJobId: (jobId: string) => void;
  onAddJobCard: (job: JobCard) => void;
  onRemoveJobId: (jobId: string) => void;
}

const ACTIVE_RUN_STATUSES = new Set(["running"]);

function stagePillClass(stage: WorkflowJobStatus["stage"]): string {
  if (stage === "completed") return "pill pill-success";
  if (stage === "failed") return "pill pill-error";
  if (stage === "awaiting_hitl") return "pill pill-warning";
  if (stage === "skipped" || stage === "queued") return "pill pill-neutral";
  return "pill pill-running";
}

export function ProcessJobsPage({
  profiles,
  onRefreshProfiles,
  selectedProfileName,
  onSelectProfileName,
  queuedJobs,
  onAddJobId,
  onAddJobCard,
  onRemoveJobId,
}: ProcessJobsPageProps) {
  const [manualJobId, setManualJobId] = useState("");
  const [showManualJobModal, setShowManualJobModal] = useState(false);
  const [pauseForHitl, setPauseForHitl] = useState(false);
  const [maxConcurrency, setMaxConcurrency] = useState(2);

  const [showProfileModal, setShowProfileModal] = useState(false);
  const [starting, setStarting] = useState(false);
  const [runError, setRunError] = useState<string | null>(null);
  const [activeRun, setActiveRun] = useState<WorkflowRun | null>(null);
  const [selectedRunJobId, setSelectedRunJobId] = useState<string | null>(null);
  const [hitlChecked, setHitlChecked] = useState<Record<string, boolean>>({});
  const [resuming, setResuming] = useState(false);

  const [previewPdf, setPreviewPdf] = useState<PdfMetadataItem | null>(null);
  const [subTab, setSubTab] = useState<"workflow" | "history">("workflow");
  const [historyItems, setHistoryItems] = useState<JobHistoryItem[]>([]);
  const [loadingHistory, setLoadingHistory] = useState(false);
  const [historyJobId, setHistoryJobId] = useState<string | null>(null);
  const [historyDetails, setHistoryDetails] = useState<JobFullDetails | null>(null);
  const [loadingDetails, setLoadingDetails] = useState(false);
  const [detailsError, setDetailsError] = useState<string | null>(null);
  const [reportProfileFilter, setReportProfileFilter] = useState("");
  const [downloadingReport, setDownloadingReport] = useState(false);
  const [reportError, setReportError] = useState<string | null>(null);
  const [previewReportUrl, setPreviewReportUrl] = useState<string | null>(null);
  const [togglingApplied, setTogglingApplied] = useState<Record<string, boolean>>({});

  useEffect(() => {
    if (!activeRun || !ACTIVE_RUN_STATUSES.has(activeRun.status)) {
      return;
    }
    const timer = window.setInterval(async () => {
      try {
        const latest = await api.getWorkflowRun(activeRun.run_id);
        setActiveRun(latest);
        if (latest.status === "awaiting_hitl") {
          const initial: Record<string, boolean> = {};
          for (const c of latest.hitl_candidates) {
            initial[c.job_id] = true;
          }
          setHitlChecked(initial);
        }
        if (!selectedRunJobId) {
          const firstWithPdfs = latest.jobs.find((j) => j.pdfs.length > 0);
          if (firstWithPdfs) {
            setSelectedRunJobId(firstWithPdfs.job_id);
          }
        }
      } catch {
        // Keep polling gracefully
      }
    }, 1200);
    return () => window.clearInterval(timer);
  }, [activeRun, selectedRunJobId]);

  useEffect(() => {
    void loadHistory();
  }, [activeRun?.status]);

  async function loadHistory() {
    setLoadingHistory(true);
    try {
      const items = await api.listJobHistory();
      setHistoryItems(items);
    } catch {
      // Ignore transient error
    } finally {
      setLoadingHistory(false);
    }
  }

  async function openHistoryDetails(jobId: string) {
    setHistoryJobId(jobId);
    setHistoryDetails(null);
    setDetailsError(null);
    setLoadingDetails(true);
    try {
      const details = await api.getJobDetails(jobId);
      setHistoryDetails(details);
    } catch (err) {
      setDetailsError(err instanceof Error ? err.message : "Failed to load job details");
    } finally {
      setLoadingDetails(false);
    }
  }

  async function handleDownloadReportPdf() {
    setReportError(null);
    setDownloadingReport(true);
    try {
      await api.downloadHistoryReportPdf(reportProfileFilter || undefined);
    } catch (err) {
      setReportError(err instanceof Error ? err.message : "Failed to generate report PDF");
    } finally {
      setDownloadingReport(false);
    }
  }

  async function handleToggleApplied(jobId: string, applied: boolean) {
    setReportError(null);
    setTogglingApplied((prev) => ({ ...prev, [jobId]: true }));
    try {
      const updated = await api.setJobApplied(jobId, applied);
      setHistoryItems((prev) =>
        prev.map((item) =>
          item.job_id === jobId ? { ...item, applied: updated.applied } : item
        )
      );
      setHistoryDetails((prev) =>
        prev && prev.job.job_id === jobId ? { ...prev, applied: updated.applied } : prev
      );
    } catch (err) {
      setReportError(err instanceof Error ? err.message : "Failed to update applied status");
    } finally {
      setTogglingApplied((prev) => ({ ...prev, [jobId]: false }));
    }
  }

  function handleAddManualJob() {
    const trimmed = manualJobId.trim();
    if (!trimmed) return;
    onAddJobId(trimmed);
    setManualJobId("");
  }

  async function handleStartWorkflow() {
    setRunError(null);
    if (!selectedProfileName) {
      setRunError("Please select or create a User Data profile first.");
      return;
    }
    if (queuedJobs.length === 0) {
      setRunError("Please add at least one job ID to process.");
      return;
    }

    setStarting(true);
    setSelectedRunJobId(null);
    try {
      const run = await api.startWorkflowRun({
        profile_name: selectedProfileName,
        job_ids: queuedJobs.map((j) => j.job_id),
        auto_confirm_hitl: !pauseForHitl,
        max_concurrency: maxConcurrency,
      });
      setActiveRun(run);
    } catch (err) {
      setRunError(err instanceof Error ? err.message : "Failed to start workflow");
    } finally {
      setStarting(false);
    }
  }

  async function handleResumeHitl() {
    if (!activeRun) return;
    setResuming(true);
    setRunError(null);
    try {
      const chosen = Object.entries(hitlChecked)
        .filter(([, checked]) => checked)
        .map(([jid]) => jid);
      const updated = await api.resumeWorkflowRun(activeRun.run_id, chosen);
      setActiveRun(updated);
    } catch (err) {
      setRunError(err instanceof Error ? err.message : "Failed to resume workflow");
    } finally {
      setResuming(false);
    }
  }

  const selectedRunJob =
    activeRun?.jobs.find((j) => j.job_id === selectedRunJobId) ?? null;

  const historyProfileOptions = Array.from(
    new Set(historyItems.flatMap((item) => item.profiles))
  ).sort();

  const reportEligibleCount = historyItems.filter(
    (item) =>
      item.ats_count > 0 &&
      item.pdf_count > 0 &&
      (!reportProfileFilter || item.profiles.includes(reportProfileFilter))
  ).length;

  return (
    <div>
      <div className="page-header">
        <div>
          <h1>Process Jobs</h1>
          <p>Choose your user resume profile, confirm queued job IDs, run the workflow, or inspect processed job history.</p>
        </div>
      </div>

      <div className="subtabs" role="tablist" aria-label="Process Jobs sections">
        <button
          type="button"
          className={`subtab-btn ${subTab === "workflow" ? "active" : ""}`}
          onClick={() => setSubTab("workflow")}
        >
          <Play size={14} /> Run Workflow
        </button>
        <button
          type="button"
          className={`subtab-btn ${subTab === "history" ? "active" : ""}`}
          onClick={() => {
            setSubTab("history");
            void loadHistory();
          }}
        >
          <History size={14} /> History ({historyItems.length})
        </button>
      </div>

      {subTab === "history" ? (
        <div className="card">
          <div className="card-title">
            <span>Processed Jobs History ({historyItems.length})</span>
            <div className="row-actions">
              {historyProfileOptions.length > 0 && (
                <select
                  className="select"
                  aria-label="Filter report by profile"
                  style={{ width: "auto", padding: "5px 10px", fontSize: 12.5 }}
                  value={reportProfileFilter}
                  onChange={(e) => setReportProfileFilter(e.target.value)}
                >
                  <option value="">All Profiles</option>
                  {historyProfileOptions.map((prof) => (
                    <option key={prof} value={prof}>
                      {prof}
                    </option>
                  ))}
                </select>
              )}
              <button
                type="button"
                className="btn btn-sm"
                disabled={reportEligibleCount === 0}
                title="Preview Resident Evil dossier PDF report (ATS + PDF jobs only)"
                onClick={() =>
                  setPreviewReportUrl(api.historyReportPdfUrl(reportProfileFilter || undefined, true))
                }
              >
                <Eye size={13} /> Preview Report
              </button>
              <button
                type="button"
                className="btn btn-sm btn-primary"
                disabled={downloadingReport || reportEligibleCount === 0}
                title="Download Resident Evil dossier PDF report (ATS + PDF jobs only)"
                onClick={handleDownloadReportPdf}
              >
                {downloadingReport ? (
                  <Loader2 size={13} className="spin" />
                ) : (
                  <Download size={13} />
                )}
                Report PDF ({reportEligibleCount})
              </button>
              <button type="button" className="btn btn-sm" disabled={loadingHistory} onClick={loadHistory}>
                <RefreshCw size={13} className={loadingHistory ? "spin" : ""} /> Refresh
              </button>
            </div>
          </div>

          {reportError && (
            <div className="alert alert-error" style={{ marginBottom: 12 }}>
              {reportError}
            </div>
          )}

          {historyItems.length === 0 ? (
            <p style={{ margin: 0, fontSize: 13, color: "var(--muted)" }}>
              No jobs saved or processed in SQLite yet.
            </p>
          ) : (
            historyItems.map((item) => {
              const linkedInUrl = getLinkedInJobUrl(item.job_id, item.job_url);
              return (
                <div className="status-row" key={item.job_id} style={{ cursor: "default" }}>
                  <div className="row-actions" style={{ justifyContent: "space-between" }}>
                    <div>
                      <strong>{item.title || `Job #${item.job_id}`}</strong>
                      <span style={{ marginLeft: 8, fontSize: 12, color: "var(--muted)" }}>
                        #{item.job_id}
                        {item.company_name ? ` · ${item.company_name}` : ""}
                        {item.location ? ` · ${item.location}` : ""}
                      </span>
                    </div>
                    <div className="row-actions">
                      {item.ats_count > 0 && item.pdf_count > 0 && (
                        <label
                          className={`applied-toggle ${item.applied ? "is-applied" : ""}`}
                          title="Mark whether you have applied to this job"
                        >
                          <input
                            type="checkbox"
                            checked={item.applied}
                            disabled={Boolean(togglingApplied[item.job_id])}
                            onChange={(e) => handleToggleApplied(item.job_id, e.target.checked)}
                          />
                          <span>{item.applied ? "Applied" : "Applied?"}</span>
                        </label>
                      )}
                      {item.has_summary && <span className="pill pill-running">Summary</span>}
                      {item.ats_count > 0 && <span className="pill pill-success">ATS JSON ({item.ats_count})</span>}
                      {item.pdf_count > 0 && <span className="pill pill-neutral">{item.pdf_count} PDFs</span>}
                      {linkedInUrl && (
                        <a
                          className="btn btn-sm"
                          href={linkedInUrl}
                          target="_blank"
                          rel="noreferrer"
                          style={{ textDecoration: "none" }}
                        >
                          <ExternalLink size={12} /> View on LinkedIn
                        </a>
                      )}
                      <button
                        type="button"
                        className="btn btn-sm btn-primary"
                        onClick={() => openHistoryDetails(item.job_id)}
                      >
                        <Eye size={13} /> View Description
                      </button>
                    </div>
                  </div>
                </div>
              );
            })
          )}
        </div>
      ) : (
        <>

      {runError && (
        <div className="alert alert-error">
          <span>{runError}</span>
          <button type="button" className="btn btn-sm" onClick={() => setRunError(null)}>
            Dismiss
          </button>
        </div>
      )}

      <div className="grid-2" style={{ marginBottom: 16 }}>
        <div className="card">
          <div className="card-title">
            <span>1. Select User Data Profile</span>
            <button type="button" className="btn btn-sm" onClick={() => setShowProfileModal(true)}>
              <UserCheck size={14} /> Create / Edit Profiles
            </button>
          </div>
          <div className="field" style={{ marginBottom: 10 }}>
            <label>Active Resume Profile</label>
            <select
              className="select"
              value={selectedProfileName}
              onChange={(e) => onSelectProfileName(e.target.value)}
            >
              <option value="">-- Choose a saved profile --</option>
              {profiles.map((p) => (
                <option key={p.profile_name} value={p.profile_name}>
                  {p.profile_name} {p.name ? `(${p.name})` : ""}
                </option>
              ))}
            </select>
          </div>
          {selectedProfileName && (
            <div style={{ fontSize: 12.5, color: "var(--muted)" }}>
              Using saved SQLite profile <strong>{selectedProfileName}</strong>. Click "Create / Edit Profiles" to customize or add another profile.
            </div>
          )}
        </div>

        <div className="card">
          <div className="card-title">
            <span>2. Job IDs to Process ({queuedJobs.length})</span>
            <button type="button" className="btn btn-sm" onClick={() => setShowManualJobModal(true)}>
              <Plus size={14} /> Add Manual Job
            </button>
          </div>
          <div className="row-actions" style={{ flexWrap: "nowrap", marginBottom: 10 }}>
            <input
              className="input"
              placeholder="Add LinkedIn job ID manually (e.g. 4490318721)"
              value={manualJobId}
              onChange={(e) => setManualJobId(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter") {
                  e.preventDefault();
                  handleAddManualJob();
                }
              }}
            />
            <button type="button" className="btn" onClick={handleAddManualJob}>
              <Plus size={14} /> Add
            </button>
          </div>
          {queuedJobs.length === 0 ? (
            <p style={{ margin: 0, fontSize: 13, color: "var(--muted)" }}>
              No jobs queued yet. Add from Search Jobs or type a job ID above.
            </p>
          ) : (
            <div className="row-actions">
              {queuedJobs.map((j) => (
                <span className="pill pill-neutral" key={j.job_id}>
                  <span>
                    {j.title ? `${j.title.slice(0, 28)} ` : ""}#{j.job_id}
                  </span>
                  {(() => {
                    const url = getLinkedInJobUrl(j.job_id, j.job_url);
                    return url ? (
                      <a
                        href={url}
                        target="_blank"
                        rel="noreferrer"
                        title="View on LinkedIn"
                        style={{ color: "var(--primary)", display: "inline-flex" }}
                      >
                        <ExternalLink size={11} />
                      </a>
                    ) : null;
                  })()}
                  <button
                    type="button"
                    onClick={() => onRemoveJobId(j.job_id)}
                    style={{
                      border: "none",
                      background: "transparent",
                      padding: 0,
                      cursor: "pointer",
                      display: "inline-flex",
                    }}
                    title="Remove"
                  >
                    <X size={12} />
                  </button>
                </span>
              ))}
            </div>
          )}
        </div>
      </div>

      <div className="card" style={{ marginBottom: 18 }}>
        <div className="row-actions" style={{ justifyContent: "space-between" }}>
          <div className="row-actions" style={{ gap: 18 }}>
            <label style={{ display: "inline-flex", alignItems: "center", gap: 7, fontSize: 13 }}>
              <input
                type="checkbox"
                checked={pauseForHitl}
                onChange={(e) => setPauseForHitl(e.target.checked)}
              />
              Pause for HITL approval after fetching descriptions
            </label>
            <label style={{ display: "inline-flex", alignItems: "center", gap: 7, fontSize: 13 }}>
              Workers:
              <select
                className="select"
                style={{ width: 72, padding: "4px 8px" }}
                value={maxConcurrency}
                onChange={(e) => setMaxConcurrency(Number(e.target.value))}
              >
                <option value={1}>1</option>
                <option value={2}>2</option>
                <option value={3}>3</option>
                <option value={4}>4</option>
              </select>
            </label>
          </div>
          <button
            type="button"
            className="btn btn-primary"
            disabled={starting || queuedJobs.length === 0 || !selectedProfileName}
            onClick={handleStartWorkflow}
          >
            {starting ? <Loader2 size={15} className="spin" /> : <Play size={15} />}
            {starting ? "Starting..." : "Start Workflow"}
          </button>
        </div>
      </div>

      {activeRun && (
        <div className="card" style={{ marginBottom: 18 }}>
          <div className="card-title">
            <div className="row-actions">
              <span>Workflow Run: {activeRun.run_id}</span>
              <span
                className={
                  activeRun.status === "completed"
                    ? "pill pill-success"
                    : activeRun.status === "failed"
                      ? "pill pill-error"
                      : activeRun.status === "awaiting_hitl"
                        ? "pill pill-warning"
                        : "pill pill-running"
                }
              >
                {activeRun.status === "running" && <Loader2 size={12} className="spin" />}
                {activeRun.status}
              </span>
            </div>
            <span style={{ fontSize: 12, color: "var(--muted)" }}>
              Profile: {activeRun.profile_name}
            </span>
          </div>

          {activeRun.status === "awaiting_hitl" && (
            <div className="subcard" style={{ marginBottom: 14, borderColor: "#fde68a", background: "#fffbeb" }}>
              <div className="card-title" style={{ marginBottom: 8 }}>
                <span>HITL Review — Select Relevant Jobs to Continue</span>
                <button
                  type="button"
                  className="btn btn-primary btn-sm"
                  disabled={resuming}
                  onClick={handleResumeHitl}
                >
                  {resuming ? <Loader2 size={13} className="spin" /> : <Play size={13} />}
                  Confirm & Resume Workflow
                </button>
              </div>
              {activeRun.hitl_candidates.map((cand) => (
                <label
                  key={cand.job_id}
                  style={{
                    display: "flex",
                    alignItems: "flex-start",
                    gap: 10,
                    padding: "8px 10px",
                    background: "#fff",
                    borderRadius: 8,
                    border: "1px solid var(--border)",
                    marginBottom: 8,
                    cursor: "pointer",
                  }}
                >
                  <input
                    type="checkbox"
                    checked={Boolean(hitlChecked[cand.job_id])}
                    onChange={(e) =>
                      setHitlChecked((prev) => ({ ...prev, [cand.job_id]: e.target.checked }))
                    }
                    style={{ marginTop: 3 }}
                  />
                  <div style={{ flex: 1 }}>
                    <div className="row-actions" style={{ justifyContent: "space-between" }}>
                      <div style={{ fontWeight: 600, fontSize: 13.5 }}>
                        {cand.title || `Job #${cand.job_id}`} <span style={{ color: "var(--muted)" }}>#{cand.job_id}</span>
                      </div>
                      {(() => {
                        const url = getLinkedInJobUrl(cand.job_id);
                        return url ? (
                          <a
                            className="btn btn-sm"
                            href={url}
                            target="_blank"
                            rel="noreferrer"
                            style={{ textDecoration: "none" }}
                            onClick={(e) => e.stopPropagation()}
                          >
                            <ExternalLink size={12} /> View on LinkedIn
                          </a>
                        ) : null;
                      })()}
                    </div>
                    <div style={{ fontSize: 12, color: "var(--muted)", marginTop: 3 }}>
                      {cand.raw_description.slice(0, 220)}
                      {cand.raw_description.length > 220 ? "..." : ""}
                    </div>
                  </div>
                </label>
              ))}
            </div>
          )}

          <div>
            <div style={{ fontSize: 12.5, color: "var(--muted)", marginBottom: 8 }}>
              Click any job row to inspect its 4 generated PDF resume templates.
            </div>
            {activeRun.jobs.map((job) => (
              <div
                key={job.job_id}
                className={`status-row ${selectedRunJobId === job.job_id ? "selected" : ""}`}
                onClick={() => setSelectedRunJobId(job.job_id)}
              >
                <div className="row-actions" style={{ justifyContent: "space-between" }}>
                  <div>
                    <strong>{job.title || `Job #${job.job_id}`}</strong>
                    <span style={{ marginLeft: 8, fontSize: 12, color: "var(--muted)" }}>
                      #{job.job_id} {job.company_name ? `· ${job.company_name}` : ""}
                    </span>
                  </div>
                  <div className="row-actions">
                    {(() => {
                      const url = getLinkedInJobUrl(job.job_id, job.job_url);
                      return url ? (
                        <a
                          className="btn btn-sm"
                          href={url}
                          target="_blank"
                          rel="noreferrer"
                          style={{ textDecoration: "none" }}
                          onClick={(e) => e.stopPropagation()}
                        >
                          <ExternalLink size={12} /> View on LinkedIn
                        </a>
                      ) : null;
                    })()}
                    {job.pdfs.length > 0 && (
                      <span className="pill pill-neutral">{job.pdfs.length} PDFs</span>
                    )}
                    <span className={stagePillClass(job.stage)}>
                      {job.stage === "completed" && <CheckCircle2 size={12} />}
                      {job.stage === "failed" && <XCircle size={12} />}
                      {!["completed", "failed", "queued", "skipped", "awaiting_hitl"].includes(job.stage) && (
                        <Loader2 size={12} className="spin" />
                      )}
                      {job.label}
                    </span>
                  </div>
                </div>
                {job.error && (
                  <div style={{ marginTop: 6, fontSize: 12.5, color: "var(--danger)" }}>
                    Error: {job.error}
                  </div>
                )}
              </div>
            ))}
          </div>

          {selectedRunJob && (
            <div className="subcard" style={{ marginTop: 14 }}>
              <div className="card-title">
                <span>
                  Generated Templates for #{selectedRunJob.job_id}
                  {selectedRunJob.title ? ` (${selectedRunJob.title})` : ""}
                </span>
                <div className="row-actions">
                  {selectedRunJob.ats_record_id && (
                    <span style={{ fontSize: 12, color: "var(--muted)" }}>
                      ATS Record ID: {selectedRunJob.ats_record_id}
                    </span>
                  )}
                  {(() => {
                    const url = getLinkedInJobUrl(selectedRunJob.job_id, selectedRunJob.job_url);
                    return url ? (
                      <a
                        className="btn btn-sm"
                        href={url}
                        target="_blank"
                        rel="noreferrer"
                        style={{ textDecoration: "none" }}
                      >
                        <ExternalLink size={12} /> View on LinkedIn
                      </a>
                    ) : null;
                  })()}
                </div>
              </div>

              {selectedRunJob.pdfs.length === 0 ? (
                <p style={{ margin: 0, fontSize: 13, color: "var(--muted)" }}>
                  {selectedRunJob.stage === "failed"
                    ? "PDF generation skipped because this job failed."
                    : "PDFs will appear here once rendering completes."}
                </p>
              ) : (
                <div className="template-grid">
                  {selectedRunJob.pdfs.map((pdf) => (
                    <div className="template-card" key={pdf.id}>
                      <div>
                        <div className="row-actions" style={{ marginBottom: 6 }}>
                          <FileText size={16} color="#2563eb" />
                          <strong style={{ fontSize: 13.5 }}>
                            {pdf.template_name.replace(/_/g, " ")}
                          </strong>
                        </div>
                        <div style={{ fontSize: 11.5, color: "var(--muted)", wordBreak: "break-all" }}>
                          {pdf.file_name}
                        </div>
                      </div>
                      <div className="row-actions">
                        <button
                          type="button"
                          className="btn btn-sm"
                          onClick={() => setPreviewPdf(pdf)}
                        >
                          <ExternalLink size={13} /> Preview
                        </button>
                        <a
                          className="btn btn-sm btn-primary"
                          href={api.pdfUrl(pdf.id, false)}
                          download={pdf.file_name}
                          style={{ textDecoration: "none" }}
                        >
                          <Download size={13} /> Download
                        </a>
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}
        </div>
      )}
        </>
      )}

      {historyJobId && (
        <JobHistoryDetailsModal
          jobId={historyJobId}
          details={historyDetails}
          loading={loadingDetails}
          error={detailsError}
          togglingApplied={Boolean(togglingApplied[historyJobId])}
          onToggleApplied={(applied) => handleToggleApplied(historyJobId, applied)}
          onAtsUpdated={(updatedRecord, regeneratedPdfs) => {
            setHistoryDetails((prev) => {
              if (!prev) return prev;
              const nextAts = prev.ats_records.map((r) =>
                r.id === updatedRecord.id ? updatedRecord : r
              );
              const nextPdfs =
                regeneratedPdfs !== null
                  ? [
                      ...regeneratedPdfs,
                      ...prev.pdfs.filter((p) => p.user_id !== updatedRecord.user_id),
                    ]
                  : prev.pdfs;
              return { ...prev, ats_records: nextAts, pdfs: nextPdfs };
            });
            if (regeneratedPdfs !== null) {
              void loadHistory();
            }
          }}
          onClose={() => setHistoryJobId(null)}
          onPreviewPdf={(pdf) => setPreviewPdf(pdf)}
          onSummaryGenerated={(summary) =>
            setHistoryDetails((prev) => (prev ? { ...prev, job_summary: summary } : prev))
          }
        />
      )}

      {showProfileModal && (
        <div className="modal-backdrop" onClick={() => setShowProfileModal(false)}>
          <div className="modal modal-lg" onClick={(e) => e.stopPropagation()}>
            <div className="modal-header">
              <div>
                <h2 style={{ margin: 0, fontSize: 18 }}>Manage & Select User Data</h2>
                <div style={{ fontSize: 13, color: "var(--muted)" }}>
                  Create or edit a profile, or click "Use" to select it for this workflow.
                </div>
              </div>
              <button type="button" className="btn btn-sm" onClick={() => setShowProfileModal(false)}>
                <X size={15} />
              </button>
            </div>
            <div className="modal-body">
              <UserDataManager
                profiles={profiles}
                onRefreshProfiles={onRefreshProfiles}
                selectedProfileName={selectedProfileName}
                onSelectProfile={(name) => {
                  onSelectProfileName(name);
                  setShowProfileModal(false);
                }}
                compactHeader
              />
            </div>
          </div>
        </div>
      )}

      {previewPdf && (
        <div className="modal-backdrop" onClick={() => setPreviewPdf(null)}>
          <div className="modal modal-lg" style={{ height: "86vh" }} onClick={(e) => e.stopPropagation()}>
            <div className="modal-header">
              <div>
                <h2 style={{ margin: 0, fontSize: 17 }}>{previewPdf.file_name}</h2>
                <div style={{ fontSize: 12.5, color: "var(--muted)" }}>
                  Template: {previewPdf.template_name} · Job ID: {previewPdf.job_id}
                </div>
              </div>
              <div className="row-actions">
                {(() => {
                  const url = getLinkedInJobUrl(previewPdf.job_id, previewPdf.job_url);
                  return url ? (
                    <a
                      className="btn btn-sm"
                      href={url}
                      target="_blank"
                      rel="noreferrer"
                      style={{ textDecoration: "none" }}
                    >
                      <ExternalLink size={13} /> View on LinkedIn
                    </a>
                  ) : null;
                })()}
                <a
                  className="btn btn-sm btn-primary"
                  href={api.pdfUrl(previewPdf.id, false)}
                  download={previewPdf.file_name}
                  style={{ textDecoration: "none" }}
                >
                  <Download size={13} /> Download
                </a>
                <button type="button" className="btn btn-sm" onClick={() => setPreviewPdf(null)}>
                  <X size={15} />
                </button>
              </div>
            </div>
            <div className="modal-body" style={{ padding: 0 }}>
              <iframe
                title={previewPdf.file_name}
                src={api.pdfUrl(previewPdf.id, true)}
                style={{ width: "100%", height: "100%", border: "none", minHeight: "68vh" }}
              />
            </div>
          </div>
        </div>
      )}

      {previewReportUrl && (
        <div className="modal-backdrop" onClick={() => setPreviewReportUrl(null)}>
          <div className="modal modal-lg" style={{ height: "86vh" }} onClick={(e) => e.stopPropagation()}>
            <div className="modal-header">
              <div>
                <h2 style={{ margin: 0, fontSize: 17 }}>Processed Applications Dossier Report</h2>
                <div style={{ fontSize: 12.5, color: "var(--muted)" }}>
                  Resident Evil Dossier Format · {reportEligibleCount} job(s) with ATS + PDF
                  {reportProfileFilter ? ` · Profile: ${reportProfileFilter}` : ""}
                </div>
              </div>
              <div className="row-actions">
                <button
                  type="button"
                  className="btn btn-sm btn-primary"
                  disabled={downloadingReport}
                  onClick={handleDownloadReportPdf}
                >
                  {downloadingReport ? <Loader2 size={13} className="spin" /> : <Download size={13} />}
                  Download PDF
                </button>
                <button type="button" className="btn btn-sm" onClick={() => setPreviewReportUrl(null)}>
                  <X size={15} />
                </button>
              </div>
            </div>
            <div className="modal-body" style={{ padding: 0 }}>
              <iframe
                title="Applications Dossier Report PDF"
                src={previewReportUrl}
                style={{ width: "100%", height: "100%", border: "none", minHeight: "68vh" }}
              />
            </div>
          </div>
        </div>
      )}

      {showManualJobModal && (
        <ManualJobModal
          onClose={() => setShowManualJobModal(false)}
          onCreated={(job) => onAddJobCard(job)}
        />
      )}
    </div>
  );
}
