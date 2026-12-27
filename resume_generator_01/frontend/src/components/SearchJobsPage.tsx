import { useState, type FormEvent } from "react";
import {
  Briefcase,
  Check,
  ExternalLink,
  Eye,
  Loader2,
  MapPin,
  Plus,
  RefreshCw,
  Search,
  X,
} from "lucide-react";
import { api } from "../api/client";
import { getLinkedInJobUrl, type JobCard, type JobDescriptionDetail } from "../types";
import { JobSummarySection } from "./JobSummarySection";
import { ManualJobModal } from "./ManualJobModal";
import { ReNoteModal } from "./ReNoteModal";

interface SearchJobsPageProps {
  queuedJobs: JobCard[];
  onToggleQueue: (job: JobCard) => void;
  onAddManualJob: (job: JobCard) => void;
}

export function SearchJobsPage({ queuedJobs, onToggleQueue, onAddManualJob }: SearchJobsPageProps) {
  const [keywords, setKeywords] = useState("Agentic AI");
  const [locations, setLocations] = useState("Hyderabad");
  const [experienceLevel, setExperienceLevel] = useState("mid-senior");
  const [postedWithin, setPostedWithin] = useState("7d");
  const [companiesText, setCompaniesText] = useState("");
  const [individualSearch, setIndividualSearch] = useState(false);
  const [limit, setLimit] = useState(15);

  const [results, setResults] = useState<JobCard[]>([]);
  const [searching, setSearching] = useState(false);
  const [searchError, setSearchError] = useState<string | null>(null);
  const [hasSearched, setHasSearched] = useState(false);

  const [selectedJob, setSelectedJob] = useState<JobCard | null>(null);
  const [jdDetail, setJdDetail] = useState<JobDescriptionDetail | null>(null);
  const [loadingJd, setLoadingJd] = useState(false);
  const [jdError, setJdError] = useState<string | null>(null);
  const [showManualModal, setShowManualModal] = useState(false);

  const queuedSet = new Set(queuedJobs.map((j) => j.job_id));

  async function handleSearch(e: FormEvent) {
    e.preventDefault();
    if (!keywords.trim()) {
      setSearchError("Please enter keywords to search.");
      return;
    }
    setSearchError(null);
    setSearching(true);
    setHasSearched(true);
    try {
      const targetCompanies = companiesText
        .split(",")
        .map((c) => c.trim())
        .filter(Boolean);
      const res = await api.searchJobs({
        keywords: keywords.trim(),
        locations: locations.trim(),
        target_companies: targetCompanies,
        individual_search: individualSearch && targetCompanies.length > 0,
        experience_level: experienceLevel,
        posted_within: postedWithin || null,
        limit,
      });
      setResults(res.jobs);
    } catch (err) {
      setSearchError(err instanceof Error ? err.message : "Failed to search LinkedIn jobs");
    } finally {
      setSearching(false);
    }
  }

  async function openJobDescription(job: JobCard, refresh = false) {
    setSelectedJob(job);
    setJdError(null);
    setLoadingJd(true);
    if (!refresh) {
      setJdDetail(null);
    }
    try {
      const detail = await api.getJobDescription(job.job_id, refresh);
      setJdDetail(detail);
    } catch (err) {
      setJdError(err instanceof Error ? err.message : "Failed to load job description");
    } finally {
      setLoadingJd(false);
    }
  }

  return (
    <div>
      <div className="page-header">
        <div>
          <h1>Search Jobs</h1>
          <p>Search LinkedIn openings, inspect full job descriptions, and shortlist jobs to process.</p>
        </div>
        <button type="button" className="btn" onClick={() => setShowManualModal(true)}>
          <Plus size={15} /> Add Manual Job
        </button>
      </div>

      <form className="card" onSubmit={handleSearch} style={{ marginBottom: 18 }}>
        <div className="grid-3" style={{ marginBottom: 12 }}>
          <div className="field">
            <label>Keywords *</label>
            <input
              className="input"
              placeholder="e.g. Agentic AI, Python, LangGraph"
              value={keywords}
              onChange={(e) => setKeywords(e.target.value)}
            />
          </div>
          <div className="field">
            <label>Location</label>
            <input
              className="input"
              placeholder="e.g. Hyderabad, Remote"
              value={locations}
              onChange={(e) => setLocations(e.target.value)}
            />
          </div>
          <div className="field">
            <label>Experience Level</label>
            <select
              className="select"
              value={experienceLevel}
              onChange={(e) => setExperienceLevel(e.target.value)}
            >
              <option value="">Any</option>
              <option value="internship">Internship</option>
              <option value="entry">Entry Level</option>
              <option value="associate">Associate</option>
              <option value="mid-senior">Mid-Senior</option>
              <option value="director">Director</option>
              <option value="executive">Executive</option>
            </select>
          </div>
          <div className="field">
            <label>Posted Within</label>
            <select
              className="select"
              value={postedWithin}
              onChange={(e) => setPostedWithin(e.target.value)}
            >
              <option value="">Any Time</option>
              <option value="24h">Past 24 Hours</option>
              <option value="7d">Past 7 Days</option>
              <option value="14d">Past 14 Days</option>
              <option value="30d">Past 30 Days</option>
            </select>
          </div>
          <div className="field">
            <label>Target Companies (comma-separated, optional)</label>
            <input
              className="input"
              placeholder="Cisco, Deloitte, ServiceNow"
              value={companiesText}
              onChange={(e) => setCompaniesText(e.target.value)}
            />
          </div>
          <div className="field">
            <label>Max Results</label>
            <select className="select" value={limit} onChange={(e) => setLimit(Number(e.target.value))}>
              <option value={10}>10 jobs</option>
              <option value={15}>15 jobs</option>
              <option value={25}>25 jobs</option>
              <option value={40}>40 jobs</option>
            </select>
          </div>
        </div>

        <div className="row-actions" style={{ justifyContent: "space-between" }}>
          <label style={{ display: "inline-flex", alignItems: "center", gap: 8, fontSize: 13 }}>
            <input
              type="checkbox"
              checked={individualSearch}
              onChange={(e) => setIndividualSearch(e.target.checked)}
            />
            Search each target company separately
          </label>
          <button type="submit" className="btn btn-primary" disabled={searching}>
            {searching ? <Loader2 size={15} className="spin" /> : <Search size={15} />}
            {searching ? "Searching LinkedIn..." : "Search Jobs"}
          </button>
        </div>
      </form>

      {searchError && (
        <div className="alert alert-error">
          <span>{searchError}</span>
        </div>
      )}

      {hasSearched && !searching && results.length === 0 && !searchError && (
        <div className="card">
          <p style={{ margin: 0, color: "var(--muted)" }}>
            No job cards returned for this query. Try broadening keywords, location, or time filter.
          </p>
        </div>
      )}

      {results.length > 0 && (
        <div>
          <div style={{ marginBottom: 10, fontSize: 13, color: "var(--muted)" }}>
            Found {results.length} jobs. Click any job to inspect its description or add it to your shortlist.
          </div>
          <div className="job-grid">
            {results.map((job) => {
              const inQueue = queuedSet.has(job.job_id);
              return (
                <div className="job-card" key={job.job_id}>
                  <div>
                    <div className="row-actions" style={{ justifyContent: "space-between", alignItems: "flex-start" }}>
                      <h3 className="job-card-title">{job.title || `Job #${job.job_id}`}</h3>
                      <span className="pill pill-neutral">#{job.job_id}</span>
                    </div>
                    <div className="job-card-meta">
                      <span>
                        <Briefcase size={12} style={{ verticalAlign: "middle", marginRight: 5 }} />
                        {job.company_name || "Company unlisted"}
                      </span>
                      <span>
                        <MapPin size={12} style={{ verticalAlign: "middle", marginRight: 5 }} />
                        {job.location || "Location unlisted"}
                        {job.posted_time ? ` · ${job.posted_time}` : ""}
                      </span>
                    </div>
                  </div>

                  <div className="row-actions" style={{ justifyContent: "space-between" }}>
                    <div className="row-actions">
                      <button
                        type="button"
                        className="btn btn-sm"
                        onClick={() => openJobDescription(job)}
                      >
                        <Eye size={14} /> View JD
                      </button>
                      {(() => {
                        const url = getLinkedInJobUrl(job.job_id, job.job_url);
                        return url ? (
                          <a
                            className="btn btn-sm"
                            href={url}
                            target="_blank"
                            rel="noreferrer"
                            style={{ textDecoration: "none" }}
                            title="View on LinkedIn"
                          >
                            <ExternalLink size={13} /> View on LinkedIn
                          </a>
                        ) : null;
                      })()}
                    </div>
                    <button
                      type="button"
                      className={`btn btn-sm ${inQueue ? "btn-success" : "btn-primary"}`}
                      onClick={() => onToggleQueue(job)}
                    >
                      {inQueue ? (
                        <>
                          <Check size={14} /> Added
                        </>
                      ) : (
                        <>
                          <Plus size={14} /> Add to List
                        </>
                      )}
                    </button>
                  </div>
                </div>
              );
            })}
          </div>
        </div>
      )}

      {selectedJob && (
        <ReNoteModal
          title={jdDetail?.title || selectedJob.title || `Job #${selectedJob.job_id}`}
          subtitle={`${(jdDetail?.company_name || selectedJob.company_name) || "Unknown Company"}${(jdDetail?.location || selectedJob.location) ? ` · ${jdDetail?.location || selectedJob.location}` : ""} · ID: ${selectedJob.job_id}`}
          onClose={() => setSelectedJob(null)}
          footer={
            <>
              <button
                type="button"
                className="re-note-btn"
                disabled={loadingJd}
                onClick={() => openJobDescription(selectedJob, true)}
              >
                <RefreshCw size={14} /> Refresh JD
              </button>
              <button
                type="button"
                className={`re-note-btn ${queuedSet.has(selectedJob.job_id) ? "re-note-btn-danger" : "re-note-btn-primary"}`}
                onClick={() =>
                  onToggleQueue({
                    ...selectedJob,
                    title: jdDetail?.title || selectedJob.title,
                    company_name: jdDetail?.company_name || selectedJob.company_name,
                  })
                }
              >
                {queuedSet.has(selectedJob.job_id) ? (
                  <>
                    <X size={14} /> Remove from List
                  </>
                ) : (
                  <>
                    <Plus size={14} /> Add to List
                  </>
                )}
              </button>
            </>
          }
        >
          {loadingJd ? (
            <div className="row-actions" style={{ padding: "24px 0" }}>
              <Loader2 size={18} className="spin" />
              <span className="re-note-text">Retrieving dossier file from LinkedIn...</span>
            </div>
          ) : jdError ? (
            <div className="alert alert-error">{jdError}</div>
          ) : jdDetail ? (
            <div>
              <div className="row-actions" style={{ marginBottom: 12 }}>
                {jdDetail.seniority_level && (
                  <span className="re-note-pill">{jdDetail.seniority_level}</span>
                )}
                {jdDetail.employment_type && (
                  <span className="re-note-pill">{jdDetail.employment_type}</span>
                )}
                {jdDetail.posted_time && (
                  <span className="re-note-pill">{jdDetail.posted_time}</span>
                )}
                {jdDetail.cached && <span className="re-note-pill re-note-pill-accent">Cached in Archive</span>}
                {(() => {
                  const url = getLinkedInJobUrl(selectedJob.job_id, jdDetail.job_url || selectedJob.job_url);
                  return url ? (
                    <a
                      className="re-note-btn"
                      href={url}
                      target="_blank"
                      rel="noreferrer"
                    >
                      <ExternalLink size={13} /> View on LinkedIn
                    </a>
                  ) : null;
                })()}
              </div>

              <JobSummarySection
                jobId={selectedJob.job_id}
                summary={jdDetail.job_summary}
                onSummaryGenerated={(summary) =>
                  setJdDetail((prev) => (prev ? { ...prev, job_summary: summary } : prev))
                }
              />

              <div className="re-note-section">
                <h3 className="re-note-heading">
                  <span>Job Description :</span>
                </h3>
                <pre className="re-note-text">
                  {jdDetail.raw_description || "No description text parsed for this listing."}
                </pre>
              </div>
            </div>
          ) : null}
        </ReNoteModal>
      )}

      {showManualModal && (
        <ManualJobModal
          onClose={() => setShowManualModal(false)}
          onCreated={(job) => onAddManualJob(job)}
        />
      )}
    </div>
  );
}
