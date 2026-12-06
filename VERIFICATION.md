# Vérification — CloudDesk Live v7.5 (6 décembre 2026)

## Vérification source

`./verify-source.sh` a été exécuté sur la source v7.5 : les 38 tests unitaires ont réussi, ainsi que l’analyse de syntaxe Python et la validation de syntaxe shell. Le script de build a été contrôlé syntaxiquement. L’archive ZIP a passé le contrôle CRC; SHA-256 : à recalculer lors de la distribution.

Le workflow GitHub Actions ajouté en v7.2.1 a été relu et testé par assertions statiques : déclenchement manuel seulement, aucun déclencheur push/pull request, durée maximale 180 minutes et artefact conservé 1 jour. Le workflow n’a pas été exécuté et n’a pas été validé par GitHub.

## Non vérifié

- Aucune ISO n’a été construite ou téléchargée. Le workflow GitHub préparé n’a pas été lancé. La tentative FAI.me n’a pas été soumise; l’action a expiré avant confirmation, sans changement sur le site. Aucun job n’existe.
- L’accès GitHub est non connecté/non utilisable et aucun dépôt n’a été créé.
- Aucun démarrage en QEMU/VM ou sur USB; aucun test de Wi-Fi, UEFI/Secure Boot, veille, son ou GPU sur matériel réel.
- Aucun serveur MCP distant, tunnel public HTTPS, connexion à Pally ou commande du laptop.

La nouvelle source ajoute un module MCP stdio facultatif et des tests sur les limites d’écriture locale. 38 tests unitaires, syntaxe Python et shell ont réussi dans le bac à sable. Le SDK MCP n’a pas été installé et le transport stdio n’a pas été lancé; il n’y a pas de test client MCP. Le livrable demeure une source de prototype et une configuration de build, pas un OS live prêt à démarrer. Le module MCP stdio ne se connecte pas à Pally et ne contrôle pas le bureau.

## v7.5 : aperçu navigateur hors ligne et corrections source

La maquette française `CloudDesk-preview.html` est embarquée à la racine du projet et dans le système cible. Elle marque visiblement toutes les données et actions comme simulées, et n’utilise pas de réseau, de stockage local, d’API système ou d’accès aux fichiers. Un test de source vérifie ces limites. L’aperçu ne constitue pas un test de l’ISO ou du matériel.

La v7.5 aligne le décompte documentaire sur les 24 tests exécutés, ajoute `firefox-esr` au profil lean car le lanceur l’appelle, et ajoute la disposition XKB arabe `ara` à la liste proposée. Ce sont des corrections de source seulement; ni le volume de l’ISO ni l’interface clavier n’ont été validés au démarrage.

## v7.6 (sandbox, 6 décembre 2026)
38 tests unitaires passent. Client MCP officiel (mcp 2.3.0) testé sur le serveur stdio et sur le serveur admin facultatif (sortie : `live-build/tests/admin_e2e_output.txt`; sudo et nmcli simulés). Hook de menu de démarrage fr_CA testé sur des fichiers d'exemple. Échecs observés en CI (runner Ubuntu), corrigés dans la source mais non revérifiés par un build complet ici : (1) bits d'exécution perdus dans le ZIP, donc `build-iso.sh` est lancé par `sh` et les hooks/lanceur reçoivent `chmod +x` ; (2) l'hôte Ubuntu exige `lb config --mode debian` avec les miroirs `deb.debian.org` (variable `DEB_MIRROR`) ; (3) la suite de sécurité héritée `trixie/updates` renvoie 404, d'où `--security false` ; (5) conflit sysvinit-core/systemd-sysv dans le chroot (live-build hôte par défaut sur sysvinit), d'où `--initsystem systemd` ; (4) `Contents-amd64.gz` renvoie 404, d'où `--firmware-chroot false` (les paquets `firmware-*` restent dans les listes de paquets). Le paquet `debian-archive-keyring` est ajouté au workflow.
