# Vérification — CloudDesk Live v7.7-dev (6 décembre 2026)

- `./verify-source.sh` : 440 tests unitaires, syntaxe Python et shell; exécuté aussi par la CI avant chaque build.
- Builds : ISO `lean` construites en CI (runs 47675524423, 47681110293 : releases `v7.6-lean-run9`, `v7.7-dev-run10`); contrôles CI : SHA-256, catalogue El Torito, menus fr_CA/ar_SA avec `persistence`, lien symbolique de `clouddesk-link.service`, bits d'exécution.
- Non vérifié : démarrage dans QEMU/VM ou sur matériel, Wi-Fi, UEFI/Secure Boot, persistance USB réelle, installation de python3-cryptography confirmée seulement par le journal CI du build suivant.

## Historique (ci-dessous : états antérieurs, périmés pour la partie « aucune ISO »)

# Vérification — CloudDesk Live v7.5 (6 décembre 2026)

## Vérification source

`./verify-source.sh` a été exécuté sur la source v7.5 : les 44 tests unitaires de l’époque ont réussi (historique v7.5; état actuel : ligne 3), ainsi que l’analyse de syntaxe Python et la validation de syntaxe shell. Le script de build a été contrôlé syntaxiquement. L’archive ZIP a passé le contrôle CRC; SHA-256 : à recalculer lors de la distribution.

Le workflow GitHub Actions ajouté en v7.2.1 a été relu et testé par assertions statiques : déclenchement manuel seulement, aucun déclencheur push/pull request, durée maximale 180 minutes et artefact conservé 1 jour. Le workflow n’a pas été exécuté et n’a pas été validé par GitHub.

## Non vérifié

- Aucune ISO n’a été construite ou téléchargée. Le workflow GitHub préparé n’a pas été lancé. La tentative FAI.me n’a pas été soumise; l’action a expiré avant confirmation, sans changement sur le site. Aucun job n’existe.
- L’accès GitHub est non connecté/non utilisable et aucun dépôt n’a été créé.
- Aucun démarrage en QEMU/VM ou sur USB; aucun test de Wi-Fi, UEFI/Secure Boot, veille, son ou GPU sur matériel réel.
- Aucun serveur MCP distant, tunnel public HTTPS, connexion à Pally ou commande du laptop.

[Historique v7.5, périmé : ce paragraphe décrit une étape ancienne, avant les builds ISO ci-dessus] La nouvelle source ajoute un module MCP stdio facultatif et des tests sur les limites d’écriture locale. 44 tests unitaires de l’époque (historique, périmé; état actuel : ligne 3). Le SDK MCP n’a pas été installé et le transport stdio n’a pas été lancé; il n’y a pas de test client MCP. Le livrable demeure une source de prototype et une configuration de build, pas un OS live prêt à démarrer. Le module MCP stdio ne se connecte pas à Pally et ne contrôle pas le bureau.

## v7.5 : aperçu navigateur hors ligne et corrections source

La maquette française `CloudDesk-preview.html` est embarquée à la racine du projet et dans le système cible. Elle marque visiblement toutes les données et actions comme simulées, et n’utilise pas de réseau, de stockage local, d’API système ou d’accès aux fichiers. Un test de source vérifie ces limites. L’aperçu ne constitue pas un test de l’ISO ou du matériel.

La v7.5 aligne le décompte documentaire sur les 24 tests exécutés, ajoute `firefox-esr` au profil lean car le lanceur l’appelle, et ajoute la disposition XKB arabe `ara` à la liste proposée. Ce sont des corrections de source seulement; ni le volume de l’ISO ni l’interface clavier n’ont été validés au démarrage.

## v7.6 (sandbox, 6 décembre 2026)
Historique (44 tests à l’époque; actuel : ligne 3). Client MCP officiel (mcp 2.3.0) testé sur le serveur stdio et sur le serveur admin facultatif (sortie : `live-build/tests/admin_e2e_output.txt`; sudo et nmcli simulés). Hook de menu de démarrage fr_CA testé sur des fichiers d'exemple. Échecs observés en CI (runner Ubuntu), corrigés dans la source mais non revérifiés par un build complet ici : (1) bits d'exécution perdus dans le ZIP, donc `build-iso.sh` est lancé par `sh` et les hooks/lanceur reçoivent `chmod +x` ; (2) l'hôte Ubuntu exige `lb config --mode debian` avec les miroirs `deb.debian.org` (variable `DEB_MIRROR`) ; (3) la suite de sécurité héritée `trixie/updates` renvoie 404, d'où `--security false` ; (5) conflit sysvinit-core/systemd-sysv dans le chroot (live-build hôte par défaut sur sysvinit), d'où `--initsystem systemd` ; (4) `Contents-amd64.gz` renvoie 404, d'où `--firmware-chroot false` (les paquets `firmware-*` restent dans les listes de paquets). Le paquet `debian-archive-keyring` est ajouté au workflow.

## Stop and restart rule (rule per the signed v27 pairing wording; the owner has not separately confirmed the consent text in his own words)
- Stop turns auto-installs OFF durably (survives link restart and reboot). The link itself restarts and a paired device still receives commands, but an install (apt/pip/rollback) is not auto-confirmed: it needs the per-action confirmation step (his tap) until Autonomie is switched on again in the panel (no re-pairing needed). A NEW pairing tap turns auto-installs on. Tests: `tests/test_restart_rule.py`.
- Stop does not kill an apt/dpkg/pip run that already started (killing it can break the package database); the panel says so.
- The mock relay's grant deadline is fixed from the pairing tap (like the relay), not sliding.
- Persistence write branches (partition append, image file) are exercised by `tests/test_persistence_write.py` with sfdisk/dd/shell real and mkfs/mount/lsblk stubbed on temp files. Residual: real device nodes, partprobe/udev timing, real mkfs -d and remount need a root run on a real stick (tester VM).

## Hardware flexibility checklist (tester plan)

Rule: every feature is best-effort. When a part is missing the user sees one clear FR/AR sentence, never a crash, a traceback or a blank screen. Mark each line PASS / FAIL / NOT-TESTED with the machine or VM used.

- No network card, or Wi-Fi only, or USB-only networking: desktop, panel and hardware report open; link stays off with a plain message.
- No relay file on the stick (clouddesk-relay.conf): link stays off, panel says so in FR/AR.
- No GPU acceleration (software rendering, VM without 3D): desktop and dock work.
- Low RAM (2 GB, then 4 GB): boots, panel opens, dock closes by itself, idle memory noted.
- Legacy BIOS and UEFI boot (VM for each).
- Screens: 1024x600, 1366x768, 1920x1080, and a portrait window: dock width is clamped, no content off-screen.
- No sound card: no error dialog.
- Missing wmctrl or xfconf-query, or a window manager that ignores hints: panel still opens, just undocked.
- Windows disks (NTFS) mount read-only; a disk that fails to mount gives a message, not a hang.
- Hardware report: runs with no sensors, no battery, no DMI data, a USB NIC, and when lspci or lsusb fail.
- Operator tools (device_inventory, device_metrics) return partial JSON with empty fields when a source is missing.
- Devices card (D1, read-only): on a VM with no USB bus the card says "Détection indisponible / الكشف غير متاح"; with USB passthrough a stick, an Arduino or a phone shows by class with VID:PID; the boot stick never gets a "mine" button; unplug then replug needs a new tap; device_info is refused before the tap.
- Pressing Stop during any of the above stops work without a crash.
- Carte Réseau / الشبكة (N1, lecture seule) : sur du vrai matériel, vérifier la ligne verte/orange/rouge avec Wi-Fi, avec câble, sans réseau et sans carte Wi-Fi (message clair, jamais d’écran vide), et que « Mesurer » ne sonde pas plus d’une fois par 30 s.
- Carte Appareils du réseau / أجهزة الشبكة (L1, lecture seule) : sur un vrai réseau domestique, « Chercher » liste la box, la TV/Chromecast, l’imprimante, une caméra ; rien n’est contacté, aucune action sans « C’est le mien » ; changer de réseau (autre Wi-Fi) efface les « mien » ; sur réseau public ou sans réseau, message clair et aucune recherche.
- Carte Auto-contrôle / فحص ذاتي : au premier affichage du panneau, cinq points (réseau, disque, mémoire, écran, lien équipe) ; sur un vieux PC (1 à 2 Go), une machine sans Wi-Fi et sans lien configuré, vérifier qu’aucun point ne plante (gris = « Mesure indisponible ») ; une seule photo doit montrer les cinq lignes.
- Journal par appareil (Résultats-équipe/appareil-<marque>-<modèle>-<date>.txt) : après le premier auto-contrôle, le fichier apparaît dans Résultats-équipe avec le rapport matériel et les cinq points ; un seul fichier par machine et par jour, 30 au plus ; rien n’est envoyé nulle part ; sans clé de sauvegarde ou sans dossier, message clair et pas de plantage.
- Mode sûr (entrée « Mode sur, sans equipe / Safe mode, no team » du menu de démarrage, BIOS et UEFI) : démarre comme le mode français avec clouddesk.safe=1 ; vérifier sur une vraie machine que le bureau et le panneau s’ouvrent, que le lien équipe ne démarre pas (systemctl status clouddesk-link : « condition failed »), que l’auto-contrôle affiche « Mode sûr : lien équipe coupé », et que le démarrage normal ne change pas.
- File d’attente hors ligne (résultats de l’équipe) : couper le réseau juste après qu’une demande de l’équipe a été exécutée (par exemple pendant un « apt_upgrade » simulé) ; au retour du réseau le résultat est renvoyé une fois, la demande n’est jamais rejouée ; le point « Lien équipe » affiche « Réseau coupé : N résultat(s) en attente » ; le bouton Stop vide la file.
- Aperçu local (carte « Aperçu / معاينة ») : mettre un index.html de test dans Résultats-équipe/apercu/ (avec un script qui tente fetch vers 127.0.0.1:8765, vers un site externe, lit document.cookie et essaie de changer window.top.location). Attendu : tout échoue, la page reste dans le cadre, « Fermer l’aperçu » et le bouton Arrêter ferment le serveur, 30 min sans requête le ferme, un port 8770 déjà pris donne « Impossible de démarrer l’aperçu ». Non testé sur un vrai navigateur dans la source.
- Réglages (bouton « Sauvegarder mes réglages ») : un clic crée Résultats-équipe/reglages-<id>-<date>.json (langue, clavier, persistance, autonomie, mode sûr, classe de RAM, points de l’auto-contrôle). Vérifier à la main : aucun jeton, code, mot de passe, SSID, MAC, numéro de série. Rien n’est envoyé; aucun code de restauration n’existe.
- Vue des étapes (carte Activité) : lignes en français/arabe sans noms d’outils bruts, ligne « En ce moment », bouton Arrêter l’équipe dans la carte. Auto-contrôle, ligne Écran : doit afficher la vraie taille (ex. 1024×768) dans l’ordre largeur×hauteur, aussi en arabe; noter la valeur affichée et la vraie résolution.
- Carte « À toi / دورك » : l’équipe appelle ask_person (ex. press_button); la carte orange apparaît (FR + AR, nom de classe de l’appareil si donné), « C’est fait » ou « Annuler » la ferme, 10 min sans réponse la ferme, Arrêter l’équipe l’annule. Aucun champ de saisie dans la carte; « fait » ne débloque rien (un « Confirmer » ou « C’est le mien » reste demandé).
- Menu de démarrage BIOS et UEFI : les titres sont en ASCII (« Demarrer en francais / Start in French », « Demarrer en arabe / Start in Arabic », « Mode sur, sans equipe / Safe mode, no team », « Mode compatibilite / Compatibility mode (fail-safe) »). Vérifier qu’aucune lettre n’est illisible dans le menu BIOS et dans le menu UEFI, et que l’entrée Utilities/outils (si présente) est lisible.
