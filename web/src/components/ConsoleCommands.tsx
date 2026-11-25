/** 控制台与画布复用同一个命令面板及根节点主题；只保存非敏感的主题偏好。 */
import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { CommandPalette, type PaletteCommand } from "./blockdiagram/CommandPalette";

export type ThemePreference = "system" | "light" | "dark";
const THEME_KEY = "cda.theme";
const THEME_EVENT = "cda-theme-change";

export function readThemePreference(): ThemePreference {
  try {
    const saved = localStorage.getItem(THEME_KEY);
    if (saved === "light" || saved === "dark") return saved;
  } catch { /* 浏览器禁用存储时仍可跟随系统。 */ }
  return "system";
}

export function applyTheme(preference: ThemePreference): void {
  if (preference === "system") document.documentElement.removeAttribute("data-theme");
  else document.documentElement.dataset.theme = preference;
}

function useTheme() {
  const [preference, setPreference] = useState<ThemePreference>(readThemePreference);
  const [saveError, setSaveError] = useState(false);
  useEffect(() => {
    applyTheme(readThemePreference());
    const changed = (event: Event) => {
      const next = (event as CustomEvent<ThemePreference>).detail;
      setPreference(next);
    };
    const stored = (event: StorageEvent) => {
      if (event.key !== THEME_KEY && event.key !== null) return;
      const next = readThemePreference();
      applyTheme(next);
      setPreference(next);
    };
    window.addEventListener(THEME_EVENT, changed);
    window.addEventListener("storage", stored);
    return () => {
      window.removeEventListener(THEME_EVENT, changed);
      window.removeEventListener("storage", stored);
    };
  }, []);
  const select = (next: ThemePreference) => {
    applyTheme(next);
    setPreference(next);
    window.dispatchEvent(new CustomEvent(THEME_EVENT, { detail: next }));
    try {
      localStorage.setItem(THEME_KEY, next);
      setSaveError(false);
    } catch { setSaveError(true); }
  };
  return { preference, select, saveError };
}

export function ThemeControl() {
  const theme = useTheme();
  return <label>Theme
    <select aria-label="Theme" value={theme.preference}
      onChange={(event) => theme.select(event.target.value as ThemePreference)}>
      <option value="system">System</option><option value="light">Light</option><option value="dark">Dark</option>
    </select>
    {theme.saveError ? <span role="status">Theme applies to this session; preference could not be saved.</span> : null}
  </label>;
}

export function useConsoleCommands(): PaletteCommand[] {
  const navigate = useNavigate();
  const theme = useTheme();
  return [
    { id: "console-new", label: "New run", keywords: "console create", run: () => navigate("/runs/new") },
    { id: "console-runs", label: "View runs", keywords: "console list", run: () => navigate("/runs") },
    { id: "console-designs", label: "Design catalog", keywords: "console designs", run: () => navigate("/designs") },
    { id: "console-settings", label: "Settings", keywords: "console preferences", run: () => navigate("/settings") },
    ...(["system", "light", "dark"] as const).map((preference) => ({
      id: `theme-${preference}`, label: `Theme: ${preference}`,
      hint: theme.preference === preference ? "Selected" : undefined,
      keywords: "appearance theme", run: () => theme.select(preference),
    })),
  ];
}

export function ConsoleCommands() {
  const [open, setOpen] = useState(false);
  const commands = useConsoleCommands();
  useEffect(() => {
    const keydown = (event: KeyboardEvent) => {
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "k" && !event.altKey) {
        event.preventDefault();
        setOpen(true);
      }
    };
    window.addEventListener("keydown", keydown);
    return () => window.removeEventListener("keydown", keydown);
  }, []);
  return <div className="console-tools">
    <button type="button" onClick={() => setOpen(true)}>Commands <kbd>Ctrl+K</kbd></button>
    <ThemeControl />
    {open ? <CommandPalette commands={commands} onClose={() => setOpen(false)} /> : null}
  </div>;
}
