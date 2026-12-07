#!/usr/bin/python3
"""Team-side upload of the ENCRYPTED settings archives (output of settings-backup.py) to the team's private HF dataset. Cyber-signed destinations: team HF (private) + team Drive (private folder). Andro's own copy is NOT here (destination pending).
usage: settings-upload.py ARCHIVE_DIR TOKEN_FILE [DATASET_ID]
Only files named settings-*.tgz.enc that start with the openssl 'Salted__' header and are <= 1 MB are sent; anything else is ignored. Plain JSON is never uploaded.
The dataset is created private. Privacy is verified through the API BEFORE the first upload and again AFTER it; if either check says not private, nothing more is sent and the line is loud.
Keeps the latest 14 archives in the dataset. The token is read from a file at run time and never printed. One result line; failure is a loud line and exit 1, no retry loop.
Drive: the team Drive copy is done by the agent with the Drive tool; `--drive-plan LISTING_FILE` prints which names to keep and which to delete (latest 14) so retention is the same."""
import re, sys
from pathlib import Path

KEEP = 14; MAX_BYTES = 1024 * 1024; DEFAULT_ID = "instinct-helper-26895/clouddesk-settings"
NAME_RE = re.compile(r"^settings-\d{4}-\d{2}-\d{2}-[0-9a-f]{8}\.tgz\.enc$")

def candidates(d: Path):
    out = []
    for p in sorted(d.iterdir()):
        if p.is_symlink() or not p.is_file() or not NAME_RE.match(p.name) or p.stat().st_size > MAX_BYTES: continue
        try:
            with p.open("rb") as f: head = f.read(8)
        except OSError: continue
        if head == b"Salted__": out.append(p)
    return out

def retention(names, keep=KEEP):
    ordered = sorted(set(n for n in names if NAME_RE.match(n)), reverse=True)  # date then hash; newest date first
    return ordered[:keep], ordered[keep:]

class Hub:
    """Real transport (huggingface_hub, imported lazily). Tests replace this class."""
    def __init__(self, token: str):
        from huggingface_hub import HfApi
        self.api = HfApi(token=token)
    def create(self, rid): self.api.create_repo(rid, repo_type="dataset", private=True, exist_ok=True)
    def is_private(self, rid): return self.api.dataset_info(rid).private
    def list(self, rid): return list(self.api.list_repo_files(rid, repo_type="dataset"))
    def put(self, rid, path: Path): self.api.upload_file(path_or_fileobj=str(path), path_in_repo=path.name, repo_id=rid, repo_type="dataset")
    def delete(self, rid, name): self.api.delete_file(name, repo_id=rid, repo_type="dataset")

def run(d: Path, token: str, rid: str, hub) -> str:
    files = candidates(d)
    if not files: raise RuntimeError("no encrypted archive to upload")
    hub.create(rid)
    if hub.is_private(rid) is not True: raise RuntimeError("dataset not private before upload")
    remote = set(hub.list(rid)); sent = 0
    for p in files:
        if p.name not in remote: hub.put(rid, p); sent += 1
    if hub.is_private(rid) is not True: raise RuntimeError("dataset not private after upload")
    keep, drop = retention(hub.list(rid))
    for n in drop: hub.delete(rid, n)
    return f"settings upload ok: sent={sent} kept={len(keep)} deleted={len(drop)} private=verified"

def main(argv, hub_cls=Hub) -> int:
    try:
        if len(argv) == 4 and argv[1] == "--drive-plan":
            keep, drop = retention(Path(argv[2]).read_text().split()); print("KEEP " + " ".join(keep)); print("DELETE " + " ".join(drop)); return 0
        if len(argv) not in (3, 4): raise RuntimeError("usage")
        d, tok = Path(argv[1]), Path(argv[2])
        if not d.is_dir() or not tok.is_file(): raise RuntimeError("missing input or token file")
        rid = argv[3] if len(argv) == 4 else DEFAULT_ID
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,39}/[A-Za-z0-9][A-Za-z0-9_.-]{0,59}", rid): raise RuntimeError("bad dataset id")
        print(run(d, tok.read_text().strip(), rid, hub_cls(tok.read_text().strip()))); return 0
    except Exception as e:
        print(f"!!!!!! SETTINGS UPLOAD FAILED: {type(e).__name__}: {str(e)[:80]} !!!!!!"); return 1

if __name__ == "__main__": sys.exit(main(sys.argv))
