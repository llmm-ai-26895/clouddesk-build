# CloudDesk Live v7.7-dev — source, tests, workflow de build (état du 6 décembre 2026)

## État actuel

- Des ISO `lean` ont été construites par GitHub Actions (conteneur `debian:trixie`, workflow manuel) : voir les releases du dépôt `clouddesk-build` (`v7.6-lean-run9`, `v7.7-dev-run10`). Elles ne sont pas démarrées sur matériel réel; seules les vérifications CI (somme SHA-256, menus fr_CA/ar_SA, unité de lien activée, bits d'exécution) sont prouvées.
- Profils : `lean` = bureau XFCE, français/arabe, Wi-Fi, Firefox ESR, outils disque de base; `standard` = `lean` + gparted, gnome-disk-utility, file-roller, mousepad, terminal et capture d'écran XFCE.
- Le script `live-build/build-iso.sh` est utilisé tel quel par la CI; sur un hôte Ubuntu, définir `LEGACY_HOST_FLAGS="--security false --firmware-chroot false"`.
- La CI exécute `verify-source.sh` (tests unitaires, syntaxe Python et shell) avant le build.
- Lien distant : clés Ed25519 (le relais signe, le laptop épingle la clé publique dans `/etc/clouddesk/relay-pubkey`; vide = lien désactivé), console locale et chat, persistance USB optionnelle (`PERSISTENCE.md`). Prototype, non testé en démarrage réel.

## Historique (versions précédentes, conservé pour mémoire)

### Ancien en-tête : v7.6 — source, aperçu autonome, tests et serveur MCP local facultatif

## Résultat actuel

La v7.4 ajoute `CloudDesk-preview.html`, une maquette autonome en français que l’on peut ouvrir dans un navigateur. Ses états et boutons sont fictifs; elle ne touche pas au PC, ne lit aucun fichier et n’accède pas au réseau. Un test automatique vérifie que cette page reste sans API système ou stockage local.


Ce ZIP contient le prototype v6 amélioré, les tests et un workflow de build manuel ajouté en v7.2.1. Il ne contient pas d’ISO amorçable nouvellement construit. Les fichiers du prototype restent un tableau local de diagnostic; ils ne donnent pas à Pally le contrôle du laptop.

Cible provisoire : Debian 13 stable, amd64/x86-64, XFCE, interface française. La configuration existante vise deux profils et un démarrage live sans écriture automatique sur le disque ou une clé USB. Elle n’affirme pas la compatibilité avec un modèle de laptop donné; 32 bits, Secure Boot, Wi-Fi, veille, son et GPU n’ont pas été testés sur matériel réel.

## Corrections v7.5

Le profil lean contient maintenant `firefox-esr`, appelé par le lanceur du tableau. Le poids ajouté à l’image et les performances sur matériel modeste restent à mesurer. Le démarrage propose `us,ca,fr,ara`; `ara` est le nom XKB documenté pour la disposition arabe. La langue par défaut est le français canadien (`fr_CA.UTF-8`, décision d’Andro du 6 décembre 2026); le menu de démarrage propose aussi l’arabe `ar_SA.UTF-8` (claviers `us,ara,fr`); `CLOUDDESK_LOCALE` remplace la langue par défaut à la construction. La configuration clavier n’a pas encore été testée dans une ISO démarrée.

## Tests de source

La commande `./verify-source.sh` a réussi sur cette version : 100 tests unitaires, syntaxe Python et shell. Le workflow GitHub Actions de v7.2.1 se déclenche uniquement à la demande, garde l’artefact 1 jour, limite le job à 180 minutes et utilise un manifeste SHA-256 portable. Le workflow n’a pas été lancé. Ces contrôles de source ne compilent pas l’image, ne la démarrent pas dans une VM et ne testent pas le Wi-Fi matériel.

## Route CI préparée, non exécutée

Le fichier `.github/workflows/build-iso.yml` permet à un propriétaire de dépôt GitHub d’exécuter manuellement un build, avec profil `lean` ou `standard`. Il ne se déclenche pas sur push ou pull request, n’écrit pas de clé USB et conserve l’ISO et son SHA-256 pendant un jour. Le job est limité à 180 minutes. La présence de la workflow ne prouve pas que le runner dispose d’assez d’espace ni que le build aboutit. Aucun build n’a été lancé.

## Routes examinées

1. L’hôte local Pally n’a pas `live-build`, `debootstrap` ni QEMU; cette route a déjà été testée et n’a pas pu produire d’ISO.
2. FAI.me propose un formulaire Debian Live x86-64 personnalisable. La demande a été préparée mais n’a pas été soumise; l’action de confirmation a expiré sans changement sur le site. Le site n’affiche pas de prix, donc la gratuité n’est pas confirmée. Aucun job ou ISO n’existe.
3. GitHub Actions pourrait fournir un hôte Linux avec sudo, mais GitHub est actuellement non connecté/non utilisable et aucun dépôt de projet n’est disponible. Le workflow préparé n’a pas été lancé. Aucun dépôt n’a été créé.

## Pally et contrôle à distance

Pally peut connecter un serveur MCP personnalisé que le propriétaire héberge, s’il est publiquement joignable en HTTPS. Le prototype local reste lié à `127.0.0.1`; il n’a ni serveur MCP, ni tunnel HTTPS, ni authentification distante ni liaison Pally. La page publique Pally MCP décrit l’usage de Pally depuis des clients IA compatibles et n’est pas un endpoint qui contrôle le laptop. Voir `REMOTE-CONTROL-FEASIBILITY.md`.

Aucune commande shell ouverte, aucun accès root public, aucun tunnel ni identifiant n’est installé. Les changements de réseau qui peuvent couper la connexion, suppressions, paiements, envois externes et accès aux identifiants doivent garder un contrôle explicite.

ISO officielle Debian 13.8.0 XFCE: 3,6 Go pour amd64; Debian recommande au moins 2 GiB de RAM pour un bureau Live. Cette image générique n’intègre pas CloudDesk.

## Serveur MCP local ajouté en v7.3

La source contient un serveur MCP optionnel en transport stdio avec cinq outils bornés : état système, Wi-Fi en lecture seule, liste/lecture/écriture de texte dans `~/CloudDeskWorkspace`. Il ne s’exécute pas automatiquement, n’écoute pas en HTTP, n’a pas de shell ou de privilèges administrateur et ne contrôle pas le bureau. Le SDK n’est pas inclus dans l’ISO; il doit être installé dans un environnement virtuel avant utilisation. Cette voie donne des outils à un hôte MCP local compatible, pas à Pally cloud. Les tests du périmètre de fichiers sont ajoutés; le serveur SDK lui-même n’a pas été exécuté.

## Utilisation future

Sur un hôte Debian compatible, `live-build/build-iso.sh` construit uniquement une ISO dans son dossier de projet et sa somme SHA-256; il ne flashe pas de média. Vérifier le SHA-256, démarrer d’abord en VM, puis tester une clé dédiée dont le contenu est sauvegardé. Aucune de ces étapes n’est confirmée par le présent rapport.
