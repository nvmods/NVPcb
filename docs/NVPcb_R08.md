# NVPcb R08 — démarrage atelier

- Par défaut, la fenêtre NVPcb est ouverte et sélectionnée dans la zone principale, avec la fenêtre d'application maximisée.
- Les sept panneaux UGS redondants ne sont plus ouverts automatiquement sur une installation neuve.
- Une migration de l'agencement R07 s'exécute à chaque démarrage du système de fenêtres : les panneaux natifs redondants déjà restaurés sont fermés, sans réinitialiser le profil ni les réglages GRBL.
- Les outils natifs restent disponibles dans le menu Window. Le Designer, les éditeurs et les outils spécialisés ne sont pas fermés par la migration.
- Window > NVPcb - Espace atelier permet de revenir à l'agencement compact après avoir utilisé ces fenêtres.
- Le titre, l'écran de démarrage et le tableau de bord identifient la R08 ; les crédits UGS sont conservés.
- Aucune modification du moteur GRBL, du palpage, du G-code, des cartes de hauteur ou des réglages machine par rapport à la R07. Le dossier utilisateur et le lanceur restent inchangés.

Recette sur Windows : avec un profil R07 contenant les onglets UGS ouverts, lancer la R08, vérifier la zone atelier et les réglages. Ouvrir puis refermer via le menu Window un outil natif ; relancer pour vérifier la disparition des doublons. Les tests automatisés valident l'ensemble des IDs à fermer et la conservation des fenêtres spécialisées ; une validation du rendu réel sous Windows est nécessaire.
