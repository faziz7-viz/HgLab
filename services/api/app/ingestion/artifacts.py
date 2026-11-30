"""Immutable, content-addressed local artifacts; callers never supply filenames."""

import hashlib
import os
from pathlib import Path
import re
import tempfile

from .contracts import IngestionError


class ArtifactStore:
    def __init__(self, root: Path):
        self.root = Path(root)
        try:
            self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
        except OSError:
            raise IngestionError("ARTIFACT_WRITE_FAILED", retryable=True) from None

    def path(self, digest: str) -> Path:
        if not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest):
            raise IngestionError("ARTIFACT_INVALID")
        path = self.root / digest[:2] / digest
        if path.parent.is_symlink() or path.is_symlink():
            raise IngestionError("ARTIFACT_INVALID")
        return path

    def put(self, data: bytes) -> str:
        digest = hashlib.sha256(data).hexdigest()
        target = self.path(digest)
        temporary = None
        try:
            target.parent.mkdir(mode=0o700, exist_ok=True)
            with tempfile.NamedTemporaryFile(dir=target.parent, prefix=".write-", delete=False) as handle:
                temporary = Path(handle.name)
                handle.write(data)
                handle.flush()
                os.fsync(handle.fileno())
            try:
                os.link(temporary, target)
            except FileExistsError:
                self.read(digest)
            # Persist the directory entry as well as the bytes before checkpointing.
            fd = os.open(target.parent, os.O_RDONLY)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
            return digest
        except IngestionError:
            raise
        except OSError:
            raise IngestionError("ARTIFACT_WRITE_FAILED", retryable=True) from None
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)

    def read(self, digest: str) -> bytes:
        try:
            data = self.path(digest).read_bytes()
        except IngestionError:
            raise
        except OSError:
            raise IngestionError("ARTIFACT_UNAVAILABLE", retryable=True) from None
        if hashlib.sha256(data).hexdigest() != digest:
            raise IngestionError("ARTIFACT_CORRUPT")
        return data


    def root_hash(self):
        # This private binding prevents a reconfigured or replaced root from
        # certifying cleanup of another directory.
        stat=self.root.stat()
        identity=(str(self.root.resolve()),stat.st_dev,stat.st_ino)
        return hashlib.sha256(repr(identity).encode()).hexdigest()

    def unlink_verified(self,digest):
        import stat
        self.path(digest)
        flags=os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW
        root=os.open(self.root,flags)
        try:
            try: folder=os.open(digest[:2],flags,dir_fd=root)
            except FileNotFoundError: return
            try:
                try: fd=os.open(digest,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK,dir_fd=folder)
                except FileNotFoundError: return
                with os.fdopen(fd,'rb') as stream:
                    if not stat.S_ISREG(os.fstat(fd).st_mode) or hashlib.file_digest(stream,'sha256').hexdigest()!=digest:
                        raise IngestionError('ARTIFACT_INVALID')
                os.unlink(digest,dir_fd=folder)
                os.fsync(folder)
                try: os.stat(digest,dir_fd=folder,follow_symlinks=False)
                except FileNotFoundError: return
                raise IngestionError('ARTIFACT_UNAVAILABLE')
            finally:
                os.close(folder)
        finally:
            os.close(root)
