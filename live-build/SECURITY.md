# Limites de sécurité

- Liaison du tableau exclusive à `127.0.0.1:8765`; aucun port Wi-Fi/Ethernet public.
- Pas de commande fournie par le client, pas d’accès à un chemin de fichier libre, pas de lecture/écriture disque.
- La seule action d’ouverture utilise une URL fixe et une confirmation utilisateur.
- Les écritures exigent un jeton aléatoire en mémoire, l’origine exacte et un client loopback.
- Refus d’exécution sous root. Pas de tunnel, d’auto-démarrage, de télémétrie, de stockage du jeton ou de liaison Pally.
- Ce serveur n’est pas un serveur MCP et n’autorise pas le contrôle à distance. Il ne protège pas contre un autre processus malveillant exécuté sous le même compte local.

Pally peut connecter un serveur MCP personnalisé du propriétaire joignable en HTTPS public; cela ne rend pas ce tableau local compatible ni accessible à Pally. N’expose pas ce serveur avant une conception séparée, une authentification, des permissions étroites, des journaux, une révocation et des confirmations sensibles.
