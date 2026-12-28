import { useState, type FormEvent } from "react";
import { FileSpreadsheet, Loader2, Lock, LogIn, UserPlus } from "lucide-react";
import { api } from "../api/client";
import type { AuthUser } from "../types";
import type { AppTheme } from "../utils/preferences";

interface AuthGateProps {
  theme: AppTheme;
  onAuthenticated: (user: AuthUser) => void;
}

export function AuthGate({ theme, onAuthenticated }: AuthGateProps) {
  const [mode, setMode] = useState<"login" | "register">("login");
  const [email, setEmail] = useState("");
  const [displayName, setDisplayName] = useState("");
  const [password, setPassword] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function handleSubmit(e: FormEvent) {
    e.preventDefault();
    setError(null);
    setSubmitting(true);
    try {
      const res =
        mode === "login"
          ? await api.login(email, password)
          : await api.register(email, password, displayName);
      onAuthenticated(res.user);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Authentication failed");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div className="auth-screen" data-theme={theme}>
      <div className="card auth-card">
        <div className="auth-header">
          <div className="brand-icon">
            <FileSpreadsheet size={18} />
          </div>
          <div>
            <h1 className="auth-title">ATS Resume Studio</h1>
            <p className="auth-subtitle">
              {mode === "login"
                ? "Sign in to access your profiles and job history"
                : "Create an account with isolated profiles and job history"}
            </p>
          </div>
        </div>

        <div className="auth-tabs" role="tablist">
          <button
            type="button"
            role="tab"
            aria-selected={mode === "login"}
            className={`auth-tab ${mode === "login" ? "active" : ""}`}
            onClick={() => {
              setMode("login");
              setError(null);
            }}
          >
            <LogIn size={14} />
            <span>Sign In</span>
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={mode === "register"}
            className={`auth-tab ${mode === "register" ? "active" : ""}`}
            onClick={() => {
              setMode("register");
              setError(null);
            }}
          >
            <UserPlus size={14} />
            <span>Create Account</span>
          </button>
        </div>

        <form onSubmit={handleSubmit} className="auth-form">
          {mode === "register" && (
            <label className="auth-field">
              <span>Display Name</span>
              <input
                type="text"
                placeholder="e.g. Bilal"
                value={displayName}
                onChange={(e) => setDisplayName(e.target.value)}
                autoComplete="name"
              />
            </label>
          )}

          <label className="auth-field">
            <span>Email</span>
            <input
              type="email"
              required
              placeholder="you@example.com"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              autoComplete="email"
            />
          </label>

          <label className="auth-field">
            <span>Password</span>
            <input
              type="password"
              required
              minLength={6}
              placeholder={mode === "register" ? "At least 6 characters" : "Enter password"}
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              autoComplete={mode === "login" ? "current-password" : "new-password"}
            />
          </label>

          {error && <div className="auth-error">{error}</div>}

          <button type="submit" className="btn btn-primary auth-submit" disabled={submitting}>
            {submitting ? <Loader2 size={15} className="spin" /> : <Lock size={15} />}
            <span>{mode === "login" ? "Sign In" : "Create Account"}</span>
          </button>
        </form>
      </div>
    </div>
  );
}
