# Advanced Data Recovery Software

A Python desktop application (Windows) that finds deleted files on a drive or disk image and recovers them.
Jais Jojen, BCA Semester VI, St. Berchmans College (Autonomous)

## Easy start (Windows)
Double-click **Start.bat** and click **Yes** when Windows asks for permission. It installs what is needed and opens the software as Administrator.

## Or from Command Prompt
### Install (once)
```
python -m pip install -r requirements.txt
```

### Run
Open **Command Prompt as Administrator** (needed to read a drive), then:
```
cd path\to\data_recovery_software
python app.py
```
Disk images (.dd, .img, .vhd) do not need administrator rights.

## How to use
1. Choose a drive (for example `C:`) or click **Open image...**.
2. Choose the scan type and click **Scan**.
   - *Recycle Bin files*: NTFS drives only. Shows the original name and folder of files deleted from the Recycle Bin.
   - *All deleted files*: every deleted file (for example Shift+Delete) with its folder. On NTFS it reads the file table directly; on FAT and others it walks the folders.
3. Search or filter the results. Click a file to preview images and text.
4. Select one or more files, choose a folder on a **different drive**, and click **Recover selected**.
   Each recovered file is hashed (SHA-256) and the saved copy is checked against it.
5. **Find duplicates** compares found files by hash. **History** reloads earlier scans. **Report** saves an HTML report.

## Files
| File | Purpose |
|---|---|
| app.py | Window (CustomTkinter): scan, filter, preview, recover, history, report |
| scanner.py | Reads drives and images with pytsk3, reads the NTFS file table, finds deleted files and Recycle Bin records |
| recovery.py | Recovery Possibility, recovery, SHA-256 check, duplicate detection |
| database.py | SQLite history (`recovery_history.db`, created on first run) |
| report.py | HTML report generator |

## Limits
Recovery is not guaranteed. Data that was overwritten, or erased by SSD TRIM, cannot be recovered.
The drive being scanned is only read, never written to.
