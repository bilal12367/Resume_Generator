import { useState, type FormEvent } from "react";
import { Loader2, Plus, X } from "lucide-react";
import { api } from "../api/client";
import type { JobCard } from "../types";

interface ManualJobModalProps {
  onClose: () => void;
  onCreated: (job: JobCard) => void;
}

export function ManualJobModal({ onClose, onCreated }: ManualJobModalProps) {
  const [jobId, setJobId] = useState("");
  const [title, setTitle] = useState("");
  const [companyName, setCompanyName] = useState("");
  const [location, setLocation] = useState("");
  const [seniorityLevel, setSeniorityLevel] = useState("");
  const [employmentType, setEmploymentType] = useState("");
  const [jobUrl, setJobUrl] = useState("");
  const [rawDescription, setRawDescription] = useState("");

  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function handleSubmit(e: FormEvent) {
    e.preventDefault();
    setError(null);
    if (!title.trim()) {
      setError("Job Title is required.");
      return;
    }
    if (!rawDescription.trim()) {
      setError("Job Description text is required.");
      return;
    }

    setSaving(true);
    try {
      const created = await api.createManualJob({
        job_id: jobId.trim() || undefined,
        title: title.trim(),
        company_name: companyName.trim(),
        location: location.trim(),
        seniority_level: seniorityLevel.trim(),
        employment_type: employmentType.trim(),
        job_url: jobUrl.trim(),
        raw_description: rawDescription.trim(),
      });
      onCreated({
        job_id: created.job_id,
        title: created.title,
        company_name: created.company_name,
        location: created.location,
        job_url: created.job_url,
      });
      onClose();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to save manual job");
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className="modal-backdrop" onClick={onClose}>
      <div className="modal" onClick={(e) => e.stopPropagation()}>
        <div className="modal-header">
          <div>
            <h2 style={{ margin: 0, fontSize: 18 }}>Add Manual Job Description</h2>
            <div style={{ fontSize: 13, color: "var(--muted)", marginTop: 3 }}>
              Saves the job description to SQLite with a unique Job ID and adds it to your process list.
            </div>
          </div>
          <button type="button" className="btn btn-sm" onClick={onClose}>
            <X size={15} />
          </button>
        </div>

        <form onSubmit={handleSubmit} style={{ display: "flex", flexDirection: "column", overflow: "hidden" }}>
          <div className="modal-body">
            {error && <div className="alert alert-error">{error}</div>}

            <div className="grid-2" style={{ marginBottom: 12 }}>
              <div className="field">
                <label>Unique Job ID (optional — blank auto-generates)</label>
                <input
                  className="input"
                  placeholder="e.g. manual_openai_01 (or leave blank)"
                  value={jobId}
                  onChange={(e) => setJobId(e.target.value)}
                />
              </div>
              <div className="field">
                <label>Job Title *</label>
                <input
                  className="input"
                  placeholder="e.g. Senior Agentic AI Engineer"
                  value={title}
                  onChange={(e) => setTitle(e.target.value)}
                />
              </div>
              <div className="field">
                <label>Company Name</label>
                <input
                  className="input"
                  placeholder="e.g. Acme Corp"
                  value={companyName}
                  onChange={(e) => setCompanyName(e.target.value)}
                />
              </div>
              <div className="field">
                <label>Location</label>
                <input
                  className="input"
                  placeholder="e.g. Hyderabad / Remote"
                  value={location}
                  onChange={(e) => setLocation(e.target.value)}
                />
              </div>
              <div className="field">
                <label>Seniority Level</label>
                <input
                  className="input"
                  placeholder="e.g. Mid-Senior"
                  value={seniorityLevel}
                  onChange={(e) => setSeniorityLevel(e.target.value)}
                />
              </div>
              <div className="field">
                <label>Employment Type</label>
                <input
                  className="input"
                  placeholder="e.g. Full-time"
                  value={employmentType}
                  onChange={(e) => setEmploymentType(e.target.value)}
                />
              </div>
            </div>

            <div className="field" style={{ marginBottom: 12 }}>
              <label>Job Posting URL (optional)</label>
              <input
                className="input"
                placeholder="https://..."
                value={jobUrl}
                onChange={(e) => setJobUrl(e.target.value)}
              />
            </div>

            <div className="field">
              <label>Job Description *</label>
              <textarea
                className="textarea"
                style={{ minHeight: 200 }}
                placeholder="Paste the complete job description here..."
                value={rawDescription}
                onChange={(e) => setRawDescription(e.target.value)}
              />
            </div>
          </div>

          <div className="modal-footer">
            <button type="button" className="btn" onClick={onClose}>
              Cancel
            </button>
            <button type="submit" className="btn btn-primary" disabled={saving}>
              {saving ? <Loader2 size={14} className="spin" /> : <Plus size={14} />}
              {saving ? "Saving..." : "Save & Add to List"}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
