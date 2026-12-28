export interface PersonalDetails {
  name: string;
  title: string;
  location: string;
  phone: string;
  email: string;
  linkedin: string;
  github: string;
}

export interface CoverLetter {
  salutation: string;
  objective: string;
}

export interface ExperienceItem {
  role: string;
  company: string;
  location: string;
  dates: string;
  highlights: string[];
}

export interface ProjectItem {
  name: string;
  tech_stack: string;
  highlights: string[];
}

export interface SkillCategory {
  category: string;
  items: string[];
}

export interface EducationItem {
  degree: string;
  institution: string;
  dates: string;
}

export interface ResumeDataJson {
  personal_details: PersonalDetails;
  cover_letter: CoverLetter;
  experience: ExperienceItem[];
  projects: ProjectItem[];
  skills: SkillCategory[];
  education: EducationItem[];
  certifications: string[];
}

export interface UserProfileRecord {
  profile_name: string;
  name: string;
  title: string;
  email: string;
  updated_at: string;
  data: ResumeDataJson;
}

export interface JobCard {
  job_id: string;
  title: string;
  company_name: string;
  location: string;
  posted_date?: string;
  posted_time?: string;
  job_url?: string;
}

export interface JobSummaryData {
  job_id?: string;
  experience?: number[] | null;
  primary_technologies_skills?: string[];
  preferred_skills?: string[];
  short_description?: string;
  location?: string | null;
  wfo_type?: string;
}

export interface JobDescriptionDetail extends JobCard {
  num_applicants?: string;
  seniority_level?: string;
  employment_type?: string;
  job_function?: string;
  industries?: string;
  minimal_description?: string;
  raw_description: string;
  skills_required?: string[];
  job_summary?: JobSummaryData | null;
  cached?: boolean;
}

export interface JobHistoryItem {
  job_id: string;
  title: string;
  company_name: string;
  location: string;
  job_url?: string;
  has_description: boolean;
  has_summary: boolean;
  ats_count: number;
  pdf_count: number;
  applied: boolean;
  profiles: string[];
  updated_at: string;
}

export interface AtsRecordItem {
  id: string;
  job_id: string;
  user_id: string;
  ats_json: Record<string, unknown>;
  created_at: string;
}

export interface JobFullDetails {
  job: JobDescriptionDetail;
  job_summary: JobSummaryData | null;
  applied: boolean;
  ats_records: AtsRecordItem[];
  pdfs: PdfMetadataItem[];
}

export interface PdfMetadataItem {
  id: string;
  job_id: string;
  user_id: string;
  ats_record_id: string;
  template_name: string;
  file_name: string;
  pdf_path: string;
  job_url?: string;
  created_at: string;
}

export interface WorkflowJobStatus {
  job_id: string;
  title: string;
  company_name: string;
  job_url?: string;
  stage:
    | "queued"
    | "fetching_jd"
    | "fetched"
    | "awaiting_hitl"
    | "llm_summarizer"
    | "ats_generation"
    | "resume_generator"
    | "completed"
    | "skipped"
    | "failed";
  label: string;
  error: string | null;
  ats_record_id: string | null;
  pdfs: PdfMetadataItem[];
  updated_at: string;
}

export interface HitlCandidate {
  job_id: string;
  title: string;
  raw_description: string;
}

export interface WorkflowRun {
  run_id: string;
  thread_id: string;
  profile_name: string;
  job_ids: string[];
  auto_confirm_hitl: boolean;
  status: string;
  created_at: string;
  updated_at: string;
  hitl_candidates: HitlCandidate[];
  errors: Array<{ job_id?: string; node?: string; error?: string }>;
  jobs: WorkflowJobStatus[];
}

export interface AuthUser {
  id: string;
  email: string;
  display_name: string;
  created_at: string;
}

export type NavTab = "search" | "process" | "user-data";

export function getLinkedInJobUrl(jobId: string, jobUrl?: string): string | null {
  const trimmed = jobUrl?.trim();
  if (trimmed) return trimmed;
  if (/^\d+$/.test(jobId)) {
    return `https://www.linkedin.com/jobs/view/${encodeURIComponent(jobId)}/`;
  }
  return null;
}

export function createEmptyResumeData(): ResumeDataJson {
  return {
    personal_details: {
      name: "",
      title: "",
      location: "",
      phone: "",
      email: "",
      linkedin: "",
      github: "",
    },
    cover_letter: {
      salutation: "Dear Hiring Manager,",
      objective: "",
    },
    experience: [],
    projects: [],
    skills: [],
    education: [],
    certifications: [],
  };
}
