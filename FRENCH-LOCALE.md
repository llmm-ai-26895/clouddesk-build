# Langue et clavier

La demande est un système live de langue française. Le build fixe `locales=fr_CA.UTF-8` (français canadien, choix de construction provisoire cohérent avec le domicile de l’utilisateur à Toronto), ajoute la tâche Debian `task-french-desktop`, et installe le paquet de commutation clavier Xfce.

Le démarrage propose quatre dispositions (`us,ca,fr,ara`); `keyboard-options=grp:alt_shift_toggle` permet de les parcourir avec Alt+Shift. Cela évite de présumer le clavier physique. Le choix de disposition par défaut est `us`; l’utilisateur peut changer vers `ca` ou `fr`. Cette sélection doit être vérifiée après compilation sur le vrai laptop.

Références consultées le 6 décembre 2026:
- Manuel Debian Live, langue et clavier au démarrage: https://live-team.pages.debian.net/live-manual/html/live-manual/customizing-run-time-behaviours.en.html
- Manuel Debian Live, tâches linguistiques: https://live-team.pages.debian.net/live-manual/html/live-manual/customizing-package-installation.en.html
- Tâches Debian trixie, dont `task-french` et `task-french-desktop`: https://packages.debian.org/source/trixie/tasksel
- Paquet de commutation clavier Xfce: https://packages.debian.org/trixie/xfce4-xkb-plugin
- Paquet de configuration clavier: https://packages.debian.org/trixie/keyboard-configuration
- Noms des dispositions XKB et options : https://manpages.debian.org/trixie/xkb-data/xkeyboard-config.7.en.html

Aucune ISO n’a été construite; l’installation de ces paquets et l’application de ces options, y compris `ara`, n’ont donc pas été testées au démarrage.
