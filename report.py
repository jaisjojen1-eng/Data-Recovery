"""Report generator: saves an HTML report of one scan and its recoveries."""
from html import escape

import database


def generate(sid, path):
    s = database.session(sid)
    items = database.load_items(sid)
    done = database.recoveries(sid, limit=100000)
    verified = sum(1 for r in done if r[5])
    rows = "".join(
        f"<tr><td>{escape(i.name)}</td><td>{escape(i.folder)}</td><td>{i.size}</td>"
        f"<td>{escape(i.when)}</td><td>{i.chance}</td></tr>" for i in items)
    rec = "".join(
        f"<tr><td>{escape(r[1])}</td><td>{escape(r[3])}</td><td>{r[4][:16]}...</td>"
        f"<td>{'Yes' if r[5] else 'No'}</td><td>{r[0]}</td></tr>" for r in done)
    page = f"""<!DOCTYPE html><html><head><meta charset="utf-8"><title>Recovery report</title>
<style>body{{font-family:Segoe UI,Arial,sans-serif;margin:30px}}table{{border-collapse:collapse;width:100%}}
td,th{{border:1px solid #999;padding:5px;text-align:left;font-size:13px}}th{{background:#1F3864;color:white}}</style></head><body>
<h1>Advanced Data Recovery Software: Recovery Report</h1>
<p><b>Source:</b> {escape(s[1])}<br><b>Scan type:</b> {s[2]}<br><b>Scan time:</b> {s[3]}</p>
<p><b>Deleted files found:</b> {s[4]}<br><b>Recovery attempts:</b> {len(done)}<br>
<b>Verified (SHA-256 matches):</b> {verified}</p>
<h2>Files found</h2><table><tr><th>Name</th><th>Original folder</th><th>Size (bytes)</th><th>Date</th><th>Chance</th></tr>{rows}</table>
<h2>Recoveries</h2><table><tr><th>File</th><th>Saved to</th><th>SHA-256</th><th>Verified</th><th>Time</th></tr>{rec}</table>
<p><i>Recovery cannot be guaranteed when data has been overwritten or erased by SSD TRIM.</i></p></body></html>"""
    with open(path, "w", encoding="utf-8") as f:
        f.write(page)
    return path
