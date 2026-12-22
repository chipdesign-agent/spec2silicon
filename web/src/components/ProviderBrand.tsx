const brands: Record<string, string> = {
  synopsys: "Synopsys_Logo.svg", vcs: "Synopsys_Logo.svg", verdi: "Synopsys_Logo.svg",
  primetime: "Synopsys_Logo.svg", design_compiler: "Synopsys_Logo.svg",
  cadence: "Cadence-Logo.svg", xcelium: "Cadence-Logo.svg", innovus: "Cadence-Logo.svg", genus: "Cadence-Logo.svg",
  siemens: "siemens.svg", questa: "siemens.svg", modelsim: "siemens.svg",
  amd: "amd.svg", vivado: "amd.svg", intel: "intel.svg", quartus: "intel.svg",
  nvidia: "nvidia.svg", kicad: "kicad.svg",
};

export function ProviderBrand({ name, fallback = "" }: { name: string; fallback?: string }) {
  const resolve = (value: string) => {
    const key = value.trim().toLowerCase().replace(/[ -]+/g, "_");
    return brands[key] ?? value.toLowerCase().split(/[\s_./-]+/).map((part) => brands[part]).find(Boolean);
  };
  const file = resolve(name) ?? resolve(fallback);
  return file ? <img className="provider-brand" src={"/brand/" + file} alt="" aria-hidden="true" /> : null;
}
