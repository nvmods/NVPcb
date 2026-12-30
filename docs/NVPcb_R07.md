# NVPcb R07 — atelier 3018

Portage du cycle NicoPCB R10.4 dans la fenêtre R06 : connexion unique UGS (GRBL 1.1), profils CNC et laser distincts, pas de réouverture du port ni d'envoi automatique à la connexion.

## Utilisation
1. Ouvrir le NC d'isolation original dans l'atelier PCB. Connecter, homing explicite, positionner le zéro XY au coin du cuivre. Test clips une fois par connexion. Zéro Z sur cuivre nu (épaisseur 0).
2. Cartographie : points X/Y, hauteur, limite, avance réglables. Le premier point est mesuré trois fois ; fermeture à 0,010 mm. La carte ne devient utilisable qu'après contrôle complet. La zone doit rester sur le cuivre, fixation immobile. Simulation hors machine disponible.
3. Isolation : profondeur en mm et pas maximal, passes successives, parcours à vide, usinage compensé. Carte et dernière profondeur mémorisées. Rejouer la même profondeur sur confirmation.
4. Perçage : sélectionner le NC d'origine, position de référence à Z haut, changer l'outil, raccorder les clips, palper. Recherche rapide 20–100 mm/min, marge ajustée à la course, dégagement et trois contacts fins. Seul G54 Z change. Contrôle court sur 3 points × 2 contacts, 0,010 mm pour isolation / 0,050 mm pour finition. Retirer les clips avant usinage.
5. Détourage : sélectionner le profil adapté et son NC, référencer l'outil, contrôle court, compléter le contour hors maillage sur cuivre intact. Utiliser de préférence le profil doux avec peau 0,2 mm (passe max 0,15 mm, XY au plus 60 mm/min, Z au plus 10). Les autres profils sont également plafonnés à ces avances ; profondeur selon le fichier. Le contour se fait en dernier.
6. Carte sauvegardée automatiquement dans ~/.nvpcb/sessions/derniere_carte.json ; journal_grbl.log dans le même dossier. Après reconnexion : homing et contrôle court, ou nouvelle référence si outil changé. Import des JSON R10.4 ; les opérations interrompues restent identifiées. Reprise perçage depuis le premier trou, contour depuis le début seulement si arrêt au premier passage doux confirmé et contour mesuré conservé. Ne jamais repalper un sillon. Une gravure interrompue demande une nouvelle carte.

Les étapes sont sélectionnables indépendamment, mais un usinage compensé requiert une carte et un outil effectivement validés. G54 est conservé au homing ; les offsets temporaires G92/TLO sont annulés. Ce profil correspond aux réglages de la 3018 de Nico, pas à une CNC générique. Aucun changement de $21 : GRBL gère les fins de course matérielles ; hors déclenchement matériel, un filtrage temporaire des impulsions X/Y est limité aux mouvements Z de perçage, loin des butées. Le palpeur actif ou l'alarme restent bloquants.

La progression de l'atelier compte les commandes acquittées et confirme la fin par Idle. Pause à la limite du bloc, arrêt logiciel par reset, ce n'est pas un arrêt d'urgence matériel. Le panneau atelier est défilable. Le flux NC générique et laser reste piloté via UGS ; les imports Gerber/Excellon et exports hors ligne existants sont conservés, pas de duplication du moteur LightBurn.

## Validation
Tester d'abord machine sans outil et parcours à vide ; puis chute de cuivre et outil à faible profondeur. La machine réelle et les contacts ne peuvent pas être certifiés par des tests logiciels.
