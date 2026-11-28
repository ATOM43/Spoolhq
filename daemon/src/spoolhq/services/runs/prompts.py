"""The implementer's rendered prompt, kept per attempt (T54): ``prompt.md`` and its hash."""

import hashlib

from spoolhq.services.runs.files import ArtifactName, write_artifact
from spoolhq.services.runs.log import RunLog
from spoolhq.services.runs.model import Attempt


def record_prompt(run_log: RunLog, attempt: Attempt, prompt: str) -> str:
    """Write ``prompt.md`` atomically (redacted, like every attempt file) and store the
    SHA-256 of the written bytes on the attempt row; returns that digest."""
    path = write_artifact(attempt, ArtifactName.PROMPT, prompt)
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    with run_log.transaction() as tx:
        tx.conn.execute("UPDATE attempts SET prompt_sha256 = ? WHERE id = ?", (digest, attempt.id))
    return digest
