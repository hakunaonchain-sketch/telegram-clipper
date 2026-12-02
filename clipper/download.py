import re, subprocess, sys
from pathlib import Path

def fetch(url, outdir):
    """Download a link to outdir/source.mp4. Google Drive links via gdown, everything else via yt-dlp."""
    outdir = Path(outdir); outdir.mkdir(parents=True, exist_ok=True)
    dest = outdir / "source.mp4"
    if re.search(r"drive\.google\.com|docs\.google\.com", url):
        subprocess.run([sys.executable, "-m", "gdown", "--fuzzy", url, "-O", str(dest)], check=True, capture_output=True, text=True)
        return dest
    p = subprocess.run([sys.executable, "-m", "yt_dlp", "-f", "bv*[height<=1080]+ba/b[height<=1080]/b", "--merge-output-format", "mp4", "--no-playlist",
                        "--max-filesize", "3G", "-o", str(outdir / "source.%(ext)s"), url], capture_output=True, text=True)
    if p.returncode != 0:
        tail = (p.stderr or p.stdout)[-400:]
        hint = " YouTube often blocks GitHub's servers (bot check). Try a Google Drive link or upload a file under 20 MB." if "youtube" in url or "youtu.be" in url else ""
        raise RuntimeError(f"Download failed: {tail.strip()}{hint}")
    found = sorted(outdir.glob("source.*"))
    if not found: raise RuntimeError("Download produced no file")
    return found[0]
