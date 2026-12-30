# Architecture 0.3.6

## Contrat

Le téléphone est Bluetooth HFP Audio Gateway. Le côté utilisateur est un `AudioEndpointConfig` Bluetooth ou PipeWire.

## Deux familles d'objets PipeWire

### Téléphone HFP AG

Pendant un appel, PipeWire peut exposer le transport SCO sous forme de streams :

```text
api.bluez5.sco.source + Stream/Output/Audio = downlink téléphone → PC
api.bluez5.sco.sink   + Stream/Input/Audio  = uplink PC → téléphone
```

Ces streams ne sont pas nécessairement visibles comme source/sink dans l'API Pulse.

### Endpoint audio utilisateur

Un casque Bluetooth HFP classique, un Jabra USB ou une interface ALSA/PipeWire est traité comme :

```text
Audio/Source = microphone/entrée
Audio/Sink   = écouteur/sortie
```

## Graphe natif

```text
phone.downlink (Stream/Output/Audio)
              ─────────────────────► audio.sink (Audio/Sink)

audio.source (Audio/Source)
              ─────────────────────► phone.uplink (Stream/Input/Audio)
```

`pw-dump` découvre les nœuds et ports. `pw-link` crée seulement les liens manquants. Si WirePlumber a déjà créé le bon lien parce que l'endpoint a été placé par défaut, il est réutilisé et n'est pas revendiqué par `phone-bridge`.

## Transaction `start`

```text
mémoriser defaults
→ préparer audio endpoint
   ├─ bluetooth : ConnectProfile(HF), profil HFP, endpoints audio
   └─ pipewire  : attendre source/sink nommés
→ mettre audio source/sink en defaults (si activé)
→ ConnectProfile(AG) sur le téléphone
→ sélectionner le profil PipeWire audio-gateway
→ attendre les streams SCO natifs téléphone
→ assurer liens downlink et uplink
→ attendre 700 ms
→ refuser si un nœud requis est error/disparu
→ écrire state v3
```

## État runtime v3

Le state contient :

- `routing_backend = pipewire-native` ;
- nœuds `phone_downlink_node` / `phone_uplink_node` ;
- `audio_source` / `audio_sink` ;
- liste des liens et propriété `created` ;
- defaults précédents ;
- contrôleurs Bluetooth ;
- `double_sco_required`.

À `stop`, seuls les liens `created=true` sont explicitement supprimés. Les liens déjà présents avant la création sont laissés au session manager. Les anciens IDs `module-loopback` restent nettoyables si un state 0.2 résiduel existe.

## Double SCO

En mode Bluetooth/Bluetooth, les deux transports ne sont prouvés que si deux connexions synchrones réussies sont simultanément actives au niveau HCI. `dual-sco-test` automatise ce critère au lieu d'inférer la capacité depuis le MTU SCO ou la version Bluetooth.

Depuis 0.3.1, le test capture d'abord un fichier **btsnoop** via `btmon -w`, puis le décode après arrêt via `btmon -r`. Un simple header btsnoop ou une sortie décodée sans événement HCI est classé `INVALID_CAPTURE`; dans ce cas aucun verdict matériel n'est rendu. Le rapport sépare `sync_requests`, `sync_events`, `controller_failures`, `disconnect_events` et paquets SCO par adresse.

Le statut d'une éventuelle liaison multipoint directe téléphone ↔ casque est **hors du graphe BlueZ local** et n'est pas observable de façon fiable par Linux. La précondition du test est donc de désélectionner/déconnecter cette liaison directe pendant la mesure.

## Relation avec Ambient

Aucune API inter-projet. Le contrat reste PipeWire : Ambient observe le changement de sources/sorties et l'activité audio.

### Test double-SCO isolé (0.3.6)

Le test matériel ne doit pas appeler `bridge.start()` après avoir établi le SCO casque, car la préparation complète du bridge peut elle-même reconfigurer le profil casque. La phase 2 conserve donc le transport casque et exécute seulement `ConnectProfile(HFP_AUDIO_GATEWAY_UUID)` côté téléphone, la sélection `audio-gateway` et l'observation de la pile. Cette séparation permet de savoir si le second SCO est bloqué avant HCI plutôt que de confondre ce blocage avec le routage final.

Le rapport expose une progression diagnostique : BlueZ ACL → contrôle HFP/RFCOMM → codec → carte BlueZ PipeWire → profil `audio-gateway` → streams HFP natifs → demande/établissement SCO.

### Instrumentation codec et essai CVSD-only (0.3.6)

La négociation HFP est une séquence, pas un booléen. Le diagnostic conserve donc chaque `+BCS:<id>` et `AT+BCS=<id>` dans l'ordre. Cela permet de distinguer une tentative mSBC suivie d'un fallback CVSD d'une négociation stable.

Le mode `--cvsd-only` agit volontairement au niveau du **monitor BlueZ WirePlumber**, avant la phase casque, car `bluez5.enable-msbc` est une propriété de monitor et non un choix local au seul Pixel dans WirePlumber 0.4. Le test redémarre WirePlumber, reconstruit ensuite le SCO casque et ne passe au téléphone qu'après preuve HCI du premier SCO. L'override est stocké sous `$XDG_CONFIG_HOME`, jamais dans `/etc`, puis restauré après la mesure.

La phase téléphone capture en parallèle une fenêtre du journal utilisateur afin de corréler : RFCOMM/BCS → carte BlueZ → profil audio-gateway → création de transport/nœuds → demande SCO. Cette instrumentation n'est pas utilisée par le bridge normal.
