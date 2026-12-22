"""Resolve the approved local toolchain images from a running Compose project."""

from __future__ import annotations

import os
from pathlib import Path
import re
import subprocess
from collections.abc import Mapping

ROOT = Path(__file__).resolve().parents[1]
COMPOSE_FILE = ROOT / "docker" / "workspace-eda.compose.yml"
PROJECT_ENV = "CDA_EDA_COMPOSE_PROJECT"
IMAGE_ENV = {
    "simulation": "CDA_LOCAL_SIMULATION_IMAGE_ID",
    "synthesis": "CDA_LOCAL_ADVANCED_IMAGE_ID",
    "orfs": "EDA_DOCKER_IMAGE",
}


def workspace_eda_images(env: Mapping[str, str] | None = None) -> dict[str, str]:
    source = os.environ if env is None else env
    project = source.get(PROJECT_ENV, "cda-eda-dev")
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]*", project):
        raise ValueError(f"Invalid {PROJECT_ENV}")
    compose = ["docker", "compose", "-f", str(COMPOSE_FILE), "-p", project]
    images = {}
    for service, key in IMAGE_ENV.items():
        containers = subprocess.run(
            [*compose, "ps", "--status", "running", "-q", service],
            cwd=ROOT, env=source, check=True, capture_output=True, text=True, timeout=15,
        ).stdout.split()
        if len(containers) != 1:
            raise RuntimeError(f"Expected one running {service} service in Compose project {project}")
        health, _, image = subprocess.run(
            ["docker", "container", "inspect", "--format", "{{.State.Health.Status}} {{.Image}}", containers[0]],
            cwd=ROOT, env=source, check=True, capture_output=True, text=True, timeout=15,
        ).stdout.strip().partition(" ")
        if health != "healthy" or not re.fullmatch(r"sha256:[0-9a-f]{64}", image):
            raise RuntimeError(f"Compose service {project}/{service} has no healthy local image")
        images[key] = image
    return images
