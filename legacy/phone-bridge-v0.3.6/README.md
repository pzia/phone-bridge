# phone-bridge 0.3.6

`phone-bridge` est un outil Linux autonome pour faire passer un appel téléphonique Bluetooth par le PC vers un endpoint audio choisi.

Le téléphone est toujours Bluetooth/HFP. Le côté utilisateur peut être :

1. un casque Bluetooth — deux transports SCO/eSCO, éventuellement sur un seul contrôleur ;
2. un casque Bluetooth sur un second contrôleur — même graphe, ressources radio séparées ;
3. une source + sortie PipeWire (USB, filaire, Jabra, interface audio) — un seul SCO.

```text
Mode A — sans matériel supplémentaire
Téléphone BT/HFP ⇄ PC ⇄ BT/HFP casque
                    2 SCO/eSCO

Mode B — deux contrôleurs
Téléphone BT/hci1 ⇄ PC ⇄ hci0/BT casque
                    2 SCO/eSCO séparés

Mode C — robuste
Téléphone BT/HFP ⇄ PC ⇄ USB/filaire/Jabra
                    1 SCO/eSCO
```

Le projet n'enregistre aucun audio, n'a aucun daemon permanent et ne dépend d'aucun transcripteur. Ambient Transcriber ou tout autre logiciel audio reste indépendant et observe simplement la topologie PipeWire.

## Changement majeur 0.3

Un téléphone HFP Audio Gateway n'est pas nécessairement exposé par `pipewire-pulse` comme un `Audio/Source` + `Audio/Sink`. Sur Ubuntu 24.04 / PipeWire, l'audio d'appel peut apparaître comme deux **streams natifs** :

```text
bluez_input.<PHONE>.0   factory=api.bluez5.sco.source
                        media.class=Stream/Output/Audio
                        = downlink, téléphone → PC

bluez_output.<PHONE>.1  factory=api.bluez5.sco.sink
                        media.class=Stream/Input/Audio
                        = uplink, PC → téléphone
```

La 0.2 attendait à tort ces objets dans `pactl list sources/sinks`. La 0.3 découvre donc le téléphone avec `pw-dump` et route avec `pw-link`. Les endpoints utilisateur classiques restent configurables avec leurs noms PipeWire/Pulse habituels.

## Principes

- aucun daemon permanent ;
- aucune modification permanente de WirePlumber ;
- aucune dépendance Python tierce ;
- profils persistants ;
- routage téléphone **PipeWire natif** avec `pw-dump` + `pw-link` ;
- les liens corrects déjà créés par WirePlumber sont réutilisés ;
- rollback des liens créés par `phone-bridge` ;
- restauration des defaults à l'arrêt ;
- diagnostic `dual-sco-test` en une commande ;
- mise à jour atomique depuis un ZIP ;
- lanceur `.desktop` optionnel.

---

## 1. Installation

Ubuntu 24.04 :

```bash
sudo apt update
sudo apt install -y \
  python3 bluez \
  pipewire pipewire-pulse wireplumber \
  pulseaudio-utils usbutils pciutils unzip
```

Puis :

```bash
unzip phone-bridge-v0.3.6.zip
cd phone-bridge-v0.3.6
./scripts/install.sh
export PATH="$HOME/.local/bin:$PATH"
```

Vérifier :

```bash
phone-bridge --version
phone-bridge doctor
```

`doctor` vérifie notamment `pw-dump` et `pw-link`.

## 2. Inventaire

```bash
phone-bridge controllers
phone-bridge devices
phone-bridge audio-endpoints
```

`controllers` utilise maintenant `lsusb` sans option non portable et peut donc afficher l'identifiant USB du contrôleur Bluetooth lorsqu'il est présent.

## 3. Profil téléphone + casque Bluetooth

```bash
phone-bridge profile-add mobile-shokz \
  --phone AA:BB:CC:DD:EE:FF \
  --audio bluetooth \
  --device 11:22:33:44:55:66
```

Avec deux contrôleurs :

```bash
phone-bridge profile-add mobile-shokz \
  --phone AA:BB:CC:DD:EE:FF \
  --phone-controller hci1 \
  --audio bluetooth \
  --device 11:22:33:44:55:66 \
  --audio-controller hci0
```

## 4. Profil téléphone + USB/filaire

Lister les endpoints :

```bash
phone-bridge audio-endpoints
```

Puis :

```bash
phone-bridge profile-add mobile-jabra-usb \
  --phone AA:BB:CC:DD:EE:FF \
  --audio pipewire \
  --input 'alsa_input.usb-...Jabra...' \
  --output 'alsa_output.usb-...Jabra...'
```

Ce mode ne demande qu'un seul transport SCO/eSCO.

## 5. Probe

```bash
phone-bridge probe mobile-shokz
```

Le probe reste non destructif. Il indique les rôles HFP, contrôleurs, endpoints audio visibles et, si un appel HFP est déjà actif, les streams natifs du téléphone.

## 6. Démarrer pendant un appel

```bash
phone-bridge start mobile-shokz
```

ou :

```bash
phone-bridge start mobile-jabra-usb
```

Ordre 0.3 :

```text
préparer l'endpoint audio
→ le rendre temporairement default si demandé
→ connecter le téléphone HFP
→ détecter les streams SCO natifs du téléphone
→ relier downlink → audio.output avec pw-link
→ relier audio.input → uplink avec pw-link
→ vérifier que les nœuds ne passent pas en error
→ écrire state.json
```

Le graphe logique est :

```text
Téléphone downlink ─────► sortie audio
entrée audio       ─────► téléphone uplink
```

`latency_msec` reste lu pour compatibilité des profils 0.1/0.2 mais les liens natifs 0.3 n'ajoutent plus un `module-loopback` PulseAudio imposant cette latence.

## 7. État / arrêt / reconnexion

```bash
phone-bridge status
phone-bridge stop
phone-bridge reconnect mobile-shokz
phone-bridge reset
```

Pour déconnecter explicitement les profils HFP :

```bash
phone-bridge stop --disconnect
```

## 8. Test double SCO en une commande

Avec un appel déjà actif :

```bash
phone-bridge dual-sco-test mobile-shokz
```

La commande :

1. rappelle que la liaison Bluetooth directe téléphone ↔ casque multipoint doit être déconnectée/non sélectionnée pendant le test ;
2. demande `sudo` pour `btmon` ;
3. capture en **btsnoop binaire** avec `btmon -w` (pas de stdout texte bufferisé) ;
   - depuis 0.3.2, la capture est lancée dans un répertoire privé sous `/tmp` et `stderr` de `btmon` est conservé ;
   - en 0.3.3, `sudo -v` est exécuté interactivement avant la capture, puis `btmon` est lancé avec `sudo -n` dans un groupe de processus séparé **sans nouvelle session**, afin de conserver le TTY et son ticket sudo ;
4. **phase 1** : conserve la connexion Bluetooth PC↔casque existante, sélectionne HFP et envoie uniquement du silence vers le casque via un sink nul temporaire ;
5. arrête/décode cette première capture et exige une preuve HCI `Synchronous Connect Complete` pour le casque ;
6. **seulement si le SCO/eSCO casque est confirmé**, démarre une seconde capture puis active **uniquement** le profil HFP Audio Gateway du téléphone, sans lancer le bridge ni reconfigurer le casque ;
7. observe séparément BlueZ/ACL, la carte/profil `audio-gateway`, les streams natifs PipeWire téléphone et les marqueurs RFCOMM/HFP/codec visibles dans `btmon` ;
8. interprète la seconde phase en considérant le SCO casque comme déjà actif au début de la capture ;
9. supprime uniquement le sink/loopback silencieux de diagnostic ;
10. refuse tout verdict matériel si l'une des captures requises est vide/invalide ;
11. distingue `HEADSET_SCO_NOT_ESTABLISHED`, `SECOND_SCO_NOT_REQUESTED`, `SECOND_SCO_REJECTED`, `SECOND_SCO_NOT_COMPLETED`, `SECOND_SCO_DROPPED_FIRST`, `DOUBLE_SCO_PASS` et `INVALID_CAPTURE` ;
12. écrit un rapport texte facile à joindre :

```text
~/phone-bridge-dual-sco-YYYYMMDD-HHMMSS.txt
```

La trace btsnoop brute est supprimée par défaut afin d'éviter de conserver des secrets de pairing. Pour la garder explicitement :

```bash
phone-bridge dual-sco-test mobile-shokz --keep-raw
```

Le rapport contient deux sections `btmon.phase_headset` et `btmon.phase_second_sco`, plus `phone_hfp_probe.stage_summary`, la séquence codec complète et le journal audio filtré en 0.3.6. La première doit prouver le SCO/eSCO Shokz **avant** toute tentative téléphone. La seconde permet ensuite de savoir si le second SCO est demandé, rejeté, inachevé, s'il fait tomber le premier, ou si les deux sont réellement simultanés. Une capture invalide produit `result = INVALID_CAPTURE` et **ne peut jamais être interprétée comme un échec matériel**.

Le critère fort est :

```text
simultaneous_sco_observed = true
```

c'est-à-dire deux handles SCO/eSCO associés au téléphone et au casque actifs en même temps. Le multipoint du casque n'est pas une preuve de double-SCO et Linux ne peut pas observer directement la liaison distante téléphone ↔ casque.

### Diagnostic HFP téléphone 0.3.6

Quand le second SCO n'est pas demandé, `phone_hfp_probe.stage_summary.blocking_stage` localise la dernière couche observée parmi : ACL BlueZ, contrôle HFP/RFCOMM, négociation codec, carte BlueZ PipeWire, profil `audio-gateway`, streams téléphone, demande SCO. Le test ne relance plus `bridge.start()` pendant la phase matérielle : il garde le SCO Shokz intact et ne sollicite que le téléphone.

La 0.3.6 enregistre **toute** la négociation `+BCS` / `AT+BCS` dans `codec_sequence`, avec `codec_selected_initial`, `codec_selected_final` et `codec_switch_observed`. Elle joint aussi au rapport une tranche filtrée du journal utilisateur `wireplumber` / `pipewire` / `pipewire-pulse` couvrant exactement la phase téléphone.

Pour le test A/B CVSD uniquement :

```bash
phone-bridge dual-sco-test mobile-shokz --cvsd-only
```

Cette option crée temporairement un override **utilisateur** WirePlumber (`bluez5.enable-msbc=false`), redémarre WirePlumber, exécute les deux phases du test en CVSD, puis restaure automatiquement le fichier précédent et redémarre WirePlumber. Aucun fichier `/etc` n'est modifié. Le redémarrage coupe/recrée temporairement les transports audio Bluetooth ; il est donc réservé au diagnostic. Le rapport expose `wireplumber_codec_override.restored` et `phone_hfp_probe.stage_summary.cvsd_only_effective`.

## 9. Un clic

Après validation du profil :

```bash
phone-bridge launcher-install mobile-shokz
```

Le launcher appelle `phone-bridge toggle mobile-shokz`.

## 10. Mise à jour

Depuis 0.1/0.2 :

```bash
phone-bridge stop
phone-bridge self-update ~/Téléchargements/phone-bridge-v0.3.6.zip \
  --sha256 '<empreinte>'
```

Les profils dans `~/.config/phone-bridge/profiles.toml` restent hors releases et sont conservés.

## Documentation

- [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md)
- [`docs/TESTING.md`](docs/TESTING.md)
- [`docs/BACKLOG.md`](docs/BACKLOG.md)
- [`docs/PROJECT_PLAN.md`](docs/PROJECT_PLAN.md)
- [`docs/UPDATE.md`](docs/UPDATE.md)
- [`docs/TECHNICAL_REFERENCES.md`](docs/TECHNICAL_REFERENCES.md)
