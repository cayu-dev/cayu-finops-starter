"""Where a tool result too long for the model is kept, so that the model can page through it.

The agent gets no shell, no network and no files here. AWS is read in a sandbox of its own
(`integrations/aws.py`)."""

from pathlib import Path

from cayu.artifacts import ArtifactStore, LocalArtifactStore
from cayu.environments import Environment, EnvironmentSpec
from cayu.runtime import ExecutionProfileBehaviorIdentity

from configuration.settings import configured_data_volume

_PROJECT_ROOT = Path(__file__).parents[1]
_LOCAL_ENVIRONMENT_IDENTITY = ExecutionProfileBehaviorIdentity(
    name="cayu-finops-starter.standard.local_environment",
    behavior_version="1",
    implementation_version="1",
)


def build_local_environment(artifact_store: ArtifactStore | None = None) -> Environment:
    return Environment(
        EnvironmentSpec(
            name="local",
            execution_profile_identity=_LOCAL_ENVIRONMENT_IDENTITY,
            metadata={
                "profile": "standard-local-v1",
                "runner": "unavailable",
                "network": "unavailable",
            },
        ),
        artifact_store=artifact_store
        or LocalArtifactStore(
            (configured_data_volume() or _PROJECT_ROOT / "data") / "artifacts",
            store_id="standard-local-artifacts",
        ),
    )
