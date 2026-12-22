import type { ComponentProps, ReactNode } from "react";

import { useT } from "../../i18n/I18nContext";
import { AssistantDrawer, type AssistantIntent } from "../AssistantDrawer";
import { WorkspaceModelPicker } from "../WorkspaceModelPicker";
import { AiAssistant } from "./AiAssistant";
import { GenerateDiagramPanel } from "./GenerateDiagramPanel";

export function CanvasAssistantDrawer({ intent, onIntent, review, changes, region, onCloseRegion }: {
  intent: AssistantIntent | null;
  onIntent: (intent: AssistantIntent | null) => void;
  review: Omit<ComponentProps<typeof AiAssistant>, "changes" | "opening">;
  changes: Omit<ComponentProps<typeof GenerateDiagramPanel>, "composer">;
  region?: ReactNode;
  onCloseRegion?: () => void;
}) {
  const t = useT();
  return <AssistantDrawer open={intent !== null || Boolean(region)} title={region ? "Selection Copilot" : t("rail.ai")}
    onClose={() => region ? onCloseRegion?.() : onIntent(null)}>
    <div className="assistant-intents">
      <strong>{changes.canvasDesignKey || changes.designId.slice(0, 12)}</strong>
      <WorkspaceModelPicker />
    </div>
    {region ? <div className="assistant-scroll">{region}</div> : null}
    <div hidden={Boolean(region)} style={{ display: region ? "none" : "contents" }}>
      <AiAssistant {...review} key={changes.designId} opening={intent}
        changes={{ ...changes, onApply: candidate => { changes.onApply(candidate); onIntent(null); } }} />
    </div>
  </AssistantDrawer>;
}
