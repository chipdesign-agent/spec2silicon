import { SettingsTabs } from "../components/SettingsTabs";
import { EnterprisePage } from "./EnterprisePage";

/** Workspace / Access keeps the existing v3 governance panels under the product settings route. */
export function AccessPage() {
  return <div className="stack"><SettingsTabs /><EnterprisePage /></div>;
}
