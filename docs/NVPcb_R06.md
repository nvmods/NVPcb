# NVPcb R06 — tableau de bord atelier

Branche dédiée à partir de R05 (UGS 2.1.30). L'atelier s'ouvre dans la zone éditeur ; au besoin ouvrir Window > Plugins > NVPcb – Atelier PCB et maximiser l'onglet. La palette sombre est locale à NVPcb.

- Gauche : coordonnées pièce et machine (mm), zéros, homing, jog XY/Z en pas ou maintien suivant les capacités du contrôleur. Le maintien s'arrête au relâchement, à la sortie du bouton, à la perte de focus ou d'état compatible. Régler la vitesse et le pas avant de bouger.
- Centre : parcours 2D issu du fichier traité par le parseur UGS, position de travail, option rapides, vue de la carte importée R10.4 ; les commandes acquittées apparaissent en cyan si leur numéro source est unique. Une commande acquittée peut encore être dans le planificateur GRBL. La progression ne signifie pas exécution physique ; 100 % exige la fin du flux et Idle. L'aperçu est limité en taille/complexité ; utiliser au besoin le visualiseur natif.
- Droite : opérations indépendantes, import PCB/NC, calcul et export compensé, carte Z et détail du rapport. Les fonctions R05 restent disponibles. La carte R10.4 chargée est à revalider ; une carte de simulation n'autorise pas d'export réel.
- Bas : journal UGS, progression, pause/reprise et annulation natives. Arrêt logiciel différent d'un arrêt matériel.
- Laser : profil de lancement, import SVG, NC et Designer UGS. Pas de modification automatique de $32. Un seul équipement connecté. Vérifier paramètres machine, puissance, matière et protection physique avant utilisation.

Les automatismes spécialisés de R10.4 (revalidation courte, changement d'outil depuis Z haut, palpage multipoints/complément de contour et reprise automatique d'un perçage interrompu) ne sont pas encore transposés. Palpage et autolevel ouvrent les outils natifs UGS ; les profils ne sont pas encore des configurations machine persistantes indépendantes. Voir également NVPcb_R05.md.

Le test de layout hors connexion à 1024 × 728 vérifie les contrôles d'accès et le rendu Swing sans machine. La capture de développement utilise des données simulées, pas une machine en cours d'usinage. Le build complet et l'assemblage Windows x64 sont effectués par le workflow GitHub Actions. Aucun essai CNC ou laser réel effectué pour R06 ; tester d'abord sans outil et sans puissance, en surveillant l'arrêt matériel.
