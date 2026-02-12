"""
Parallel test execution coordinator.

Manages spec distribution across multiple CI containers via the Cypress Cloud
API. Each container requests the next spec to run, and the Cloud service uses
historical run data for optimal load balancing.

Reference:
    packages/server/lib/modes/record.ts:L521-547 (createInstance)
    packages/server/lib/modes/run.ts:L58-106 (iterateThroughSpecs)
"""

import logging
import os
import uuid
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from ..recording.cloud_recorder import CloudRecorder, CloudConfig

logger = logging.getLogger("cypress_ci.parallel.coordinator")


@dataclass
class SpecAssignment:
    """A spec file assigned to this CI container by the Cloud API.

    Attributes:
        spec: Path to the spec file to run.
        instance_id: Cloud-assigned instance ID for result tracking.
        claimed_index: Position in the overall spec distribution.
        total_specs: Total number of specs in the run.
        estimated_duration_ms: Estimated duration based on history.
    """

    spec: str = ""
    instance_id: str = ""
    claimed_index: int = 0
    total_specs: int = 0
    estimated_duration_ms: Optional[int] = None


@dataclass
class ParallelConfig:
    """Configuration for parallel test execution.

    Attributes:
        ci_build_id: Unique identifier linking all parallel containers.
        group: Group name for organizing the parallel run.
        machine_id: Unique identifier for this specific container.
        auto_cancel_after_failures: Cancel run after N consecutive failures.
        specs: Full list of spec files (for non-Cloud parallel execution).
    """

    ci_build_id: str = ""
    group: Optional[str] = None
    machine_id: str = field(default_factory=lambda: str(uuid.uuid4())[:8])
    auto_cancel_after_failures: Optional[int] = None
    specs: List[str] = field(default_factory=list)


class ParallelCoordinator:
    """Coordinates parallel Cypress test execution across CI containers.

    Supports two modes:
    1. Cloud-orchestrated: Specs are distributed by Cypress Cloud API using
       historical timing data for optimal load balancing.
    2. Local round-robin: For environments without Cloud access, specs are
       split evenly based on container index and total container count.

    Example (Cloud mode):
        >>> recorder = CloudRecorder(cloud_config)
        >>> coordinator = ParallelCoordinator(recorder=recorder)
        >>> while True:
        ...     assignment = coordinator.claim_next_spec()
        ...     if assignment is None:
        ...         break
        ...     result = executor.run_spec(assignment.spec)
        ...     coordinator.report_completion(assignment, result)

    Example (Local mode):
        >>> coordinator = ParallelCoordinator.from_local(
        ...     specs=all_specs,
        ...     container_index=0,
        ...     total_containers=4,
        ... )
        >>> for spec in coordinator.get_local_specs():
        ...     result = executor.run_spec(spec)
    """

    def __init__(
        self,
        config: Optional[ParallelConfig] = None,
        recorder: Optional[CloudRecorder] = None,
    ) -> None:
        self.config = config or ParallelConfig()
        self.recorder = recorder
        self._claimed_specs: List[SpecAssignment] = []
        self._completed_specs: List[str] = []
        self._failure_count: int = 0
        self._cancelled: bool = False

    @classmethod
    def from_local(
        cls,
        specs: List[str],
        container_index: int,
        total_containers: int,
    ) -> "ParallelCoordinator":
        """Create a coordinator for local (non-Cloud) parallel execution.

        Distributes specs across containers using round-robin assignment.

        Args:
            specs: Full list of spec file paths.
            container_index: Zero-based index of this container.
            total_containers: Total number of parallel containers.

        Returns:
            Configured ParallelCoordinator with local specs assigned.
        """
        assigned = [
            spec for i, spec in enumerate(specs) if i % total_containers == container_index
        ]

        config = ParallelConfig(specs=assigned)
        coordinator = cls(config=config)

        logger.info(
            "Local parallel mode: container %d/%d assigned %d/%d specs",
            container_index + 1,
            total_containers,
            len(assigned),
            len(specs),
        )

        return coordinator

    def claim_next_spec(self) -> Optional[SpecAssignment]:
        """Request the next spec to run from Cypress Cloud.

        The Cloud API uses historical timing data to assign specs optimally,
        giving slower specs to faster machines and balancing the overall
        execution time.

        Returns:
            SpecAssignment with the next spec to run, or None if all specs
            have been claimed or the run is cancelled.
        """
        if self._cancelled:
            logger.info("Run has been cancelled; no more specs to claim")
            return None

        # Check auto-cancel threshold
        if (
            self.config.auto_cancel_after_failures is not None
            and self._failure_count >= self.config.auto_cancel_after_failures
        ):
            logger.warning(
                "Auto-cancelling run after %d failures (threshold: %d)",
                self._failure_count,
                self.config.auto_cancel_after_failures,
            )
            self._cancelled = True
            return None

        # Cloud-orchestrated mode
        if self.recorder and self.recorder.is_enabled:
            return self._claim_from_cloud()

        # Local mode: return next from pre-assigned list
        return self._claim_local()

    def _claim_from_cloud(self) -> Optional[SpecAssignment]:
        """Claim the next spec from the Cypress Cloud API.

        Mirrors createInstance from record.ts:L521-547.

        Returns:
            SpecAssignment or None if no more specs.
        """
        try:
            response = self.recorder._api_request(
                "POST",
                f"/runs/{self.recorder._run_metadata.run_id}/instances",
                {
                    "groupId": self.recorder._run_metadata.group_id,
                    "machineId": self.config.machine_id,
                },
            )

            spec = response.get("spec")
            if not spec:
                logger.info("No more specs to claim from Cloud")
                return None

            assignment = SpecAssignment(
                spec=spec,
                instance_id=response.get("instanceId", ""),
                claimed_index=response.get("claimedInstances", 0),
                total_specs=response.get("totalInstances", 0),
                estimated_duration_ms=response.get("estimated"),
            )

            self._claimed_specs.append(assignment)
            logger.info(
                "Claimed spec %d/%d: %s",
                assignment.claimed_index,
                assignment.total_specs,
                assignment.spec,
            )
            return assignment

        except Exception as e:
            logger.error("Failed to claim spec from Cloud: %s", e)
            return None

    def _claim_local(self) -> Optional[SpecAssignment]:
        """Get the next spec from the local pre-assigned list.

        Returns:
            SpecAssignment or None if all specs have been run.
        """
        remaining = [
            s for s in self.config.specs if s not in self._completed_specs
        ]

        if not remaining:
            return None

        spec = remaining[0]
        assignment = SpecAssignment(
            spec=spec,
            instance_id=str(uuid.uuid4())[:8],
            claimed_index=len(self._completed_specs) + 1,
            total_specs=len(self.config.specs),
        )

        self._claimed_specs.append(assignment)
        return assignment

    def report_completion(
        self,
        assignment: SpecAssignment,
        results: Dict[str, Any],
    ) -> None:
        """Report that a spec has completed execution.

        Args:
            assignment: The spec assignment that was completed.
            results: Test results for the spec.
        """
        self._completed_specs.append(assignment.spec)

        failures = results.get("failures", 0)
        if failures > 0:
            self._failure_count += failures

        if self.recorder and self.recorder.is_enabled:
            self.recorder.upload_spec_results(
                spec=assignment.spec,
                results=results,
                instance_id=assignment.instance_id,
            )

        logger.info(
            "Spec completed: %s (pass=%d, fail=%d)",
            assignment.spec,
            results.get("passes", 0),
            failures,
        )

    def get_local_specs(self) -> List[str]:
        """Get the list of specs assigned to this container in local mode.

        Returns:
            List of spec file paths.
        """
        return list(self.config.specs)

    @property
    def stats(self) -> Dict[str, int]:
        """Get current parallel execution statistics.

        Returns:
            Dictionary with claimed, completed, and remaining counts.
        """
        return {
            "claimed": len(self._claimed_specs),
            "completed": len(self._completed_specs),
            "remaining": len(self._claimed_specs) - len(self._completed_specs),
            "failures": self._failure_count,
        }
