import { useEffect, useState } from "react";
import { FileJson, Plus, Save, Sparkles, Trash2 } from "lucide-react";
import { api } from "../api/client";
import {
  createEmptyResumeData,
  type EducationItem,
  type ExperienceItem,
  type ProjectItem,
  type ResumeDataJson,
  type SkillCategory,
  type UserProfileRecord,
} from "../types";

interface UserDataManagerProps {
  profiles: UserProfileRecord[];
  onRefreshProfiles: () => Promise<void>;
  selectedProfileName?: string;
  onSelectProfile?: (profileName: string) => void;
  compactHeader?: boolean;
}

export function UserDataManager({
  profiles,
  onRefreshProfiles,
  selectedProfileName,
  onSelectProfile,
  compactHeader = false,
}: UserDataManagerProps) {
  const [editingOriginalName, setEditingOriginalName] = useState<string | null>(null);
  const [profileName, setProfileName] = useState("");
  const [formData, setFormData] = useState<ResumeDataJson>(createEmptyResumeData());
  const [jsonMode, setJsonMode] = useState(false);
  const [rawJsonText, setRawJsonText] = useState("");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  useEffect(() => {
    if (profiles.length > 0 && editingOriginalName === null && !profileName) {
      const target =
        profiles.find((p) => p.profile_name === selectedProfileName) ?? profiles[0];
      loadIntoEditor(target);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [profiles]);

  function loadIntoEditor(profile: UserProfileRecord) {
    setEditingOriginalName(profile.profile_name);
    setProfileName(profile.profile_name);
    const normalized: ResumeDataJson = {
      ...createEmptyResumeData(),
      ...profile.data,
      personal_details: {
        ...createEmptyResumeData().personal_details,
        ...(profile.data?.personal_details ?? {}),
      },
      cover_letter: {
        ...createEmptyResumeData().cover_letter,
        ...(profile.data?.cover_letter ?? {}),
      },
      experience: profile.data?.experience ?? [],
      projects: profile.data?.projects ?? [],
      skills: profile.data?.skills ?? [],
      education: profile.data?.education ?? [],
      certifications: profile.data?.certifications ?? [],
    };
    setFormData(normalized);
    setRawJsonText(JSON.stringify(normalized, null, 2));
    setError(null);
    setNotice(null);
  }

  function startNewProfile() {
    setEditingOriginalName(null);
    setProfileName("");
    const empty = createEmptyResumeData();
    setFormData(empty);
    setRawJsonText(JSON.stringify(empty, null, 2));
    setError(null);
    setNotice(null);
  }

  async function handleLoadSample() {
    setError(null);
    try {
      const sample = await api.getSampleTemplate();
      setFormData(sample);
      setRawJsonText(JSON.stringify(sample, null, 2));
      if (!profileName) {
        setProfileName(`profile_${Date.now().toString().slice(-4)}`);
      }
      setNotice("Loaded template structure from bilal_resume_data_ai.json.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load sample template");
    }
  }

  function toggleJsonMode() {
    setError(null);
    if (!jsonMode) {
      setRawJsonText(JSON.stringify(formData, null, 2));
      setJsonMode(true);
    } else {
      try {
        const parsed = JSON.parse(rawJsonText) as ResumeDataJson;
        setFormData(parsed);
        setJsonMode(false);
      } catch (err) {
        setError(`Invalid JSON: ${err instanceof Error ? err.message : "Parse error"}`);
      }
    }
  }

  async function handleSave() {
    setError(null);
    setNotice(null);
    const trimmedName = profileName.trim();
    if (!trimmedName) {
      setError("Please enter a unique profile name.");
      return;
    }

    let payloadData = formData;
    if (jsonMode) {
      try {
        payloadData = JSON.parse(rawJsonText) as ResumeDataJson;
        setFormData(payloadData);
      } catch (err) {
        setError(`Invalid JSON: ${err instanceof Error ? err.message : "Parse error"}`);
        return;
      }
    }

    setSaving(true);
    try {
      let saved: UserProfileRecord;
      if (editingOriginalName === null) {
        saved = await api.createUserProfile(trimmedName, payloadData);
        setNotice(`Created profile '${saved.profile_name}'.`);
      } else {
        saved = await api.updateUserProfile(
          editingOriginalName,
          payloadData,
          trimmedName !== editingOriginalName ? trimmedName : undefined
        );
        setNotice(`Updated profile '${saved.profile_name}'.`);
      }
      setEditingOriginalName(saved.profile_name);
      setProfileName(saved.profile_name);
      await onRefreshProfiles();
      onSelectProfile?.(saved.profile_name);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to save profile");
    } finally {
      setSaving(false);
    }
  }

  async function handleDelete(targetName: string) {
    setError(null);
    setNotice(null);
    try {
      await api.deleteUserProfile(targetName);
      if (editingOriginalName === targetName) {
        startNewProfile();
      }
      await onRefreshProfiles();
      setNotice(`Deleted profile '${targetName}'.`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to delete profile");
    }
  }

  const updateExperience = (idx: number, patch: Partial<ExperienceItem>) => {
    setFormData((prev) => ({
      ...prev,
      experience: prev.experience.map((item, i) => (i === idx ? { ...item, ...patch } : item)),
    }));
  };

  const updateProject = (idx: number, patch: Partial<ProjectItem>) => {
    setFormData((prev) => ({
      ...prev,
      projects: prev.projects.map((item, i) => (i === idx ? { ...item, ...patch } : item)),
    }));
  };

  const updateSkill = (idx: number, patch: Partial<SkillCategory>) => {
    setFormData((prev) => ({
      ...prev,
      skills: prev.skills.map((item, i) => (i === idx ? { ...item, ...patch } : item)),
    }));
  };

  const updateEducation = (idx: number, patch: Partial<EducationItem>) => {
    setFormData((prev) => ({
      ...prev,
      education: prev.education.map((item, i) => (i === idx ? { ...item, ...patch } : item)),
    }));
  };

  return (
    <div>
      {!compactHeader && (
        <div className="page-header">
          <div>
            <h1>User Data Management</h1>
            <p>Create, edit, or delete resume profiles stored in SQLite (matching bilal_resume_data_ai.json).</p>
          </div>
          <div className="row-actions">
            <button type="button" className="btn" onClick={handleLoadSample}>
              <Sparkles size={15} /> Load Sample Data
            </button>
            <button type="button" className="btn btn-primary" onClick={startNewProfile}>
              <Plus size={15} /> New Profile
            </button>
          </div>
        </div>
      )}

      {error && (
        <div className="alert alert-error">
          <span>{error}</span>
          <button type="button" className="btn btn-sm" onClick={() => setError(null)}>
            Dismiss
          </button>
        </div>
      )}
      {notice && (
        <div className="alert alert-success">
          <span>{notice}</span>
          <button type="button" className="btn btn-sm" onClick={() => setNotice(null)}>
            Dismiss
          </button>
        </div>
      )}

      <div className="split-layout">
        <div className="card">
          <div className="card-title">
            <span>Saved Profiles ({profiles.length})</span>
            <button type="button" className="btn btn-sm btn-primary" onClick={startNewProfile}>
              <Plus size={14} /> New
            </button>
          </div>
          {profiles.length === 0 ? (
            <p className="profile-meta">No profiles yet. Click New or Load Sample Data to create one.</p>
          ) : (
            profiles.map((p) => (
              <div
                key={p.profile_name}
                className={`profile-item ${editingOriginalName === p.profile_name ? "selected" : ""}`}
                onClick={() => loadIntoEditor(p)}
              >
                <div>
                  <div className="profile-name">{p.profile_name}</div>
                  <div className="profile-meta">
                    {p.name || "Unnamed"} {p.title ? `· ${p.title}` : ""}
                  </div>
                </div>
                <div className="row-actions" onClick={(e) => e.stopPropagation()}>
                  {onSelectProfile && (
                    <button
                      type="button"
                      className="btn btn-sm btn-success"
                      onClick={() => onSelectProfile(p.profile_name)}
                    >
                      Use
                    </button>
                  )}
                  <button
                    type="button"
                    className="btn btn-sm btn-danger"
                    title="Delete profile"
                    onClick={() => handleDelete(p.profile_name)}
                  >
                    <Trash2 size={13} />
                  </button>
                </div>
              </div>
            ))
          )}
        </div>

        <div className="card">
          <div className="card-title">
            <span>
              {editingOriginalName
                ? `Editing Profile: ${editingOriginalName}`
                : "Create New User Profile"}
            </span>
            <div className="row-actions">
              <button type="button" className="btn btn-sm" onClick={handleLoadSample}>
                <Sparkles size={14} /> Fill Sample
              </button>
              <button type="button" className="btn btn-sm" onClick={toggleJsonMode}>
                <FileJson size={14} /> {jsonMode ? "Form Editor" : "Raw JSON"}
              </button>
              <button type="button" className="btn btn-primary" disabled={saving} onClick={handleSave}>
                <Save size={15} /> {saving ? "Saving..." : editingOriginalName ? "Save Changes" : "Create Profile"}
              </button>
            </div>
          </div>

          <div className="field" style={{ marginBottom: 16 }}>
            <label>Unique Profile Name *</label>
            <input
              className="input"
              placeholder="e.g. bilal_ai_resume_2026"
              value={profileName}
              onChange={(e) => setProfileName(e.target.value)}
            />
          </div>

          {jsonMode ? (
            <div className="field">
              <label>Resume JSON Payload</label>
              <textarea
                className="textarea"
                style={{ minHeight: 460, fontFamily: "monospace", fontSize: 12.5 }}
                value={rawJsonText}
                onChange={(e) => setRawJsonText(e.target.value)}
              />
            </div>
          ) : (
            <div style={{ display: "flex", flexDirection: "column", gap: 18 }}>
              <section className="subcard">
                <h3 style={{ margin: "0 0 10px", fontSize: 14 }}>Personal Details</h3>
                <div className="grid-2">
                  {(
                    [
                      ["name", "Full Name"],
                      ["title", "Professional Title"],
                      ["location", "Location"],
                      ["phone", "Phone"],
                      ["email", "Email"],
                      ["linkedin", "LinkedIn URL"],
                      ["github", "GitHub URL"],
                    ] as const
                  ).map(([key, label]) => (
                    <div className="field" key={key}>
                      <label>{label}</label>
                      <input
                        className="input"
                        value={formData.personal_details[key] ?? ""}
                        onChange={(e) =>
                          setFormData((prev) => ({
                            ...prev,
                            personal_details: { ...prev.personal_details, [key]: e.target.value },
                          }))
                        }
                      />
                    </div>
                  ))}
                </div>
              </section>

              <section className="subcard">
                <h3 style={{ margin: "0 0 10px", fontSize: 14 }}>Cover Letter / Summary</h3>
                <div className="field" style={{ marginBottom: 10 }}>
                  <label>Salutation</label>
                  <input
                    className="input"
                    value={formData.cover_letter.salutation}
                    onChange={(e) =>
                      setFormData((prev) => ({
                        ...prev,
                        cover_letter: { ...prev.cover_letter, salutation: e.target.value },
                      }))
                    }
                  />
                </div>
                <div className="field">
                  <label>Objective / Career Summary</label>
                  <textarea
                    className="textarea"
                    value={formData.cover_letter.objective}
                    onChange={(e) =>
                      setFormData((prev) => ({
                        ...prev,
                        cover_letter: { ...prev.cover_letter, objective: e.target.value },
                      }))
                    }
                  />
                </div>
              </section>

              <section className="subcard">
                <div className="card-title" style={{ marginBottom: 10 }}>
                  <span>Experience ({formData.experience.length})</span>
                  <button
                    type="button"
                    className="btn btn-sm"
                    onClick={() =>
                      setFormData((prev) => ({
                        ...prev,
                        experience: [
                          ...prev.experience,
                          { role: "", company: "", location: "", dates: "", highlights: [""] },
                        ],
                      }))
                    }
                  >
                    <Plus size={13} /> Add Role
                  </button>
                </div>
                {formData.experience.map((exp, idx) => (
                  <div className="card" key={idx} style={{ padding: 12 }}>
                    <div className="row-actions" style={{ justifyContent: "space-between", marginBottom: 8 }}>
                      <strong>Role #{idx + 1}</strong>
                      <button
                        type="button"
                        className="btn btn-sm btn-danger"
                        onClick={() =>
                          setFormData((prev) => ({
                            ...prev,
                            experience: prev.experience.filter((_, i) => i !== idx),
                          }))
                        }
                      >
                        <Trash2 size={13} /> Remove
                      </button>
                    </div>
                    <div className="grid-2" style={{ marginBottom: 8 }}>
                      <div className="field">
                        <label>Role</label>
                        <input
                          className="input"
                          value={exp.role}
                          onChange={(e) => updateExperience(idx, { role: e.target.value })}
                        />
                      </div>
                      <div className="field">
                        <label>Company</label>
                        <input
                          className="input"
                          value={exp.company}
                          onChange={(e) => updateExperience(idx, { company: e.target.value })}
                        />
                      </div>
                      <div className="field">
                        <label>Location</label>
                        <input
                          className="input"
                          value={exp.location}
                          onChange={(e) => updateExperience(idx, { location: e.target.value })}
                        />
                      </div>
                      <div className="field">
                        <label>Dates</label>
                        <input
                          className="input"
                          value={exp.dates}
                          onChange={(e) => updateExperience(idx, { dates: e.target.value })}
                        />
                      </div>
                    </div>
                    <div className="field">
                      <label>Highlights (one bullet per line)</label>
                      <textarea
                        className="textarea"
                        value={exp.highlights.join("\n")}
                        onChange={(e) =>
                          updateExperience(idx, {
                            highlights: e.target.value.split("\n"),
                          })
                        }
                      />
                    </div>
                  </div>
                ))}
              </section>

              <section className="subcard">
                <div className="card-title" style={{ marginBottom: 10 }}>
                  <span>Projects ({formData.projects.length})</span>
                  <button
                    type="button"
                    className="btn btn-sm"
                    onClick={() =>
                      setFormData((prev) => ({
                        ...prev,
                        projects: [...prev.projects, { name: "", tech_stack: "", highlights: [""] }],
                      }))
                    }
                  >
                    <Plus size={13} /> Add Project
                  </button>
                </div>
                {formData.projects.map((proj, idx) => (
                  <div className="card" key={idx} style={{ padding: 12 }}>
                    <div className="row-actions" style={{ justifyContent: "space-between", marginBottom: 8 }}>
                      <strong>Project #{idx + 1}</strong>
                      <button
                        type="button"
                        className="btn btn-sm btn-danger"
                        onClick={() =>
                          setFormData((prev) => ({
                            ...prev,
                            projects: prev.projects.filter((_, i) => i !== idx),
                          }))
                        }
                      >
                        <Trash2 size={13} /> Remove
                      </button>
                    </div>
                    <div className="grid-2" style={{ marginBottom: 8 }}>
                      <div className="field">
                        <label>Project Name</label>
                        <input
                          className="input"
                          value={proj.name}
                          onChange={(e) => updateProject(idx, { name: e.target.value })}
                        />
                      </div>
                      <div className="field">
                        <label>Tech Stack</label>
                        <input
                          className="input"
                          value={proj.tech_stack}
                          onChange={(e) => updateProject(idx, { tech_stack: e.target.value })}
                        />
                      </div>
                    </div>
                    <div className="field">
                      <label>Highlights (one bullet per line)</label>
                      <textarea
                        className="textarea"
                        value={proj.highlights.join("\n")}
                        onChange={(e) =>
                          updateProject(idx, { highlights: e.target.value.split("\n") })
                        }
                      />
                    </div>
                  </div>
                ))}
              </section>

              <section className="subcard">
                <div className="card-title" style={{ marginBottom: 10 }}>
                  <span>Skills ({formData.skills.length})</span>
                  <button
                    type="button"
                    className="btn btn-sm"
                    onClick={() =>
                      setFormData((prev) => ({
                        ...prev,
                        skills: [...prev.skills, { category: "", items: [] }],
                      }))
                    }
                  >
                    <Plus size={13} /> Add Skill Group
                  </button>
                </div>
                {formData.skills.map((skill, idx) => (
                  <div className="card" key={idx} style={{ padding: 12 }}>
                    <div className="grid-2">
                      <div className="field">
                        <label>Category</label>
                        <input
                          className="input"
                          value={skill.category}
                          onChange={(e) => updateSkill(idx, { category: e.target.value })}
                        />
                      </div>
                      <div className="field">
                        <label>Items (comma-separated)</label>
                        <div className="row-actions" style={{ flexWrap: "nowrap" }}>
                          <input
                            className="input"
                            value={skill.items.join(", ")}
                            onChange={(e) =>
                              updateSkill(idx, {
                                items: e.target.value
                                  .split(",")
                                  .map((s) => s.trim())
                                  .filter(Boolean),
                              })
                            }
                          />
                          <button
                            type="button"
                            className="btn btn-sm btn-danger"
                            onClick={() =>
                              setFormData((prev) => ({
                                ...prev,
                                skills: prev.skills.filter((_, i) => i !== idx),
                              }))
                            }
                          >
                            <Trash2 size={13} />
                          </button>
                        </div>
                      </div>
                    </div>
                  </div>
                ))}
              </section>

              <section className="subcard">
                <div className="card-title" style={{ marginBottom: 10 }}>
                  <span>Education ({formData.education.length})</span>
                  <button
                    type="button"
                    className="btn btn-sm"
                    onClick={() =>
                      setFormData((prev) => ({
                        ...prev,
                        education: [...prev.education, { degree: "", institution: "", dates: "" }],
                      }))
                    }
                  >
                    <Plus size={13} /> Add Education
                  </button>
                </div>
                {formData.education.map((edu, idx) => (
                  <div className="card" key={idx} style={{ padding: 12 }}>
                    <div className="grid-3">
                      <div className="field">
                        <label>Degree</label>
                        <input
                          className="input"
                          value={edu.degree}
                          onChange={(e) => updateEducation(idx, { degree: e.target.value })}
                        />
                      </div>
                      <div className="field">
                        <label>Institution</label>
                        <input
                          className="input"
                          value={edu.institution}
                          onChange={(e) => updateEducation(idx, { institution: e.target.value })}
                        />
                      </div>
                      <div className="field">
                        <label>Dates</label>
                        <div className="row-actions" style={{ flexWrap: "nowrap" }}>
                          <input
                            className="input"
                            value={edu.dates}
                            onChange={(e) => updateEducation(idx, { dates: e.target.value })}
                          />
                          <button
                            type="button"
                            className="btn btn-sm btn-danger"
                            onClick={() =>
                              setFormData((prev) => ({
                                ...prev,
                                education: prev.education.filter((_, i) => i !== idx),
                              }))
                            }
                          >
                            <Trash2 size={13} />
                          </button>
                        </div>
                      </div>
                    </div>
                  </div>
                ))}
              </section>

              <section className="subcard">
                <div className="field">
                  <label>Certifications (one per line)</label>
                  <textarea
                    className="textarea"
                    placeholder="AWS Certified Solutions Architect"
                    value={formData.certifications.join("\n")}
                    onChange={(e) =>
                      setFormData((prev) => ({
                        ...prev,
                        certifications: e.target.value.split("\n").filter((x) => x.trim().length > 0),
                      }))
                    }
                  />
                </div>
              </section>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
