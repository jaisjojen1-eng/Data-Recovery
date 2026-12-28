"""Scanner: finds deleted files on a drive or disk image using pytsk3 (The Sleuth Kit)."""
import ntpath
import struct
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

import pytsk3

FILE_TYPES = {
    "Images": {"jpg", "jpeg", "png", "gif", "bmp", "webp", "tif", "tiff"},
    "Documents": {"txt", "pdf", "doc", "docx", "xls", "xlsx", "ppt", "pptx", "csv", "odt", "rtf", "md"},
    "Audio": {"mp3", "wav", "aac", "flac", "ogg", "m4a"},
    "Video": {"mp4", "mkv", "avi", "mov", "wmv", "flv"},
    "Archives": {"zip", "rar", "7z", "tar", "gz"},
}


def category(name):
    """Return the file-type group of a file name."""
    ext = ntpath.splitext(name)[1].lower().lstrip(".")
    for group, extensions in FILE_TYPES.items():
        if ext in extensions:
            return group
    return "Other"


def is_admin():
    try:
        import ctypes
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return True  # not Windows


@dataclass
class Found:
    """One deleted file found by a scan."""
    name: str
    folder: str
    size: int
    when: str
    ts: float | None
    inode: int | None      # where the file data is stored (None = data record missing)
    offset: int            # start of the filesystem inside the image
    kind: str              # "Recycle Bin" or "Folder scan"
    chance: str = "?"
    sha256: str = ""
    dup: str = ""
    db_id: int = 0


class Source:
    """A drive (for example C:) or disk image, opened read-only."""

    def __init__(self, path):
        self.path = path
        self.img = pytsk3.Img_Info(path)
        self.fs_list = []
        try:  # the image is one filesystem
            self.fs_list.append((0, pytsk3.FS_Info(self.img)))
        except OSError:  # the image has partitions
            volume = pytsk3.Volume_Info(self.img)
            for part in volume:
                if part.flags == pytsk3.TSK_VS_PART_FLAG_ALLOC:
                    offset = part.start * volume.info.block_size
                    try:
                        self.fs_list.append((offset, pytsk3.FS_Info(self.img, offset=offset)))
                    except OSError:
                        pass  # unsupported partition
        if not self.fs_list:
            raise OSError("No supported filesystem found in this source")
        self.fs = dict(self.fs_list)


def is_deleted_file(meta):
    return (meta is not None and meta.type == pytsk3.TSK_FS_META_TYPE_REG
            and bool(meta.flags & pytsk3.TSK_FS_META_FLAG_UNALLOC))


def parse_i_file(data):
    """Read one Recycle Bin $I record: (original path, size, deleted time)."""
    version, size, filetime = struct.unpack("<qqq", data[:24])
    if version == 2:  # Windows 10 / 11
        length = struct.unpack("<i", data[24:28])[0]
        raw = data[28:28 + length * 2]
    elif version == 1:  # Windows 7 / 8
        raw = data[24:24 + 520]
    else:
        raise ValueError("not a valid $I record")
    path = raw.decode("utf-16-le", "replace").split("\x00")[0]
    deleted = datetime(1601, 1, 1, tzinfo=timezone.utc) + timedelta(microseconds=filetime // 10)
    return path, size, deleted


def read_mft(fs, progress, stop):
    """Read the NTFS file table (MFT) directly. Every record keeps the file's name and
    its parent folder, even after the file is deleted. Returns:
      folders  {record: (name, parent)}   deleted  [(record, name, parent, modified)]
      recycle_i / recycle_r  {name after the $I / $R prefix: record} for deleted Recycle Bin files."""
    mft = fs.open_meta(inode=0)
    total = mft.info.meta.size
    head = mft.read_random(0, 1024)
    rec = struct.unpack_from("<I", head, 0x1C)[0] if head[:4] == b"FILE" else 1024
    rec = rec if rec in (1024, 2048, 4096) else 1024
    folders, deleted, recycle_i, recycle_r = {}, [], {}, {}
    step = rec * 4096
    for start in range(0, total, step):
        if stop.is_set():
            break
        progress(start / total, f"Reading the file table... {len(deleted)} deleted files found")
        block = mft.read_random(start, min(step, total - start))
        for k in range(len(block) // rec):
            r = block[k * rec:(k + 1) * rec]
            if r[:4] != b"FILE":
                continue
            flags = struct.unpack_from("<H", r, 0x16)[0]
            best, attr = None, struct.unpack_from("<H", r, 0x14)[0]
            while attr + 24 <= len(r):  # go through the attributes of this record
                kind, length = struct.unpack_from("<II", r, attr)
                if kind == 0xFFFFFFFF or length == 0 or attr + length > len(r):
                    break
                if kind == 0x30 and r[attr + 8] == 0:  # $FILE_NAME (stored inside the record)
                    c = attr + struct.unpack_from("<H", r, attr + 0x14)[0]
                    if c + 0x42 <= len(r):
                        n, space = r[c + 0x40], r[c + 0x41]
                        name = r[c + 0x42:c + 0x42 + n * 2].decode("utf-16-le", "replace")
                        if best is None or (best[3] == 2 and space != 2):  # prefer the long name
                            best = (struct.unpack_from("<Q", r, c)[0] & 0xFFFFFFFFFFFF, name,
                                    struct.unpack_from("<Q", r, c + 0x10)[0], space)
                attr += length
            if best is None:
                continue
            inum, (parent, name, modified, _) = start // rec + k, best
            if flags & 2:
                folders[inum] = (name, parent)
            elif not flags & 1:  # deleted file
                if name[:2] == "$I":
                    recycle_i[name[2:]] = inum
                elif name[:2] == "$R":
                    recycle_r[name[2:]] = inum
                elif not name.startswith("$"):
                    deleted.append((inum, name, parent, modified))
    return folders, deleted, recycle_i, recycle_r


def folder_path(folders, parent):
    parts = []
    while parent != 5 and len(parts) < 64:  # record 5 is the root folder
        if parent not in folders:
            parts.append("?")
            break
        name, parent = folders[parent]
        parts.append(name)
    return "\\" + "\\".join(reversed(parts))


def filetime_to_ts(filetime):
    ts = (filetime - 116444736000000000) / 10_000_000
    return ts if 946684800 <= ts <= 4102444800 else None  # years 2000 - 2100


def ntfs_filesystems(src):
    types = {pytsk3.TSK_FS_TYPE_NTFS, getattr(pytsk3, "TSK_FS_TYPE_NTFS_DETECT", pytsk3.TSK_FS_TYPE_NTFS)}
    return [(o, fs) for o, fs in src.fs_list if fs.info.ftype in types]


def scan_recycle_bin(src, progress, stop):
    """Find files deleted from the Recycle Bin. The $I record gives the original name
    and folder; the matching $R record (same name) holds the file data."""
    ntfs = ntfs_filesystems(src)
    if not ntfs:
        raise OSError("The Recycle Bin scan needs an NTFS drive. "
                      "Use 'All deleted files' for other filesystems.")
    found = []
    for offset, fs in ntfs:
        _, _, recycle_i, recycle_r = read_mft(fs, progress, stop)
        for suffix, inum in recycle_i.items():
            try:
                entry = fs.open_meta(inode=inum)
                meta = entry.info.meta
                if not is_deleted_file(meta) or not 28 <= meta.size <= 1024:
                    continue
                path, size, when = parse_i_file(entry.read_random(0, meta.size))
                local = when.astimezone()
            except (OSError, ValueError, struct.error, OverflowError):
                continue  # not a readable $I record
            if path[1:3] != ":\\" or not 2000 <= when.year <= 2100:
                continue
            found.append(Found(ntpath.basename(path), ntpath.dirname(path), size,
                               f"{local:%d-%m-%Y %H:%M}", when.timestamp(),
                               recycle_r.get(suffix), offset, "Recycle Bin"))
        # data records whose $I name record was already overwritten: still recoverable, name lost
        for suffix, inum in recycle_r.items():
            if suffix in recycle_i:
                continue
            try:
                meta = fs.open_meta(inode=inum).info.meta
            except OSError:
                continue
            if not is_deleted_file(meta) or meta.size == 0:
                continue
            ts = meta.mtime or None
            when = f"{datetime.fromtimestamp(ts):%d-%m-%Y %H:%M}" if ts else ""
            found.append(Found("$R" + suffix, "(original name and folder lost)", meta.size, when, ts,
                               inum, offset, "Recycle Bin"))
    progress(1.0, f"{len(found)} deleted files found")
    return found


def scan_deleted_ntfs(fs, offset, progress, stop):
    """All deleted files on an NTFS drive, with their folders, from the file table."""
    folders, deleted, _, _ = read_mft(fs, progress, stop)
    found = []
    for inum, name, parent, modified in deleted:
        if stop.is_set():
            break
        try:
            meta = fs.open_meta(inode=inum).info.meta
        except OSError:
            continue
        if not is_deleted_file(meta) or meta.size == 0:
            continue
        ts = filetime_to_ts(modified)
        when = f"{datetime.fromtimestamp(ts):%d-%m-%Y %H:%M}" if ts else ""
        found.append(Found(name, folder_path(folders, parent), meta.size, when, ts, inum, offset, "File table"))
    found.sort(key=lambda f: f.ts or 0, reverse=True)  # newest first
    return found


def scan_folders(src, progress, stop):
    """Walk every folder and collect entries the filesystem marks as deleted."""
    found, counter = [], [0]

    def walk(fs, offset, path):
        try:
            directory = fs.open_dir(path)
        except OSError:
            return
        for entry in directory:
            if stop.is_set():
                return
            name = entry.info.name.name.decode("utf-8", "replace")
            meta = entry.info.meta
            if name in (".", "..") or meta is None:
                continue
            counter[0] += 1
            if counter[0] % 200 == 0:
                progress(None, f"Checked {counter[0]} entries... {len(found)} deleted files found")
            deleted = bool(meta.flags & pytsk3.TSK_FS_META_FLAG_UNALLOC)
            if meta.type == pytsk3.TSK_FS_META_TYPE_DIR:
                if not deleted and not (path == "/" and name.startswith("$")):
                    walk(fs, offset, path.rstrip("/") + "/" + name)
            elif deleted and meta.type == pytsk3.TSK_FS_META_TYPE_REG and meta.size > 0:
                ts = meta.mtime or None
                when = f"{datetime.fromtimestamp(ts):%d-%m-%Y %H:%M}" if ts else ""
                found.append(Found(name, path, meta.size, when, ts, meta.addr, offset, "Folder scan"))

    ntfs = dict(ntfs_filesystems(src))
    for offset, fs in src.fs_list:
        if offset in ntfs:
            found += scan_deleted_ntfs(fs, offset, progress, stop)
        else:
            walk(fs, offset, "/")
    progress(1.0, f"{len(found)} deleted files found")
    return found
