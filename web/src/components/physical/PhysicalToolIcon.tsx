const PATHS = {
  setup: "M4 7h16M4 17h16M9 4v6m6 4v6",
  flows: "M4 5h6v5H4zM14 14h6v5h-6zM7 10v6h7",
  history: "M3 12a9 9 0 1 0 3-7L3 8m0-5v5h5m4-1v5l3 2",
  experiments: "M9 3h6m-5 0v7l-5 8a2 2 0 0 0 2 3h10a2 2 0 0 0 2-3l-5-8V3M8 15h8",
  layers: "m3 8 9-5 9 5-9 5-9-5zm0 4 9 5 9-5m-18 4 9 5 9-5",
  inspect: "M12 3v4m0 10v4M3 12h4m10 0h4m-9-7a7 7 0 1 0 0 14 7 7 0 0 0 0-14z",
  ai: "m12 3 2.2 6.8L21 12l-6.8 2.2L12 21l-2.2-6.8L3 12l6.8-2.2L12 3z",
  fullscreen: "M9 3H3v6m12-6h6v6M3 15v6h6m12-6v6h-6",
  exitFullscreen: "M9 3v6H3m18 0h-6V3M3 15h6v6m6 0v-6h6",
} as const;

export function PhysicalToolIcon({ tool }: { tool: keyof typeof PATHS }) {
  return <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor"
    strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d={PATHS[tool]} /></svg>;
}
