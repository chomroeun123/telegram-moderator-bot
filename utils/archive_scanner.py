"""
Smart Archive Malware Scanner for SentinelBot.
Peeks INSIDE .zip, .rar, .7z, .tar, .gz archives WITHOUT extracting or executing files.
Allows clean archives (PDF, DOCX, images, videos) while blocking hidden executables/scripts.
"""

import logging
import shutil
import subprocess
import tarfile
import zipfile
from pathlib import Path
from typing import Dict, List, Any

from config import FORBIDDEN_EXTENSIONS

logger = logging.getLogger("ArchiveScanner")


def _find_dangerous_entries(entries: List[str]) -> List[str]:
    """Returns any entry paths whose extension matches FORBIDDEN_EXTENSIONS."""
    hits: List[str] = []
    for entry in entries:
        clean_entry = entry.strip().replace("\\", "/")
        if not clean_entry or clean_entry.endswith("/"):
            continue
        ext = Path(clean_entry).suffix.lower()
        if ext in FORBIDDEN_EXTENSIONS:
            hits.append(clean_entry)
    return hits


def _scan_zip(file_path: Path) -> Dict[str, Any]:
    with zipfile.ZipFile(file_path, "r") as zf:
        infos = zf.infolist()
        names = [info.filename for info in infos]
        dangerous = _find_dangerous_entries(names)
        encrypted = any(info.flag_bits & 0x1 for info in infos)
        if dangerous:
            return {"status": "infected", "dangerous_files": dangerous, "total_files": len(names)}
        if encrypted:
            return {"status": "password_protected", "dangerous_files": [], "total_files": len(names)}
        return {"status": "clean", "dangerous_files": [], "total_files": len(names)}


def _scan_tar(file_path: Path) -> Dict[str, Any]:
    with tarfile.open(file_path, "r:*") as tf:
        names = [m.name for m in tf.getmembers()]
        dangerous = _find_dangerous_entries(names)
        if dangerous:
            return {"status": "infected", "dangerous_files": dangerous, "total_files": len(names)}
        return {"status": "clean", "dangerous_files": [], "total_files": len(names)}


def _scan_with_bsdtar(file_path: Path) -> Dict[str, Any]:
    bsdtar_bin = shutil.which("bsdtar")
    if not bsdtar_bin:
        return {"status": "unsupported", "dangerous_files": [], "total_files": 0}

    proc = subprocess.run(
        [bsdtar_bin, "-tf", str(file_path)],
        capture_output=True,
        text=True,
        timeout=15,
    )
    stderr_lower = (proc.stderr or "").lower()
    if "passphrase" in stderr_lower or "encrypted" in stderr_lower or "password" in stderr_lower:
        return {"status": "password_protected", "dangerous_files": [], "total_files": 0}
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr.strip() or f"bsdtar exited with {proc.returncode}")

    names = [line.strip() for line in proc.stdout.splitlines() if line.strip()]
    dangerous = _find_dangerous_entries(names)
    if dangerous:
        return {"status": "infected", "dangerous_files": dangerous, "total_files": len(names)}
    return {"status": "clean", "dangerous_files": [], "total_files": len(names)}


def _scan_with_7z(file_path: Path) -> Dict[str, Any]:
    sevenz_bin = shutil.which("7z") or shutil.which("7za")
    if not sevenz_bin:
        return {"status": "unsupported", "dangerous_files": [], "total_files": 0}

    proc = subprocess.run(
        [sevenz_bin, "l", "-slt", "-p", str(file_path)],
        capture_output=True,
        text=True,
        timeout=15,
    )
    combined = (proc.stdout or "") + "\n" + (proc.stderr or "")
    combined_lower = combined.lower()

    names: List[str] = []
    encrypted = False
    for line in (proc.stdout or "").splitlines():
        if line.startswith("Path = "):
            val = line[7:].strip()
            # Skip header line that echoes the archive itself
            if val and Path(val).resolve() != file_path.resolve():
                names.append(val)
        elif line.startswith("Encrypted = +"):
            encrypted = True

    dangerous = _find_dangerous_entries(names)
    if dangerous:
        return {"status": "infected", "dangerous_files": dangerous, "total_files": len(names)}
    if encrypted or "wrong password" in combined_lower or "encrypted" in combined_lower:
        return {"status": "password_protected", "dangerous_files": [], "total_files": len(names)}
    if proc.returncode != 0 and not names:
        raise RuntimeError(proc.stderr.strip() or f"7z exited with {proc.returncode}")
    return {"status": "clean", "dangerous_files": [], "total_files": len(names)}


def scan_archive(file_path: Path) -> Dict[str, Any]:
    """
    Inspects archive contents without extracting.
    Returns dict:
      status: "clean" | "infected" | "password_protected" | "unsupported" | "error"
      dangerous_files: List[str]
      total_files: int
    """
    ext = file_path.suffix.lower()
    try:
        if ext == ".zip":
            return _scan_zip(file_path)
        if ext in (".tar", ".gz", ".tgz"):
            return _scan_tar(file_path)
        if ext in (".rar", ".7z"):
            # Try bsdtar first (handles RAR4/RAR5 & 7z cleanly), then fall back to 7z
            for fn in (_scan_with_bsdtar, _scan_with_7z):
                try:
                    res = fn(file_path)
                    if res.get("status") != "unsupported":
                        return res
                except Exception as inner_err:
                    logger.debug(f"{fn.__name__} failed for {file_path.name}: {inner_err}")
            return {"status": "unsupported", "dangerous_files": [], "total_files": 0}
        return {"status": "unsupported", "dangerous_files": [], "total_files": 0}
    except zipfile.BadZipFile:
        return {"status": "error", "dangerous_files": [], "total_files": 0}
    except Exception as e:
        logger.warning(f"Archive scan error for {file_path.name}: {e}")
        return {"status": "error", "dangerous_files": [], "total_files": 0}
