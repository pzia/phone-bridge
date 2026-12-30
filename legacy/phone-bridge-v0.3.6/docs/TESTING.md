# Recette 0.3.6

## TST-001 — environnement

```bash
phone-bridge --version
phone-bridge doctor
phone-bridge controllers
phone-bridge devices
phone-bridge audio-endpoints
```

Attendu : `pw-dump` et `pw-link` sont `OK` dans `doctor`.

## TST-010 — profil Bluetooth

```bash
phone-bridge profile-add test-bt \
  --phone PHONE_MAC \
  --audio bluetooth \
  --device HEADSET_MAC
phone-bridge probe test-bt
```

Attendu : `double_sco_required=true`.

## TST-020 — test double SCO séquentiel

Appel actif, liaison directe téléphone ↔ casque multipoint déconnectée/non sélectionnée, puis une seule commande :

```bash
phone-bridge dual-sco-test test-bt
```

La 0.3.6 doit effectuer deux phases HCI distinctes, sans lancer le bridge complet pendant la phase téléphone.

**Phase 1 — casque seulement** : la connexion Bluetooth PC↔casque peut déjà être établie, mais le test force une activité HFP silencieuse et exige :

```text
btmon.phase_headset.capture_valid = true
btmon.phase_headset.successful_sync_addresses contient HEADSET_MAC
headset_probe.sco_confirmed_before_phone = true
```

Si cette preuve n'existe pas, le téléphone ne doit pas être sollicité et le résultat doit être :

```text
HEADSET_SCO_NOT_ESTABLISHED
```

**Phase 2 — second SCO téléphone** : elle ne démarre qu'après validation de la phase 1. Elle active uniquement HFP AG côté téléphone et conserve le SCO casque. Les verdicts possibles sont :

```text
DOUBLE_SCO_PASS
SECOND_SCO_NOT_REQUESTED
SECOND_SCO_REJECTED
SECOND_SCO_NOT_COMPLETED
SECOND_SCO_DROPPED_FIRST
INVALID_CAPTURE
```

`DOUBLE_SCO_PASS` exige que le SCO/eSCO casque soit considéré actif au début de la phase 2 et qu'un SCO/eSCO téléphone réussisse avant toute déconnexion du casque.

Une capture vide/inexploitable doit toujours donner `INVALID_CAPTURE` et jamais un verdict matériel négatif. Le rapport est écrit sous `~/phone-bridge-dual-sco-*.txt`.

## TST-030 — bridge Bluetooth

Si TST-020 passe :

```bash
phone-bridge start test-bt
phone-bridge status
```

Attendu :

```text
routing_backend = pipewire-native
links_ok = [true, ...]
node_health sans "error"
active = true
```

Le test fonctionnel vérifie les deux directions vocales.

## TST-040 — profil USB/PipeWire

```bash
phone-bridge profile-add test-usb \
  --phone PHONE_MAC \
  --audio pipewire \
  --input SOURCE_NAME \
  --output SINK_NAME
phone-bridge probe test-usb
```

Attendu : `double_sco_required=false`.

Pendant un appel :

```bash
phone-bridge start test-usb
phone-bridge status
phone-bridge stop
```

Ce mode doit fonctionner avec un seul SCO téléphone et deux liens natifs PipeWire.

## TST-050 — absence de module-loopback 0.3

Pendant un bridge 0.3 :

```bash
pactl list modules short | grep module-loopback || true
```

Aucun nouveau `module-loopback` n'est requis par phone-bridge 0.3. Les routes doivent être visibles avec :

```bash
pw-link -lI
```

## TST-060 — rollback

Provoquer un endpoint invalide ou un transport HFP en erreur. `start` doit :

- supprimer les liens natifs qu'il a créés ;
- restaurer les defaults ;
- ne pas supprimer un lien préexistant qu'il n'a pas créé ;
- nettoyer un éventuel ancien state v2 au `stop`.

## TST-070 — compatibilité profils

Les profils 0.1/0.2 doivent rester lisibles sans migration destructive.


## Échec de démarrage btmon

Depuis 0.3.2, si `btmon` quitte avant le test, la CLI affiche son `stderr` et la commande exacte. La capture temporaire est placée dans un répertoire privé sous `/tmp`, puis supprimée après décodage.


## Régression sudo/TTY (0.3.3)

`dual-sco-test` doit authentifier `sudo` avec `sudo -v` dans le terminal appelant, puis lancer la capture via `sudo -n btmon -w ...` en conservant la même session/TTY. Le sous-processus est placé dans un groupe de processus distinct (`process_group=0`) et **ne doit pas** utiliser `start_new_session=True`. Ceci permet l'arrêt par groupe de processus sans invalider le ticket sudo lié au TTY.

## TST-021 — localisation de la couche téléphone (0.3.6)

Pour un résultat `SECOND_SCO_NOT_REQUESTED`, vérifier `phone_hfp_probe.stage_summary` et `phone_hfp_probe.control_plane`. Le rapport doit distinguer au minimum :

```text
ACL_CONNECTED_HFP_CONTROL_NOT_OBSERVED_IN_PHASE
HFP_CODEC_NOT_NEGOTIATED_IN_PHASE
PIPEWIRE_BLUEZ_CARD_NOT_MATERIALIZED_AFTER_HFP_CODEC
PIPEWIRE_AUDIO_GATEWAY_PROFILE_NOT_ACTIVE
PIPEWIRE_PHONE_STREAMS_NOT_MATERIALIZED
SCO_NOT_REQUESTED_AFTER_PHONE_STREAMS
```

Le test doit aussi contenir `audio_state_history`, qui ne conserve que les changements d'état pour éviter un rapport volumineux.

## TST-022 — régression CLI 0.3.4

Un résultat staged (`SECOND_SCO_*`, `DOUBLE_SCO_PASS`, `INVALID_CAPTURE`) ne doit jamais accéder à `btmon.capture_valid` à la racine. Codes de sortie attendus : 0 pour `DOUBLE_SCO_PASS`, 5 pour `INVALID_CAPTURE`, 4 pour les autres résultats valides.

## TST-023 — séquence codec complète (0.3.6)

Sur une trace contenant successivement `+BCS: 2`, `AT+BCS=2`, `+BCS: 1`, `AT+BCS=1`, le rapport doit produire :

```text
codec_selected_initial = mSBC
codec_selected_final = CVSD
codec_switch_observed = true
codec_sequence = [2, 2, 1, 1]
```

Le champ historique `codec_selected` doit suivre la **sélection finale**, pas la première occurrence.

## TST-024 — journal transport téléphone (0.3.6)

Le rapport doit contenir `audio_journal` pour l'intervalle de la phase 2 et filtrer les unités utilisateur `wireplumber`, `pipewire`, `pipewire-pulse` sur les marqueurs Bluetooth/HFP/SCO/transport/error. Une absence de lignes pertinentes est permise et ne doit pas invalider la capture HCI.

## TST-025 — CVSD-only temporaire (0.3.6)

```bash
phone-bridge dual-sco-test test-bt --cvsd-only
```

Sur WirePlumber 0.4.x, vérifier l'usage temporaire de :

```text
~/.config/wireplumber/bluetooth.lua.d/99-phone-bridge-cvsd-only.lua
```

Sur WirePlumber 0.5+, vérifier :

```text
~/.config/wireplumber/wireplumber.conf.d/99-phone-bridge-cvsd-only.conf
```

Dans les deux cas : aucune modification `/etc`, `bluez5.enable-msbc=false`, redémarrage WirePlumber avant test, restauration du fichier précédent après test, second redémarrage. Le rapport final doit indiquer `wireplumber_codec_override.restored=true`. Si une négociation mSBC apparaît malgré l'override, `cvsd_only_effective` doit rester `false`.
