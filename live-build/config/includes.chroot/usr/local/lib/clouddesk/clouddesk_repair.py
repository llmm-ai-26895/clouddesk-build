#!/usr/bin/python3
"""Offline network repair playbook ("Dépannage réseau"). Deterministic rules, no AI, no internet needed.
Runs only when the person at this computer presses the button (panel or side dock); never from the remote link.
Fixes are small and reversible: rfkill unblock, radio on, restart NetworkManager/timesyncd, rescan, DNS fallback on the active connection."""
from __future__ import annotations
import os, re, socket, subprocess, time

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
 "noroute": ("Le Wi-Fi est connecté, mais Internet ne passe pas encore. Souvent il faut ouvrir une page de connexion (hôtel, école, café). Appuie sur le bouton « Page de connexion » : une page s’ouvre pour te connecter.", "الواي فاي متصل لكن الإنترنت لا يعمل بعد. غالبا تحتاج إلى فتح صفحة تسجيل الدخول (فندق، مدرسة، مقهى). اضغط زر «صفحة الدخول» لتفتح لك الصفحة."),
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


# ---------------------------------------------------------------- hardware report (read-only, offline, photo-friendly)
NET_MODS = re.compile(r"^(r8169|r8168|r8125|r8152|r8153|e1000e?|igb|igc|ixgbe|tg3|bnx2|alx|atl1c|atl2|sky2|forcedeth|8139\w*|via_rhine|cdc_\w+|rndis_host|ax88\w+|asix|smsc\w+|lan78xx|iwlwifi|iwlmvm|iwldvm|ath\d+k?\w*|ath_\w+|rtw\w*|rtl8\w+|rtlwifi|brcm\w+|b43|bcma|ssb|wl|mt76\w*|mt79\w*|mt7\w+|rt2\w+|rt3\w+|rt5\w+|cfg80211|mac80211|libertas\w*|mwifiex\w*|ipw2\w+|wlcore|ti_wl\w*|qmi_wwan|ipheth|usbnet|hv_netvsc|virtio_net|vmxnet3|e1000)\b")
FW_ERR = re.compile(r"(firmware|iwlwifi|r8169|r8152|rtl8|rtw8|rtw_|ath\d|brcm|mt79|mt76|e1000|igc|bnx|tg3|alx|usbnet|cdc_)", re.I)
FW_BAD = re.compile(r"(fail|error|missing|direct firmware load|not found|unsupported|timeout|timed out|unable|can't|cannot)", re.I)

def _cat(p, n=200):
    try:
        with open(p, encoding="utf-8", errors="replace") as f: return f.read(n).strip()
    except OSError: return ""

def hardware_report(save_to=None) -> dict:
    L = []
    def sec(t): L.extend(["", "== " + t + " =="])
    def add(x, w=96):
        for line in str(x).splitlines():
            line = line.rstrip()
            while len(line) > w: L.append(line[:w]); line = "  " + line[w:]
            L.append(line)
    L.append("CloudDesk - rapport materiel / تقرير الجهاز   " + time.strftime("%Y-%m-%d %H:%M"))
    sec("Ordinateur / الجهاز")
    dmi = "/sys/class/dmi/id/"
    add("%s %s | produit %s | BIOS %s %s" % (_cat(dmi + "sys_vendor"), _cat(dmi + "product_name"), _cat(dmi + "product_version"), _cat(dmi + "bios_vendor"), _cat(dmi + "bios_version")))
    add("noyau: " + (_run(["uname", "-r"], 5)[1].strip()) + " | boot: " + ("UEFI" if os.path.isdir("/sys/firmware/efi") else "BIOS/legacy"))
    sec("Demarrage / وقت الإقلاع")   # read-only timing: how long boot took and which units were slowest, so the team can compare machines
    rc, o = _run(["systemd-analyze", "time"], 10)
    add(o.strip().splitlines()[0] if rc == 0 and o.strip() else "systemd-analyze indisponible")
    rc, o = _run(["systemd-analyze", "blame", "--no-pager"], 10)
    for l in (o.splitlines()[:10] if rc == 0 else []): add("  " + l.strip()[:90])
    rc, o = _run(["systemctl", "show", "clouddesk-link.service", "-p", "ActiveEnterTimestampMonotonic", "--value"], 5)
    if rc == 0 and o.strip().isdigit() and int(o.strip()) > 0: add("lien equipe actif %.1f s apres le noyau" % (int(o.strip()) / 1e6))
    sec("Carte reseau PCI (lspci -nnk) / بطاقات الشبكة")
    rc, o = _run(["lspci", "-nnk"], 10)
    blocks = [b for b in re.split(r"\n(?=\S)", o) if b.strip()] if rc == 0 else []
    net = [b for b in blocks if re.search(r"network|ethernet|wireless|802\.11|\[02\d\d\]", b.splitlines()[0], re.I)]
    if not blocks: add("lspci indisponible ou aucun bus PCI visible (disque/BIOS en mode particulier ?)")
    for b in net:
        ls = [x.strip() for x in b.splitlines() if x.strip()]
        drv = [x for x in ls if x.startswith("Kernel driver in use")]
        add(ls[0]); add("   " + "; ".join(x for x in ls[1:] if x.startswith(("Kernel driver", "Kernel modules"))))
        if not drv: add("   >>> PAS DE PILOTE CHARGE pour cette carte / لا يوجد تعريف محمّل")
    if blocks and not net:
        add("Aucune carte reseau PCI reconnue. Tous les peripheriques PCI (pour la photo) :")
        for b in blocks[:40]: add("  " + b.splitlines()[0][:92])
    sec("USB (lsusb) / USB")
    rc, o = _run(["lsusb"], 8)
    usb = [l for l in o.splitlines() if "root hub" not in l] if rc == 0 else []
    for l in usb[:20]: add(l[:96])
    if not usb: add("aucun peripherique USB (hors hubs)")
    sec("rfkill / حجب الراديو")
    add(_run(["rfkill", "list"], 5)[1].strip() or "rfkill: rien (aucune radio vue par le noyau)")
    sec("Memoire / الذاكرة")
    mi = {}
    for ln in _cat("/proc/meminfo", 4096).splitlines():
        k, _, v = ln.partition(":")
        try: mi[k] = int(v.split()[0]) // 1024
        except (ValueError, IndexError): pass
    add("RAM %s Mo, disponible %s Mo | swap %s Mo, libre %s Mo | zram: %s | cpus: %s" % (mi.get("MemTotal", "?"), mi.get("MemAvailable", "?"), mi.get("SwapTotal", "?"), mi.get("SwapFree", "?"), "oui" if os.path.exists("/sys/block/zram0") else "non", os.cpu_count()))
    rc, o = _run(["ps", "-eo", "rss,comm", "--sort=-rss"], 5)
    if rc == 0: add("Plus gros: " + ", ".join("%s %d Mo" % (l.split(None, 1)[1][:18], int(l.split()[0]) // 1024) for l in o.splitlines()[1:7] if l.split() and l.split()[0].isdigit()))
    sec("Pilotes reseau charges (lsmod) / التعريفات المحمّلة")
    rc, o = _run(["lsmod"], 5)
    mods = sorted({l.split()[0] for l in o.splitlines()[1:] if l.split() and NET_MODS.match(l.split()[0])}) if rc == 0 else []
    add(", ".join(mods) or "aucun pilote reseau charge")
    sec("Interfaces (ip link, y compris DOWN) / الواجهات")
    add(_run(["ip", "-br", "link"], 5)[1].strip() or "ip indisponible")
    add(_run(["nmcli", "-t", "-f", "DEVICE,TYPE,STATE", "device"], 8)[1].strip() or "NetworkManager indisponible")
    sec("Messages noyau reseau/firmware (erreurs) / رسائل الأخطاء")
    rc, o = _run(["journalctl", "-k", "-b", "--no-pager", "-q"], 10)
    if rc != 0 or not o.strip(): rc, o = _run(["dmesg"], 10)
    errs = [l[-170:] for l in o.splitlines() if FW_ERR.search(l) and FW_BAD.search(l)][-14:] if rc == 0 else []
    for l in errs: add(l, 100)
    if not errs: add("aucune erreur de pilote/firmware visible dans le journal du noyau")
    sec("Diagnostic / التشخيص")
    links = [l.split()[0] for l in _run(["ip", "-br", "link"], 5)[1].splitlines() if l.split()]
    real_if = [i for i in links if not re.match(r"^(lo|dummy\d*|sit\d*|ip6tnl\d*|tunl\d*|bond\d*)$", i)]
    if not net and not real_if and not [m for m in mods if not m.startswith(("cfg80211", "mac80211"))]:
        add("Aucune carte reseau n'est vue : probable puce non supportee, carte desactivee dans le BIOS, ou pilote absent.")
        add("Solution immediate : cable Ethernet ou partage de connexion USB du telephone, puis envoie cette photo a l'equipe.")
    elif net and not any(x.startswith("Kernel driver in use") for b in net for x in b.splitlines() if x.strip().startswith("Kernel")) :
        add("Carte vue mais sans pilote : il manque un pilote ou un firmware (voir messages ci-dessus).")
    else: add("Au moins une carte reseau est reconnue; voir Dépannage réseau pour la suite.")
    text = "\n".join(L).strip() + "\n"
    saved = None
    if save_to:
        try:
            os.makedirs(os.path.dirname(save_to), exist_ok=True)
            with open(save_to, "w", encoding="utf-8") as f: f.write(text)
            saved = save_to
        except OSError: saved = None
    return {"ok": True, "text": text, "file": saved}
