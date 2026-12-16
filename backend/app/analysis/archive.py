"""Bounded ZIP download and selective extraction; never executes repository code."""
import json
import re
import stat
import tempfile
import zipfile
from pathlib import Path, PurePosixPath
from urllib.parse import quote
from uuid import UUID

import httpx

MAX_ARCHIVE_BYTES = 10 * 1024 * 1024
MAX_EXPANDED_BYTES = 50 * 1024 * 1024
MAX_FILE_BYTES = 2 * 1024 * 1024
MAX_ENTRIES = 3000
EXCLUDED = {"node_modules", ".git", "dist", "build", ".venv", "coverage"}


class DownloadError(Exception):
    pass


def extract_typescript(archive_path: Path, destination: Path) -> list[str]:
    files = []
    with zipfile.ZipFile(archive_path) as archive:
        entries = archive.infolist()
        if len(entries) > MAX_ENTRIES or sum(item.file_size for item in entries) > MAX_EXPANDED_BYTES:
            raise DownloadError("Archive exceeds entry or expanded-size limit")
        seen, roots = set(), set()
        for entry in entries:
            raw = entry.filename
            parts = PurePosixPath(raw).parts
            if (not parts or raw.startswith('/') or '\\' in raw or '..' in parts
                    or ':' in raw or len(raw) > 500):
                raise DownloadError("Unsafe archive path")
            roots.add(parts[0])
            if len(roots) != 1:
                raise DownloadError("Expected one repository root in archive")
            mode = stat.S_IFMT(entry.external_attr >> 16)
            if mode not in {0, stat.S_IFREG, stat.S_IFDIR}:
                raise DownloadError("Archive contains a link or special file")
            if entry.is_dir():
                continue
            if len(parts) < 2:
                raise DownloadError("File outside repository root")
            relative = PurePosixPath(*parts[1:])
            if relative in seen:
                raise DownloadError("Duplicate archive path")
            seen.add(relative)
            if (EXCLUDED.intersection(relative.parts) or relative.suffix != '.ts'
                    or relative.name.endswith('.d.ts')):
                continue
            if entry.file_size > MAX_FILE_BYTES or entry.flag_bits & 1:
                raise DownloadError("Source file is too large or encrypted")
            with archive.open(entry) as source:
                content = source.read(MAX_FILE_BYTES + 1)
            if len(content) > MAX_FILE_BYTES:
                raise DownloadError("Source file exceeds size limit")
            try:
                content.decode('utf-8')
            except UnicodeDecodeError:
                continue
            if b'\0' in content:
                continue
            target = destination.joinpath(*relative.parts)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(content)
            files.append(relative.as_posix())
    if not files:
        raise DownloadError("No supported UTF-8 TypeScript files found")
    return sorted(files)


def download_snapshot(client: httpx.Client, owner: str, name: str, sha: str,
                      snapshot_id: UUID, storage: Path) -> Path:
    if re.fullmatch(r'[0-9a-f]{40}', sha) is None:
        raise DownloadError("Expected a full commit SHA")
    storage.mkdir(parents=True, exist_ok=True)
    final = storage / str(snapshot_id)
    if final.exists():
        raise DownloadError(f"Snapshot is already downloaded at {final}")
    url = f"https://codeload.github.com/{quote(owner, safe='')}/{quote(name, safe='')}/zip/{sha}"
    try:
        with tempfile.TemporaryDirectory(prefix='.download-', dir=storage) as temporary:
            work = Path(temporary)
            archive_path = work / 'source.zip'
            with client.stream('GET', url, follow_redirects=False) as response:
                if response.status_code != 200:
                    raise DownloadError(f"GitHub archive request failed ({response.status_code})")
                size = 0
                with archive_path.open('wb') as output:
                    for chunk in response.iter_bytes(chunk_size=65536):
                        size += len(chunk)
                        if size > MAX_ARCHIVE_BYTES:
                            raise DownloadError("Compressed archive exceeds 10 MiB limit")
                        output.write(chunk)
            output_dir = work / 'result'
            source_dir = output_dir / 'source'
            source_dir.mkdir(parents=True)
            files = extract_typescript(archive_path, source_dir)
            (output_dir / 'manifest.json').write_text(json.dumps({
                'snapshot_id': str(snapshot_id), 'commit_sha': sha, 'files': files,
            }, indent=2), encoding='utf-8')
            # Publish only the complete extraction; partial work is discarded on failure.
            output_dir.rename(final)
        return final / 'source'
    except httpx.HTTPError as exc:
        raise DownloadError("Could not download archive; check network/GitHub availability") from exc
    except (zipfile.BadZipFile, RuntimeError, NotImplementedError) as exc:
        raise DownloadError("Invalid or unsupported ZIP archive") from exc
