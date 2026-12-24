# Observatoire Fourmizzz S5 — Peuples du Silence

Site communautaire indépendant, non officiel. Les données publiques proviennent de l'API Fourmizzz. Aucun mot de passe du jeu n'est nécessaire. L'hébergement proposé sur GitHub Pages et les exécutions standards GitHub Actions sont gratuits pour un dépôt **public**. Tout visiteur pourra consulter le site et le dépôt, y compris les archives : ne pas publier si cette visibilité est indésirable.

## 1. Tester localement sous Windows (facultatif)

Décompresser l'archive ZIP. Le fichier `LANCER_DEMO.bat` installe les trois dépendances et ouvre une démonstration fictive dans le navigateur. Ou, dans CMD, depuis le dossier décompressé :

```bat
py -3.12 -m pip install -r requirements.txt
py -3.12 observatoire.py --demo --site demo
start demo\index.html
```

Pour collecter les données réelles :

```bat
py -3.12 observatoire.py --liste-alliances
py -3.12 observatoire.py
start site\index.html
```

Le premier appel réel recherche le nom « Peuples du Silence » (insensible à la casse/accents) dans l'export des alliances. Si le résultat est absent ou ambigu, copier le tag exact affiché par `--liste-alliances` dans `config.json` à la place de `null`. Les jours sont toujours en Europe/Brussels. Sans date initiale, collecte d'hier à aujourd'hui. Les mesures sont dans `archive/` et les résultats dans `site/`. Le programme ne doit pas tourner en boucle : une exécution par heure au plus, conformément aux bonnes pratiques de l'API.

### Si tu as utilisé le premier script SQLite

Importer ses archives (optionnel) avec :

```bat
py -3.12 observatoire.py --import-db "E:\DATA\Fourmizzz\S5\donnees_fourmizzz\historique.sqlite" --rapport-seul
```

Le tag affiché doit être renseigné dans `config.json` si la résolution automatique n'a pas encore eu lieu. Les empreintes et dates de collecte non présentes dans l'ancienne base restent vides. Les exports importés ne sont pas téléchargés de nouveau. Relancer `--rapport-seul` après modification du tag. Pour publier cet historique, inclure les fichiers `archive/*.jsonl` dans le dépôt initial.

## 2. Créer le dépôt GitHub

1. Créer un compte gratuit sur https://github.com/signup (si nécessaire).
2. https://github.com/new : nom `fourmizzz-s5`, visibilité **Public**, cocher `Add a README file`, puis `Create repository`. La branche doit s'appeler `main`.
3. Dans le dépôt, `Add file` → `Upload files`, déposer les fichiers `observatoire.py`, `dashboard.html`, `requirements.txt`, `config.json`, `README.md` (facultatif : `LANCER_DEMO.bat`, `.gitignore`). Valider avec `Commit changes`. **Ne pas déposer le ZIP, les fichiers de démonstration ou le dossier site.** Si une archive locale doit être importée, déposer aussi le dossier `archive` et ses fichiers JSONL. Un dépôt sans archive est accepté, le script créera le dossier.
4. Créer le workflow : onglet `Code` → `Add file` → `Create new file`. Dans le nom du fichier, saisir exactement `.github/workflows/observatoire.yml` (les `/` créent les dossiers). Ouvrir le fichier du même nom dans le ZIP avec le Bloc-notes, copier **tout** son contenu dans GitHub, puis `Commit changes`. Le workflow sera également fourni dans le ZIP. Si l'éditeur de fichiers cachés de Windows ne montre pas `.github`, activer l'affichage des éléments masqués ou ouvrir `WORKFLOW_A_COPIER.txt`, copie identique fournie.
5. Onglet `Settings` → `Pages` → `Build and deployment` → `Source` = **GitHub Actions**. Dans `Settings` → `Actions` → `General`, s'assurer que les actions GitHub sont autorisées. Le workflow demande explicitement `contents: write` pour conserver les archives ; si l'organisation interdit cette permission, un administrateur doit l'autoriser. Sur un dépôt personnel, les réglages standards suffisent normalement. Une première exécution déclenchée avant l'activation de Pages peut échouer ; relancer après activation.
6. Onglet `Actions` → `Collecte S5 et publication` → `Run workflow` → `Run workflow` (branche `main`). L'exécution réalise la collecte, la sauvegarde dans Git et le déploiement. Dans le détail de l'exécution, vérifier les étapes `Collecte et génération` et `Publier`. Si l'accès au S5 échoue, le site affiche l'erreur et ne substitue jamais de données fictives.
7. Dans `Settings` → `Pages`, récupérer l'adresse du site, de la forme `https://IDENTIFIANT.github.io/fourmizzz-s5/`. Transmettre ce lien à la personne souhaitée. Aucun compte GitHub n'est nécessaire pour lire le site.

Documentation : https://docs.github.com/en/pages/getting-started-with-github-pages/configuring-a-publishing-source-for-your-github-pages ; https://docs.github.com/en/pages/getting-started-with-github-pages/creating-a-github-pages-site

## 3. Paramétrer la période historique et les alliances

Exemple de `config.json` (remplacer les tags par leurs valeurs exactes, ne pas utiliser les exemples comme tags réels) :

```json
{
  "alliances": [
    {"name": "Peuples du Silence", "tag": null}
  ],
  "start_date": "2026-12-01",
  "max_exports_per_run": 96
}
```

Modifier le fichier sur GitHub, puis `Commit changes` ; le workflow se déclenche. `start_date` est une date locale, inclusive. `null` démarre par hier/aujourd'hui puis conserve la première date archivée. Le rattrapage est limité à 96 exports par exécution, espacés d'une seconde, en commençant par les plus anciens. Il se poursuit aux exécutions suivantes. S5 conserve en principe ses versions historiques (voir documentation de l'API), sans garantie de disponibilité de chaque heure. Pour arrêter un gros rattrapage, modifier la date de départ ; les données déjà archivées sont conservées. Un tag est associé à un nom dans `archive/alliances.json`; pour suivre une alliance supplémentaire, ajouter un objet à la liste `alliances` et spécifier la date de début souhaitée. Les graphiques collectifs comparent les alliances configurées ; les filtres individuels permettent de choisir une alliance et un joueur.

## 4. Données, calculs et contrôle

- `archive/AAAA-MM-JJ.jsonl` : une ligne par couple version UTC et tag ; membres sous forme `[id,pseudo,tdc]`, date de collecte UTC, Last-Modified, SHA-256 du fichier complet reçu. Toutes les versions téléchargées sont conservées. Le journal des exports est également publié en CSV.
- Dernière version archivée par heure UTC et par tag pour les moyennes ; une absence n'est pas un zéro. Les jours durent 23, 24 ou 25 h selon l'heure légale belge. Les valeurs sont en cm².
- TDC moyen, min, max, premier/dernier, différence, écart-type population, CV, n, couverture, moyennes mobiles 7/14/30 jours calendaires consécutifs (aucun résultat si jour absent, jours partiels inclus). Variations horaires uniquement entre heures UTC consécutives. Pour chaque export, le TDC total est la somme des membres présents. Une alliance vide donne un total nul si l'export est valide.
- Téléchargement de six CSV et d'un classeur XLSX avec feuilles de données et graphique du total moyen par alliance. Les CSV et archives font référence au-delà de la limite de lignes Excel. Les liens sources du journal renvoient à l'export original Fourmizzz. SHA-256 permet de comparer le fichier reçu à une copie ultérieure s'il n'a pas changé. Les archives importées de SQLite ne disposent pas de ces métadonnées.
- Les fichiers téléchargés sont conservés sans relecture automatique si le serveur régénère une version durant la même minute. La couverture d'un joueur combine disponibilité de l'export et appartenance. Le programme ne mesure pas les fluctuations intrahoraires, ni les causes des variations. Le site marque les échecs et les données de démonstration.

## 5. Maintenance et limites

Le workflow est programmé à la minute 25 de chaque heure UTC (les exports sont normalement produits dans les 10 minutes suivant l'heure). GitHub peut retarder ou exceptionnellement omettre des exécutions ; le rattrapage couvre les versions accessibles. Si GitHub désactive le workflow pour inactivité (60 jours sans activité du dépôt), le réactiver dans Actions. Une collecte qui échoue affiche un avertissement et conserve les données précédentes, mais une panne de déploiement ne peut pas modifier la page déjà en ligne. Consulter l'onglet Actions pour le diagnostic. Les données brutes sont conservées en texte dans Git et l'ensemble des statistiques est reconstruit à chaque exécution ; pour de très gros historiques, surveiller la taille des fichiers et partitionner les données publiées si nécessaire (limites GitHub Pages : https://docs.github.com/en/pages/getting-started-with-github-pages/github-pages-limits). Ne jamais ajouter de secret ni de données non publiques à ce dépôt.

Tester la logique : `py -3.12 -m unittest test_observatoire.py` après installation des dépendances.

API officielle : https://www.fourmizzz.fr/developer.php
