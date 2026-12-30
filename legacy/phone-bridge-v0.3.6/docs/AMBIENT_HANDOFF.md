# Phone Bridge 0.3.6 — mémoire technique AMBIENT

**Statut :** prototype historique importé le 30 décembre 2026 ; reprise du sujet reportée par le mainteneur. Ce dossier n'est ni une dépendance, ni une livraison de Phone Bridge, ni une décision d'intégration à Ambient 2.0. Ne pas exécuter les scripts historiques sur la machine réelle.

## 1. Provenance et périmètre

Archive fournie par le mainteneur : `phone-bridge-v0.3.6.zip`, SHA-256 `a740593cd84a50f5e922155cb835ce3bbd916b64c6dd852c62b867605e1a89d1` (calculé lors de l'import, aucune signature ou empreinte externe fournie). Les 38 fichiers sont conservés, soit 210 843 octets avant annotations. Aucun binaire, trace HCI brute, journal réel, audio ni profil personnel n'est ajouté. Deux adresses MAC ressemblant à des identifiants réels sont remplacées dans le profil exemple et trois fichiers de tests, y compris les noms de nœuds PipeWire dérivés. Les valeurs de remplacement sont fictives et cohérentes. Les annotations `# AMBIENT LEGACY :` expliquent le code sans modification de l'AST Python. Voir [manifest](SOURCE_MANIFEST.md) pour le détail des écarts. Les modes exécutables ne sont pas reproduits. Pas de LICENSE autonome ni de champ licence dans pyproject : vérifier les droits avant réutilisation ou redistribution dans une release ; l'import autorisé par le mainteneur ne crée pas une licence.

## 2. Modèle mental

Phone Bridge route un appel, il ne transcrit ni n'enregistre et n'est pas un daemon. Le téléphone constitue le HFP Audio Gateway distant ; le PC joue le rôle HFP correspondant et connecte éventuellement un deuxième appareil, casque mains libres. On distingue :

| Mode | Route physique | SCO/eSCO nécessaires | Limite |
|---|---|---:|---|
| Bluetooth / Bluetooth, même contrôleur | Téléphone — PC — casque | 2 | Simultanéité à démontrer sur le matériel |
| Bluetooth / Bluetooth, deux contrôleurs | Téléphone — hciN PC hciM — casque | 2 | Répartition radio, pas preuve de succès |
| Bluetooth / PipeWire USB/filaire | Téléphone — PC — source/sink USB | 1 | Noms exacts des endpoints dans le profil |

Trois plans indépendants : BlueZ/D-Bus pour connexion et profil ; PipeWire pour nœuds, ports, routes et état ; HCI/btmon pour preuve des transports synchrones. `Connected: yes`, un profil actif, des streams visibles ou un casque multipoint ne suffisent pas à prouver deux SCO simultanés.

```text
Téléphone  Stream/Output/Audio  (api.bluez5.sco.source)
                    ↓ downlink
           Audio/Sink (écoute de l'utilisateur)
           Audio/Source (microphone de l'utilisateur)
                    ↓ uplink
Téléphone  Stream/Input/Audio  (api.bluez5.sco.sink)
```

Le téléphone AG apparaît en streams natifs, non nécessairement dans pactl sources/sinks. Ne pas inverser la direction en se fiant au préfixe du nom : lire media.class, factory et ports. `pw-dump` est la lecture du graphe, `pw-link -L` la création persistante d'un lien manquant. Les IDs de graphe sont éphémères. Les nœuds de casque/export Pulse restent utiles pour les defaults.

## 3. Carte de lecture du code

Tous les chemins ci-dessous sont relatifs au dossier du snapshot.

| Fichier | Responsabilité | Fonction/objet à suivre |
|---|---|---|
| [cli.py](../src/phone_bridge/cli.py) | argparse, dispatch, retours CLI | parser, main, _build_profile |
| [config.py](../src/phone_bridge/config.py) | Modèle de profils TOML et compatibilité 0.1 | PhoneConfig, AudioEndpointConfig, BridgeProfile, _parse_profile |
| [bluetooth.py](../src/phone_bridge/bluetooth.py) | Inventaire bluetoothctl/busctl, résolution contrôleur et appels ConnectProfile | bluez_device_path, connect_profile, disconnect_profile, controller_snapshot |
| [audio.py](../src/phone_bridge/audio.py) | pactl JSON, sélection HFP, defaults et endpoints classiques | _profile_candidates, ensure_hfp_profile, wait_duplex_endpoints |
| [pipewire_native.py](../src/phone_bridge/pipewire_native.py) | Graphe natif Node/Port/Link, identification HFP, appariement et routes | PipeWireGraph.from_payload, phone_stream_nodes, _port_pairs, ensure_node_link |
| [bridge.py](../src/phone_bridge/bridge.py) | Orchestration transactionnelle start/stop/status et rollback | start, _prepare_audio_endpoint, _rollback_partial, status, stop |
| [diagnostics.py](../src/phone_bridge/diagnostics.py) | Protocole expérimental en deux captures, interprétation HCI, codec et journal | summarize_btmon, _interpret_sequential, summarize_phone_control, _phone_stage_summary, dual_sco_test |
| [util.py](../src/phone_bridge/util.py) | XDG, commandes bornées, JSON atomique et logs | state_path, atomic_json_write, append_event |
| [doctor.py](../src/phone_bridge/doctor.py) | Inventaire prérequis, formatage | collect |
| [launcher.py](../src/phone_bridge/launcher.py) | Entrée desktop toggle | install_launcher/remove_launcher |
| [scripts/update_from_zip.py](../scripts/update_from_zip.py) | Vérification archive, version, tests et déploiement historique | safe_extract, locate_root, main |

### Cycle normal et propriété

1. Vérifier l'état courant ; même profil déjà actif = retour idempotent, autre profil = refus sans force.
2. Photographier les defaults source/sink et connexions Bluetooth préexistantes.
3. Préparer l'endpoint utilisateur, en HFP headset ou source/sink PipeWire nommés. Optionnellement modifier les defaults avant l'arrivée des streams téléphone pour permettre à WirePlumber de router.
4. Appeler ConnectProfile du téléphone (Audio Gateway), demander le profil audio-gateway et attendre les deux streams natifs.
5. Pour chaque direction, apparier ports par canal, sinon stratégies mono/cardinalité. Réutiliser les liens existants. Un échec pw-link peut correspondre à une création concurrente de WirePlumber ; relire le graphe avant de conclure.
6. Revoir la santé des quatre nœuds après 700 ms. Le state v3 n'est écrit qu'après ces vérifications.
7. À l'échec, compensation des routes déjà enregistrées, defaults et nouvelles connexions. À l'arrêt, seuls les liens `created=true` sont supprimables par le programme, sauf nettoyage des anciens modules du state v1/v2. Les erreurs de nettoyage sont parfois absorbées : ce n'est pas un protocole de rollback durable.

### Persistances historiques

| Emplacement XDG | Contenu | Portée |
|---|---|---|
| config/phone-bridge/profiles.toml | profils, périphériques, defaults, timeout, mode codec | persistant, privé |
| runtime/phone-bridge/state.json | version=3, profil, contrôleurs et connexions antérieures, noms des quatre nœuds, liens avec created, anciens defaults et état de santé | runtime, pas source de vérité sur graphe |
| data/phone-bridge/phone-bridge.jsonl | événements CLI et erreurs, MAC/noms de ports possibles | local et sensible |
| data/phone-bridge/releases et current | versions installées | historique, hors nouveau déploiement |

La publication state JSON se fait via fichier temporaire et rename. Cela ne garantit pas fsync, ni exclusion mutuelle. Un crash entre le routage et la publication du state peut laisser des routes orphelines. Les tests ne couvrent pas de façon exhaustive la concurrence, les changements de defaults par un autre utilisateur du graphe ou une création partielle de liens à l'intérieur de ensure_node_link. À réexaminer avant tout portage.

## 4. Diagnostic double SCO : preuve et interprétation

Le protocole est volontairement distinct du bridge réel. Phase 1 : capture HCI séparée, endpoint casque avec silence temporaire, validation du succès SCO/eSCO du casque. Phase 2 autorisée seulement avec capture valide et premier SCO confirmé ; on conserve le casque et on sollicite uniquement HFP téléphone. Pas de bridge.start() dans cette phase. Le parseur transporte l'adresse/handle initial du casque dans l'analyse de la deuxième capture. Il suit les succès, demandes, échecs et déconnexions, pas uniquement un compteur de paquets.

| Verdict historique | Signification |
|---|---|
| INVALID_CAPTURE | Capture requise invalide ; aucun verdict matériel |
| HEADSET_SCO_NOT_ESTABLISHED | Première preuve SCO non observée |
| SECOND_SCO_NOT_REQUESTED | Pas de demande SCO téléphone observée ; chercher le blocage en amont |
| SECOND_SCO_REJECTED | Demande suivie d'un rejet observé |
| SECOND_SCO_NOT_COMPLETED | Demande sans succès final observé |
| SECOND_SCO_DROPPED_FIRST | Perte du premier transport lors de la tentative |
| DOUBLE_SCO_PASS | Deux transports simultanément observés selon le protocole |

Chaîne de recherche de la couche bloquante : ACL BlueZ → contrôle RFCOMM/HFP → négociation codec → carte BlueZ PipeWire → audio-gateway → streams téléphone → demande SCO. La fenêtre de capture peut ne pas inclure un événement antérieur : « non observé » n'est pas « absent ». Les séquences +BCS et AT+BCS conservent les choix initiaux/finals (CVSD = 1, mSBC = 2 pour les scénarios historiques) et les bascules. L'expérience CVSD-only écrit temporairement un override utilisateur WirePlumber et redémarre le session manager ; à réserver à une recette isolée. Ne jamais activer ce mode comme conséquence d'un échec de transcription. Le journal filtré et les traces btsnoop peuvent contenir des données sensibles ; ne pas les exporter automatiquement, même si les lignes de clés de pairing connues sont écartées.

## 5. Index tests et validation de l'import

| Suite | Scénarios de référence |
|---|---|
| test_native | rôles téléphone, appariement liens, exclusion ports monitor |
| test_audio | matching MAC, préférence mSBC, profil téléphone, endpoints nommés |
| test_bluetooth | UUID et déduplication chemins BlueZ |
| test_bridge | start Bluetooth/PipeWire, rollback si streams téléphone manquants |
| test_config | roundtrip, profil 0.1, refus même périphérique et endpoint incomplet |
| test_diagnostics | simultanéité HCI, isolation deux phases, invalidité, sudo TTY, codec complet, CVSD temporaire et journal |
| test_cli | codes 0/4/5, transmission de --cvsd-only |
| test_launcher / test_updater | fichier desktop isolé, rejet traversal et versions |

Vérification locale Python 3.12.16 : `PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=src python -m unittest discover -s tests -v`.
51 tests collectés dans l'archive originale et dans la copie annotée : 50 réussis dans chaque cas ; 1 erreur identique, `test_btmon_capture_uses_private_tmp_directory`, car le sandbox ne dispose pas de /tmp utilisable en écriture pour mkdtemp(dir="/tmp"). Aucun correctif fonctionnel appliqué à cette archive. Les quatre scripts shell passent bash -n. Les 10 modules annotés ont un AST identique à leur original ; les trois suites anonymisées conservent leurs assertions avec identifiants fictifs. Il n'y a pas de validation matérielle Bluetooth, de redémarrage WirePlumber, d'installation ni d'exécution de btmon/sudo. Aucun résultat de performance ou succès double-SCO n'est affirmé.

## 6. Reprise future (non arbitrée)

- Commencer par une recette matérielle avec un téléphone et un endpoint USB/filaire (un SCO), puis une configuration Bluetooth/Bluetooth ; ne pas déduire la capacité des contrôleurs de leurs versions. Préserver une sortie manuelle sûre et maîtriser le multipoint.
- Vérifier les versions réelles d'Ubuntu, PipeWire, WirePlumber, BlueZ, profils HFP et disponibilité des outils par inventaire ; la cible historique était Ubuntu 24.04, la V2 vise 26.04.
- Réutiliser l'identification des streams et les tests de provenance si pertinents, pas les installations ni le CLI comme dépendance obligatoire. Phone Bridge reste autonome et aucune API inter-projets n'est fournie.
- Si une future décision intègre des chemins d'appel à Ambient, préserver les pistes/source provenance séparées, gérer hotplug et décès de nœuds, empêcher la réingestion de la préécoute et les boucles/duplications, distinguer capture et routage. Consentement explicite et traitement local ; aucun transfert automatique d'un appel.
- Points ouverts historiques : conflits de liens, reconnexion bornée, identités stables des endpoints, mesure de latence, matrice contrôleur/firmware, rapports expurgés, restauration après crash et concurrence. Voir [BACKLOG](BACKLOG.md), [TESTING](TESTING.md), [ARCHITECTURE](ARCHITECTURE.md).
- Ne pas modifier le planning V2, ajouter de daemon, hook, API ni dépendance maintenant. La décision sur ce sujet sera reprise séparément.

## 7. Veille technique postérieure au snapshot

Voir [VEILLE-2026-12-30](VEILLE-2026-12-30.md) : nouveaux projets depuis septembre (Handset, Kaller, Switchhook, Saiph, Tandem), état des évolutions PipeWire/BlueZ, références Git fixées et recette comparative à reprendre ultérieurement. Aucun résultat double SCO sur le matériel cible n'a été validé. Ce document est un complément documentaire, pas une modification des sources d'origine ou un changement du planning V2.
