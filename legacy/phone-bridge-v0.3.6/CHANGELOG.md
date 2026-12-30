# Changelog

## 0.3.6 — 2026-08-14

- `dual-sco-test` enregistre désormais la **séquence codec HFP complète** dans l'ordre (`+BCS` et `AT+BCS`) au lieu de résumer toute présence de mSBC par `codec_selected=mSBC` ; `codec_selected_initial`, `codec_selected_final` et `codec_switch_observed` rendent visible une bascule mSBC → CVSD ;
- validation sur le rapport réel 0.3.5 du Pixel : la séquence extraite est `mSBC → mSBC → CVSD → CVSD`, sélection finale CVSD ;
- ajout d'une tranche `journalctl --user` filtrée sur `wireplumber`, `pipewire` et `pipewire-pulse` pendant la phase téléphone afin de corréler HFP/BlueZ/transport avec le graphe ;
- nouvelle option `dual-sco-test --cvsd-only` : override WirePlumber **temporaire et utilisateur** de `bluez5.enable-msbc=false`, support des syntaxes WirePlumber 0.4 (Lua) et 0.5+ (conf), redémarrage contrôlé puis restauration automatique ;
- un fichier d'override préexistant au même chemin est sauvegardé octet pour octet et restauré ; aucun `/etc` n'est modifié ;
- `stage_summary` expose `codec_sequence`, le codec initial/final, la bascule éventuelle et `cvsd_only_effective` ;
- 51 tests automatisés.

## 0.3.5 — 2026-08-13

- correction du crash CLI `KeyError: capture_valid` introduit par le format de rapport à deux phases de 0.3.4 ;
- `dual-sco-test` ne lance plus `bridge.start()` pendant la phase 2 : le SCO Shokz prouvé en phase 1 reste intact et seul le profil HFP Audio Gateway du téléphone est activé ;
- instrumentation de la pile téléphone par couches : snapshot BlueZ `Connected`, résultat `ConnectProfile`, carte/profil PipeWire/Pulse, apparition des streams HFP natifs et état des nœuds ;
- extraction `btmon` des marqueurs RFCOMM/HFP (`BRSF`, `BAC`, `CIND`, `CMER`, `BCS`) et identification mSBC/CVSD quand visible ;
- nouveau `phone_hfp_probe.stage_summary.blocking_stage` pour distinguer ACL, contrôle HFP, codec, carte BlueZ, profil `audio-gateway`, streams PipeWire et demande SCO ;
- le diagnostic n'arrête plus un bridge utilisateur ni les liaisons ACL préexistantes en fin de test ; seuls les modules audio silencieux temporaires du probe casque sont nettoyés ;
- 45 tests automatisés.

## 0.3.4 — 2026-08-13

- `dual-sco-test` devient un test **séquentiel à deux captures HCI** : SCO/eSCO casque confirmé d'abord, téléphone seulement ensuite ;
- une connexion Bluetooth PC↔casque déjà établie est conservée et distinguée explicitement d'un transport HFP SCO/eSCO actif ;
- activation silencieuse du HFP casque via `module-null-sink` + `module-loopback` temporaire vers le sink casque, sans tonalité ni retour micro ;
- la phase téléphone n'est jamais lancée tant que `Synchronous Connect Complete` du casque n'a pas été observé ;
- le parseur reconnaît aussi les commandes locales `Setup Synchronous Connection` / `Enhanced Setup Synchronous Connection` ;
- la seconde capture démarre avec le handle/adresse SCO casque déjà établis afin de détecter correctement le vrai chevauchement des deux transports ;
- nouveaux verdicts précis : `HEADSET_SCO_NOT_ESTABLISHED`, `SECOND_SCO_NOT_REQUESTED`, `SECOND_SCO_REJECTED`, `SECOND_SCO_NOT_COMPLETED`, `SECOND_SCO_DROPPED_FIRST`, `DOUBLE_SCO_PASS`, `INVALID_CAPTURE` ;
- `--keep-raw` conserve séparément les captures `-headset.btsnoop` et `-second.btsnoop` ;
- 39 tests unitaires.

## 0.3.3 — 2026-08-13

- correction de `dual-sco-test` quand `sudo -v` réussit mais que `btmon` échoue ensuite avec « a terminal is required » ;
- cause : `btmon` était lancé avec `start_new_session=True`, supprimant son terminal de contrôle alors que le ticket sudo est couramment lié au TTY ;
- `btmon` est maintenant placé dans un **nouveau groupe de processus** (`process_group=0`) tout en restant dans la session/TTY du terminal appelant ;
- après l'authentification interactive `sudo -v`, les opérations de capture/décodage utilisent `sudo -n` : aucune demande de mot de passe cachée n'est possible ;
- le nettoyage du répertoire temporaire utilisateur ne dépend plus de sudo ;
- 33 tests unitaires.

## 0.3.2 — 2026-08-13

- durcissement du démarrage `btmon` dans `dual-sco-test` après un arrêt prématuré observé sur Ubuntu 24.04 ;
- capture temporaire déplacée dans un répertoire privé `/tmp/phone-bridge-btmon-<uid>-*` au lieu de `/run/user/<uid>/phone-bridge` ;
- `stderr` de `btmon` est conservé pendant le démarrage et inclus dans l'erreur si le processus quitte prématurément ;
- le message d'erreur contient aussi la commande réellement exécutée, afin qu'un prochain échec soit directement actionnable ;
- nettoyage du répertoire temporaire, y compris en cas d'arrêt prématuré ;
- 31 tests unitaires.

## 0.3.1 — 2026-08-13

- correction de `dual-sco-test` : capture HCI en btsnoop avec `btmon -w`, puis décodage déterministe avec `btmon -r` ;
- validation explicite de la capture (`capture_valid`, taille > header btsnoop, présence d'événements décodés) ;
- nouveau résultat `INVALID_CAPTURE` : une capture vide n'est plus assimilée à un échec double-SCO ;
- rapport enrichi avec demandes SCO/eSCO, créations synchrones, adresses/handles, erreurs contrôleur et déconnexions ;
- parsing btmon par blocs d'événements pour éviter d'associer l'adresse/handle de l'événement suivant ;
- conservation optionnelle `--keep-raw` au format `.btsnoop`, avec permissions utilisateur 0600 ;
- rappel explicite de la précondition multipoint : la liaison directe téléphone ↔ casque doit être déconnectée/non sélectionnée pendant le test ;
- 29 tests unitaires.

## 0.3.0 — 2026-08-13

- correction de l'hypothèse 0.2 selon laquelle un téléphone HFP AG devait apparaître dans `pactl sources/sinks` ;
- découverte des streams téléphoniques avec `pw-dump` ;
- identification native `api.bluez5.sco.source` / `api.bluez5.sco.sink` ;
- routage avec liens PipeWire natifs `pw-link` au lieu des deux `module-loopback` Pulse ;
- préparation de l'endpoint audio avant connexion du téléphone afin que WirePlumber cible les bons defaults ;
- réutilisation des liens déjà corrects créés par la politique WirePlumber ;
- rollback uniquement des liens créés par `phone-bridge` ;
- compatibilité de nettoyage avec un ancien `state.json` 0.1/0.2 ;
- sélection explicite du profil téléphone `audio-gateway` ;
- commande `dual-sco-test` avec rapport texte auto-analysé et trace brute supprimée par défaut ;
- `doctor` exige désormais `pw-dump` et `pw-link` ;
- correction du probe matériel `lsusb -nn` → `lsusb` ;
- 25 tests unitaires.

## 0.2.0 — 2026-08-13

- abstraction `téléphone Bluetooth + endpoint audio` ;
- endpoint audio `bluetooth` ou `pipewire` ;
- support téléphone + Jabra USB/casque filaire/interface audio avec un seul SCO ;
- commande `audio-endpoints` ;
- profils TOML imbriqués `phone` / `audio` ;
- compatibilité en lecture avec les profils 0.1 `phone + headset` ;
- état runtime v2 avec `mode`, `audio_type`, `double_sco_required` ;
- rollback amélioré.

## 0.1.0 — 2026-08-13

- PoC autonome téléphone Bluetooth ↔ Linux ↔ casque Bluetooth ;
- profils, loopbacks, restauration, launcher, updater ZIP.
