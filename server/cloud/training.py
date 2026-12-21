"""Training library gate (app-CLAUDE §3, D-156): the one way a photo copy enters or leaves the `training/` bucket.

The carpenter's per-job tick (`projects.training_consent`, set on the photo-upload screen, off by default until the
lawyer answers) is the only switch. A job without the tick stores no training copy: `put_training_copy` refuses.
Un-ticking (or deleting the job / account) deletes every training copy of that job.
Copies live at `training/<owner>/<project_id>/<photo_id>.jpg`: ids only, so a withdrawal can find them; the copy itself
holds no user, job or address fields (the bytes are the server-cleaned image, EXIF / GPS already dropped).
"""
from .repo import Project
from .storage import Storage


class NoTrainingConsent(PermissionError):
    """The job has no training tick: nothing may go into the training library."""


def training_path(project_id: str, photo_id: str) -> str:
    return f"{project_id}/{photo_id}.jpg"


def put_training_copy(storage: Storage, project: Project, photo_id: str, data: bytes) -> None:
    if not project.training_consent:
        raise NoTrainingConsent("training copy refused: no consent on this job")
    storage.put("training", project.user_id, training_path(project.id, photo_id), data)


def delete_copy(storage: Storage, user_id: str, project_id: str, photo_id: str) -> int:
    """T-025: one photo deleted → its training copy goes too (app-CLAUDE §3). Returns 0 or 1."""
    return storage.delete("training", user_id, training_path(project_id, photo_id))


def withdraw(storage: Storage, project: Project) -> int:
    """Delete every training copy of this job. Returns how many were deleted."""
    return storage.delete_prefix("training", project.user_id, project.id)
