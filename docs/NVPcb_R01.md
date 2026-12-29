# NVPcb R01 — préparation PCB dans UGS

Fork de [Universal Gcode Sender](https://github.com/winder/Universal-G-Code-Sender), GPL-3.0-or-later. Base stable : UGS v2.1.30 (`cb230914c0cc5c10f1b9c97bddd58ba56363b8af`). La branche `nvpcb-base-2.1.30` est la référence inchangée ; `nvpcb-r01` contient nos développements. Le `master` reste la branche amont.

## Ce qui est intégré

Dans UGS Platform, ouvrir **Fenêtre / Plugins / NVPcb - Préparation PCB** (le chemin exact dépend de la langue d'UGS). Le panneau peut rester à côté du DRO et des déplacements existants.

- Charger le NC d'isolation original compatible NicoPCB R10.4 (G21/G90/G17/G94/G54, mouvements linéaires, M3 S1000).
- Charger la carte JSON R10.4 ; matrice 2D et dénivelé, origine G54 enregistrée, contrôle du maillage et des mesures de référence, correspondance avec le NC (SHA-256 si disponible, sinon bornes XY exactes).
- Calculer une passe individuelle ou plusieurs passes successives, avec profondeur finale réglable et incrément jusqu'à 0,030 mm. Le calcul ne modifie ni le G54, ni la carte, ni la dernière profondeur réellement exécutée.
- Prévisualisation numérique corrigée par interpolation bilinéaire, segmentation XY maximale de 0,5 mm, erreur de corde ≤ 0,0008 mm, contrôle de l'enveloppe des déplacements enregistrée et de la composante d'avance Z. Les cas non pris en charge sont refusés ; pas d'extrapolation.

**R01 est une préparation hors ligne, pas une version d'usinage NVPcb.** Aucun fichier NC exécutable n'est exporté et aucune commande n'est envoyée à GRBL. La carte ne devient pas valide sur la machine lorsque le JSON est chargé. Les fonctions natives UGS restent inchangées ; ne pas combiner l'autolevel UGS avec un NC déjà compensé ailleurs. Utiliser NicoPCB R10.4 pour les usinages réels jusqu'à validation des nouvelles fonctions.

## Suite de la migration

1. R02 : passer par `BackendAPI` et les événements UGS, une seule connexion série, identification de la machine, homing, zéro courant, palpage Z depuis le haut à deux vitesses, cartographie et revalidation courte.
2. R03 : exécution contrôlée de gravure compensée avec reprise des passes et conservation carte + profondeur confirmée, sans refaire toute la grille lorsque rien n'a bougé.
3. R04 : perçage, référence outil, détourage doux avec peau de 0,2 mm, reprise d'opération et suivi des trous. Chaque opération accessible indépendamment, sous réserve de ses préconditions physiques (carte, outil, position, dégagement).
4. R05 : essais réels progressifs sur CNC 3018 (d'abord parcours à vide/outil éloigné), configuration Windows 10 x64, vérification après coupure et reprise. Les protections GRBL et l'arrêt matériel ne sont pas remplacés par des heuristiques logicielles.

## Build / tests

UGS v2.1.30 utilise le JDK 25; `./mvnw -B -ntp clean install` puis `./mvnw -B -ntp package -pl ugs-platform/application -P create-win64-package -DskipTests=true`. Le workflow GitHub NVPcb doit produire une archive Windows x64 avec Java fourni dans les artefacts. Pas besoin de Python ni de pyserial dans le panneau Java. Le pilote de la carte CNC et la compatibilité effective Windows 10 restent à essayer sur le PC cible.

Tests Java du module `ugs-platform-surfacescanner` (JUnit 4) + tests locaux de géométrie hors contrôleur. Vérification de parité avec la référence R10.4 locale : 4 030 points pour des passes à 0,030 et 0,040 mm, mêmes valeurs min/max Z et dégagement ; aucun fichier de session, coordonnées d'usinage réelles ou fichier client n'est inclus dans ce dépôt public.
