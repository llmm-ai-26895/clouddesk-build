# Langue et clavier

Langue par défaut du live : français canadien, `fr_CA.UTF-8` (décision d'Andro, 6 décembre 2026, par précaution), avec les dispositions `us,ca,fr,ara` (Alt+Shift pour changer). Le menu de démarrage propose une deuxième entrée « Démarrer en arabe / ابدأ بالعربية » (la première entrée est « Démarrer en français / ابدأ بالفرنسية ») avec `locales=ar_SA.UTF-8 keyboard-layouts=us,ara,fr`. Cette entrée est ajoutée par le hook `live-build/config/hooks/normal/9000-clouddesk-bootmenu.hook.binary` à isolinux (`live.cfg`) et à GRUB (`grub.cfg`). À la construction, `CLOUDDESK_LOCALE` et `CLOUDDESK_KEYMAPS` remplacent la langue et les claviers par défaut de la première entrée (la deuxième reste en arabe). Les profils installent `task-french-desktop`, `task-arabic-desktop` et `fonts-noto-core`.

Le hook a été testé seulement sur des fichiers d'exemple au format live-build, pas dans une vraie construction ni au démarrage.

Références consultées le 6 décembre 2026:
- Manuel Debian Live, langue et clavier au démarrage: https://live-team.pages.debian.net/live-manual/html/live-manual/customizing-run-time-behaviours.en.html
- Manuel Debian Live, tâches linguistiques: https://live-team.pages.debian.net/live-manual/html/live-manual/customizing-package-installation.en.html
- Tâches Debian trixie, dont `task-french` et `task-french-desktop`: https://packages.debian.org/source/trixie/tasksel
- Paquet de commutation clavier Xfce: https://packages.debian.org/trixie/xfce4-xkb-plugin
- Paquet de configuration clavier: https://packages.debian.org/trixie/keyboard-configuration
- Noms des dispositions XKB et options : https://manpages.debian.org/trixie/xkb-data/xkeyboard-config.7.en.html

Aucune ISO n’a été construite; l’installation de ces paquets et l’application de ces options, y compris `ara`, n’ont donc pas été testées au démarrage.
