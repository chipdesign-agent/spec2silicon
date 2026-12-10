import { NavLink } from "react-router-dom";

const TABS = [
  { to: "/settings/profiles", label: "Simulators" },
  { to: "/settings/providers", label: "EDA Tools" },
  { to: "/settings/identity", label: "Login / SSO" },
  { to: "/settings/access", label: "Access Control" },
  { to: "/settings/model", label: "AI Models" },
];

export function SettingsTabs() {
  return <nav aria-label="Settings sections" className="settings-tabs row wrap">
    {TABS.map((tab) => <NavLink key={tab.to} to={tab.to} className={({ isActive }) => isActive ? "button button-primary" : "button"}>{tab.label}</NavLink>)}
  </nav>;
}
