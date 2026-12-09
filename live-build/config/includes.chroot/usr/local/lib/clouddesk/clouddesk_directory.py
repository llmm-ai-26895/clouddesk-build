#!/usr/bin/python3
"""Signed relay directory: where the team relay address comes from, so the public image holds no relay URL.
The image pins ONE offline root key (/etc/clouddesk/directory-root). The directory file (a static https file) carries a short-lived
signing key certified by that root, and a payload signed by that key: {v, relay_url, seq, issued_at, expires_at, min_client_version}.
Verified here: both signatures, expiry (max 48 h) with issued-at, a clock that is not before the image build date, a seq that never goes
backwards, a sane https relay URL (real host, no userinfo/fragment/query), the client version floor. The fetch never follows a redirect,
is https only, is size-capped, and reads only the one pinned directory URL. Nothing here sends any machine information."""
from __future__ import annotations
import base64, email.utils, json, re, time, urllib.error, urllib.parse, urllib.request
from pathlib import Path

CLIENT_VERSION = 1
MAX_BYTES = 8192
MAX_LIFETIME = 48 * 3600
SKEW = 300

class DirectoryError(Exception):
    """code is a short machine word; fr/ar are the messages shown in the panel. Never wedges anything: the caller just shows it."""
    MSG = {
        "fetch": ("Annuaire de l'équipe injoignable. Vérifie Internet et réessaie.", "تعذر الوصول إلى دليل الفريق. تحقق من الإنترنت وأعد المحاولة."),
        "format": ("Annuaire illisible.", "دليل غير مقروء."),
        "signature": ("Annuaire non authentique: refusé.", "الدليل غير موثوق: مرفوض."),
        "expired": ("Annuaire périmé. Réessaie plus tard.", "الدليل منتهي. أعد المحاولة لاحقا."),
        "clock": ("L'heure de l'ordinateur semble fausse. Connecte Internet une minute puis réessaie.", "ساعة الحاسوب غير صحيحة. اتصل بالإنترنت دقيقة ثم أعد المحاولة."),
        "rollback": ("Annuaire plus ancien que le dernier connu: refusé.", "الدليل أقدم من آخر دليل معروف: مرفوض."),
        "url": ("Adresse d'équipe refusée.", "عنوان الفريق مرفوض."),
        "version": ("Cette version de CloudDesk est trop ancienne. Utilise la dernière image.", "هذه النسخة قديمة. استخدم أحدث صورة."),
        "config": ("Annuaire non configuré dans cette image.", "الدليل غير مضبوط في هذه الصورة."),
    }
    def __init__(self, code: str): super().__init__(code); self.code = code
    @property
    def fr(self): return self.MSG[self.code][0]
    @property
    def ar(self): return self.MSG[self.code][1]

def canonical(o) -> bytes: return json.dumps(o, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")

def _pub(b64: str):
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    raw = base64.b64decode(b64.strip(), validate=True)
    if len(raw) != 32: raise ValueError("key length")
    return Ed25519PublicKey.from_public_bytes(raw)

def _verify(pub, sig_b64: str, msg: bytes) -> bool:
    from cryptography.exceptions import InvalidSignature
    try: pub.verify(base64.b64decode(sig_b64, validate=True), msg); return True
    except (InvalidSignature, ValueError, TypeError): return False

def valid_relay_url(u) -> bool:
    if not isinstance(u, str) or not (8 <= len(u) <= 200) or not u.isascii() or any(c in u for c in " \t\r\n\\"): return False
    p = urllib.parse.urlsplit(u)
    if p.scheme != "https" or not p.hostname or p.username is not None or p.password is not None or p.fragment or p.query: return False
    h = p.hostname
    if not re.fullmatch(r"[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+", h) or re.fullmatch(r"[0-9.]+", h): return False   # a real DNS name, never an IP literal
    try: port = p.port
    except ValueError: return False
    return port in (None, 443)

def verify(raw: bytes, root_b64: str, now: float, build_epoch: float, last_seq: int = 0, client_version: int = CLIENT_VERSION) -> dict:
    """Return the verified payload or raise DirectoryError."""
    try:
        if len(raw) > MAX_BYTES: raise ValueError
        env = json.loads(raw.decode("utf-8")); cert = env["cert"]; payload_s = env["payload"]
        if not (isinstance(cert, dict) and isinstance(payload_s, str) and isinstance(env["cert_sig"], str) and isinstance(env["sig"], str)): raise ValueError
        root = _pub(root_b64); key = _pub(cert["pub"]); not_after = float(cert["not_after"])
    except (ValueError, KeyError, TypeError, UnicodeDecodeError): raise DirectoryError("format") from None
    if not _verify(root, env["cert_sig"], b"cd-dir-cert|" + canonical(cert)) or not _verify(key, env["sig"], b"cd-dir|" + payload_s.encode("utf-8")): raise DirectoryError("signature")
    try:
        p = json.loads(payload_s); seq = int(p["seq"]); iat = float(p["issued_at"]); exp = float(p["expires_at"]); url = p["relay_url"]; mcv = int(p.get("min_client_version", 0))
        if p.get("v") != 1 or isinstance(p["seq"], bool): raise ValueError
    except (ValueError, KeyError, TypeError): raise DirectoryError("format") from None
    if now < build_epoch: raise DirectoryError("clock")          # a live session clock before NTP can sit in the past: refuse rather than accept an old file
    if exp - iat <= 0 or exp - iat > MAX_LIFETIME or now > exp or now > not_after: raise DirectoryError("expired")
    if now < iat - SKEW: raise DirectoryError("clock")
    if seq < last_seq: raise DirectoryError("rollback")
    if not valid_relay_url(url): raise DirectoryError("url")
    if mcv > client_version: raise DirectoryError("version")
    return {"relay_url": url.rstrip("/"), "seq": seq, "expires_at": exp}

class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k): return None

def fetch(url: str, timeout: float = 10.0) -> bytes:
    """One GET to the pinned directory URL. https only, no redirect, size cap."""
    p = urllib.parse.urlsplit(url)
    if p.scheme != "https" or not p.hostname or p.username is not None or p.fragment: raise DirectoryError("config")
    op = urllib.request.build_opener(_NoRedirect, urllib.request.HTTPSHandler())
    try:
        with op.open(urllib.request.Request(url, headers={"User-Agent": "clouddesk-directory/1"}), timeout=timeout) as r:
            if r.status != 200: raise DirectoryError("fetch")
            data = r.read(MAX_BYTES + 1)
    except (urllib.error.URLError, OSError, ValueError): raise DirectoryError("fetch") from None
    if len(data) > MAX_BYTES: raise DirectoryError("format")
    return data

def server_time(url: str, timeout: float = 10.0) -> float:
    """Epoch seconds from the Date header of an HTTPS reply from the pinned directory host (TLS-authenticated, port 443: works where NTP is blocked).
    https only, no redirect, the body is never read. Raises DirectoryError."""
    p = urllib.parse.urlsplit(url)
    if p.scheme != "https" or not p.hostname or p.username is not None or p.fragment: raise DirectoryError("config")
    op = urllib.request.build_opener(_NoRedirect, urllib.request.HTTPSHandler())
    try:
        with op.open(urllib.request.Request(url, headers={"User-Agent": "clouddesk-directory/1"}), timeout=timeout) as r:
            d = r.headers.get("Date")
        return email.utils.parsedate_to_datetime(d).timestamp()
    except (urllib.error.URLError, OSError, ValueError, TypeError, AttributeError): raise DirectoryError("fetch") from None

def load_config(conf_dir="/etc/clouddesk") -> tuple[str, str, float]:
    """(directory url, root pubkey b64, build epoch). Missing/empty root or url = not configured."""
    d = Path(conf_dir)
    def first(n):
        try: return next((l.strip() for l in (d / n).read_text().splitlines() if l.strip() and not l.startswith("#")), "")
        except OSError: return ""
    url, root, be = first("directory-url"), first("directory-root"), first("build-epoch")
    if not url or not root: raise DirectoryError("config")
    try: return url, root, float(be or 0)
    except ValueError: return url, root, 0.0

def resolve(state_dir: Path, conf_dir="/etc/clouddesk", now: float | None = None, fetcher=fetch) -> dict:
    """Fetch + verify + remember seq (atomic, 0600). Raises DirectoryError."""
    url, root, be = load_config(conf_dir); now = time.time() if now is None else now
    f = Path(state_dir) / "directory-seq"
    try: last = int(f.read_text().strip())
    except (OSError, ValueError): last = 0
    out = verify(fetcher(url), root, now, be, last)
    state_dir = Path(state_dir); state_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    import os
    tmp = state_dir / "directory-seq.tmp"; fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as h: h.write(str(out["seq"]))
    os.replace(tmp, f); return out
