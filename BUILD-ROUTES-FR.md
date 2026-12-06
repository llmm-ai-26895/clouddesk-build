> État du 6 décembre 2026 : la route GitHub Actions a été exécutée avec succès (conteneur debian:trixie); les passages ci-dessous « non exécuté » sont historiques. Voir README.md.

# Routes de construction — reprise v7.2 (6 décembre 2026)

## GitHub Actions : workflow manuel préparé, non exécuté

La source v7.2 contient `.github/workflows/build-iso.yml`, manuel seulement, profil `lean` par défaut ou `standard`, durée maximale 180 minutes, artefacts 1 jour, permissions de lecture seule du dépôt. Il ne lance aucun build automatiquement, ne publie pas de release et ne flashe pas de support. Le script écrit un SHA-256 portable.

État lu dans Pally : GitHub n’est pas connecté/utilisable; aucun dépôt de projet n’est disponible. Aucun run, artifact ou coût n’a été créé. La capacité disque du runner peut limiter le profil standard; il faut un résultat de run pour trancher. Le workflow est du code préparé, pas une compilation.

## FAI.me : candidat sans tarif affiché; aucune soumission

La page FAI.me pour Debian Live a été lue en direct et le formulaire a été préparé pour tester une voie distante. La page n’affiche ni tarif ni paiement, mais elle ne donne pas de garantie contractuelle que le service est gratuit. Aucun frais n’a été engagé.

Configuration préparée :
- Debian 13 Trixie stable, Français, XFCE, cible annoncée Intel/AMD 64 bits.
- Outils système standard et firmware Linux non-free activés.
- Paquets : `network-manager network-manager-gnome python3 python3-venv git curl ca-certificates`.
- OpenSSH et partition de données désactivés; aucun courriel, clé SSH, URL personnalisée ou script saisi.
- Hôte et compte local génériques : `debian`. Les champs de mot de passe restent vides; le formulaire indique qu’un mot de passe sera généré et que sudo sera configuré.

Le site indique que son image Live vise les notebooks, PC et VM 64 bits Intel/AMD et propose Debian 13, XFCE, français, firmware non-free et paquets personnalisés. Le courriel est marqué facultatif.

Le navigateur a préparé l’action finale. L’action de confirmation a ensuite expiré avant son envoi; le résultat enregistré indique qu’aucun autre changement n’a eu lieu sur le site. Aucun POST de création n’a été exécuté; il n’y a donc ni job, ni page de statut, ni ISO, ni URL à récupérer. La soumission ne sera pas relancée. Il n’a pas été possible de tester le contenu ou le démarrage de l’image.

Source consultée : https://fai-project.org/FAIme/live/

## GitHub Actions : limites du runner

La documentation GitHub indique que les runners Linux standard pour dépôts publics sont gratuits et illimités; le runner Ubuntu standard listé offre 4 CPU, 16 Go de RAM et 14 Go de SSD, et les VM Linux offrent sudo sans mot de passe. Le manuel Debian Live demande Linux, root, live-build, debootstrap et un point de montage avec les droits nécessaires. Les prérequis semblent compatibles en principe avec une VM standard, mais l’espace disque peut limiter une image XFCE complète.

Aucun build GitHub Actions n’a été lancé : GitHub est actuellement non connecté/non utilisable, et aucun dépôt de projet n’est disponible ici. Aucun dépôt public n’a été créé ni compte connecté. Les quotas Free privés et la limite de stockage d’artefacts peuvent aussi empêcher la récupération d’une ISO volumineuse; la configuration du compte n’a pas été lue.

Sources :
- https://docs.github.com/en/actions/reference/runners/github-hosted-runners
- https://docs.github.com/en/actions/reference/limits
- https://live-team.pages.debian.net/live-manual/html/live-manual/installation.en.html

## Hôte intégré Pally

La disponibilité des mêmes outils dans l’environnement Pally a déjà été vérifiée : `lb`, `debootstrap` et `qemu-system-x86_64` y manquent. Les tentatives de compilation ou d’exécution socket dans ce même bac à sable ont échoué ou n’ont pas produit de test ISO. Ne pas répéter ces essais tant que l’environnement ne change pas.


## Debian Live officiel : ISO prête, mais non personnalisée

Le répertoire officiel Debian Live amd64 a été lu en direct le 6 décembre 2026 et annonce une image Debian 13.8.0 XFCE prête à l'emploi, d'environ 3,6 Go. Elle pourrait fournir un environnement Live de base sans construire une image personnalisée. L'index officiel indique 3,6 Go pour l'édition XFCE; Debian recommande au moins 2 GiB de RAM pour un bureau Live, 4 GiB ou plus pour GNOME et KDE. Elle n'inclut pas le prototype CloudDesk ni ses outils MCP; elle ne satisfait donc pas le livrable demandé. Aucun ISO de plusieurs gigaoctets n'a été téléchargé ni démarré dans ce bac à sable.

Source officielle : https://cdimage.debian.org/debian-cd/current-live/amd64/iso-hybrid/

## MCP local testé au niveau du périmètre

La source v7.3 ajoute un serveur MCP en stdio et des tests de confinement d'un espace de travail de fichiers. Le SDK Python 2.3.0 est un paquet PyPI distinct, absent des paquets Debian stable consultés; il n'est pas préinstallé et aucun pip install n'a été tenté. Le transport stdio ne convient pas au connecteur Pally cloud, qui exige une URL HTTPS publique.


## Cloud Shell Google : piste sans facturation, accès owner-only requis

Documentation officielle lue le 6 décembre 2026 : Cloud Shell est gratuit pour les titulaires d’un compte Google Cloud; le quota par défaut est de 50 heures par semaine, chaque session s’arrête après 12 heures, et l’inactivité de 40 minutes ferme la session. Le `$HOME` persistant est limité à 5 Go. La documentation décrit un compte Unix avec `sudo`/privilèges root.

La route a été vérifiée dans un navigateur invité : Google a demandé une connexion avant Cloud Shell. Aucun compte n’a été sélectionné, aucune session n’a démarré et aucune ressource ou facture n’a été créée. La documentation ne garantit pas ici que l’espace temporaire, les montages requis par live-build, ni la virtualisation QEMU sont disponibles avec assez de stockage pour construire et démarrer l’image. C’est un candidat à essayer après une connexion Google owner-only, pas un build confirmé ni une solution à un clic.

Sources officielles :
- https://cloud.google.com/shell/pricing
- https://docs.cloud.google.com/shell/docs/quotas-limits
- https://docs.cloud.google.com/shell/docs/how-cloud-shell-works
- https://live-team.pages.debian.net/live-manual/html/live-manual/installation.en.html
