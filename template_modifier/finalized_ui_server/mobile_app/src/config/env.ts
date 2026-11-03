/**
 * Environment configuration helper.
 * Reads API_BASE_URL from process.env (or .env bundler),
 * configured according to hostname 'bilal1-job-scraper-2.taile80bab.ts.net'
 */

declare const process: any;
const static_base = 'https://bilal1-job-scraper-2-1';
const getEnvBaseUrl = (): string | null => {
  try {
    console.log("Start")
    if (typeof process !== 'undefined' && process.env) {
      console.log("Start1")
      console.log(process.env)
      if (process.env.API_BASE_URL && typeof process.env.API_BASE_URL === 'string') {
        const val = process.env.API_BASE_URL.trim();
        if (val.length > 0) return val;
      }
      if (process.env.REACT_APP_API_BASE_URL && typeof process.env.REACT_APP_API_BASE_URL === 'string') {
        const val = process.env.REACT_APP_API_BASE_URL.trim();
        if (val.length > 0) return val;
      }
      if (process.env.EXPO_PUBLIC_API_URL && typeof process.env.EXPO_PUBLIC_API_URL === 'string') {
        const val = process.env.EXPO_PUBLIC_API_URL.trim();
        if (val.length > 0) return val;
      }
    }
  } catch (e) {
    // ignore
    // throw e
    return static_base
  }
  return static_base
};

export const ENV_CONFIG = {
  TAILSCALE_HOSTNAME: getEnvBaseUrl() + '.taile80bab.ts.net',
  TAILSCALE_FUNNEL_URL: getEnvBaseUrl() + '.taile80bab.ts.net',
  DETECTED_API_BASE_URL: getEnvBaseUrl() + '.taile80bab.ts.net',
  DEFAULT_FALLBACK_URL: getEnvBaseUrl() + '.taile80bab.ts.net',
};
