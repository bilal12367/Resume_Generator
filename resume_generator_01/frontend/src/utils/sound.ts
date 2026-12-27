import { loadSavedSoundEnabled } from "./preferences";

let sharedAudioCtx: AudioContext | null = null;
const lastPlayedByKind: Record<"open" | "close", number> = {
  open: 0,
  close: 0,
};

function getAudioContext(): AudioContext | null {
  if (typeof window === "undefined") return null;
  const Ctor =
    window.AudioContext ||
    (window as unknown as { webkitAudioContext?: typeof AudioContext }).webkitAudioContext;
  if (!Ctor) return null;
  if (!sharedAudioCtx || sharedAudioCtx.state === "closed") {
    sharedAudioCtx = new Ctor();
  }
  return sharedAudioCtx;
}

/**
 * Synthesizes a paper-rustle / page-turn sound using filtered noise.
 * `direction = "open"` sweeps upward like lifting a page; `"close"` sweeps downward like shutting a file.
 */
export function playPageTurnSound(direction: "open" | "close" = "open"): void {
  try {
    if (!loadSavedSoundEnabled()) return;
    const nowMs = Date.now();
    if (nowMs - lastPlayedByKind[direction] < 150) return;
    lastPlayedByKind[direction] = nowMs;

    const ctx = getAudioContext();
    if (!ctx) return;

    const trigger = () => {
      const duration = direction === "open" ? 0.34 : 0.24;
      const sampleRate = ctx.sampleRate;
      const frameCount = Math.floor(sampleRate * duration);
      const buffer = ctx.createBuffer(1, frameCount, sampleRate);
      const data = buffer.getChannelData(0);

      for (let i = 0; i < frameCount; i++) {
        data[i] = Math.random() * 2 - 1;
      }

      const noise = ctx.createBufferSource();
      noise.buffer = buffer;

      const highpass = ctx.createBiquadFilter();
      highpass.type = "highpass";
      highpass.frequency.setValueAtTime(direction === "open" ? 650 : 750, ctx.currentTime);

      const bandpass = ctx.createBiquadFilter();
      bandpass.type = "bandpass";
      bandpass.Q.setValueAtTime(direction === "open" ? 1.15 : 1.35, ctx.currentTime);

      const now = ctx.currentTime;
      const gain = ctx.createGain();
      gain.gain.setValueAtTime(0.001, now);

      if (direction === "open") {
        bandpass.frequency.setValueAtTime(1500, now);
        bandpass.frequency.exponentialRampToValueAtTime(2900, now + 0.14);
        bandpass.frequency.exponentialRampToValueAtTime(1350, now + duration);

        gain.gain.linearRampToValueAtTime(0.11, now + 0.05);
        gain.gain.linearRampToValueAtTime(0.045, now + 0.11);
        gain.gain.linearRampToValueAtTime(0.18, now + 0.18);
        gain.gain.exponentialRampToValueAtTime(0.001, now + duration);
      } else {
        bandpass.frequency.setValueAtTime(2600, now);
        bandpass.frequency.exponentialRampToValueAtTime(1050, now + duration);

        gain.gain.linearRampToValueAtTime(0.16, now + 0.04);
        gain.gain.linearRampToValueAtTime(0.08, now + 0.12);
        gain.gain.exponentialRampToValueAtTime(0.001, now + duration);
      }

      noise.connect(highpass);
      highpass.connect(bandpass);
      bandpass.connect(gain);
      gain.connect(ctx.destination);

      noise.start(now);
      noise.stop(now + duration);
    };

    if (ctx.state === "suspended") {
      void ctx.resume().then(trigger).catch(() => {});
    } else {
      trigger();
    }
  } catch {
    // Ignore audio failures on restricted environments
  }
}
