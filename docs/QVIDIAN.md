# Qvidian dans l'app : ce que l'API permet vraiment, et ce qui a été branché

Source de l'analyse : le paquet `qpa_Oct26_consolidated.zip` (racine du dépôt).

Guide officiel consulté : [Guidelines for using Qvidian Web Services](https://help.uplandsoftware.com/qvidian/prod/ws/devqvidian/html/GuidlinesForUsing.htm), [Authentication Tokens](https://help.uplandsoftware.com/qvidian/prod/ws/devqvidian/html/AuthenticationTokens.htm), [Error Handling](https://help.uplandsoftware.com/qvidian/prod/ws/devqvidian/html/ErrorHandling.htm), [Authentication Web Service](https://help.uplandsoftware.com/qvidian/prod/ws/devqvidian/html/e79e26c4-32ed-4439-8412-249c0dec8c1b.htm) et [Qvidian Web Service](https://help.uplandsoftware.com/qvidian/prod/ws/devqvidian/html/15ee468b-a8d1-4835-b440-28f04ad82fc5.htm).

Contrôle du WSDL d'authentification : `https://qpalogin.qvidian.com/QvidianAuthentication.asmx?WSDL` répond HTTP 200. Le service en ligne et `WSDL/QvidianAuthentication.wsdl` exposent les mêmes quatre opérations (`Connect`, `ConnectByAPIKey`, `ConnectByAuthToken`, `ConnectionTerminate`). Le WSDL du zip annonce une adresse `localhost`, celui en ligne `qpalogin.qvidian.com`; les documents ne sont donc pas identiques octet pour octet et la correspondance constatée porte sur les opérations, pas sur une identité complète de schéma.

**Ce qui a été lu :**
- les deux WSDL :
  - `WSDL/Qvidian.wsdl` : 101 opérations ;
  - `WSDL/QvidianAuthentication.wsdl` : 4 opérations ;
- le guide `SSO For Web Service Applications.docx` ;
- les exemples :
  - `WSQvidianManual` : C#, application Windows ;
  - `WSQvidianTest.UI` : VB.NET, banc de test web de toutes les opérations ;
  - `SSOQvidianWebServices` : C#, connexion SSO.

**Comment l'analyse a été faite :**
- chaque opération du WSDL a été comparée au code des exemples : 98 opérations sur 101 y sont appelées au moins une fois ;
- `dropDownItemDelete`, `projectsRemove` et `reportParamsSave` n'ont aucun exemple ;
- aucun appel réel n'a été possible depuis l'environnement de développement : le serveur Qvidian n'est pas joignable.

Légende :
- ✅ **confirmé** : présent dans le WSDL **et** utilisé dans un exemple fourni ;
- 🟡 **à confirmer** : présent dans le WSDL, mais son comportement n'est pas documenté ;
- ❌ **manquant** : information absente du paquet.

## 1. Authentification

**Abonnement européen (testé le 16/10/2026).** L'instance de l'équipe est en Europe (`qpa-1.qvidian.eu`, version 20.2). Le service de connexion à utiliser est `https://qpalogin.qvidian.eu/QvidianAuthentication.asmx`, désormais la valeur par défaut de l'app.
- Son WSDL répond (HTTP 200) avec les 4 mêmes opérations que le zip.
- Le portail `https://qpalogin.qvidian.eu/` renvoie vers `Login.aspx` en conservant `SSOWebService`. La page affiche « User Name » et « Password (not required for SSO) » : c'est un abonnement mixte, où l'adresse e-mail suffit pour partir vers le SSO, **sans SubscriberSuffix**.
- `qpalogin.qvidian.com` (adresse des exemples) répond aussi, mais c'est le portail générique, hors Europe. Les adresses `qpa-1.qvidian.eu/…/Login/QvidianAuthentication.asmx` ne répondent pas.


| Point | Statut | Détail |
|---|---|---|
| Service d'authentification | ✅ | `QvidianAuthentication.asmx`. Le guide et l'appel HTTPS testé utilisent `https://qpalogin.qvidian.com/QvidianAuthentication.asmx`; le WSDL en ligne annonce une URL SOAP en HTTP et le zip conserve `localhost` comme adresse de développement. |
| `Connect(userName, password)` | ✅ | Renvoie `ConnectionBinding` : `AuthToken`, `AuthUserName`, `QvidianURL` (adresse du service principal), `LibraryURL`, `ProjectsURL`, etc. |
| `ConnectByAPIKey(userName, apiKey)` | ✅ | Même retour. Utilisée par le banc de test si une clé d'API est fournie. |
| `ConnectByAuthToken(userName, authToken)` | ✅ | Jeton SSO, ou « Reconnect » avec le jeton courant (exemple du banc de test). |
| `ConnectionTerminate(authenticationToken)` | ✅ | Fermeture de session. |
| En-tête SOAP | ✅ | `QvidianCredentialHeader/AuthenticationToken` sur chaque appel à `Qvidian.asmx`. Le service d'authentification accepte aussi `IgnoreLockedOut`. |
| SSO | ✅ exemple du paquet | Redirection vers le portail QPA avec `SSOWebService` (URL de retour en Base64) et, si connu, `SubscriberSuffix`. L'exemple de retour contient `SSOToken` et `SSOLogin`; `SSOUserID` est facultatif et l'app ne l'utilise pas. L'app passe le jeton et le login à `ConnectByAuthToken`. |
| Limite du SSO | ✅ | En cas d'échec chez le fournisseur d'identité, QPA affiche une page d'erreur et ne rappelle jamais l'app (guide SSO, § *Limitations*). |
| Durée de vie du jeton | ✅ guide | « Authentication Tokens » : le jeton vaut le temps de la connexion, jusqu'à `ConnectionTerminate` ou l'expiration de la session — réglage serveur `ConnectionTimeout`, **1200 s (20 min) par défaut**. L'app garde la session ouverte par un petit appel de lecture toutes les 10 min (`QVIDIAN_KEEPALIVE_MINUTES`) ; si la session a quand même expiré, elle tente une reconnexion avec le jeton, sinon demande de refaire le SSO. |
| Mode de connexion de l'abonnement | ❌ | Explicite, SSO seul ou mixte (guide SSO) : à demander à l'administrateur Qvidian. |
| Valeur de `SubscriberSuffix` | ✅ facultatif dans l'exemple | L'exemple `SSOQvidianWebServices/Default.aspx.cs` redirige sans lui quand il est vide (`?SSOWebService=…` seul) : l'app fait de même. Sa valeur réelle reste à demander à l'administrateur Qvidian. |

### Précisions du guide en ligne (pages des méthodes de connexion) ✅
- `Connect` : le mot de passe ne peut pas être vide. **Un compte qui se connecte uniquement par SSO n'a pas de mot de passe Qvidian** : il passe par le bouton SSO (ou une clé d'API).
- `ConnectByAPIKey` : la clé d'API est générée pour l'utilisateur dans l'administration Qvidian; aucun identifiant ou exemple de clé n'est conservé dans ce dépôt.
- `ConnectByAuthToken` : le jeton doit être un GUID, sinon Qvidian renvoie `AuthenticationTokenMismatch`. L'app transmet le jeton reçu du portail tel quel (après décodage Base64 tolérant) et affiche la raison d'un refus dans l'onglet Connexion.
- Le guide indique que `Connect` exige nom d'utilisateur et mot de passe; un compte SSO seul doit passer par le SSO ou une clé d'API. Les codes de rejet sont propres à l'opération; le client n'en implémente pas encore une traduction exhaustive (❌).
- `ConnectionBinding` renvoie aussi les adresses des anciens services (Administration, Common, Projects, Library, ContentLibrary). Le guide confirme qu'on peut tout faire avec le seul `Qvidian.asmx` (`QvidianURL`) : c'est ce que fait l'app.

## 2. Rechercher et récupérer les contenus

| Opération | Statut | Paramètres → retour |
|---|---|---|
| `libraryFolderGetTop()` | ✅ | → `LibraryFolder` racine : id, titre, `ChildFolderCount`, `ContentCount`, droits. |
| `libraryFoldersGetList(parentFolderID)` | ✅ | → sous-dossiers. |
| `libraryFolderContentGetList(folderID)` | ✅ limité | Le guide indique un maximum de 500 éléments et un ensemble de champs réduit. Champs renvoyés : ContentID, Revision, GUID, ContentType(Name), Title, IsBundle, ContentFileExt, LCID(Language), Enabled, CheckedOut(ByUserName), Expired, DateToExpire, AlertEnabled — **ni texte ni compteurs d'utilisation**. L'app ne s'en sert qu'en repli. |
| `librarySearchRequestInit()` puis `librarySearch(LibrarySearchRequest)` | ✅ | Recommandé par le guide pour les dossiers : filtre `LibraryFolderID`, champs choisis et pagination. Voie recommandée par le guide (« specifying the folder ID as a filter on the LibraryFolderID column ») : c'est ainsi que l'app synchronise chaque dossier, page par page, avec texte, utilisations et dates. `searchFields` doit contenir au moins un champ. |
| `libraryContentDetailsGet(contentID)` | ✅ | → un `Content` complet. |
| `libraryContentGet(contentID)` / `libraryContentGetWithMergeCodes` | ✅ | → fichier (`fileName`, `fileContent` en Base64). |
| `libraryContentPreviewHTMLGet(contentID, revision)` | ✅ | → `htmlContent`. Dépend sans doute du droit `AllowPreviewHTML` (🟡). |
| `librarySavedSearchGetList` / `librarySavedSearchGet` | ✅ | Recherches enregistrées. |
| `projectList(projectListType, pageSize, currentPage)` | ✅ | → `ProjectInfo[]` : nom, type, dates, statut, propriétaires. Mode `AllProjects`, `MyProjects`, `MyProjectsArchived`… |
| `projectSearch(projectListType, pageSize, currentPage, columnsToReturn, searchFilter, orderOn)` | ✅ | Filtres typés : chaîne, nombre, date, booléen, imbriqués (`QvidianProjectQuerying.cs`). |
| `projectDocumentsGetList(projectID)` / `projectDocumentGet(projectID, projectDocID)` | ✅ | Documents d'un projet (fichiers). |
| `projectBuiltDocumentsGetList` / `projectBuiltDocumentGet` | ✅ | Documents générés d'un projet. |
| `projectRFPFileGetList(projectID, componentID)` | ✅ | Fichiers RFP du projet (`ProjectRFPFile`). |
| `projectFileListGetList(projectID, componentID)` | ✅ | Contenus choisis dans une liste de fichiers (`SelectedFile` : `ContentID`, `Revision`, `OutOfDate`). |
| `projectSelectionItemGetList(...)` | ✅ | Éléments sélectionnés dans un projet. |
| `eventAuditSearch(SimpleSearchCriteria)` | ✅ | Journal d'audit : `EventID`, objet, utilisateur, date. |
| `HasPermissions(Permission)` | ✅ | Vérifie un droit, par exemple `EditAllContent`. |

**Détail de la recherche (`librarySearch`).** On initialise la requête avec `librarySearchRequestInit`, puis on règle :
- `searchCriteria` :
  - pagination : `pageSize`, `pageIndex` ;
  - tri : `sortField`, `sortDesc` ;
  - colonnes renvoyées : `searchFields` ;
  - filtres : `filtersAND` / `filtersOR`, avec `FilterCriteria` (propriété, métadonnée personnalisée, mot-clé, dossier) et des opérateurs `EqualTo`, `MatchesAny`, `Contains`… ;
- `searchTermsCriteria` :
  - mots cherchés : `terms` ;
  - mode de recherche : `defaultBehavior`, au choix `AnyOfTheseWords`, `AllOfTheseWords`, `ExactPhrase`, `SemanticSearch` ;
  - champs fouillés : `foundInFields` (`Title`, `Content`, `Comments`, `SearchTerms`…) ;
  - langues : `languageIDs` ;
- ou une recherche système (`systemSearchType`) : `AllExpiredContent`, `AllExpiringContent`, `BulkLoaded`…

Le résultat (`contentDataList`) est un tableau de `Content`, avec `totalCount`.

**Champs utiles d'un `Content`** (présence confirmée dans le WSDL du paquet ✅) :
- identification : `ContentID`, `Revision`, `GUID` ;
- contenu : `Title` (la question type), `ContentText`, `ContentType` (`QA`, `Item`, `Slide`, `File`) ;
- emplacement : `LibraryFolderPath` ;
- langue : `LCID`, `LCIDLanguage` ;
- état : `Enabled`, `Expired`, `DateToExpire` ;
- historique : `DateCreated`, `DateLastModified`, `DateContentUpdated` ;
- usage : `TimesUsedCount`, `DateLastUsed`, `LastUsedByUserName`. Ces champs sont présents dans le type `Content`; l'app les demande parmi les champs de recherche étendus, mais le serveur peut les refuser. Le guide ne précise pas si le compteur correspond spécifiquement à une sélection dans un projet RFP (🟡) ;
- droits et blocages : `CheckedOut`, `CheckedOutByUserName`, `InlineEdit`, `EditPerm` ;
- termes : `LearnedTerms`, `AssignedTerms` ;
- `SubmittedContentMetadata.QuestionText` (la question d'origine d'un contenu soumis depuis un projet) ;
- `AIAssistExcluded`, `AIEngineGenerated`.

### Erreurs (guide « Error Handling ») ✅
Deux voies complémentaires :
- un objet renvoyé porte `HasErrors = true` et des codes (`errors`, énumération `ErrorCodes`) ; ses autres champs ne sont alors pas remplis ;
- sinon, une `SoapException` dont le détail contient `<Error>` avec `Number`, `Message`, `Source`.

L'app gère les deux :
- un contenu en erreur est écarté d'une liste, ou signalé avec son code ;
- une exception est traduite en phrase claire.

Le guide confirme que chaque code est unique, défini par l'énumération `ErrorCodes`, et que les codes possibles sont détaillés dans les pages des méthodes. Le client récupère le numéro, le message et la source d'une `SoapException`, mais ne traduit pas encore les codes Qvidian en libellés métier (❌). Pour un objet `HasErrors`, il écarte les entrées en erreur sans lire les autres champs, conformément au guide.

### Audit et usage
- ✅ Le WSDL fournit `TimesUsedCount` et `DateLastUsed` sur `Content`; l'app les conserve pour le classement, sans en déduire un lien vers un projet.
- ✅ `AuditEventType` est une énumération de types d'audit (`Connect`, `Download`, `Preview`, `Search`, `SavedSearch`).
- ❌ La correspondance entre ces types et les numéros `EventID` du journal n'est pas publiée dans le guide consulté. Les numéros 301, 308, 309 et 310 sont seulement des valeurs présentes dans l'exemple de recherche d'audit; ne pas les interpréter comme une table complète.

## 3. Écrire dans Qvidian

| Opération | Statut | Usage dans l'app |
|---|---|---|
| `libraryContentDetailsUpdate(contentIDs[], ContentUpdates)` | ✅ | Modifications en masse, une seule et même modification pour tous les contenus. Chaque champ a son drapeau `…Updated` : seuls les champs marqués sont modifiés. Le banc de test considère qu'une liste vide en retour veut dire « succès » ; sinon chaque contenu renvoyé porte ses codes d'erreur. |
| `libraryContentRevisionAdd(contentID, fileData)` | ✅ | Nouvelle révision d'un contenu fichier. **Non branchée.** |
| `libraryContentAdd` / `libraryContentNew` / `libraryContentDelete` | ✅ | **Non branchées** : l'app ne crée et ne supprime rien. |

Champs modifiables par `ContentUpdates` :
- `Enabled` ;
- `DateToExpire` ;
- `AlertText`, `AlertEnabled` ;
- `Comments` ;
- `Title` ;
- `ContentText` ;
- `LibraryFolderID` ;
- `OwnerIDs` ;
- `KeywordIDs`, `LearnedTerms` ;
- `LCID` ;
- `ProjectRestrictions` ;
- `ContentCustomX` (métadonnées personnalisées).

## 4. Ce qui manque (à demander à l'administrateur Qvidian ou à tester sur le poste)

1. L'adresse réelle du service d'authentification de l'abonnement, et le `SubscriberSuffix` pour le SSO.
2. Le droit d'utiliser l'API pour le compte, ou une clé d'API (`ConnectByAPIKey`).
3. Le lien entre une question d'un projet RFP et le contenu retenu pour y répondre (le guide confirme seulement que `TimesUsedCount` est « le nombre de fois où ce contenu a été utilisé », calculé par le serveur ; il ne dit pas dans quel contexte). **Aucune opération ne le renvoie directement.**
   - Il existe :
     - les compteurs `TimesUsedCount` et `DateLastUsed` de chaque contenu ;
     - la question d'origine des contenus soumis (`SubmittedContentMetadata.QuestionText`) ;
     - les documents des projets (`projectDocumentGet`) ;
     - le journal d'audit.
   - Les numéros d'événement de l'audit (`EventID`) ne sont pas documentés : seuls 301, 308, 309 et 310 (connexions) apparaissent dans un exemple.
4. Le contenu de `ContentText` pour un contenu Q&A : texte de la réponse, HTML, ou vide pour un contenu « fichier ». La mise à jour de `ContentText` pour un contenu fichier n'est pas documentée.
   - L'app lit `ContentText`, puis l'aperçu HTML s'il est vide **ou coupé** : les listes et la recherche ne renvoient qu'un extrait d'environ 1000 caractères ; le texte entier vient de l'aperçu (sinon de `libraryContentDetailsGet`), à la synchronisation et avant l'export JSON de l'Analyse IA (champ `texte_complet`).
   - En écriture, elle avertit pour les contenus non éditables en ligne.
5. Les colonnes acceptées dans `searchFields` au-delà de celles des exemples :
   - colonnes des exemples : `ContentID`, `Revision`, `ContentTypeName`, `Title`, `ContentFileExt`, `LCIDLanguage`, `Enabled`, `ContentText` ;
   - l'app tente aussi `DateLastUsed`, `TimesUsedCount`… et revient aux colonnes des exemples si Qvidian les refuse.
6. Le format compressé des résultats (`contentDataCompressed`) : non documenté, l'app le désactive.
7. Les limites de débit et la taille maximale des lots.

## 5. Intégration réalisée

Le moteur Fabric n'est pas modifié. Seuls ont changé les points demandés :
- le compléteur RFI : ajout de la source Qvidian, du classement agrégé et du correctif de lenteur ;
- une nouvelle fenêtre.

| Où | Quoi |
|---|---|
| `backend/merlin/qvidian/soap.py`, `transport.py`, `client.py` | Client SOAP sans dépendance supplémentaire. Chaque requête part par Python (certificats et proxy de Windows), sinon par la connexion de Windows (comme Edge). Les erreurs Qvidian sont traduites en phrases claires. |
| `snapshot.py` | Instantané local SQLite avec recherche plein texte, dans `data/qvidian/` (jamais committé). La synchronisation parcourt les dossiers. Chaque version de texte déjà vue est gardée : les réponses évoluent. |
| `suggest.py`, `backend/merlin/rfi/aggregate.py` | Réponse qualitative la plus choisie récemment (voir § 6). |
| `audit.py`, `rules.yaml` | Carte des erreurs : code informatique dans les textes, textes à compléter, textes dépassés, contenus expirés, doublons, langue, contenus jamais utilisés. Règles modifiables sans toucher au code. |
| `ai.py` | Analyse IA par Copilot, sans API : prompt à copier (identifiants `C<id>`, tableau imposé), réponse collée relue. Les constats apparaissent dans la carte et sont liés à la révision du contenu. |
| `bulk.py` | Modifications en masse protégées (§ 7). |
| `demo.py` | Bibliothèque de démonstration fictive avec des défauts volontaires. **Jamais mélangée aux vraies données** : instantané séparé, et utilisée dans les RFI seulement en mode démonstration. |
| `api/qvidian.py`, `frontend/src/pages/Qvidian.tsx` | Vue « Qvidian » à onglets : aperçu (santé), carte des erreurs, bibliothèque, réponses types, analyse IA, modifier, connexion (SSO, raison du dernier échec, import des projets). |
| `backend/merlin/rfi/service.py` | Source Qvidian dans l'analyse. Chaque case reçoit `choices` (toutes les sources classées). Cache des cases. |
| `frontend/src/components/rfi/review/SourceCarousel.tsx` | Carrousel « comparer et choisir » du compléteur. |

## 6. Agrégation : la réponse la plus choisie, la plus récente, dans sa dernière rédaction

**Questions retenues.** Pour une question de RFI, l'app garde les contenus Qvidian qui répondent à **la même question** :
- la similarité des mots porteurs est pondérée par leur rareté dans la bibliothèque ;
- un contenu doit être proche de la meilleure correspondance ;
- une question voisine moins proche n'est pas mélangée.

**Score.** Chaque contenu, ancien RFI, valeur Fabric, extrait de DIC ou réponse Copilot est un vote. Les textes proches (mises à jour, reformulations) forment une famille. Le score d'une famille est la somme, sur ses votes, de :

```
poids(source) × similarité × récence × (1 + log2(utilisations)) × contrôle
```

- **Récence** : `0,5 ^ (âge en jours / 365)`. Une réponse choisie il y a un an pèse moitié moins ; la demi-vie se règle avec `QVIDIAN_HALF_LIFE_DAYS`. Fabric, les documents officiels et la bibliothèque validée ne vieillissent pas.
- **Poids des sources** :

  | Source | Poids |
  |---|---|
  | Fabric | 3 |
  | DIC, prospectus, réponse validée | 2,5 |
  | Copilot | 1,5 |
  | Qvidian, ancien RFI | 1 |

- **Contrôle** : vérifié dans Fabric × 1,5 ; contredit × 0,3 ; réutilisation bloquée × 0,3.

**Texte proposé.** C'est la **version la plus récente** de la famille la mieux classée.

**Garde-fous :**
- une réponse Qvidian n'est **jamais automatique** : toujours « à vérifier » ;
- elle n'entre jamais dans une liste déroulante hors des choix du client.

## 7. Écritures : lecture seule par défaut, mot de passe pour passer en force

1. **Prévisualiser** (aucune écriture, pas de mot de passe) : avant et après pour chaque contenu, avec les alertes.
2. **Écrire** : il faut le mot de passe `QVIDIAN_WRITE_PASSWORD`, défini dans le `.env` du poste et jamais dans le code.
   - Chaque contenu est relu dans Qvidian juste avant l'écriture.
   - Les contenus en alerte sont laissés de côté :
     - extrait par quelqu'un ;
     - modifié depuis la synchronisation ;
     - sans droit d'édition ;
     - texte d'un contenu fichier.
   - **Passer en force** (même mot de passe) les écrit quand même.
3. Cinq mots de passe faux bloquent l'écriture pendant 5 minutes.
4. Chaque lot est journalisé dans `data/qvidian/journal.jsonl`, avec la valeur d'avant et la valeur d'après, et peut être **annulé**.

Actions disponibles :
- désactiver ou réactiver ;
- fixer une date d'expiration ;
- poser ou retirer une alerte ;
- remplacer le commentaire ;
- rechercher et remplacer dans le titre ou dans le texte.

## 8. Projets Qvidian vers anciens RFI

« Importer les projets » fait trois choses :
- il liste les projets (`projectList`) ;
- il télécharge leurs documents Excel et Word (`projectDocumentsGetList`, puis `projectDocumentGet`) ;
- il les verse dans les anciens RFI du compléteur, avec l'origine `qvidian`.

Ces réponses sont ensuite comparées à Fabric. Elles ne sont jamais copiées d'office : `auto_copy_allowed` reste toujours faux.

## 9. Réglages (`.env`)

```
QVIDIAN_MODE=auto                 # auto | demo | off
QVIDIAN_AUTH_URL=https://qpalogin.qvidian.com/QvidianAuthentication.asmx
QVIDIAN_USER=                     # facultatif : sinon connexion depuis la fenêtre
QVIDIAN_PASSWORD=                 # ou QVIDIAN_API_KEY=
QVIDIAN_SUBSCRIBER_SUFFIX=        # SSO
QVIDIAN_WRITE_PASSWORD=           # mot de passe des modifications en masse (jamais committé)
QVIDIAN_HALF_LIFE_DAYS=365
QVIDIAN_KEEPALIVE_MINUTES=10      # maintien de la session (20 min d'inactivité côté serveur)
```

## 10. Compléteur RFI : « Choisir » sans attendre

**Avant :**
- chaque clic sur « Choisir » relançait l'analyse complète du questionnaire : Fabric, précédents SharePoint, documents officiels ;
- soit environ 40 secondes, avec l'atelier grisé.

**Maintenant :**
- l'analyse garde chaque case calculée (cache en mémoire, par document et contexte) ;
- un choix ne recalcule que la case concernée, sans relire Fabric : test `test_choose_recomputes_only_the_chosen_cell` ;
- le choix s'affiche immédiatement, et l'atelier n'est plus grisé ;
- le bouton « Analyser » repart de zéro.

## 11. Relecture complète du guide en ligne (1 167 pages, 16/10/2026)
- **Utilisations** : `TimesUsedCount` = « nombre de fois où le contenu a été utilisé » ; `DateLastUsed` = « dernière utilisation (par des projets, d'autres contenus, etc.) ». Cela confirme le principe de l'agrégation (fréquence × récence). L'utilisation ne se limite pas aux projets RFP.
- **`ContentText`** : « extrait texte du fichier associé au contenu », généré par le système à la création.
- **`libraryContentPreviewHTMLGet`** : `revision = -1` donne la dernière révision. Pas d'exception : au-delà de 60 s de conversion, il ne renvoie rien. L'erreur `LibraryContentPreviewUnsupportedFileType` est possible.
- **`libraryContentDetailsUpdate`** : la modification s'applique à tous les identifiants, même si certains échouent. Liste vide = tout a réussi ; aucun retour = pas de droit produit. Il faut au moins le droit d'édition sur chaque contenu.
- **`libraryContentDetailsGet`** : renvoie la dernière révision seulement. Erreurs possibles : `AuthenticationNoProducts`, `LibraryContentDoesNotExist`.
- **`projectList` / `projectSearch`** : le mode `AllProjects` exige `ManageAllProjects` (ou ses variantes par rôle ou partenaire). Sinon la liste est vide : l'app repasse alors sur `MyProjects`. Avec `pageSize = -1`, tout est renvoyé.
- **Documents de projet** (`projectDocumentsGetList` / `projectDocumentGet`) : il faut être propriétaire ou participant du projet, ou avoir les droits « Manage All ».
- **`eventAuditSearch`** : il faut `ViewEventAuditing` ou `ManageEventAuditing`.
  - `pageSize` de 1 à 1000, 50 par défaut ; tri par défaut : `AuditID` décroissant.
  - Colonnes filtrables : `ObjectTypeName`, `EventTitle`, `UserLoginName`, `UserFullName`, `EventSummary`, `EventDetail`, `EventDateUTC`, `AuditID`, `EventID`, `UserID`, `EventObjectID`, `ObjectType`, `AuditVersionID`.
  - La signification des `EventID` reste ❌ non publiée.
- **Ce qui n'existe pas dans le guide** : la table des codes `ErrorCodes` (seuls des noms sont cités), et aucune page SSO au-delà de la propriété `ssoLink`.
- Les services décrits sont « limités » et « ciblés sur des besoins d'intégration de quelques clients clés » (Introduction).

## 12. Essais réels sur le serveur européen (16/10/2026, sans identifiant réel)
Le vrai client de l'app (`QvidianClient`) a été appelé sur `https://qpalogin.qvidian.eu/QvidianAuthentication.asmx` avec des identifiants factices.
- `Connect` : la requête SOAP est acceptée et lue. Réponse : erreur 2003 « Authentication failed », source `Connect`. L'app la traduit bien en « connexion refusée ».
- `ConnectByAPIKey` : même comportement, « Authentication failed ».
- `ConnectByAuthToken` (la voie du SSO) :
  - un jeton qui n'est pas un GUID → « Invalid authentication token » ;
  - un nom ou un jeton vide → « UserName and/or Authentication Token are empty » ;
  - un GUID inconnu → « User Name cannot be empty ».
  
  Les paramètres sont donc bien lus par le serveur.
- Le WSDL en ligne a exactement les mêmes types et paramètres que celui du zip.
- Le portail `https://qpalogin.qvidian.eu/?SSOWebService=…` renvoie vers `Login.aspx` et garde l'adresse de retour. Sa page de connexion accepte un nom d'utilisateur sans mot de passe pour le SSO.

**Non testé (impossible sans compte)** :
- la connexion Microsoft ;
- le retour vers l'app avec le jeton SSO ;
- tous les appels de lecture qui suivent la connexion : dossiers, recherche filtrée par dossier, contenus ;
- les droits réels du compte.

## 13. Section Qvidian repensée, recherche sémantique et optimisation des appels (novembre 2026)

**Interface** : Qvidian est une partie de l'app à part entière (`/qvidian/*`, `frontend/src/pages/qvidian/`) avec sa
barre latérale : Cockpit · Recherche · Bibliothèque (explorateur de dossiers, tri par usage) · Réponses types · Santé ·
Analyse IA · Modifier · Journal · API & moteur · Connexion. Recherche globale par la touche « / », sélection gardée d'une
vue à l'autre, fiche détaillée par contenu (`/qvidian/contenu/:id` : niveau et indices, popularité, défauts, versions,
contenus proches). Les anciens liens `?onglet=` redirigent vers la nouvelle vue.

**Recherche** : moteur hybride décrit dans `docs/RECHERCHE_SEMANTIQUE.md` (niveau société / stratégie / fonds / part,
utilisations, récence, familles de versions ; nDCG@10 = 0,95 mesuré sur des questions jamais vues). Le compléteur RFI
en profite aussi : les réponses types formulées autrement sont désormais rappelées (`suggest.py`), le filtre de
similarité restant inchangé.

**Optimisation des appels** (`merlin/qvidian/telemetry.py`, écran « API & moteur ») :

| Mécanisme | Détail | Statut |
|---|---|---|
| Télémétrie | Par opération SOAP : appels, erreurs, p50 / p95, Ko reçus, cache, relances ; 200 derniers appels (jamais le contenu ni le jeton) | ✅ |
| Cache des lectures | `libraryContentDetailsGet` (`QVIDIAN_CACHE_SECONDS`, 300 s), dossiers et permissions (10 min), aperçu HTML d'une révision (1 h) ; invalidé contenu par contenu après une écriture | ✅ |
| Limiteur de débit | Seau à jetons partagé par tous les fils (`QVIDIAN_MAX_CALLS_PER_SECOND`, 8/s, rafales ×2) | ✅ |
| Relances | Lectures seulement, délai dépassé / coupure / HTTP 5xx, 2 au plus, attente exponentielle avec gigue ; **une écriture n'est jamais relancée** | ✅ |
| Synchronisation parallèle | Arbre des dossiers d'abord, contenus des dossiers en parallèle (`QVIDIAN_CONCURRENCY`, 4), aperçus HTML aussi ; doublons de dossiers fusionnés | ✅ |
| Synchronisation incrémentale | `librarySearch` filtré `DateLastModified` `GreaterThanOrEqual` `DateType` (valeur AAAA-MM-JJ, veille de la dernière synchronisation) | 🟡 opérateurs et type confirmés par l'énumération du WSDL, format de date par l'exemple `EventDateUTC` ; acceptation par le serveur à confirmer au premier essai — refus ⇒ repli automatique sur la synchronisation complète, mémorisé |
| Suppressions | Contrôle par lots de 200 identifiants (`ContentID` `MatchesAny`, forme de l'exemple du test UI) ; aucun identifiant reconnu ⇒ contrôle ignoré plutôt que tout effacer | ✅ forme confirmée par l'exemple |

**Nouvelles écritures** (mêmes garde-fous : prévisualisation, mot de passe d'équipe, relecture avant écriture, journal
annulable) : réécrire le texte d'un contenu (un seul à la fois, `ContentText`), déplacer vers un dossier
(`LibraryFolderID`), ajouter des termes de recherche (`LearnedTerms`, fusionnés sans doublon). Ces champs figurent dans
`ContentUpdates` du WSDL ; comme pour `ContentText` déjà en place, l'écriture d'un contenu fichier (Word) reste signalée
« à tester d'abord sur un contenu ».

**Mot de passe d'équipe** : il se règle uniquement dans le `.env` du poste (`QVIDIAN_WRITE_PASSWORD=…`), jamais dans le
code ; l'écran « Modifier » le demande au moment d'écrire (5 erreurs ⇒ verrou de 5 minutes).


## 14. Appris des anciens RFI, connexion par clé d'API sans SSO (novembre 2026)

- **Historique** (`merlin/qvidian/history.py`) : chaque réponse rédigée des anciens RFI (SharePoint « final », projets
  Qvidian importés, lot 02) est rapprochée du contenu Qvidian correspondant — identique, autre version (≥ 0,55) ou
  reprise dans une réponse plus longue (≥ 85 % de ses mots). Les questions de ces RFI deviennent un champ et une voie de
  recherche à part (« questions déjà posées »), et « choisi dans N anciens RFI » renforce le classement — seulement
  quand la question passée couvre vraiment la question posée. Mesuré (jeu jamais vu, lexical) : nDCG@10 0,901 → 0,938.
  Écrans Cockpit et API & moteur : « Appris des anciens RFI » (relecture à la demande, automatique après une
  synchronisation). Fichier local `data/qvidian/<instantané>.history.json`, jamais committé.
- **Clé d'API** : `QVIDIAN_USER` + `QVIDIAN_API_KEY` dans `.env` ⇒ connexion au démarrage de l'app, sans SSO ; quand la
  session expire (20 min), elle est rouverte d'office avec la clé. Le bouton SSO n'apparaît plus. Au démarrage,
  instantané, liens historiques, index de recherche et carte des erreurs sont préparés en arrière-plan ; la carte des
  erreurs est gardée en mémoire et l'écran garde son dernier état : revenir sur la section est immédiat.

## 15. Clé d'API saisie dans l'app, chargement rapide (novembre 2026)

- **Sans .env** : Qvidian › Connexion → carte « Connexion par clé d'API » (identifiant du compte Qvidian, souvent l'e-mail
  professionnel, + clé). Espaces et retours à la ligne d'un copier-coller retirés avant l'envoi (cause fréquente de refus).
  « Mémoriser sur ce poste » (coché par défaut) : `data/qvidian/credentials.json` (jamais committé), secret chiffré par
  Windows (DPAPI, `win32crypt.CryptProtectData`) — illisible depuis un autre compte ou un autre poste. La clé n'est jamais
  renvoyée au navigateur ni écrite dans un journal ; une clé refusée n'est jamais mémorisée. « Oublier la clé » l'efface.
- Au lancement suivant, connexion automatique (même chemin que le .env, qui reste prioritaire s'il est rempli) et
  reconnexion silencieuse à l'expiration du jeton. Adresse du service modifiable dans la carte si l'abonnement n'est pas
  sur `qpalogin.qvidian.eu`.
- Après une connexion réussie, la synchronisation démarre seule (complète la première fois, incrémentale ensuite) :
  avant, la bibliothèque restait vide tant qu'on n'avait pas cliqué « Synchroniser », d'où l'impression que la clé
  « ne marchait pas ». Refus : message qui dit quoi vérifier (identifiant, clé complète, adresse du service).
- **Vitesse** : index de recherche gardé sur disque (`<instantané>.engine.pkl`, rechargé en ~1 s au lieu de le
  reconstruire), carte des erreurs gardée sur disque (`.audit-<profondeur>.json`), filtres d'expressions pré-compilés,
  normalisations mémorisées, regroupement des versions limité aux premiers résultats ; réponses JSON compressées (GZip),
  fichiers de l'interface gardés un an par le navigateur, moteur 3D plus chargé au démarrage ; l'écran Qvidian affiche
  l'état de connexion sans attendre la carte des erreurs. Mesures sur 6 000 contenus : recherche 1,8 s → 0,38 s,
  ouverture de l'index 28 s → ~1,4 s ; page sans requête : regroupement des versions limité aux premiers résultats
  (n'est plus quadratique ; à re-mesurer sur la vraie bibliothèque).

## Agent Copilot : des connaissances tenues à jour

Un agent Copilot M365 nourri par un zip répond avec des textes figés. L'app écrit donc la bibliothèque dans un dossier
SharePoint synchronisé sur le poste (QviAPI, « Agent Copilot »), que l'agent lit comme source de connaissances.

- **Un fichier Word par texte** (mode recommandé), rangé par dossier Qvidian de premier niveau. Un dossier SharePoint
  compte pour une seule source de l'agent. Repli : 20 fichiers au plus, un par thème.
- **En tête de chaque texte** : identifiant Qvidian, statut (actif / expiré), dossier, langue, niveau, fonds, ISIN,
  thèmes, dates, utilisations, puis les questions de RFI auxquelles ce texte a déjà répondu (ce qui le fait retrouver à
  partir d'une question de client), puis la réponse entière.
- **Incrémental** : `_merlin_export.json` garde l'empreinte de chaque fichier ; seuls les fichiers dont le contenu a
  changé sont réécrits (écriture atomique). Un texte retiré ou désactivé dans Qvidian voit son fichier retiré. Seuls des
  fichiers écrits par l'export sont modifiés ou supprimés.
- **Automatique** : relancé après chaque synchronisation Qvidian (option). Démo et réel ne se mélangent pas : changer
  de source réécrit tout le dossier.
- **Délai** : SharePoint puis Copilot réindexent les fichiers ; l'agent voit un changement après quelques minutes à
  quelques heures. À CONFIRMER sur votre locataire : qu'un dossier compte bien pour une seule source de l'agent.
- L'écran donne aussi les consignes à coller dans les instructions de l'agent (citer l'identifiant, préférer le plus
  récent, respecter le niveau fonds / part, ne rien inventer).

## Merge codes d'expérience (XPINDUS / XPSDG)

Les années d'expérience de chaque personne sont des merge codes Qvidian : `<<XPINDUS_…>>` (industrie) et
`<<XPSDG_…>>` (société). Leur valeur est une « Dropdown value » du code, « Auto-Evaluate » coché.

| Besoin | Opération | Statut |
|---|---|---|
| Lister les merge codes | `mergeCodeGetList(onlyAutoEvaluate=false)` | ✅ WSDL + exemple du test UI |
| Lire la valeur d'un code | `dropDownItemsGetList(propertyID = MergeCodeID)` | ✅ exemple du test UI |
| Écrire une valeur | `dropDownItemsSaveList` (`ERID` = MergeCodeID, `ERTextValues`) | 🟡 forme confirmée par l'exemple ; ajout ou remplacement : à confirmer au premier essai (l'app relit puis retire les anciennes valeurs) |
| Retirer une valeur | `dropDownItemDelete(EditReplaceItem)` | 🟡 élément renvoyé tel que la liste l'a donné ; à confirmer au premier essai |
| Créer un merge code | aucune opération | ❌ à faire dans Qvidian (Administration › Merge Codes) |

La page « Merge codes expérience » de QviAPI : 1. référentiel (classeur des codes + classeur des années, qui fait
foi), 2. état et mise à jour des valeurs, 3. propositions sur les textes (années en dur près d'un nom, code du mauvais
type). Les propositions sont un tri automatique à relire : moyenne d'équipe et durée d'un ancien poste ressemblent à
une expérience. Écriture d'un texte : `ContentText` (contenu saisi dans Qvidian) ; pour un contenu Word, l'effet sur
le fichier reste à tester sur un contenu avant toute campagne.
