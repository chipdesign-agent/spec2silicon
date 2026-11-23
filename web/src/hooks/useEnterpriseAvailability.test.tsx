/** 企业功能探测：仅 200 可用；无 Provider 时保持既有"可用"行为。 */
import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import {
  EnterpriseAvailabilityProvider,
  probeEnterprise,
  useEnterpriseAvailability,
  type EnterpriseAvailability,
} from "./useEnterpriseAvailability";

function statusResponse(status: number): Response {
  return { status } as Response;
}

function Probe() {
  const value = useEnterpriseAvailability();
  return <span>{value}</span>;
}

function renderAvailability(value: EnterpriseAvailability) {
  return render(
    <EnterpriseAvailabilityProvider value={value}>
      <Probe />
    </EnterpriseAvailabilityProvider>,
  );
}

describe("probeEnterprise", () => {
  it("treats only HTTP 200 as available", async () => {
    await expect(
      probeEnterprise({ fetchImpl: (async () => statusResponse(200)) as unknown as typeof fetch }),
    ).resolves.toBe(true);
    await expect(
      probeEnterprise({ fetchImpl: (async () => statusResponse(503)) as unknown as typeof fetch }),
    ).resolves.toBe(false);
    await expect(
      probeEnterprise({ fetchImpl: (async () => statusResponse(404)) as unknown as typeof fetch }),
    ).resolves.toBe(false);
  });

  it("treats a network error as unavailable", async () => {
    const failing = async () => {
      throw new Error("connection refused");
    };

    await expect(
      probeEnterprise({ fetchImpl: failing as unknown as typeof fetch }),
    ).resolves.toBe(false);
  });
});

describe("useEnterpriseAvailability", () => {
  it("returns the provider value", () => {
    renderAvailability("unavailable");
    expect(screen.getByText("unavailable")).toBeTruthy();
  });

  it("defaults to available when no provider is mounted (component tests inject a client)", () => {
    render(<Probe />);
    expect(screen.getByText("available")).toBeTruthy();
  });
});
