# Essai direct et limites — CloudDesk Live v7.4

## Ce qui peut être essayé maintenant

Ouvrir `CloudDesk-preview.html` dans un navigateur affiche une maquette française et des boutons de simulation. Les valeurs réseau/Wi-Fi et le fichier de démonstration sont fictifs, gardés en mémoire temporaire de la page et effacés en la réinitialisant. Aucun accès disque, réseau, matériel ou cloud n’a lieu.

## Ce qui n’est pas encore essayable comme système

Il n’y a pas d’ISO CloudDesk construite. La maquette n’est ni un système live ni un contrôleur PC. Pour essayer le vrai OS, il faut d’abord obtenir un build et vérifier le démarrage dans une VM puis sur un laptop; les routes locales n’ont pas les outils, GitHub n’est pas connecté, et Google Cloud Shell s’arrête à la connexion Google dans le navigateur.

Le prototype source actuel reste limité au tableau local et aux outils MCP stdio facultatifs pour statut, Wi-Fi en lecture seule et fichiers texte dans `~/CloudDeskWorkspace`. Le SDK n’a pas été installé, aucun client MCP ne l’a appelé et Pally ne peut pas l’atteindre. Pas de contrôle complet, de réglage Wi-Fi, d’édition vidéo, de génération d’application ou de connexion réseau locale vérifiés.
