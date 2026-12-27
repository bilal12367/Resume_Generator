import { useEffect, useState } from "react";
import { Cpu, FileSpreadsheet, Search, Settings, UserCog, Volume2, VolumeX } from "lucide-react";
import { api } from "./api/client";
import { FloatingQueueDrawer } from "./components/FloatingQueueDrawer";
import { ProcessJobsPage } from "./components/ProcessJobsPage";
import { SearchJobsPage } from "./components/SearchJobsPage";
import { UserDataManager } from "./components/UserDataManager";
import type { JobCard, NavTab, UserProfileRecord } from "./types";
import {
  loadSavedSoundEnabled,
  loadSavedTheme,
  saveSoundPreference,
  saveThemePreference,
  type AppTheme,
} from "./utils/preferences";

export function App() {
  const [activeTab, setActiveTab] = useState<NavTab>("search");
  const [profiles, setProfiles] = useState<UserProfileRecord[]>([]);
  const [selectedProfileName, setSelectedProfileName] = useState("");
  const [queuedJobs, setQueuedJobs] = useState<JobCard[]>([]);
  const [theme, setTheme] = useState<AppTheme>(() => loadSavedTheme());
  const [soundEnabled, setSoundEnabled] = useState<boolean>(() => loadSavedSoundEnabled());

  useEffect(() => {
    saveThemePreference(theme);
  }, [theme]);

  useEffect(() => {
    saveSoundPreference(soundEnabled);
  }, [soundEnabled]);

  async function refreshProfiles() {
    try {
      const list = await api.listUserProfiles();
      setProfiles(list);
      if (list.length > 0 && !list.some((p) => p.profile_name === selectedProfileName)) {
        setSelectedProfileName(list[0].profile_name);
      }
    } catch {
      // Backend might be offline initially
    }
  }

  useEffect(() => {
    void refreshProfiles();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  function toggleQueueJob(job: JobCard) {
    setQueuedJobs((prev) =>
      prev.some((j) => j.job_id === job.job_id)
        ? prev.filter((j) => j.job_id !== job.job_id)
        : [...prev, job]
    );
  }

  function addJobCard(job: JobCard) {
    setQueuedJobs((prev) =>
      prev.some((j) => j.job_id === job.job_id) ? prev : [...prev, job]
    );
  }

  function addJobId(jobId: string) {
    addJobCard({ job_id: jobId, title: "", company_name: "", location: "" });
  }

  function removeJobId(jobId: string) {
    setQueuedJobs((prev) => prev.filter((j) => j.job_id !== jobId));
  }

  return (
    <div className="app-shell" data-theme={theme}>
      <nav className="sidebar" aria-label="Primary navigation">
        <div className="brand">
          <div className="brand-icon">
            <FileSpreadsheet size={18} />
          </div>
          <div>
            <div className="brand-title">ATS Resume Studio</div>
            <div className="brand-sub">LangGraph Pipeline UI</div>
          </div>
        </div>

        <div className="nav-list">
          <button
            type="button"
            className={`nav-item ${activeTab === "search" ? "active" : ""}`}
            onClick={() => setActiveTab("search")}
          >
            <span className="nav-item-left">
              <Search size={17} />
              <span>Search Jobs</span>
            </span>
          </button>

          <button
            type="button"
            className={`nav-item ${activeTab === "process" ? "active" : ""}`}
            onClick={() => setActiveTab("process")}
          >
            <span className="nav-item-left">
              <Cpu size={17} />
              <span>Process Jobs</span>
            </span>
            {queuedJobs.length > 0 && <span className="nav-badge">{queuedJobs.length}</span>}
          </button>

          <button
            type="button"
            className={`nav-item ${activeTab === "user-data" ? "active" : ""}`}
            onClick={() => setActiveTab("user-data")}
          >
            <span className="nav-item-left">
              <UserCog size={17} />
              <span>User Data Management</span>
            </span>
            {profiles.length > 0 && <span className="nav-badge">{profiles.length}</span>}
          </button>
        </div>

        <div className="sidebar-settings" aria-label="Appearance settings">
          <div className="sidebar-settings-title">
            <Settings size={13} />
            <span>Settings</span>
          </div>

          <div className="setting-row">
            <span className="setting-label">
              {theme === "resident-evil" ? "Resident Evil Style" : "Modern Clean Style"}
            </span>
            <button
              type="button"
              role="switch"
              aria-checked={theme === "resident-evil"}
              aria-label="Toggle Resident Evil visual style"
              className={`switch-control ${theme === "resident-evil" ? "on" : ""}`}
              onClick={() =>
                setTheme((prev) => (prev === "resident-evil" ? "modern" : "resident-evil"))
              }
            >
              <span className="switch-thumb" />
            </button>
          </div>

          <div className="setting-row">
            <span className="setting-label" style={{ display: "inline-flex", alignItems: "center", gap: 5 }}>
              {soundEnabled ? <Volume2 size={13} /> : <VolumeX size={13} />}
              Page Sound
            </span>
            <button
              type="button"
              role="switch"
              aria-checked={soundEnabled}
              aria-label="Toggle page sound effects"
              className={`switch-control ${soundEnabled ? "on" : ""}`}
              onClick={() => setSoundEnabled((prev) => !prev)}
            >
              <span className="switch-thumb" />
            </button>
          </div>
        </div>
      </nav>

      <main className="main-content">
        {activeTab === "search" && (
          <SearchJobsPage
            queuedJobs={queuedJobs}
            onToggleQueue={toggleQueueJob}
            onAddManualJob={addJobCard}
          />
        )}

        {activeTab === "process" && (
          <ProcessJobsPage
            profiles={profiles}
            onRefreshProfiles={refreshProfiles}
            selectedProfileName={selectedProfileName}
            onSelectProfileName={setSelectedProfileName}
            queuedJobs={queuedJobs}
            onAddJobId={addJobId}
            onAddJobCard={addJobCard}
            onRemoveJobId={removeJobId}
          />
        )}

        {activeTab === "user-data" && (
          <UserDataManager
            profiles={profiles}
            onRefreshProfiles={refreshProfiles}
            selectedProfileName={selectedProfileName}
            onSelectProfile={setSelectedProfileName}
          />
        )}
      </main>

      {activeTab !== "process" && (
        <FloatingQueueDrawer
          queuedJobs={queuedJobs}
          onRemoveJob={removeJobId}
          onClear={() => setQueuedJobs([])}
          onProceedToProcess={() => setActiveTab("process")}
        />
      )}
    </div>
  );
}

export default App;
