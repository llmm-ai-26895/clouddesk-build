# Limites et sécurité

La démo livrée dans cette archive écoute seulement sur `127.0.0.1:8765`; elle ne réalise pas encore le besoin de contrôle distant. Pally offre une intégration de serveur MCP personnalisé pour un serveur du propriétaire joignable en HTTPS public, mais la démo n’implémente pas ce protocole et n’y est pas connectée. La page publique Pally MCP documente le sens inverse : parler à Pally depuis certaines applications IA.

Ne publie jamais le serveur local sans authentification forte, outils ciblés, journalisation, révocation et validation de bout en bout. Un processus local peut accéder aux ressources du compte qui l’exécute; un service système/root pourrait toucher au Wi-Fi, aux fichiers et à l’ensemble du PC. Pas de shell root arbitraire public.

Le plan ngrok Free a été décrit comme ayant un domaine public sous quotas, mais le relais peut voir les requêtes et l’inspecteur retient les données de trafic pendant 24 heures selon les pages consultées dans les notes v6. Aucun tunnel n’a été configuré. Ne transfère pas de captures d’écran, fichiers ou secrets par un tel relais sans analyse du risque.

Les suppressions destructrices, paiements/achats, envois externes, accès aux identifiants et modifications réseau susceptibles de couper la liaison doivent conserver une confirmation appropriée.

Les diagnostics Wi-Fi gardent uniquement le nom d’interface, l’état connecté/non connecté et la puissance du signal en dBm; SSID et BSSID sont filtrés. La démo ne change pas les paramètres radio.


## Module MCP facultatif v7.3

Le serveur ajouté est stdio uniquement. Il n'ouvre pas de port ni de tunnel. Il expose l'état matériel de base, le Wi-Fi sans SSID/BSSID, et la lecture/l'écriture UTF-8 dans un espace dédié. Pas de shell, d'exécution de programme, de suppression, de privilège root, d'accès au reste des fichiers ni de modification réseau. Les chemins cachés, liens symboliques, traversées de chemin, hard links à lecture et contenus dépassant 512 KiB sont refusés. Les outils restent non vérifiés avec un vrai client MCP; ne pas les exposer en HTTP.
