"""Recovery: read, estimate, recover, verify and compare deleted files."""
import hashlib
import os
import re

import filetype

CHUNK = 1024 * 1024
TEXT_EXT = {"txt", "csv", "md", "py", "log", "json", "html", "xml", "ini", "c", "java"}
ZIP_BASED = {"docx", "xlsx", "pptx", "odt", "zip", "jar", "apk"}


def open_entry(src, item):
    return src.fs[item.offset].open_meta(inode=item.inode)


def read_bytes(src, item, length):
    """Read up to `length` bytes from the start of a deleted file."""
    entry = open_entry(src, item)
    return entry.read_random(0, min(length, entry.info.meta.size))


def estimate(src, item):
    """Recovery Possibility: High, Medium or Low, from the start of the file data."""
    if item.inode is None:
        return "Low"  # the data record could not be found
    try:
        data = read_bytes(src, item, 512)
    except Exception:
        return "Low"
    if not data or not any(data):
        return "Low"  # empty or wiped
    ext = os.path.splitext(item.name)[1].lower().lstrip(".")
    guess = filetype.guess(data)
    if guess:  # the data must still look like the right type of file
        same = guess.extension == ext or {guess.extension, ext} <= {"jpg", "jpeg"}
        return "High" if same or (guess.extension == "zip" and ext in ZIP_BASED) else "Low"
    if ext in TEXT_EXT:
        printable = sum(b >= 32 or b in (9, 10, 13) for b in data)
        return "High" if printable / len(data) > 0.95 else "Low"
    return "Medium"  # type cannot be checked


def file_sha256(path):
    sha = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(CHUNK), b""):
            sha.update(chunk)
    return sha.hexdigest()


def safe_name(name):
    return re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name) or "recovered_file"


def recover(src, item, folder):
    """Copy a deleted file to `folder`, hash it, and verify the saved copy."""
    entry = open_entry(src, item)
    size = entry.info.meta.size
    base, ext = os.path.splitext(safe_name(item.name))
    path, n = os.path.join(folder, base + ext), 1
    while os.path.exists(path):  # never overwrite an existing file
        path = os.path.join(folder, f"{base}_recovered{n}{ext}")
        n += 1
    sha, done = hashlib.sha256(), 0
    with open(path, "wb") as out:
        while done < size:
            chunk = entry.read_random(done, min(CHUNK, size - done))
            if not chunk:
                break
            out.write(chunk)
            sha.update(chunk)
            done += len(chunk)
    digest = sha.hexdigest()
    return {"path": path, "sha256": digest, "verified": file_sha256(path) == digest,
            "complete": done == size, "bytes": done, "size": size}


def hash_item(src, item, stop):
    entry = open_entry(src, item)
    size, sha, done = entry.info.meta.size, hashlib.sha256(), 0
    while done < size and not stop.is_set():
        chunk = entry.read_random(done, min(CHUNK, size - done))
        if not chunk:
            break
        sha.update(chunk)
        done += len(chunk)
    return sha.hexdigest()


def find_duplicates(src, items, progress, stop):
    """Hash every found file; files with the same SHA-256 are duplicates."""
    groups = {}
    for i, item in enumerate(items):
        if stop.is_set():
            break
        progress(i / len(items), f"Comparing files... {i + 1} of {len(items)}")
        if item.inode is None or item.size == 0:
            continue
        try:
            item.sha256 = hash_item(src, item, stop)
        except Exception:
            continue
        groups.setdefault(item.sha256, []).append(item)
    count = 0
    for members in groups.values():
        for item in members:
            item.dup = "Yes" if len(members) > 1 else "No"
        count += len(members) if len(members) > 1 else 0
    return count
