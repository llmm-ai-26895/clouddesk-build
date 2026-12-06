# Conception proposée du contrôle distant CloudDesk — 6 décembre 2026

## État et portée

Cette architecture est une proposition, pas une fonction présente dans v7.5. L’archive fournit actuellement une interface locale, des diagnostics Wi-Fi en lecture seule et cinq outils MCP stdio optionnels pour le statut et les fichiers texte d’un espace de travail. Le SDK MCP, un serveur Streamable HTTP, un endpoint public, une authentification distante, les journaux d’actions et les mécanismes de retour arrière ne sont ni installés ni testés. Aucune commande de l’ordinateur n’est reçue de Pally.

La page publique Pally décrit `https://agent.pally.com/mcp` comme un serveur Streamable HTTP/OAuth 2.1 permettant à des applications IA externes d’envoyer des messages à Pally et d’utiliser `message_pally`/`check_pally`. Elle ne décrit pas un contrôleur d’ordinateur. Séparément, l’intégration Pally `custom_mcp` accepte un serveur appartenant au propriétaire, à condition qu’il soit accessible en HTTPS public; le connecteur découvre son mode d’authentification. Le raccordement CloudDesk n’existe pas encore.

## Point d’accès et protocole

- Sur le laptop, exécuter un service système utilisateur `clouddesk-agent.service`, sans privilèges root, qui expose MCP Streamable HTTP sur `127.0.0.1:8765/mcp`. Le pare-feu local n’ouvre aucun port entrant.
- Pour un essai bref, Cloudflare Quick Tunnel peut créer une URL temporaire `trycloudflare.com` sans compte ni domaine. `cloudflared` ouvre une connexion sortante depuis le laptop; l’URL change à chaque tunnel, elle cesse de fonctionner à l’arrêt du processus, sans garantie de disponibilité. La documentation indique que Quick Tunnel ne prend pas en charge SSE et qu’une personne ayant l’URL peut atteindre le service : le serveur MCP doit donc exiger une authentification applicative forte. Ce chemin ne sera utilisable qu’après un test de compatibilité Streamable HTTP sans SSE et d’authentification avec le connecteur Pally.
- Pour un usage stable, employer un Cloudflare Tunnel nommé qui route un hostname HTTPS sous un domaine contrôlé vers `127.0.0.1:8765`. Le tunnel est sortant; le laptop doit rester allumé et en ligne. Un domaine/compte et leur coût éventuel ne sont pas vérifiés ici. Aucun tunnel, domaine, hostname ou endpoint n’a été créé.
- Dans Pally, enregistrer l’URL avec `custom_mcp` après le test local et le test externe. La page Pally publique et le connecteur ont des rôles distincts : l’endpoint Pally public n’accorde pas l’accès au PC.

## Authentification et autorisation

1. Générer un secret aléatoire unique par laptop, hors de l’image ISO; le stocker côté OS avec permissions strictes et dans le coffre de connexion Pally, jamais dans le dépôt, le journal ou les paramètres de tunnel.
2. Configurer le serveur MCP pour vérifier `Authorization: Bearer …` sur chaque requête et refuser par défaut toute requête non authentifiée. Le connecteur Pally découvre le mode accepté; OAuth doit être choisi si la négociation confirme le support. N’inventer aucune compatibilité avant l’échange réel.
3. Prévoir rotation et révocation immédiates du secret, limitation de débit et arrêt d’urgence local. Le bearer prouve seulement que la requête possède le secret associé au connecteur; il ne prouve pas à lui seul quelle personne a saisi chaque ordre. La confirmation des actions et l’identité de l’utilisateur restent dans le chat Pally.
4. N’exposer que des outils MCP par fonction, avec validation stricte des arguments et droits minimaux. Aucun shell root arbitraire ni commande libre depuis Internet. Un helper root séparé ne recevrait que des actions précises via polkit/systemd. Les opérations irréversibles, suppressions, changements réseau qui peuvent couper le tunnel, lecture de secrets, publication et paiements resteraient soumises à confirmation appropriée.

## Journalisation

Écrire une entrée structurée dans journald pour chaque requête, avec identifiant de requête, heure UTC, outil, principal/token ID (jamais le secret), paramètres expurgés, résultat, code retour et durée. Une option d’export vers un collecteur distinct peut protéger les traces si le laptop est modifié, mais aucun service gratuit de journalisation ou hébergement durable n’est sélectionné. En mode live non persistant, les journaux locaux peuvent disparaître au redémarrage; il faut une partition de persistance dédiée pour les conserver. Journald local n’est pas une preuve infalsifiable face à un administrateur root ou à l’accès physique.

## Retour arrière et récupération

- Démarrage live par défaut sans persistance : les changements de session disparaissent au redémarrage, mais les changements explicitement écrits sur un disque monté peuvent survivre.
- Si le système est installé sur Btrfs, créer un instantané Snapper avant les mises à jour système et les changements de configuration, et tester le retour à cet instantané. Le format de disque n’étant pas connu, Btrfs/Snapper n’est pas une garantie universelle.
- Pour un changement réseau distant, enregistrer l’état antérieur, appliquer le changement avec une minuterie de retour automatique, puis annuler la minuterie uniquement après un contrôle de santé depuis l’extérieur. Les effets sur des services externes (message envoyé, compte modifié, publication) ne sont pas annulables par un snapshot local.
- Conserver un média de secours et un accès local physique avant toute opération de partitionnement ou de mise à jour du bootloader.

## Build et hébergement nécessaires

La construction prévue est `live-build/build-iso.sh` sur un hôte Debian avec `live-build`, `debootstrap` et espace temporaire suffisant. Le workflow GitHub Actions préparé est manuel, mais il n’a jamais été lancé : aucun dépôt n’est connecté ici. Un dépôt public pourrait bénéficier des runners Linux publics gratuits publiés par GitHub, mais publier le code n’est pas autorisé par défaut; la capacité gratuite et les quotas d’un dépôt privé ne sont pas confirmés. FAI.me n’a pas affiché de prix et sa soumission précédente a expiré avant création d’un job. Google Cloud Shell demande une connexion et n’a pas été utilisé; espace et possibilités de virtualisation ne sont pas validés. Aucune ISO CloudDesk n’existe à ce stade.

Le tunnel peut éviter un serveur applicatif tiers toujours actif, mais ne fournit pas une présence permanente quand le laptop dort, s’éteint ou perd Internet. Quick Tunnel est uniquement un test temporaire; aucun endpoint stable gratuit et prêt à l’emploi n’a été vérifié.

## Tests d’acceptation avant activation

1. Construire l’ISO et vérifier son SHA-256.
2. Démarrer dans QEMU, puis tester sur un laptop Intel/AMD x86-64 : clavier `us,ca,fr,ara`, Firefox dans le profil lean, Wi-Fi, reprise et arrêt.
3. Avec un endpoint de test, valider MCP `initialize`, l’authentification, un outil inoffensif, le refus d’un jeton invalide, l’horodatage du journal, la révocation et la perte de connexion.
4. Tester le rollback d’une modification réseau et d’une mise à jour en VM avec snapshot, avant tout essai matériel.
5. N’activer des outils plus larges qu’après revue de sécurité et preuve de chaque fonction.

## Références consultées

- Pally MCP public : https://pally.com/mcp
- Spécification MCP Streamable HTTP : https://modelcontextprotocol.io/specification/2026-07-28/basic/transports/streamable-http
- Cloudflare Quick Tunnels : https://developers.cloudflare.com/tunnel/get-started/quick-tunnels/
- Cloudflare Tunnel : https://developers.cloudflare.com/cloudflare-one/networks/connectors/cloudflare-tunnel/
- Debian Live build : https://live-team.pages.debian.net/live-manual/html/live-manual/installation.en.html
- GitHub runners : https://docs.github.com/en/actions/reference/runners/github-hosted-runners
- GitHub Actions limits : https://docs.github.com/en/actions/reference/limits
- Debian XKB layouts : https://manpages.debian.org/trixie/xkb-data/xkeyboard-config.7.en.html
