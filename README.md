# Phone Bridge — MVP CLI

Phone Bridge route un appel téléphonique Bluetooth HFP à travers un PC Ubuntu vers un endpoint audio Bluetooth ou PipeWire. Cette version est un MVP CLI Python 3.11+, sans API REST, sans serveur HTTP, sans daemon permanent et sans dépendance Python externe.

Le téléphone reste le HFP Audio Gateway distant. Le PC peut utiliser :

- un casque Bluetooth HFP : deux transports SCO/eSCO sont nécessaires, leur simultanéité doit être validée sur le matériel ;
- une source et une sortie PipeWire USB/filaire : un seul transport SCO téléphone est nécessaire.

## Installation

Sur Ubuntu, installer les outils système avec les droits d'administration si nécessaire :

```bash
sudo apt update
sudo apt install -y python3 bluez pipewire pipewire-pulse wireplumber pulseaudio-utils
```

L'installation de Phone Bridge elle-même ne demande jamais `sudo` :

```bash
./scripts/install.sh
export PATH="$HOME/.local/bin:$PATH"
phone-bridge --version
phone-bridge --help
```

L'installateur écrit dans `${XDG_DATA_HOME:-~/.local/share}/phone-bridge` et `${HOME}/.local/bin`. Il ne modifie pas la configuration utilisateur. Le dépôt Git doit rester à son emplacement : il est enregistré pour la commande `update`.

Pour utiliser directement les sources sans installer :

```bash
./phone-bridge --help
# ou
PYTHONPATH=src python3 -m phone_bridge --help
```

## Démonstration mock

Le backend mock ne recherche ni n'exécute `bluetoothctl`, `busctl`, `pactl`, `pw-dump` ou `pw-link`. Il écrit seulement son état dans le répertoire XDG de l'utilisateur.

```bash
phone-bridge --backend mock profiles
phone-bridge --backend mock probe demo
phone-bridge --backend mock start demo
phone-bridge --backend mock status
phone-bridge --backend mock toggle demo
phone-bridge --backend mock stop
phone-bridge --backend mock doctor
```

Le profil `demo` est fourni par le backend mock même sans fichier de configuration. Les adresses du profil sont fictives. `auto` ne bascule jamais silencieusement vers mock : il utilise le backend réel et signale les outils ou ressources absents.

## Configuration

Copier l'exemple sans écraser une configuration existante :

```bash
mkdir -p "${XDG_CONFIG_HOME:-$HOME/.config}/phone-bridge"
cp -n config/profiles.example.toml "${XDG_CONFIG_HOME:-$HOME/.config}/phone-bridge/profiles.toml"
```

Le fichier utilise TOML et contient les blocs `[profiles.NOM.phone]` et `[profiles.NOM.audio]`. Les profils plats historiques avec `phone` et `headset` restent lisibles. Les champs principaux sont :

- `phone.device` : adresse Bluetooth du téléphone ;
- `phone.controller` : `auto` ou `hciN` ;
- `audio.type` : `bluetooth` ou `pipewire` ;
- pour Bluetooth, `audio.device` et éventuellement `audio.controller` ;
- pour PipeWire, les noms exacts `audio.input` et `audio.output` ;
- `restore_defaults`, `disconnect_on_stop`, `prefer_wideband`, `set_audio_defaults`, `latency_msec` et `connect_timeout_seconds`.

Lister les profils :

```bash
phone-bridge profiles
```

La configuration se trouve dans `${XDG_CONFIG_HOME:-~/.config}/phone-bridge/profiles.toml`. L'état runtime est séparé dans `${XDG_RUNTIME_DIR:-${XDG_STATE_HOME:-~/.local/state}}/phone-bridge/state.json` (ou `PHONE_BRIDGE_STATE_DIR`). Les mises à jour ne réécrivent aucun de ces deux fichiers.

## Commandes

L'option globale `--backend auto|mock` se place avant la commande.

```text
phone-bridge [--backend auto|mock] start PROFIL [--force]
phone-bridge [--backend auto|mock] stop [--disconnect]
phone-bridge [--backend auto|mock] status
phone-bridge [--backend auto|mock] toggle PROFIL
phone-bridge [--backend auto|mock] profiles
phone-bridge [--backend auto|mock] probe PROFIL
phone-bridge [--backend auto|mock] doctor
phone-bridge update [--repo CHEMIN_DU_DEPOT]
phone-bridge --version
```

Les commandes métiers produisent du JSON. Codes de retour : `0` succès, `2` diagnostic réel non concluant, `3` probe avec préconditions non satisfaites, `10` erreur CLI/backend/configuration. `probe` et `doctor` sont en lecture seule.

### Comportement réel et hypothèses

Le backend réel utilise `bluetoothctl` et `busctl` pour BlueZ/HFP, `pactl` pour les endpoints et profils Pulse, `pw-dump` pour lire le graphe PipeWire et `pw-link` pour créer ou retirer les liens manquants. Il ne déduit aucune capacité double SCO de la version Bluetooth ou du contrôleur.

Par prudence, `start` réel refuse avant toute modification si le téléphone, les profils HFP, les endpoints ou les streams natifs ne sont pas visibles. Il suppose donc un appel HFP déjà actif et des ressources PipeWire déjà matérialisées. Si une ressource disparaît pendant la transaction, les liens créés et les defaults modifiés sont restaurés autant que possible ; une erreur de rollback est explicitement rapportée et l'état n'est pas publié comme actif.

Les liens déjà présents sont réutilisés et ne sont pas revendiqués. Seuls les liens créés par Phone Bridge sont supprimés à l'arrêt. Les noms PipeWire sont stables dans un profil mais peuvent changer avec le hotplug : `probe` doit être relancé après un changement matériel. Le MVP ne contient pas le diagnostic expérimental `dual-sco-test` du legacy.

## Tests

```bash
python3 -m unittest discover -s tests -v
```

Les tests utilisent uniquement `unittest` et la bibliothèque standard. Ils couvrent la configuration, le graphe PipeWire, le cycle mock via le launcher, les erreurs sans outils, l'isolation XDG et une mise à jour avec un dépôt Git local de fixture, sans Internet. Voir [docs/TESTING.md](docs/TESTING.md).

## Mise à jour

```bash
phone-bridge stop
phone-bridge update
# ou, pour un dépôt local explicite :
phone-bridge update --repo /chemin/vers/phone-bridge
```

La commande exécute `git pull --ff-only`, puis `scripts/install.py` sans root. Elle utilise le dépôt enregistré par l'installateur, `PHONE_BRIDGE_REPO`, la source Git courante ou `--repo`. En cas d'échec du pull, aucune réinstallation n'est lancée. Voir [docs/UPDATE.md](docs/UPDATE.md).

Aucun GitHub Release et aucune API REST ne font partie de ce MVP.

## Sources legacy et licences

`legacy/phone-bridge-v0.3.6/` est une copie figée des sources importées depuis `pzia/ambient`, avec leurs commentaires et documents d'origine. L'analyse Ambient est dans `legacy/phone-bridge-v0.3.6/docs/AMBIENT_HANDOFF.md`; la provenance est détaillée dans `SOURCE_MANIFEST.md`.

Aucun fichier de licence legacy n'a été modifié ou ajouté. Le snapshot importé ne contenait pas de fichier LICENSE autonome ; le LICENSE MIT à la racine s'applique à la nouvelle implémentation et ne relicense pas rétroactivement les sources legacy. Ne pas exécuter les scripts historiques sur le poste.

## Architecture et limites

Voir [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md). Le MVP n'expose aucun service réseau public. La validation matérielle Bluetooth/HFP, le double SCO et les changements de WirePlumber restent à réaliser sur Ubuntu avec du matériel de test.
