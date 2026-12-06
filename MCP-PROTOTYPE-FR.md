# Outils MCP locaux — prototype v7.3

## Portée réelle

Le code ajoute un petit serveur MCP local en transport stdio, fondé sur le SDK Python officiel MCP 2.3.0. Il propose cinq outils limités : état matériel général, diagnostic Wi-Fi en lecture seule, liste, lecture et écriture de fichiers texte dans `~/CloudDeskWorkspace`. Les fichiers créés ne sont jamais lancés par ces outils.

Le serveur n'ouvre aucun port HTTP, n'installe aucun tunnel, ne reçoit aucun ordre distant de Pally et ne contrôle pas le bureau. Le transport stdio est destiné à un hôte MCP exécuté sur le même ordinateur. Pally cloud n'accepte pas ce transport pour son intégration `custom_mcp`, qui exige une URL HTTPS publique.

Les outils n'exposent pas le nom d'utilisateur ou le nom d'hôte. Le répertoire est créé en mode privé, les chemins absolus, `..`, fichiers cachés, liens symboliques, fichiers non-UTF-8 et fichiers de plus de 512 KiB sont refusés. Aucun shell, accès root, suppression, installation de paquet ou changement Wi-Fi n'est exposé.

## Installation optionnelle

Le code du serveur est copié dans l'image si elle est construite, mais le SDK n'est pas préinstallé. Debian stable Trixie ne fournit pas le paquet `python3-mcp` dans les résultats consultés; le paquet PyPI documente `mcp==2.3.0`, Python 3.10+ et l'API `MCPServer`. Il faudrait créer un environnement virtuel et installer `requirements-mcp.txt` depuis PyPI avant de lancer le serveur. Ce parcours n'a pas été exécuté dans l'environnement actuel.

La documentation officielle du SDK indique que `mcp.run()` sans transport précise démarre le serveur en stdio. Elle déconseille le transport SSE pour un nouveau serveur. Le code ne choisit pas HTTP, et aucune URL d'accès n'est créée.

## Compatibilité et limites

Le dossier de travail permet à un hôte MCP local compatible de créer et lire des fichiers de projet pour une application; il ne compile, n'installe ni ne lance l'application. Les outils vidéo, la souris/clavier, les paramètres réseau, les changements de puissance Wi-Fi, le LAN distant et l'accès à l'ensemble du PC sont absents.

Le code source et les tests de politique sont présents. La syntaxe est contrôlée par `verify-source.sh`; le SDK et l'échange MCP stdio n'ont pas pu être installés ou exécutés ici. Aucun appel réel depuis un client MCP, aucun lien avec Pally, aucune URL HTTPS, OAuth, tunnel ou commande distante n'a été vérifié.

## Références consultées le 6 décembre 2026

- SDK Python MCP, exécution et transport stdio : https://py.sdk.modelcontextprotocol.io/run/
- Installation et exigences Python : https://py.sdk.modelcontextprotocol.io/get-started/installation/
- Version PyPI observée : https://pypi.org/project/mcp/
- Avis sécurité MCP SDK / Debian CVE tracker : https://security-tracker.debian.org/tracker/source-package/python-mcp
- Règles de sécurité MCP : https://modelcontextprotocol.io/docs/2026-07-28/tutorials/security/security_best_practices
- Capacités publiques Pally MCP : https://pally.com/mcp
