# Faisabilité du contrôle distant — état v7.3 (6 décembre 2026)

## Ce que Pally documente

La page publique Pally MCP décrit l’endpoint `https://agent.pally.com/mcp` en Streamable HTTP avec OAuth 2.1. Ses outils `message_pally` et `check_pally` permettent à un client IA externe d’envoyer un message à Pally et de récupérer sa réponse; cette page ne documente pas un endpoint d’accès à un laptop.

Dans Pally, l’intégration `custom_mcp` peut ajouter un serveur MCP appartenant au propriétaire et joignable en HTTPS public. Le serveur du prototype écoute seulement sur `127.0.0.1:8765`, et n’a pas été connecté à cette intégration. Un Pally cloud ne peut pas joindre directement une adresse loopback ou LAN privée.

Sources consultées :
- https://pally.com/mcp
- Guide d’intégration personnalisé Pally (instructions produit disponibles dans la configuration Pally, non publiées sur cette page)
- https://modelcontextprotocol.io/specification/2026-07-28/basic/transports/streamable-http
- https://modelcontextprotocol.io/docs/2026-07-28/tutorials/security/local-server-security

## État réellement construit

Le prototype fournit un tableau local et des diagnostics réseau/Wi-Fi en lecture seule. Il ne change pas la puissance radio, les réglages Wi-Fi, les routes, les paramètres du routeur ou le réseau local. Il n’édite pas les vidéos, ne génère pas d’application et n’ajoute pas d’outils à la demande. Aucun appel d’outil MCP, tunnel HTTPS, endpoint public, jeton distant, connexion Pally ou contrôle du PC n’a été vérifié.

La demande de contrôle direct exige au minimum un serveur MCP à outils ciblés, un endpoint HTTPS joignable depuis Pally, une authentification compatible, une révocation et des journaux. Il faut tester l’authentification et l’appel de bout en bout avant toute affirmation. Le code actuel n’exécute pas de commande fournie par le réseau.

## Barrières de sécurité à conserver

- Compte non-root par défaut; jamais de shell root arbitraire exposé à Internet.
- Séparer lecture système, gestion de fichiers, applications, réseau et actions administratives.
- Les modifications réseau pouvant couper la liaison, suppressions, accès aux identifiants, paiements et envois externes gardent une confirmation appropriée.
- Aucun SSID, BSSID, mot de passe Wi-Fi ou identifiant ne doit apparaître dans le tableau ou les journaux.
- Prévoir arrêt d’urgence, révocation et journaux locaux avant une connexion publique.

## Tunnel public

Les notes v6 ont évalué ngrok Free, Cloudflare Quick Tunnels et Tailscale Funnel. Aucun n’a été configuré. ngrok Free semblait offrir un domaine stable sous quotas, avec un service tiers pouvant voir le trafic; Cloudflare Quick Tunnel produit une URL temporaire et n’est pas adapté à un service stable; Tailscale Funnel nécessite compte et configuration. Aucun de ces constats ne prouve l’accessibilité du tunnel depuis Pally ni une liaison réelle.


## Ajout v7.3 : MCP local en stdio

Un module facultatif s'appuie sur le SDK MCP officiel 2.3.0 et ajoute des outils limités à l'état de base, au diagnostic Wi-Fi en lecture seule et à un espace de travail de fichiers texte. Les écritures sont confinées à `~/CloudDeskWorkspace`; elles ne lancent pas le code. Le serveur utilise stdio et ne démarre pas automatiquement.

Ce n'est pas une passerelle Pally : Pally cloud n'appelle pas le processus stdio d'un laptop. Il faudrait un endpoint MCP HTTPS public, une authentification acceptée par le connecteur Pally, un tunnel/hébergement adapté et l'enregistrement de son URL. Aucun service hébergé ou compte disponible ne peut actuellement fournir cette liaison sans étape de configuration et d'accès owner-only. Aucun de ces composants n'a été créé ou testé.


## Essai direct en v7.4

`CloudDesk-preview.html` est une simulation d’interface seulement. Elle n’est pas présentée comme contrôle direct et n’envoie aucune requête. Le vrai parcours reste bloqué avant la compilation et n’a pas de liaison Pally.
