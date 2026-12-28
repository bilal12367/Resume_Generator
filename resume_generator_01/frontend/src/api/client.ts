import type {
  AtsRecordItem,
  AuthUser,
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

let unauthorizedHandler: (() => void) | null = null;

const API_BASE_URL = (import.meta.env.VITE_API_BASE_URL ?? "").replace(/\/+$/, "");
const API_PREFIX = (() => {
  const raw = (import.meta.env.VITE_API_PREFIX ?? "/api").trim();
  if (!raw) return "/api";
  return `/${raw.replace(/^\/+|\/+$/g, "")}`;
})();

function apiUrl(path: string): string {
  const normalized = path.startsWith("/api/")
    ? `${API_PREFIX}${path.slice(4)}`
    : path === "/api"
      ? API_PREFIX
      : path;
  return `${API_BASE_URL}${normalized}`;
}

export function setUnauthorizedHandler(handler: (() => void) | null): void {
  unauthorizedHandler = handler;
}

async function requestJson<T>(url: string, init?: RequestInit): Promise<T> {
  const res = await fetch(apiUrl(url), {
    credentials: "include",
    headers: {
      "Content-Type": "application/json",
      ...(init?.headers ?? {}),
    },
    ...init,
  });
  if (!res.ok) {
    if (res.status === 401 && !url.startsWith("/api/auth/") && unauthorizedHandler) {
      unauthorizedHandler();
    }
    let message = `Request failed (${res.status})`;
    try {
      const errBody = await res.json();
      if (errBody?.detail) {
        if (typeof errBody.detail === "string") {
          message = errBody.detail;
        } else if (Array.isArray(errBody.detail)) {
          message = errBody.detail
            .map((e: { loc?: unknown[]; msg?: string }) =>
              `${Array.isArray(e.loc) ? e.loc.join(".") : "field"}: ${e.msg ?? "invalid"}`
            )
            .join("; ");
        } else {
          message = JSON.stringify(errBody.detail);
        }
      }
    } catch {
      // Ignore non-JSON error responses
    }
    throw new Error(message);
  }
  return (await res.json()) as T;
}

export const api = {
  getMe(): Promise<{ user: AuthUser }> {
    return requestJson<{ user: AuthUser }>("/api/auth/me");
  },

  login(email: string, password: string): Promise<{ user: AuthUser }> {
    return requestJson<{ user: AuthUser }>("/api/auth/login", {
      method: "POST",
      body: JSON.stringify({ email, password }),
    });
  },

  register(email: string, password: string, display_name: string): Promise<{ user: AuthUser }> {
    return requestJson<{ user: AuthUser }>("/api/auth/register", {
      method: "POST",
      body: JSON.stringify({ email, password, display_name }),
    });
  },

  logout(): Promise<{ ok: boolean }> {
    return requestJson<{ ok: boolean }>("/api/auth/logout", {
      method: "POST",
    });
  },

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

  setJobApplied(
    jobId: string,
    applied: boolean
  ): Promise<{ job_id: string; applied: boolean; status: string }> {
    return requestJson<{ job_id: string; applied: boolean; status: string }>(
      `/api/jobs/${encodeURIComponent(jobId)}/applied`,
      {
        method: "PATCH",
        body: JSON.stringify({ applied }),
      }
    );
  },

  updateAtsJson(
    atsRecordId: string,
    ats_json: Record<string, unknown>,
    regenerate_pdfs = false
  ): Promise<{ ats_record: AtsRecordItem; pdfs: PdfMetadataItem[] | null }> {
    return requestJson<{ ats_record: AtsRecordItem; pdfs: PdfMetadataItem[] | null }>(
      `/api/ats/${encodeURIComponent(atsRecordId)}`,
      {
        method: "PUT",
        body: JSON.stringify({ ats_json, regenerate_pdfs }),
      }
    );
  },

  regenerateAtsPdfs(
    atsRecordId: string
  ): Promise<{ ats_record_id: string; job_id: string; pdfs: PdfMetadataItem[] }> {
    return requestJson<{ ats_record_id: string; job_id: string; pdfs: PdfMetadataItem[] }>(
      `/api/ats/${encodeURIComponent(atsRecordId)}/regenerate-pdfs`,
      { method: "POST" }
    );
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
    return apiUrl(`/api/pdfs/${encodeURIComponent(pdfId)}/download${inline ? "?inline=1" : ""}`);
  },

  historyReportPdfUrl(userId?: string, inline = false): string {
    const params = new URLSearchParams();
    if (userId) params.set("user_id", userId);
    if (inline) params.set("inline", "1");
    const qs = params.toString();
    return apiUrl(`/api/jobs/history/report-pdf${qs ? `?${qs}` : ""}`);
  },

  async downloadHistoryReportPdf(userId?: string): Promise<void> {
    const res = await fetch(this.historyReportPdfUrl(userId, false), {
      credentials: "include",
    });
    if (!res.ok) {
      if (res.status === 401 && unauthorizedHandler) {
        unauthorizedHandler();
      }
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
