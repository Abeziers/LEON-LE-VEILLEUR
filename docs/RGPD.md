# LEON le Veilleur et le RGPD

> **Avertissement** : ce document est une aide à la mise en conformité, rédigée pour les
> utilisateurs de LEON. Il **ne constitue pas un conseil juridique**. Votre situation dépend
> de votre activité, de la finalité poursuivie et du droit applicable (RGPD, loi
> Informatique et Libertés, Code du travail, droit de la presse…). En cas de doute, consultez
> votre délégué à la protection des données (DPO) ou un avocat.

## 1. Qui est responsable ?

Rechercher, collecter, rapprocher et conserver des informations sur une personne identifiée
est un **traitement de données à caractère personnel** (art. 4 RGPD), même lorsque ces
informations sont publiques. Le caractère public d'une donnée ne la rend pas « libre de
droits » : le RGPD continue de s'appliquer.

**L'utilisateur de LEON (ou l'organisme pour lequel il agit) est le responsable de
traitement** (art. 4.7 et 24 RGPD) : c'est lui qui décide de la finalité et des moyens de la
recherche. Les auteurs du logiciel ne traitent aucune donnée : LEON s'exécute sur votre
infrastructure et stocke ses données localement (SQLite).

Exception notable : une recherche menée par une personne physique **pour un usage strictement
personnel ou domestique** sort du champ du RGPD (art. 2.2.c). Une recherche sur **soi-même**
(e-réputation) ne pose pas non plus de difficulté. Dès qu'il y a un contexte professionnel
(recrutement, commercial, enquête…), le RGPD s'applique pleinement.

## 2. Base légale (article 6)

Chaque recherche doit reposer sur une base légale. Dans la plupart des cas d'usage de LEON :

| Finalité LEON | Base légale habituelle | Points d'attention |
|---|---|---|
| `due_diligence` (partenaire, fournisseur, dirigeant) | Intérêt légitime (art. 6.1.f) ; obligation légale (art. 6.1.c) pour les entités assujetties à la LCB-FT (KYC) | Limiter aux informations professionnelles utiles à la décision |
| `recruitment` | Intérêt légitime (art. 6.1.f) | Code du travail : informations en lien direct et nécessaire avec le poste (art. L1221-6), candidat informé des méthodes utilisées (art. L1221-8 et L1221-9) |
| `journalism` | Intérêt légitime + régime dérogatoire (art. 85 RGPD, art. 80 loi Informatique et Libertés) | Les dérogations ne couvrent que l'exercice journalistique |
| `security` (prévention de la fraude) | Intérêt légitime (art. 6.1.f) | Attention aux données relatives aux infractions (art. 10) |
| `self_check` | Recherche sur soi-même | — |
| `other` | À déterminer et documenter | Justification d'autant plus détaillée |

Le **consentement** (art. 6.1.a) est rarement adapté : la personne recherchée n'est en général
pas au courant. Ne le revendiquez pas si vous ne l'avez pas réellement recueilli.

### Le test de mise en balance de l'intérêt légitime

L'intérêt légitime n'est valable que si trois conditions sont réunies (voir les lignes
directrices 1/2024 du CEPD sur l'intérêt légitime et les fiches de la CNIL) :

1. **Légitimité de l'intérêt** : intérêt licite, précis, réel et actuel (ex. vérifier
   qu'un futur cocontractant n'est pas en liquidation judiciaire).
2. **Nécessité** : la recherche est-elle nécessaire, ou un moyen moins intrusif suffirait-il
   (demander directement un extrait Kbis, des références…) ? Les données collectées sont-elles
   limitées au strict nécessaire ?
3. **Mise en balance** : vos intérêts ne doivent pas l'emporter sur les intérêts, droits et
   libertés de la personne. Tenez compte de ses **attentes raisonnables** (un dirigeant
   s'attend à ce que ses mandats publics soient consultés ; un particulier ne s'attend pas à
   un profilage de sa vie privée), de la nature des données, de l'impact possible (refus
   d'embauche, rupture commerciale) et des garanties mises en place.

Documentez ce test (une demi-page suffit souvent) et conservez-le : c'est ce que la CNIL vous
demandera en cas de contrôle. Le champ « justification » exigé par LEON en est un résumé, pas
un substitut.

## 3. Données à ne pas rechercher

- **Données sensibles** (art. 9) : santé, opinions politiques, convictions religieuses ou
  philosophiques, appartenance syndicale, orientation sexuelle, origine ethnique, données
  biométriques ou génétiques. Leur traitement est en principe interdit. Si un résultat en
  contient incidemment, ne l'exploitez pas et ne le conservez pas.
- **Condamnations et infractions** (art. 10) : traitement très encadré. Un article de presse
  mentionnant une condamnation ne vous autorise pas à constituer un fichier.
- **Données issues de fuites** : LEON n'en utilise aucune, et vous ne devez pas les combiner
  avec ses résultats.

## 4. Minimisation et exactitude (article 5)

- **Minimisation** (art. 5.1.c) : saisissez des indices (entreprise, ville) pour réduire les
  homonymes ; désactivez les sources inutiles à votre finalité ; ne conservez dans vos
  dossiers que les éléments pertinents, pas le rapport complet.
- **Exactitude** (art. 5.1.d) : le score de pertinence de LEON est une **estimation
  automatique**. Vérifiez manuellement toute information avant de l'utiliser, surtout si
  elle peut conduire à une décision défavorable. Les décisions fondées exclusivement sur un
  traitement automatisé et produisant des effets juridiques sont encadrées (art. 22).

## 5. Information de la personne concernée (article 14)

Les données n'étant pas collectées auprès de la personne, vous devez l'informer
(art. 14) **dans un délai raisonnable, au plus tard dans un mois**, ou lors du premier
contact avec elle : identité du responsable, finalité, base légale (et intérêt légitime
poursuivi), catégories de données, sources, durée de conservation, droits (accès,
rectification, effacement, opposition, limitation), droit de réclamation auprès de la CNIL.

Exemples pratiques :

- **Recrutement** : mentionner dans l'offre d'emploi ou l'accusé de réception de candidature
  que des vérifications en sources ouvertes peuvent être effectuées (c'est aussi une exigence
  du Code du travail, art. L1221-8).
- **Fournisseurs / partenaires** : clause dans vos conditions générales d'achat ou votre
  politique de confidentialité « tiers ».

L'article 14.5.b prévoit une exception lorsque l'information exigerait des **efforts
disproportionnés** ; elle s'interprète strictement et doit être justifiée et documentée.
Le régime journalistique (art. 85) peut aussi aménager cette obligation.

## 6. Durée de conservation (article 5.1.e)

Fixez une durée adaptée à la finalité, puis supprimez ou anonymisez. LEON applique par défaut
**30 jours** (`LEON_RETENTION_DAYS`) pour les rapports de recherche : réduisez-la si possible.
Si vous devez conserver une trace plus longtemps (ex. dossier de due diligence), exportez
uniquement les éléments utiles dans votre système documentaire, qui aura sa propre durée de
conservation définie dans votre registre.

## 7. Droits des personnes (articles 15 à 21)

- **Accès** (art. 15) : la personne peut demander quelles données vous détenez sur elle.
  L'export JSON / Markdown d'un rapport facilite la réponse.
- **Effacement** (art. 17) et **opposition** (art. 21) : supprimez la recherche (bouton
  « Supprimer », `DELETE /api/searches/{id}`) et les exports que vous auriez faits.
  Pour l'intérêt légitime, l'opposition doit être acceptée sauf motifs impérieux.
- Délai de réponse : **un mois**, prolongeable de deux mois si nécessaire (art. 12.3).

## 8. Registre des traitements (article 30)

Inscrivez l'usage de LEON dans votre registre des activités de traitement. Fiche suggérée :

| Rubrique | Exemple de contenu |
|---|---|
| Nom du traitement | Recherches en sources ouvertes sur des personnes (outil LEON le Veilleur) |
| Responsable / DPO | Organisme, service, contact du DPO |
| Finalité(s) | Ex. vérification préalable des partenaires commerciaux |
| Base légale | Intérêt légitime (test de mise en balance annexé) / obligation légale |
| Personnes concernées | Dirigeants et représentants de partenaires, candidats… |
| Catégories de données | Identité, fonctions et mandats, publications de presse, présence en ligne publique (métadonnées), annonces légales |
| Sources | Liste des connecteurs activés (voir README) |
| Destinataires | Personnes habilitées en interne ; aucun transfert à des tiers |
| Transferts hors UE | Requêtes envoyées aux API de fournisseurs (ex. moteurs de recherche, actualités) : vérifier leur localisation et leurs garanties |
| Durée de conservation | Ex. 30 jours pour les rapports ; journal d'audit : durée à définir |
| Mesures de sécurité | Hébergement interne, accès restreint, journal d'audit, purge automatique, sauvegardes chiffrées |

Selon l'ampleur (recherches systématiques, à grande échelle, profilage), une **analyse
d'impact (AIPD, art. 35)** peut être requise : consultez la liste des traitements soumis à
AIPD publiée par la CNIL.

## 9. Ce que fait LEON pour vous aider

| Garantie | Mise en œuvre dans LEON |
|---|---|
| Finalité obligatoire | Aucune recherche sans base légale choisie et justification d'au moins 10 caractères (`LEON_REQUIRE_PURPOSE=true` par défaut) ; refus `422` sinon |
| Journal d'audit | Chaque recherche est journalisée (qui, quand, finalité déclarée) **sans les résultats** |
| Rétention limitée | Chaque rapport porte une date d'expiration ; purge automatique au démarrage et à chaque recherche, et via `leon purge` |
| Attribution des sources | Chaque résultat indique la source, l'URL d'origine, la date de collecte et la licence |
| Effacement | Suppression d'un rapport depuis l'interface, l'API ou la CLI |
| Minimisation par conception | Sources publiques et API officielles uniquement ; réseaux sociaux limités aux métadonnées des moteurs de recherche ; aucune donnée de fuite ; aucune collecte de données sensibles ciblée |
| Exactitude | Score de pertinence et regroupement des confirmations multi-sources pour signaler les homonymes |
| Localité | Données stockées localement (SQLite), pas de service tiers propre à LEON |

Ces mesures **ne suffisent pas à elles seules** à rendre un traitement conforme : la base
légale, l'information des personnes et la tenue du registre restent de votre responsabilité.

## 10. Ressources

- CNIL — site officiel : <https://www.cnil.fr/> (rubriques « Les bases légales »,
  « Intérêt légitime », « Le registre des activités de traitement », « Recrutement »,
  « Analyse d'impact relative à la protection des données »)
- Texte du RGPD : <https://eur-lex.europa.eu/eli/reg/2016/679/oj>
- CEPD (EDPB), lignes directrices 1/2024 sur l'intérêt légitime :
  <https://www.edpb.europa.eu/>
- Code du travail, articles L1221-6 à L1221-9 (recrutement) : <https://www.legifrance.gouv.fr/>
