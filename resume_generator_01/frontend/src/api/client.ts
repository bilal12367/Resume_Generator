import type {
  JobCard,
  JobDescriptionDetail,
  JobFullDetails,
  JobHistoryItem,
  JobSummaryData,
  PdfMetadataItem,
  ResumeDataJson,
  UserProfileRecord,
  WorkflowRun,
} from "../types";

async function requestJson<T>(url: string, init?: RequestInit): Promise<T> {
  const res = await fetch(url, {
    headers: {
      "Content-Type": "application/json",
      ...(init?.headers ?? {}),
    },
    ...init,
  });
  if (!res.ok) {
    let message = `Request failed (${res.status})`;
    try {
      const errBody = await res.json();
      if (errBody?.detail) {
        message = typeof errBody.detail === "string" ? errBody.detail : JSON.stringify(errBody.detail);
      }
    } catch {
      // Ignore non-JSON error responses
    }
    throw new Error(message);
  }
  return (await res.json()) as T;
}

export const api = {
  listUserProfiles(): Promise<UserProfileRecord[]> {
    return requestJson<UserProfileRecord[]>("/api/user-data");
  },

  getSampleTemplate(): Promise<ResumeDataJson> {
    return requestJson<ResumeDataJson>("/api/user-data/template-sample");
  },

  createUserProfile(profile_name: string, data: ResumeDataJson): Promise<UserProfileRecord> {
    return requestJson<UserProfileRecord>("/api/user-data", {
      method: "POST",
      body: JSON.stringify({ profile_name, data }),
    });
  },

  updateUserProfile(
    profile_name: string,
    data: ResumeDataJson,
    new_profile_name?: string
  ): Promise<UserProfileRecord> {
    return requestJson<UserProfileRecord>(`/api/user-data/${encodeURIComponent(profile_name)}`, {
      method: "PUT",
      body: JSON.stringify({ data, new_profile_name }),
    });
  },

  deleteUserProfile(profile_name: string): Promise<{ deleted: string }> {
    return requestJson<{ deleted: string }>(`/api/user-data/${encodeURIComponent(profile_name)}`, {
      method: "DELETE",
    });
  },

  searchJobs(params: {
    keywords: string;
    locations: string;
    target_companies: string[];
    individual_search: boolean;
    experience_level: string;
    posted_within: string | null;
    offset?: number;
    limit?: number;
  }): Promise<{ jobs: JobCard[]; count: number }> {
    return requestJson<{ jobs: JobCard[]; count: number }>("/api/jobs/search", {
      method: "POST",
      body: JSON.stringify(params),
    });
  },

  getJobDescription(jobId: string, refresh = false): Promise<JobDescriptionDetail> {
    const query = refresh ? "?refresh=true" : "";
    return requestJson<JobDescriptionDetail>(`/api/jobs/${encodeURIComponent(jobId)}/description${query}`);
  },

  summarizeJob(jobId: string): Promise<{ job_id: string; job_summary: JobSummaryData | null }> {
    return requestJson<{ job_id: string; job_summary: JobSummaryData | null }>(
      `/api/jobs/${encodeURIComponent(jobId)}/summarize`,
      { method: "POST" }
    );
  },

  listJobHistory(): Promise<JobHistoryItem[]> {
    return requestJson<JobHistoryItem[]>("/api/jobs/history");
  },

  getJobDetails(jobId: string): Promise<JobFullDetails> {
    return requestJson<JobFullDetails>(`/api/jobs/${encodeURIComponent(jobId)}/details`);
  },

  listSavedJobs(): Promise<JobCard[]> {
    return requestJson<JobCard[]>("/api/jobs/saved");
  },

  createManualJob(params: {
    job_id?: string;
    title: string;
    company_name: string;
    location: string;
    seniority_level?: string;
    employment_type?: string;
    job_url?: string;
    raw_description: string;
  }): Promise<JobDescriptionDetail> {
    return requestJson<JobDescriptionDetail>("/api/jobs/manual", {
      method: "POST",
      body: JSON.stringify(params),
    });
  },

  startWorkflowRun(params: {
    profile_name: string;
    job_ids: string[];
    auto_confirm_hitl: boolean;
    max_concurrency?: number;
  }): Promise<WorkflowRun> {
    return requestJson<WorkflowRun>("/api/workflows/runs", {
      method: "POST",
      body: JSON.stringify(params),
    });
  },

  getWorkflowRun(runId: string): Promise<WorkflowRun> {
    return requestJson<WorkflowRun>(`/api/workflows/runs/${encodeURIComponent(runId)}`);
  },

  resumeWorkflowRun(runId: string, selected_job_ids: string[]): Promise<WorkflowRun> {
    return requestJson<WorkflowRun>(`/api/workflows/runs/${encodeURIComponent(runId)}/resume`, {
      method: "POST",
      body: JSON.stringify({ selected_job_ids }),
    });
  },

  listGeneratedPdfs(jobId?: string): Promise<PdfMetadataItem[]> {
    const query = jobId ? `?job_id=${encodeURIComponent(jobId)}` : "";
    return requestJson<PdfMetadataItem[]>(`/api/pdfs${query}`);
  },

  pdfUrl(pdfId: string, inline = false): string {
    return `/api/pdfs/${encodeURIComponent(pdfId)}/download${inline ? "?inline=1" : ""}`;
  },

  historyReportPdfUrl(userId?: string, inline = false): string {
    const params = new URLSearchParams();
    if (userId) params.set("user_id", userId);
    if (inline) params.set("inline", "1");
    const qs = params.toString();
    return `/api/jobs/history/report-pdf${qs ? `?${qs}` : ""}`;
  },

  async downloadHistoryReportPdf(userId?: string): Promise<void> {
    const res = await fetch(this.historyReportPdfUrl(userId, false));
    if (!res.ok) {
      let message = `Failed to generate report PDF (${res.status})`;
      try {
        const errBody = await res.json();
        if (errBody?.detail) {
          message = typeof errBody.detail === "string" ? errBody.detail : JSON.stringify(errBody.detail);
        }
      } catch {
        // Ignore non-JSON error responses
      }
      throw new Error(message);
    }
    const blob = await res.blob();
    const disposition = res.headers.get("Content-Disposition") ?? "";
    const match = disposition.match(/filename="([^"]+)"/);
    const filename = match?.[1] ?? "job_applications_dossier_report.pdf";
    const objectUrl = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = objectUrl;
    link.download = filename;
    document.body.appendChild(link);
    link.click();
    link.remove();
    window.setTimeout(() => URL.revokeObjectURL(objectUrl), 1000);
  },
};
