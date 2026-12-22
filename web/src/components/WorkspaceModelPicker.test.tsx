import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { useState } from "react";
import { MemoryRouter } from "react-router-dom";
import { expect, it, vi } from "vitest";

import type { EnterpriseClient, ModelSelection } from "../api/enterprise";
import { ApiError } from "../api/shared";
import { I18nProvider } from "../i18n/I18nContext";
import { WorkspaceModelPicker, WorkspaceModelProvider } from "./WorkspaceModelPicker";

it("loads options only when opened and preserves the request binding across AI panels", async () => {
  const modelOptions = vi.fn().mockResolvedValue({
    personal: [{ connection_id: "personal-1", display_name: "Code model", model: "model-x", protocol: "openai" }],
    organization: [],
  });
  const onSelect = vi.fn<(selection: ModelSelection) => void>();
  function View() {
    const [show, setShow] = useState(true);
    return <WorkspaceModelProvider client={{ modelOptions } as unknown as EnterpriseClient}
      scope={{ tenant: "local", project: "default", workspace: "dev" }} onSelect={onSelect}>
      <button type="button" onClick={() => setShow(!show)}>Switch panel</button>
      {show ? <WorkspaceModelPicker /> : null}
    </WorkspaceModelProvider>;
  }
  render(<MemoryRouter><I18nProvider initialLang="en"><View /></I18nProvider></MemoryRouter>);
  expect(modelOptions).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "AI model: My default" }));
  expect(await screen.findByRole("button", { name: /Code model/ })).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: /Code model/ }));
  expect(onSelect).toHaveBeenLastCalledWith({ source: "personal", connection_id: "personal-1" });
  fireEvent.click(screen.getByRole("button", { name: "Switch panel" }));
  fireEvent.click(screen.getByRole("button", { name: "Switch panel" }));
  expect(screen.getByRole("button", { name: "AI model: Code model" })).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "AI model: Code model" }));
  fireEvent.click(screen.getByRole("button", { name: "My default model" }));
  expect(onSelect).toHaveBeenLastCalledWith({ source: "personal_default" });
  await waitFor(() => expect(screen.getByRole("button", { name: "AI model: My default" })).toBeTruthy());
});

it("keeps the default available when the model catalogue fails", async () => {
  const onSelect = vi.fn<(selection: ModelSelection) => void>();
  const modelOptions = vi.fn().mockRejectedValue(new Error("unavailable"));
  render(<MemoryRouter><I18nProvider initialLang="en">
    <WorkspaceModelProvider client={{ modelOptions } as unknown as EnterpriseClient}
      scope={{ tenant: "local", project: "default", workspace: "dev" }} onSelect={onSelect}>
      <WorkspaceModelPicker />
    </WorkspaceModelProvider>
  </I18nProvider></MemoryRouter>);
  fireEvent.click(screen.getByRole("button", { name: "AI model: My default" }));
  expect(await screen.findByText("Model list unavailable.")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "My default model" }));
  expect(onSelect).toHaveBeenCalledWith({ source: "personal_default" });
});

it("explains an unconfigured model service without a pointless retry", async () => {
  const modelOptions = vi.fn().mockRejectedValue(new ApiError(404, "HTTP_ERROR", "Not found", null));
  render(<MemoryRouter><I18nProvider initialLang="en">
    <WorkspaceModelProvider client={{ modelOptions } as unknown as EnterpriseClient}
      scope={{ tenant: "local", project: "default", workspace: "dev" }} onSelect={() => undefined}>
      <WorkspaceModelPicker />
    </WorkspaceModelProvider>
  </I18nProvider></MemoryRouter>);
  fireEvent.click(screen.getByRole("button", { name: "AI model: My default" }));
  expect(await screen.findByText("AI models are not configured for this workspace.")).toBeTruthy();
  expect(screen.queryByRole("button", { name: "Retry" })).toBeNull();
  expect(screen.queryByRole("button", { name: "My default model" })).toBeNull();
  expect(screen.getByRole("link", { name: "Manage model connections" })).toBeTruthy();
});
