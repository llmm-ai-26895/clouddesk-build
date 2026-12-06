#!/usr/bin/python3
"""Offline network repair playbook ("Dépannage réseau"). Deterministic rules, no AI, no internet needed.
Runs only when the person at this computer presses the button (panel or side dock); never from the remote link.
Fixes are small and reversible: rfkill unblock, radio on, restart NetworkManager/timesyncd, rescan, DNS fallback on the active connection."""
from __future__ import annotations
import re, socket, subprocess, time

def _run(cmd, timeout=15):
    try:
        r = subprocess.run(cmd, check=False, capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL)
        return r.returncode, (r.stdout or "") + (r.stderr or "")
    except (OSError, subprocess.TimeoutExpired): return 127, ""

def _tcp(host, port, timeout=4) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout): return True
    except OSError: return False

def _dns(name="deb.debian.org") -> bool:
    try: socket.getaddrinfo(name, 80); return True
    except OSError: return False

M = {  # message code -> (fr, ar)
 "hard": ("Le Wi-Fi est coupé par un interrupteur matériel : active la touche Wi-Fi / Fn de l’ordinateur.", "الواي فاي مطفأ بمفتاح فيزيائي: فعّل زر الواي فاي أو Fn في الجهاز."),
 "soft": ("Wi-Fi bloqué par le logiciel : débloqué.", "الواي فاي كان محجوبا برمجيا: تم فكّه."),
 "noadapter": ("Aucune carte réseau reconnue par le système. Branche un câble Ethernet ou active le partage de connexion USB de ton téléphone (câble USB, puis Réglages > Partage de connexion).", "لم يتعرف النظام على أي بطاقة شبكة. صل كابل إيثرنت أو فعّل مشاركة الإنترنت عبر USB من هاتفك."),
 "firmware": ("Un pilote est reconnu mais il manque un fichier firmware : ", "تم التعرف على البطاقة لكن ينقصها ملف firmware: "),
 "nmdown": ("NetworkManager était arrêté : redémarré.", "كان NetworkManager متوقفا: تمت إعادة تشغيله."),
 "radio": ("Radio Wi-Fi éteinte : rallumée.", "راديو الواي فاي كان مطفأ: تم تشغيله."),
 "nolink": ("Pas de connexion active. Choisis un réseau Wi-Fi dans la section Wi-Fi, ou branche Ethernet / partage USB.", "لا يوجد اتصال نشط. اختر شبكة واي فاي من قسم Wi-Fi أو صل إيثرنت / مشاركة USB."),
 "noroute": ("Connecté au réseau mais sans accès à Internet (routeur sans Internet ou portail captif : ouvre un navigateur pour te connecter).", "متصل بالشبكة لكن بدون إنترنت (قد يكون الراوتر بلا إنترنت أو صفحة تسجيل دخول: افتح المتصفح)."),
 "dns": ("Internet répond mais pas les noms (DNS) : DNS de secours 1.1.1.1 / 9.9.9.9 appliqués à la connexion active.", "الإنترنت يعمل لكن أسماء المواقع لا (DNS): تم تطبيق 1.1.1.1 / 9.9.9.9 على الاتصال النشط."),
 "dnsfail": ("Les noms (DNS) ne répondent pas et la correction automatique a échoué.", "أسماء المواقع (DNS) لا تعمل وفشل الإصلاح التلقائي."),
 "time": ("L’horloge de l’ordinateur est fausse (année %s) : les sites sécurisés échoueront. Resynchronisation demandée.", "ساعة الجهاز خاطئة (سنة %s): المواقع الآمنة ستفشل. تم طلب المزامنة."),
 "ok": ("Internet fonctionne.", "الإنترنت يعمل."),
}
def msg(code, lang, extra=""): 
    t = M[code][1 if lang == "ar" else 0]
    return (t % extra if "%s" in t else t + extra)

def run_playbook(lang="fr", fix=True) -> dict:
    steps, advice = [], []
    def add(code, ok, extra="", fixed=False): steps.append({"code": code, "ok": ok, "fixed": fixed, "text": msg(code, lang, extra), "_x": extra})
    # 1 rfkill
    rc, o = _run(["/usr/sbin/rfkill", "list"])
    if "Hard blocked: yes" in o: add("hard", False)
    elif "Soft blocked: yes" in o:
        if fix: _run(["sudo", "-n", "/usr/sbin/rfkill", "unblock", "all"]); add("soft", True, fixed=True)
        else: add("soft", False)
    # 2 NetworkManager + radio
    rc, o = _run(["systemctl", "is-active", "NetworkManager"])
    if o.strip() != "active":
        if fix: _run(["sudo", "-n", "systemctl", "restart", "NetworkManager"], 40); time.sleep(3); add("nmdown", True, fixed=True)
        else: add("nmdown", False)
    rc, o = _run(["nmcli", "radio", "wifi"])
    if o.strip() == "disabled":
        if fix: _run(["nmcli", "radio", "wifi", "on"]); add("radio", True, fixed=True)
        else: add("radio", False)
    # 3 adapters
    rc, o = _run(["nmcli", "-t", "-f", "DEVICE,TYPE,STATE", "device"])
    devs = [l.split(":") for l in o.splitlines() if l.count(":") >= 2]
    nic = [d for d in devs if d[1] in ("wifi", "ethernet")]
    if not nic:
        rc, k = _run(["journalctl", "-k", "-b", "--no-pager", "-q"], 10)
        miss = sorted(set(re.findall(r"Direct firmware load for (\S+) failed", k)))[:3]
        add("firmware", False, ", ".join(miss)) if miss else add("noadapter", False)
    else:
        if fix:
            for d in nic:
                if d[1] == "wifi" and d[2] in ("disconnected", "unavailable"): _run(["nmcli", "device", "wifi", "rescan"], 15)
        # 4 link / route
        rc, o = _run(["ip", "route", "show", "default"])
        if not o.strip(): add("nolink", False)
        else:
            net = _tcp("1.1.1.1", 443) or _tcp("9.9.9.9", 443)
            if not net: add("noroute", False)
            elif not _dns():
                done = False
                if fix:
                    rc, o = _run(["nmcli", "-t", "-f", "NAME,DEVICE", "connection", "show", "--active"])
                    names = [l.rsplit(":", 1)[0] for l in o.splitlines() if l.rsplit(":", 1)[-1] and not l.endswith(":lo")]
                    if names:
                        _run(["nmcli", "connection", "modify", names[0], "ipv4.dns", "1.1.1.1 9.9.9.9", "ipv4.ignore-auto-dns", "yes"]); _run(["nmcli", "connection", "up", names[0]], 30)
                        time.sleep(2); done = _dns()
                add("dns" if done else "dnsfail", done, fixed=done)
            else:
                yr = time.gmtime().tm_year
                if yr < 2025 or yr > 2100:
                    if fix: _run(["sudo", "-n", "systemctl", "restart", "systemd-timesyncd"], 20)
                    add("time", False, str(yr))
                else: add("ok", True)
    for s_ in steps: s_["text_fr"], s_["text_ar"] = s_["_x"] and msg(s_["code"], "fr", s_["_x"]) or msg(s_["code"], "fr"), s_["_x"] and msg(s_["code"], "ar", s_["_x"]) or msg(s_["code"], "ar"); del s_["_x"]
    ok = any(s["code"] == "ok" or (s["fixed"] and s["code"] == "dns") for s in steps)
    mk = lambda k, d: "\n".join(("✓ " if s["ok"] else "✗ ") + s[k] for s in steps) or msg("ok", d)
    return {"ok": ok, "steps": steps, "text": mk("text", lang), "text_fr": mk("text_fr", "fr"), "text_ar": mk("text_ar", "ar")}
