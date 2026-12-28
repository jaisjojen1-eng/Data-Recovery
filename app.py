"""Advanced Data Recovery Software - main window.
Run from a Command Prompt opened as Administrator:  python app.py
"""
import io
import os
import queue
import threading
import time
import webbrowser
from tkinter import filedialog, messagebox, ttk

import customtkinter as ctk
from PIL import Image

import database
import recovery
import report
import scanner

MB = 1024 * 1024


def drive_list():
    try:
        import psutil
        drives = [p.device[:2] for p in psutil.disk_partitions() if len(p.device) >= 2 and p.device[1] == ":"]
        return drives or ["C:"]
    except Exception:
        return ["C:"]


def human(size):
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            return f"{size:.0f} {unit}" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024


class App(ctk.CTk):
    def __init__(self):
        ctk.set_appearance_mode("light")
        ctk.set_default_color_theme("blue")
        super().__init__()
        self.title("Advanced Data Recovery Software")
        self.geometry("1100x760")
        self.minsize(950, 650)
        self.items, self.src, self.source_path, self.session_id = [], None, "", None
        self.queue, self.stop, self.busy, self.pulsing = queue.Queue(), threading.Event(), False, False
        self.blank = ctk.CTkImage(Image.new("RGBA", (1, 1)), size=(1, 1))
        self.build()
        self.after(100, self.poll)

    # ---------------- layout ----------------
    def build(self):
        top = ctk.CTkFrame(self)
        top.pack(fill="x", padx=10, pady=(10, 4))
        ctk.CTkLabel(top, text="Source:").pack(side="left", padx=(8, 4))
        self.source_box = ctk.CTkComboBox(top, values=drive_list(), width=260)
        self.source_box.pack(side="left")
        ctk.CTkButton(top, text="Open image...", width=110, command=self.pick_image).pack(side="left", padx=6)
        self.mode_box = ctk.CTkOptionMenu(top, values=["Recycle Bin files", "All deleted files"], width=160)
        self.mode_box.pack(side="left", padx=6)
        self.scan_btn = ctk.CTkButton(top, text="Scan", width=80, command=self.start_scan)
        self.scan_btn.pack(side="left", padx=4)
        self.stop_btn = ctk.CTkButton(top, text="Stop", width=80, fg_color="gray", state="disabled",
                                      command=self.stop.set)
        self.stop_btn.pack(side="left", padx=4)

        self.bar = ctk.CTkProgressBar(self)
        self.bar.set(0)
        self.bar.pack(fill="x", padx=12, pady=(6, 0))
        self.status = ctk.CTkLabel(self, anchor="w", text="Choose a drive or disk image, then click Scan.")
        self.status.pack(fill="x", padx=14)
        if not scanner.is_admin():
            self.status.configure(text="Not running as Administrator: scanning drives will fail. "
                                       "Disk images still work.", text_color="#C00000")

        flt = ctk.CTkFrame(self)
        flt.pack(fill="x", padx=10, pady=4)
        ctk.CTkLabel(flt, text="Search:").pack(side="left", padx=(8, 4))
        self.search = ctk.CTkEntry(flt, width=200, placeholder_text="name or folder")
        self.search.pack(side="left")
        self.search.bind("<KeyRelease>", lambda e: self.populate())
        self.type_box = self.menu(flt, ["All types"] + list(scanner.FILE_TYPES) + ["Other"])
        self.size_box = self.menu(flt, ["Any size", "Under 1 MB", "1 - 100 MB", "Over 100 MB"])
        self.date_box = self.menu(flt, ["Any date", "Last 7 days", "Last 30 days"])
        self.count = ctk.CTkLabel(flt, text="")
        self.count.pack(side="right", padx=10)

        frame = ctk.CTkFrame(self)
        frame.pack(fill="both", expand=True, padx=10, pady=4)
        style = ttk.Style()
        style.theme_use("clam")
        style.configure("Treeview", rowheight=24, font=("Segoe UI", 10))
        style.configure("Treeview.Heading", font=("Segoe UI", 10, "bold"))
        cols = (("name", "File name", 200), ("folder", "Original folder", 290), ("size", "Size", 80),
                ("date", "Date", 120), ("chance", "Chance", 70), ("dup", "Duplicate", 70), ("kind", "Found by", 100))
        self.tree = ttk.Treeview(frame, columns=[c[0] for c in cols], show="headings", selectmode="extended")
        for key, title, width in cols:
            self.tree.heading(key, text=title)
            self.tree.column(key, width=width, anchor="e" if key == "size" else "w")
        scroll = ttk.Scrollbar(frame, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=scroll.set)
        self.tree.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")
        self.tree.bind("<<TreeviewSelect>>", self.on_select)

        bottom = ctk.CTkFrame(self)
        bottom.pack(fill="x", padx=10, pady=(4, 10))
        box = ctk.CTkFrame(bottom, width=300, height=190)
        box.pack(side="left", padx=8, pady=8)
        box.pack_propagate(False)
        self.preview = ctk.CTkLabel(box, text="Preview", wraplength=280, justify="left",
                                    font=("Consolas", 11), image=self.blank, compound="top")
        self.preview.pack(expand=True, fill="both", padx=4, pady=4)

        right = ctk.CTkFrame(bottom, fg_color="transparent")
        right.pack(side="left", fill="both", expand=True, padx=8)
        ctk.CTkLabel(right, text="Save recovered files to (use a different drive):").pack(anchor="w")
        row = ctk.CTkFrame(right, fg_color="transparent")
        row.pack(fill="x", pady=4)
        self.dest = ctk.CTkEntry(row, width=400)
        self.dest.pack(side="left")
        ctk.CTkButton(row, text="Browse...", width=90, command=self.pick_dest).pack(side="left", padx=6)
        row = ctk.CTkFrame(right, fg_color="transparent")
        row.pack(fill="x", pady=4)
        self.recover_btn = ctk.CTkButton(row, text="Recover selected", width=150, command=self.start_recover)
        self.recover_btn.pack(side="left")
        for text, cmd in (("Find duplicates", self.start_duplicates), ("History", self.show_history),
                          ("Report", self.make_report)):
            ctk.CTkButton(row, text=text, width=110, command=cmd).pack(side="left", padx=6)
        self.result = ctk.CTkLabel(right, text="", anchor="w", justify="left", wraplength=620)
        self.result.pack(fill="x", pady=4)

    def menu(self, parent, values):
        m = ctk.CTkOptionMenu(parent, values=values, width=120, command=lambda v: self.populate())
        m.pack(side="left", padx=6)
        return m

    # ---------------- helpers ----------------
    def pick_image(self):
        path = filedialog.askopenfilename(title="Select a disk image", filetypes=[
            ("Disk images", "*.dd *.img *.raw *.vhd *.001 *.bin"), ("All files", "*.*")])
        if path:
            self.source_box.set(path)

    def pick_dest(self):
        folder = filedialog.askdirectory(title="Choose where to save recovered files")
        if folder:
            self.dest.delete(0, "end")
            self.dest.insert(0, folder)

    def source_text(self):
        text = self.source_box.get().strip()
        if len(text) == 2 and text[1] == ":":
            return text.upper()
        return text

    def raw_path(self, text):
        return "\\\\.\\" + text if len(text) == 2 and text[1] == ":" else text

    def set_busy(self, busy):
        self.busy = busy
        self.scan_btn.configure(state="disabled" if busy else "normal")
        self.recover_btn.configure(state="disabled" if busy else "normal")
        self.stop_btn.configure(state="normal" if busy else "disabled", fg_color="#C00000" if busy else "gray")
        if not busy:
            if self.pulsing:
                self.bar.stop()
                self.bar.configure(mode="determinate")
                self.pulsing = False
            self.bar.set(0)

    def set_progress(self, frac, text):
        if frac is None:
            if not self.pulsing:
                self.bar.configure(mode="indeterminate")
                self.bar.start()
                self.pulsing = True
        else:
            if self.pulsing:
                self.bar.stop()
                self.bar.configure(mode="determinate")
                self.pulsing = False
            self.bar.set(frac)
        self.status.configure(text=text, text_color=("black", "white"))

    def ensure_source(self):
        if self.src is None:
            self.src = scanner.Source(self.raw_path(self.source_path))
        return self.src

    # ---------------- table ----------------
    def visible(self, it):
        q = self.search.get().strip().lower()
        if q and q not in it.name.lower() and q not in it.folder.lower():
            return False
        if self.type_box.get() != "All types" and scanner.category(it.name) != self.type_box.get():
            return False
        size = self.size_box.get()
        if (size == "Under 1 MB" and it.size >= MB) or (size == "1 - 100 MB" and not MB <= it.size <= 100 * MB) \
                or (size == "Over 100 MB" and it.size <= 100 * MB):
            return False
        days = {"Last 7 days": 7, "Last 30 days": 30}.get(self.date_box.get())
        if days and (not it.ts or it.ts < time.time() - days * 86400):
            return False
        return True

    def populate(self):
        self.tree.delete(*self.tree.get_children())
        shown = 0
        for i, it in enumerate(self.items):
            if self.visible(it):
                self.tree.insert("", "end", iid=str(i), values=(
                    it.name, it.folder, human(it.size), it.when, it.chance, it.dup, it.kind))
                shown += 1
        self.count.configure(text=f"Showing {shown} of {len(self.items)}")

    def selected(self):
        return [self.items[int(i)] for i in self.tree.selection()]

    def on_select(self, _event):
        sel = self.selected()
        if len(sel) == 1:
            self.show_preview(sel[0])
        else:
            self.preview.configure(image=self.blank, text=f"{len(sel)} files selected")

    def show_preview(self, item):
        try:
            if item.inode is None:
                raise ValueError("no data")
            group = scanner.category(item.name)
            data = recovery.read_bytes(self.ensure_source(), item, 5 * MB if group == "Images" else 2048)
            if group == "Images":
                img = Image.open(io.BytesIO(data))
                img.thumbnail((280, 170))
                self.pimg = ctk.CTkImage(img, size=img.size)
                self.preview.configure(image=self.pimg, text="")
            elif data and sum(b >= 32 or b in (9, 10, 13) for b in data) / len(data) > 0.95:
                self.preview.configure(image=self.blank, text=data.decode("utf-8", "replace")[:500])
            else:
                self.preview.configure(image=self.blank, text="No preview for this file type")
        except Exception:
            self.preview.configure(image=self.blank, text="Preview not available")

    # ---------------- scan ----------------
    def start_scan(self):
        text = self.source_text()
        if not text:
            return messagebox.showwarning("Source", "Choose a drive or a disk image first.")
        if len(text) == 2 and text[1] == ":" and not scanner.is_admin():
            return messagebox.showerror("Administrator needed",
                                        "Scanning a drive needs administrator rights.\n"
                                        "Close this window and run it from a Command Prompt opened as Administrator.")
        self.items, self.src, self.session_id = [], None, None
        self.populate()
        self.stop.clear()
        self.set_busy(True)
        self.set_progress(None, "Opening the source (read-only)...")
        threading.Thread(target=self.scan_worker, args=(text, self.mode_box.get()), daemon=True).start()

    def scan_worker(self, text, mode):
        put = self.queue.put
        try:
            src = scanner.Source(self.raw_path(text))
            progress = lambda frac, msg: put(("progress", frac, msg))
            scan = scanner.scan_recycle_bin if mode == "Recycle Bin files" else scanner.scan_folders
            items = scan(src, progress, self.stop)
            for i, it in enumerate(items):
                if self.stop.is_set():
                    break
                progress(i / len(items), f"Checking recovery chances... {i + 1} of {len(items)}")
                it.chance = recovery.estimate(src, it)
            try:
                sid = database.save_scan(text, mode, items)
            except Exception:  # history could not be saved; still show the results
                sid = None
            put(("scan_done", src, text, items, sid, self.stop.is_set()))
        except Exception as e:
            put(("error", f"Scan failed: {e}"))

    # ---------------- recovery ----------------
    def start_recover(self):
        sel = self.selected()
        folder = self.dest.get().strip()
        if not sel:
            return messagebox.showinfo("Recover", "Select one or more files in the table first.")
        if not folder or not os.path.isdir(folder):
            return messagebox.showinfo("Recover", "Choose a folder to save the recovered files in.")
        same = os.path.splitdrive(os.path.abspath(folder))[0].upper() == self.source_text().upper()
        if same and not messagebox.askyesno(
                "Same drive", "Saving on the drive you are recovering from can overwrite other deleted files.\n"
                              "Continue anyway?"):
            return
        self.stop.clear()
        self.set_busy(True)
        threading.Thread(target=self.recover_worker, args=(sel, folder), daemon=True).start()

    def recover_worker(self, sel, folder):
        put, ok, lines = self.queue.put, 0, []
        try:
            src = self.ensure_source()
            for i, it in enumerate(sel):
                put(("progress", i / len(sel), f"Recovering {it.name}... ({i + 1} of {len(sel)})"))
                if it.inode is None:
                    lines.append(f"{it.name}: no data found")
                    continue
                try:
                    r = recovery.recover(src, it, folder)
                except Exception as e:
                    lines.append(f"{it.name}: failed ({e})")
                    continue
                if it.db_id:
                    database.save_recovery(it, r["path"], r["sha256"], r["verified"])
                state = "OK" if r["verified"] and r["complete"] else "WARNING: " + (
                    "only part of the file was recovered" if not r["complete"] else "hash mismatch")
                ok += r["verified"] and r["complete"]
                lines.append(f"{os.path.basename(r['path'])}: {state}  SHA-256 {r['sha256'][:16]}...")
            put(("recover_done", f"Recovered {ok} of {len(sel)} files to {folder}", "\n".join(lines)))
        except Exception as e:
            put(("error", f"Recovery failed: {e}"))

    # ---------------- duplicates, history, report ----------------
    def start_duplicates(self):
        if not self.items:
            return messagebox.showinfo("Duplicates", "Scan first.")
        self.stop.clear()
        self.set_busy(True)
        threading.Thread(target=self.duplicate_worker, daemon=True).start()

    def duplicate_worker(self):
        try:
            n = recovery.find_duplicates(self.ensure_source(), self.items,
                                         lambda f, t: self.queue.put(("progress", f, t)), self.stop)
            database.update_hashes(self.items)
            self.queue.put(("duplicates_done", n))
        except Exception as e:
            self.queue.put(("error", f"Duplicate check failed: {e}"))

    def make_report(self):
        if not self.session_id:
            return messagebox.showinfo("Report", "Scan (or load a scan from History) first.")
        path = filedialog.asksaveasfilename(defaultextension=".html", initialfile="recovery_report.html",
                                            filetypes=[("HTML report", "*.html")])
        if path:
            report.generate(self.session_id, path)
            self.result.configure(text=f"Report saved: {path}")
            webbrowser.open("file:///" + path.replace("\\", "/"))

    def show_history(self):
        win = ctk.CTkToplevel(self)
        win.title("History")
        win.geometry("950x520")
        win.after(200, win.lift)
        ctk.CTkLabel(win, text="Previous scans (select one and click Load)", anchor="w").pack(fill="x", padx=10, pady=(10, 0))
        scans = ttk.Treeview(win, columns=("id", "source", "type", "time", "files"), show="headings", height=7)
        for key, title, w in (("id", "No.", 50), ("source", "Source", 330), ("type", "Scan type", 140),
                              ("time", "Time", 150), ("files", "Files found", 90)):
            scans.heading(key, text=title)
            scans.column(key, width=w)
        scans.pack(fill="x", padx=10, pady=4)
        for r in database.sessions():
            scans.insert("", "end", values=r)

        def load():
            sel = scans.selection()
            if not sel:
                return
            sid, source, mode = scans.item(sel[0])["values"][:3]
            self.session_id, self.items, self.src = int(sid), database.load_items(int(sid)), None
            self.source_path = str(source)
            self.source_box.set(str(source))
            self.mode_box.set(str(mode))
            self.populate()
            self.status.configure(text=f"Loaded scan {sid}. To recover, the source must be available again.")
            win.destroy()
        ctk.CTkButton(win, text="Load selected scan", command=load).pack(pady=4)
        ctk.CTkLabel(win, text="Recent recoveries", anchor="w").pack(fill="x", padx=10, pady=(8, 0))
        rec = ttk.Treeview(win, columns=("time", "name", "saved", "ok"), show="headings", height=9)
        for key, title, w in (("time", "Time", 140), ("name", "File", 180), ("saved", "Saved to", 480), ("ok", "Verified", 70)):
            rec.heading(key, text=title)
            rec.column(key, width=w)
        rec.pack(fill="both", expand=True, padx=10, pady=4)
        for r in database.recoveries():
            rec.insert("", "end", values=(r[0], r[1], r[3], "Yes" if r[5] else "No"))

    # ---------------- messages from worker threads ----------------
    def poll(self):
        try:
            while True:
                msg = self.queue.get_nowait()
                kind = msg[0]
                if kind == "progress":
                    self.set_progress(msg[1], msg[2])
                elif kind == "scan_done":
                    _, self.src, self.source_path, self.items, self.session_id, stopped = msg
                    self.set_busy(False)
                    self.populate()
                    self.status.configure(text=("Scan stopped. " if stopped else "Scan finished. ")
                                               + f"{len(self.items)} deleted files found."
                                               + ("" if self.session_id else " (History could not be saved.)"))
                elif kind == "recover_done":
                    self.set_busy(False)
                    self.status.configure(text=msg[1])
                    self.result.configure(text=msg[2])
                    messagebox.showinfo("Recovery finished", msg[1] + "\n\n" + msg[2])
                elif kind == "duplicates_done":
                    self.set_busy(False)
                    self.populate()
                    self.status.configure(text=f"{msg[1]} files are duplicates of another found file.")
                elif kind == "error":
                    self.set_busy(False)
                    self.status.configure(text=msg[1], text_color="#C00000")
                    messagebox.showerror("Error", msg[1])
        except queue.Empty:
            pass
        self.after(100, self.poll)


if __name__ == "__main__":
    App().mainloop()
