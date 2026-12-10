#!/usr/bin/python3
"""One-button "Activer": internet -> signed directory -> the relay proves it holds the pinned key (nonce challenge) -> relay.conf in the
local state dir. Sends no machine information at all; registration (and the pairing code the owner approves) happens afterwards, in the link.
Local only: called by the panel agent for the person at this keyboard, never a team tool. The file holds the URL only; the machine secret stays in link.json."""
from __future__ import annotations
import base64, os, secrets, urllib.error, urllib.request
from pathlib import Path
import clouddesk_directory as D

class ActivateError(Exception):
    MSG = {
        "net": ("Pas d'Internet. Connecte-toi d'abord, puis réessaie.", "لا يوجد إنترنت. اتصل أولا ثم أعد المحاولة."),
        "hello": ("Le serveur de l'équipe n'a pas prouvé son identité: rien n'a été envoyé.", "خادم الفريق لم يثبت هويته: لم يُرسل شيء."),
        "nokey": ("Clé de l'équipe absente de cette image.", "مفتاح الفريق غير موجود في هذه الصورة."),
        "code": ("Le code doit avoir 8 chiffres (celui reçu sur WhatsApp).", "يجب أن يتكون الرمز من 8 أرقام (الذي وصلك على واتساب)."),
        "write": ("Impossible d'enregistrer l'adresse sur cet ordinateur.", "تعذر حفظ العنوان على هذا الحاسوب."),
    }
    def __init__(self, code): super().__init__(code); self.code = code
    @property
    def fr(self): return self.MSG[self.code][0]
    @property
    def ar(self): return self.MSG[self.code][1]

def relay_proves_identity(url: str, pub_b64: str, nonce: str | None = None, opener=None, timeout: float = 10.0) -> bool:
    """GET <url>/machine/hello?n=<random 32 hex>; the answer must be a valid signature of "cd-hello|"+n by the pinned relay key. No redirect, https only."""
    if not D.valid_relay_url(url): return False
    n = nonce or secrets.token_hex(16)
    op = opener or urllib.request.build_opener(D._NoRedirect, urllib.request.HTTPSHandler())
    try:
        with op.open(urllib.request.Request(url.rstrip("/") + "/machine/hello?n=" + n, headers={"User-Agent": "clouddesk-link/1.0"}), timeout=timeout) as r:
            if r.status != 200: return False
            import json; sig = json.loads(r.read(2048).decode("utf-8"))["sig"]
        return D._verify(D._pub(pub_b64), sig, ("cd-hello|" + n).encode())
    except (urllib.error.URLError, OSError, ValueError, KeyError, TypeError): return False

def _first(path: Path) -> str:
    try: return next((l.strip() for l in path.read_text().splitlines() if l.strip() and not l.startswith("#")), "")
    except OSError: return ""

def write_conf(state_dir: Path, url: str) -> None:
    state_dir = Path(state_dir); state_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    tmp = state_dir / "relay.conf.tmp"; fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)   # 0600 from creation
    with os.fdopen(fd, "w") as h: h.write(url + "\n")
    os.replace(tmp, state_dir / "relay.conf")

def write_code(state_dir: Path, code: str) -> None:
    """One-shot file read by the link at its next start, sent once as pair_code, then deleted. 0600 from creation; never logged."""
    state_dir = Path(state_dir); state_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    tmp = state_dir / "activation-code.tmp"; fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as h: h.write(code + "\n")
    os.replace(tmp, state_dir / "activation-code")

def activate(state_dir: Path, conf_dir="/etc/clouddesk", net_ok=lambda: True, fetcher=D.fetch, prover=relay_proves_identity, audit=lambda *a, **k: None, now=None, code: str = "", enroll: bool = False) -> dict:
    """Return {"relay_host", "seq"} or raise DirectoryError / ActivateError (each with fr/ar). Writes relay.conf and the one-shot code file only after everything verified."""
    code = str(code or "").strip()
    if enroll and not code: pass   # automatic first-boot path: the link sends the baked enrollment token (see clouddesk_link._enroll); no code is written
    elif not (len(code) == 8 and code.isascii() and code.isdigit()): audit("activate", result="code"); raise ActivateError("code")
    if not net_ok(): audit("activate", result="net"); raise ActivateError("net")
    pub = _first(Path(conf_dir) / "relay-pubkey")
    if not pub: audit("activate", result="nokey"); raise ActivateError("nokey")
    try: d = D.resolve(state_dir, conf_dir, now=now, fetcher=fetcher)
    except D.DirectoryError as e: audit("activate", result="directory:" + e.code); raise
    if not prover(d["relay_url"], pub): audit("activate", result="hello", seq=d["seq"]); raise ActivateError("hello")
    try:
        write_conf(state_dir, d["relay_url"])
        if code: write_code(state_dir, code)
    except OSError: audit("activate", result="write", seq=d["seq"]); raise ActivateError("write") from None
    audit("activate", result="ok", seq=d["seq"]); return {"relay_host": d["relay_url"].split("//", 1)[1].split("/")[0], "seq": d["seq"]}
