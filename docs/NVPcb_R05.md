# NVPcb R05 — version de développement

Base : UGS 2.1.30, branche dédiée. L'interface NVPcb est accessible dans **Window > Plugins > NVPcb – Atelier PCB**. Le Designer et le moteur GRBL restent ceux d'UGS : un seul contrôleur connecté à la fois.

## Fonctions intégrées

- Tableau de bord bleu : DRO XYZ de travail et positions machine (mm), état GRBL, NC courant.
- Progression issue de SendProgressService (lignes acquittées / total du fichier traité), temps écoulé et durée restante estimée. GRBL peut acquitter un mouvement avant son achèvement ; le pourcentage reste au plus à 99 % jusqu'à fin de flux et Idle. Une interruption n'est pas une fin réussie.
- Ouverture NC, homing, pause, reprise et annulation via les commandes natives d'UGS ; raccourcis vers déplacements, palpeur Z et carte UGS.
- Sélection CNC / laser dans le panneau NVPcb : le lancement depuis ce panneau exige le réglage lu $32=0 / $32=1 respectivement. Aucun réglage firmware n'est modifié automatiquement. Ce contrôle n'intercepte pas les commandes des autres fenêtres UGS ; vérifier le fichier, le matériel et les paramètres avant tout envoi.
- Import direct de couches Gerber RS-274X, Excellon et SVG dans le Designer intégré. Les fichiers sont regroupés par couche, sans recentrage ni inversion automatique. Les types d'usinage sont initialement désactivés ; sélectionner les opérations adaptées, vérifier le sens des faces, les unités, les diamètres, les offsets et l'aperçu. Les lecteurs amont conservent leurs limites de compatibilité. Import direct Excellon limité au décimal absolu explicite (KiCad) : les formats à zéros supprimés/implicites et les commandes non reconnues sont refusés. Les dimensions XY des couches sont affichées avant ouverture.
- Extensions PCB supplémentaires : .gtl, .gbl, .gts, .gbs, .gto, .gbo, .gko, .gm1, .gml, .ger, .xln, .exc, en plus de .gbr/.drl.
- Le Designer UGS fournit les parcours laser contour, remplissage, raster, ainsi que l'export et la visualisation. Régler la puissance en accord avec le $30 de la machine, faire un essai à puissance réduite sur matériau approprié avec protections et extraction ; ne pas graver au laser les stratifiés FR4.
- Import des cartes R10.4 : aperçu, interpolation, passes successives, export NC corrigé ou parcours à vide sur carte réelle enregistrée. L'export refuse les cartes simulées ; une carte enregistrée n'est **pas** une validation machine. Même pièce, même G54, même outil ; revalider la carte et désactiver la compensation UGS pour éviter la double correction. L'export n'écrase pas un fichier existant et ne lance pas la machine.

- Export de finition : perçage en débourrages <= 0,6 mm, profondeur <= 1,8 mm avec martyr ; détourage doux avec peau nominale 0,2 mm sur PCB 1,6 mm (profondeur <= 1,4 mm, pas <= 0,15 mm, F60 XY et F10 Z au maximum). Les parcours sont compensés sur la grille ou le complément de contour R10.4 enregistré ; aucune extrapolation. Il faut revalider la carte et référencer l'outil monté avec R10.4/UGS. Les opérations exportées ne démarrent pas automatiquement.
- Le test d'annulation sur état Door de l'UGS amont est rendu déterministe : le statut reste activé mais le timer ne poll pas pendant les réponses simulées. Les assertions sur les commandes d'arrêt/reset et la production sont inchangées.

## Ce qui n'est pas encore porté en natif

Les automatismes spécialisés de NicoPCB R10.4 (revalidation courte, changement d'outil depuis Z haut, palpage multipoints/complément de contour, reprise automatique du perçage/détourage) ne sont pas encore réimplémentés dans ce panneau. UGS possède son autolevel natif, son palpeur et ses contrôles de déplacement ; ils ne sont pas équivalents à ces automatismes. Garder R10.4 pour les opérations déjà validées. Fermer sa connexion avant d'ouvrir le port dans UGS, et inversement.

Le sélecteur CNC / laser est un profil de lancement du panneau, pas encore deux configurations persistantes complètes. La classification de fichier NC n'est pas automatique. Le Designer n'est pas un remplacement exhaustif de LightBurn.

## Validation

Tests de géométrie, export réel/à vide, finition et progression exécutés localement (aucune machine) : 9 méthodes de tests et huit NC de finition issus des projets R01/R03 en simulation sur une carte synthétique. Compilation Maven/assemblage Windows via GitHub Actions. Aucun lancement machine ni laser réel validé. La suite amont reste activée ; jusqu'à 2 nouvelles exécutions par test en échec pour détecter les échecs transitoires, sans ignorer un échec persistant.
