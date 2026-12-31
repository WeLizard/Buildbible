"""Domain exceptions for BuildBible."""
from typing import Optional



class BuildBibleError(Exception):
    """Base exception for all BuildBible domain errors."""
    pass


class ProjectNotFoundError(BuildBibleError):
    """Raised when a referenced project ID does not exist."""
    pass


class ProjectAlreadyExistsError(BuildBibleError):
    """Raised when attempting to create a project with an existing ID."""
    pass


class ProjectCollisionError(BuildBibleError):
    """Raised when projects conflict in paths, roots, or write scopes."""
    pass


class SourceNotFoundError(BuildBibleError):
    """Raised when a source ID is not registered under the project."""
    pass


class TaskConflictError(BuildBibleError):
    """Raised when a concurrent write or SHA mismatch occurs on a task or task file."""
    pass


class LockAcquisitionError(BuildBibleError):
    """Raised when a write lock/lease cannot be acquired."""
    pass


class KitApplicationError(BuildBibleError):
    """Raised when a kit cannot be applied or causes unresolvable file conflicts."""
    pass


class WriteScopeCollisionError(BuildBibleError):
    """Raised when an execution declares a write scope overlapping an active lease."""
    pass


class RunNotFoundError(BuildBibleError):
    """Raised when a task run ID is not found."""
    pass


class OptimisticLockError(BuildBibleError):
    """Raised when a file or entity has been concurrently modified (CAS mismatch)."""
    def __init__(self, message: str, current_sha256: Optional[str] = None, expected_sha256: Optional[str] = None):
        super().__init__(message)
        self.current_sha256 = current_sha256
        self.expected_sha256 = expected_sha256


class TaskRevisionConflictError(OptimisticLockError):
    """An older task edit was preserved as a conflict draft, not published."""

    def __init__(
        self,
        message: str,
        current_revision: Optional[str],
        expected_revision: Optional[str],
        conflict_draft: str,
    ) -> None:
        super().__init__(
            message,
            current_sha256=current_revision,
            expected_sha256=expected_revision,
        )
        self.conflict_draft = conflict_draft


class UnauthorizedOwnerActionError(BuildBibleError):
    """Raised when an action requiring owner authorization is attempted without valid credentials."""
    pass


class InvalidPathOrIdentifierError(BuildBibleError):
    """Raised when a path or ID attempts traversal, escapes workspace, or has illegal characters."""
    pass


class PipelineExecutionError(BuildBibleError):
    """Raised when a node graph or execution pipeline fails verification or tool run."""
    pass

