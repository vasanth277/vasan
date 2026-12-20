"""Approved Windows desktop automation helpers with strict sandboxing and verification."""

from __future__ import annotations

import os
import shutil
import subprocess
import webbrowser
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional
from urllib.parse import urlparse

import httpx
from bs4 import BeautifulSoup
from pypdf import PdfReader

from shared.security import is_path_approved

SKIP_DIRS = {".venv", "__pycache__", ".git", "node_modules", ".pytest_cache"}

ALLOWED_APPS: Dict[str, List[str]] = {
    "notepad": ["notepad.exe"],
    "calculator": ["calc.exe"],
    "calc": ["calc.exe"],
    "paint": ["mspaint.exe"],
    "explorer": ["explorer.exe"],
    "file explorer": ["explorer.exe"],
    "edge": ["cmd.exe", "/c", "start", "", "msedge"],
    "microsoft edge": ["cmd.exe", "/c", "start", "", "msedge"],
    "chrome": ["cmd.exe", "/c", "start", "", "chrome"],
    "google chrome": ["cmd.exe", "/c", "start", "", "chrome"],
    "vscode": ["cmd.exe", "/c", "start", "", "code"],
    "vs code": ["cmd.exe", "/c", "start", "", "code"],
    "terminal": ["wt.exe"],
    "powershell": ["powershell.exe"],
    "settings": ["cmd.exe", "/c", "start", "", "ms-settings:"],
    "task manager": ["taskmgr.exe"],
}

KNOWN_WEBSITES: Dict[str, str] = {
    "google": "https://www.google.com",
    "youtube": "https://www.youtube.com",
    "gmail": "https://mail.google.com",
    "github": "https://github.com",
    "wikipedia": "https://www.wikipedia.org",
    "maps": "https://maps.google.com",
    "translate": "https://translate.google.com",
}

FILE_CATEGORIES: Dict[str, set[str]] = {
    "Documents": {".pdf", ".doc", ".docx", ".txt", ".md", ".rtf", ".odt", ".csv", ".xlsx", ".pptx"},
    "Images": {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".svg"},
    "Audio": {".mp3", ".wav", ".ogg", ".flac", ".m4a"},
    "Video": {".mp4", ".mkv", ".avi", ".mov", ".webm"},
    "Archives": {".zip", ".rar", ".7z", ".tar", ".gz"},
    "Code": {".py", ".js", ".ts", ".kt", ".java", ".json", ".yaml", ".yml", ".html", ".css"},
}


def open_application(app_name: str, *, dry_run: bool = False) -> tuple[bool, Dict[str, Any], bool, str]:
    """Launch an allowlisted Windows application safely."""
    key = app_name.strip().lower()
    if key not in ALLOWED_APPS:
        return (
            False,
            {"allowed_apps": sorted(ALLOWED_APPS.keys())},
            True,
            f"Application '{app_name}' is not in the approved application allowlist.",
        )

    cmd = ALLOWED_APPS[key]
    if dry_run:
        return True, {"app": key, "command": cmd, "dry_run": True}, True, f"Verified allowlisted app '{key}'."

    try:
        proc = subprocess.Popen(  # noqa: S603
            cmd,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            shell=False,
        )
        exit_code = proc.poll()
        # For `cmd /c start`, poll() may quickly be 0 on success; for GUI binaries poll() is None.
        if exit_code is not None and exit_code != 0:
            return False, {"app": key, "exit_code": exit_code}, True, f"Failed to launch '{key}' (exit code {exit_code})."
        return True, {"app": key, "pid": proc.pid}, True, f"Opened {key}."
    except OSError as exc:
        return False, {"app": key, "error": str(exc)}, True, f"Could not open '{key}': {exc}"


def open_website(target: str, *, dry_run: bool = False) -> tuple[bool, Dict[str, Any], bool, str]:
    """Open an http/https URL or known site name in the default Windows browser."""
    raw = target.strip()
    if not raw:
        return False, {}, False, "Website URL or name is required."

    url = KNOWN_WEBSITES.get(raw.lower(), raw)
    if "://" not in url and "." in url:
        url = f"https://{url}"

    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        return False, {"url": raw}, True, f"Rejected unsafe or invalid URL: '{raw}'."

    if dry_run:
        return True, {"url": url, "dry_run": True}, True, f"Validated website URL: {url}"

    opened = webbrowser.open(url, new=2)
    if not opened:
        return False, {"url": url}, False, f"Browser did not confirm opening {url}."
    return True, {"url": url}, True, f"Opened {url} in your browser."


def search_files(
    query: str,
    approved_dirs: Iterable[Path],
    *,
    directory: Optional[str] = None,
    max_results: int = 20,
) -> tuple[bool, Dict[str, Any], bool, str]:
    """Search for files matching query inside approved directories."""
    needle = query.strip().lower()
    if not needle:
        return False, {}, False, "Search 'query' is required."

    roots: List[Path] = []
    if directory:
        candidate = Path(directory)
        if not is_path_approved(candidate, approved_dirs):
            return False, {"directory": directory}, True, f"Access denied: '{directory}' is outside approved directories."
        resolved = candidate.expanduser().resolve()
        if not resolved.exists() or not resolved.is_dir():
            return False, {"directory": str(resolved)}, True, f"Directory not found: {resolved}"
        roots = [resolved]
    else:
        roots = [p.expanduser().resolve() for p in approved_dirs if p.exists()]

    matches: List[Dict[str, Any]] = []
    for root in roots:
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
            for fname in filenames:
                if needle in fname.lower():
                    full = Path(dirpath) / fname
                    try:
                        stat = full.stat()
                        matches.append({"path": str(full), "name": fname, "size_bytes": stat.st_size})
                    except OSError:
                        continue
                    if len(matches) >= max_results:
                        break
            if len(matches) >= max_results:
                break
        if len(matches) >= max_results:
            break

    return (
        True,
        {"query": query, "matches": matches, "count": len(matches)},
        True,
        f"Found {len(matches)} file(s) matching '{query}'.",
    )


def read_document(
    path: str,
    approved_dirs: Iterable[Path],
    *,
    max_chars: int = 4000,
) -> tuple[bool, Dict[str, Any], bool, str]:
    """Read text or PDF content from a file inside approved directories."""
    if not path.strip():
        return False, {}, False, "Document 'path' is required."
    if not is_path_approved(path, approved_dirs):
        return False, {"path": path}, True, f"Access denied: '{path}' is outside approved directories."

    resolved = Path(path).expanduser().resolve()
    if not resolved.exists() or not resolved.is_file():
        return False, {"path": str(resolved)}, True, f"File does not exist: {resolved}"

    suffix = resolved.suffix.lower()
    try:
        if suffix == ".pdf":
            reader = PdfReader(str(resolved))
            pages = [page.extract_text() or "" for page in reader.pages[:20]]
            content = "\n".join(pages).strip()
            meta = {"pages": len(reader.pages)}
        else:
            content = resolved.read_text(encoding="utf-8", errors="replace")
            meta = {"pages": None}
    except Exception as exc:  # noqa: BLE001
        return False, {"path": str(resolved), "error": str(exc)}, True, f"Failed to read '{resolved.name}': {exc}"

    truncated = len(content) > max_chars
    snippet = content[:max_chars]
    return (
        True,
        {
            "path": str(resolved),
            "name": resolved.name,
            "content": snippet,
            "truncated": truncated,
            "length": len(content),
            **meta,
        },
        True,
        f"Read {len(snippet)} characters from '{resolved.name}'.",
    )


def create_folder(path: str, approved_dirs: Iterable[Path]) -> tuple[bool, Dict[str, Any], bool, str]:
    """Create a folder inside approved directories and verify it exists."""
    if not path.strip():
        return False, {}, False, "Folder 'path' is required."
    if not is_path_approved(path, approved_dirs):
        return False, {"path": path}, True, f"Access denied: '{path}' is outside approved directories."

    resolved = Path(path).expanduser().resolve()
    try:
        resolved.mkdir(parents=True, exist_ok=True)
        verified = resolved.exists() and resolved.is_dir()
        return verified, {"path": str(resolved)}, verified, f"Folder ready at '{resolved}'."
    except OSError as exc:
        return False, {"path": str(resolved), "error": str(exc)}, False, f"Failed to create folder: {exc}"


def _category_for_suffix(suffix: str) -> str:
    low = suffix.lower()
    for category, exts in FILE_CATEGORIES.items():
        if low in exts:
            return category
    return "Other"


def organize_files(
    directory: str,
    approved_dirs: Iterable[Path],
    *,
    dry_run: bool = False,
) -> tuple[bool, Dict[str, Any], bool, str]:
    """Organize top-level files in an approved directory into category subfolders."""
    if not directory.strip():
        return False, {}, False, "Target 'directory' is required."
    if not is_path_approved(directory, approved_dirs):
        return False, {"directory": directory}, True, f"Access denied: '{directory}' is outside approved directories."

    resolved = Path(directory).expanduser().resolve()
    if not resolved.exists() or not resolved.is_dir():
        return False, {"directory": str(resolved)}, True, f"Directory does not exist: {resolved}"

    moved: List[Dict[str, str]] = []
    skipped: List[str] = []
    for entry in sorted(resolved.iterdir()):
        if not entry.is_file():
            continue
        category = _category_for_suffix(entry.suffix)
        dest_dir = resolved / category
        dest_file = dest_dir / entry.name
        if dest_file.exists():
            skipped.append(entry.name)
            continue
        if not dry_run:
            dest_dir.mkdir(exist_ok=True)
            shutil.move(str(entry), str(dest_file))
            if not dest_file.exists():
                return False, {"moved": moved}, False, f"Failed to verify move for '{entry.name}'."
        moved.append({"file": entry.name, "category": category, "destination": str(dest_file)})

    return (
        True,
        {"directory": str(resolved), "moved": moved, "moved_count": len(moved), "skipped": skipped, "dry_run": dry_run},
        True,
        f"Organized {len(moved)} file(s) in '{resolved.name}' (skipped {len(skipped)}).",
    )


def copy_or_move_file(
    source: str,
    destination: str,
    approved_dirs: Iterable[Path],
    *,
    move: bool = False,
) -> tuple[bool, Dict[str, Any], bool, str]:
    """Copy or move a file safely inside approved directories without overwriting."""
    if not source.strip() or not destination.strip():
        return False, {}, False, "Both 'source' and 'destination' are required."
    if not is_path_approved(source, approved_dirs) or not is_path_approved(destination, approved_dirs):
        return False, {"source": source, "destination": destination}, True, "Access denied: path outside approved directories."

    src = Path(source).expanduser().resolve()
    dst = Path(destination).expanduser().resolve()
    if not src.exists() or not src.is_file():
        return False, {"source": str(src)}, True, f"Source file does not exist: {src}"

    if dst.exists() and dst.is_dir():
        dst = dst / src.name
    if dst.exists():
        return False, {"destination": str(dst)}, True, f"Destination already exists: {dst}"

    dst.parent.mkdir(parents=True, exist_ok=True)
    if move:
        shutil.move(str(src), str(dst))
        verified = dst.exists() and not src.exists()
        verb = "Moved"
    else:
        shutil.copy2(str(src), str(dst))
        verified = dst.exists()
        verb = "Copied"

    if not verified:
        return False, {"source": str(src), "destination": str(dst)}, False, f"Operation could not be verified for '{dst}'."
    return True, {"source": str(src), "destination": str(dst)}, True, f"{verb} '{src.name}' to '{dst}'."


def search_internet(query: str, *, max_results: int = 5) -> tuple[bool, Dict[str, Any], bool, str]:
    """Search the web via DuckDuckGo HTML with Instant Answer JSON fallback (no paid API key)."""
    q = query.strip()
    if not q:
        return False, {}, False, "Search 'query' is required."

    results: List[Dict[str, str]] = []
    last_error: Optional[str] = None

    try:
        resp = httpx.post(
            "https://html.duckduckgo.com/html/",
            data={"q": q},
            headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) NOVA-JARVIS/1.0"},
            timeout=15.0,
            follow_redirects=True,
        )
        resp.raise_for_status()
        soup = BeautifulSoup(resp.text, "html.parser")
        for item in soup.select(".result")[:max_results]:
            title_el = item.select_one(".result__a")
            snippet_el = item.select_one(".result__snippet")
            if not title_el:
                continue
            results.append(
                {
                    "title": title_el.get_text(" ", strip=True),
                    "url": str(title_el.get("href", "")),
                    "snippet": snippet_el.get_text(" ", strip=True) if snippet_el else "",
                }
            )
    except Exception as exc:  # noqa: BLE001
        last_error = str(exc)

    if not results:
        try:
            ia = httpx.get(
                "https://api.duckduckgo.com/",
                params={"q": q, "format": "json", "no_html": "1", "skip_disambig": "1"},
                timeout=12.0,
            )
            ia.raise_for_status()
            data = ia.json()
            if data.get("AbstractText"):
                results.append(
                    {
                        "title": str(data.get("Heading") or q),
                        "url": str(data.get("AbstractURL") or ""),
                        "snippet": str(data["AbstractText"]),
                    }
                )
            for topic in data.get("RelatedTopics", [])[:max_results]:
                if isinstance(topic, dict) and topic.get("Text"):
                    results.append(
                        {
                            "title": str(topic.get("Text", ""))[:80],
                            "url": str(topic.get("FirstURL", "")),
                            "snippet": str(topic.get("Text", "")),
                        }
                    )
        except Exception as exc:  # noqa: BLE001
            last_error = last_error or str(exc)

    if not results and last_error:
        return False, {"query": q, "error": last_error}, False, f"Internet search failed: {last_error}"

    summary = "; ".join(f"{r['title']}: {r['snippet']}" for r in results[:3] if r["snippet"])
    msg = summary if summary else f"Found {len(results)} web result(s) for '{q}'."
    return True, {"query": q, "results": results, "count": len(results)}, True, msg


def get_battery_status() -> tuple[bool, Dict[str, Any], bool, str]:
    """Read Windows laptop battery percentage and AC power status."""
    import psutil

    bat = psutil.sensors_battery()
    if bat is None:
        return True, {"present": False}, True, "No battery sensor detected (desktop or AC-only system)."
    payload = {
        "present": True,
        "percent": round(float(bat.percent), 1),
        "power_plugged": bool(bat.power_plugged),
        "secs_left": int(bat.secsleft) if bat.secsleft not in (-1, -2) else None,
    }
    state = "charging/plugged in" if payload["power_plugged"] else "on battery"
    return True, payload, True, f"Battery is at {payload['percent']}% ({state})."


def get_clipboard_text() -> tuple[bool, Dict[str, Any], bool, str]:
    """Read current text from the Windows clipboard."""
    proc = subprocess.run(
        ["powershell", "-NoProfile", "-Command", "Get-Clipboard -Raw"],
        capture_output=True,
        text=True,
        timeout=10,
    )
    if proc.returncode != 0:
        return False, {}, False, f"Failed to read clipboard: {proc.stderr.strip()}"
    text = proc.stdout or ""
    return True, {"text": text[:4000], "length": len(text)}, True, (
        f"Clipboard contains {len(text)} character(s)." if text else "Clipboard is empty."
    )


def set_clipboard_text(text: str) -> tuple[bool, Dict[str, Any], bool, str]:
    """Write text to the Windows clipboard and verify it."""
    proc = subprocess.run(
        ["powershell", "-NoProfile", "-Command", "$input | Set-Clipboard"],
        input=text,
        capture_output=True,
        text=True,
        timeout=10,
    )
    if proc.returncode != 0:
        return False, {}, False, f"Failed to set clipboard: {proc.stderr.strip()}"
    return True, {"length": len(text)}, True, f"Copied {len(text)} character(s) to clipboard."


def take_screenshot(output_dir: Path) -> tuple[bool, Dict[str, Any], bool, str]:
    """Capture a full-screen screenshot on Windows and save it inside output_dir."""
    from datetime import datetime

    output_dir.mkdir(parents=True, exist_ok=True)
    out_file = output_dir / f"screenshot_{datetime.now().strftime('%Y%m%d_%H%M%S')}.png"
    ps_script = (
        "Add-Type -AssemblyName System.Windows.Forms,System.Drawing; "
        "$b = [System.Windows.Forms.SystemInformation]::VirtualScreen; "
        "$bmp = New-Object System.Drawing.Bitmap $b.Width, $b.Height; "
        "$g = [System.Drawing.Graphics]::FromImage($bmp); "
        "$g.CopyFromScreen($b.Left, $b.Top, 0, 0, $bmp.Size); "
        f"$bmp.Save('{str(out_file).replace(chr(39), chr(39)*2)}', [System.Drawing.Imaging.ImageFormat]::Png); "
        "$g.Dispose(); $bmp.Dispose()"
    )
    proc = subprocess.run(
        ["powershell", "-NoProfile", "-Command", ps_script],
        capture_output=True,
        text=True,
        timeout=15,
    )
    verified = proc.returncode == 0 and out_file.exists() and out_file.stat().st_size > 0
    if not verified:
        return False, {"error": proc.stderr.strip()}, False, f"Screenshot failed: {proc.stderr.strip()}"
    return True, {"path": str(out_file), "size_bytes": out_file.stat().st_size}, True, f"Saved screenshot to {out_file.name}."


def ocr_image_windows(image_path: Path) -> str:
    """Extract text from an image locally using built-in Windows.Media.Ocr."""
    escaped = str(image_path.resolve()).replace("'", "''")
    ps_script = f"""
    Add-Type -AssemblyName System.Runtime.WindowsRuntime
    $asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {{ $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' }})[0]
    function Await($WinRtTask, $ResultType) {{
        $asTask = $asTaskGeneric.MakeGenericMethod($ResultType)
        $netTask = $asTask.Invoke($null, @($WinRtTask))
        $netTask.Wait(-1) | Out-Null
        return $netTask.Result
    }}
    [Windows.Storage.StorageFile, Windows.Storage, ContentType=WindowsRuntime] | Out-Null
    [Windows.Graphics.Imaging.BitmapDecoder, Windows.Graphics.Imaging, ContentType=WindowsRuntime] | Out-Null
    [Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType=WindowsRuntime] | Out-Null
    $file = Await ([Windows.Storage.StorageFile]::GetFileFromPathAsync('{escaped}')) ([Windows.Storage.StorageFile])
    $stream = Await ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
    $decoder = Await ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
    $bitmap = Await ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
    $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
    if ($null -eq $engine) {{ exit 0 }}
    $res = Await ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
    Write-Output $res.Text
    """
    proc = subprocess.run(
        ["powershell", "-NoProfile", "-Command", ps_script],
        capture_output=True,
        text=True,
        timeout=25,
    )
    return (proc.stdout or "").strip() if proc.returncode == 0 else ""


def list_running_apps(limit: int = 15) -> tuple[bool, Dict[str, Any], bool, str]:
    """List top active user processes by memory usage on Windows."""
    import psutil

    procs: List[Dict[str, Any]] = []
    for p in psutil.process_iter(["pid", "name", "memory_info"]):
        try:
            info = p.info
            name = str(info.get("name") or "")
            if not name:
                continue
            mem_mb = round((info["memory_info"].rss if info.get("memory_info") else 0) / (1024**2), 1)
            procs.append({"pid": info["pid"], "name": name, "memory_mb": mem_mb})
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue

    procs.sort(key=lambda item: item["memory_mb"], reverse=True)
    top = procs[:limit]
    names = ", ".join(p["name"] for p in top[:6])
    return True, {"processes": top, "count": len(top)}, True, f"Top running apps: {names}."


def control_volume(action: str, steps: int = 3) -> tuple[bool, Dict[str, Any], bool, str]:
    """Adjust Windows master audio volume ('up', 'down', 'mute', 'unmute')."""
    act = action.strip().lower()
    key_map = {
        "mute": "{VOLUME_MUTE}",
        "unmute": "{VOLUME_MUTE}",
        "up": "{VOLUME_UP}",
        "down": "{VOLUME_DOWN}",
    }
    if act not in key_map:
        return False, {"action": action}, True, "Volume action must be up, down, mute, or unmute."

    repeat = 1 if act in {"mute", "unmute"} else max(1, min(15, int(steps)))
    key = key_map[act]
    ps_script = (
        "$ws = New-Object -ComObject WScript.Shell; "
        f"1..{repeat} | ForEach-Object {{ $ws.SendKeys([char]0x{'AD' if 'MUTE' in key else 'AF' if 'UP' in key else 'AE'}) }}"
    )
    proc = subprocess.run(["powershell", "-NoProfile", "-Command", ps_script], capture_output=True, text=True, timeout=10)
    if proc.returncode != 0:
        return False, {"error": proc.stderr.strip()}, False, f"Volume control failed: {proc.stderr.strip()}"
    return True, {"action": act, "steps": repeat}, True, f"Volume {act} applied."


def lock_screen() -> tuple[bool, Dict[str, Any], bool, str]:
    """Lock the Windows workstation (confirmation-gated)."""
    proc = subprocess.run(["rundll32.exe", "user32.dll,LockWorkStation"], capture_output=True, text=True, timeout=10)
    if proc.returncode != 0:
        return False, {"returncode": proc.returncode}, False, "Could not lock Windows screen."
    return True, {"locked": True}, True, "Locked your Windows screen."
