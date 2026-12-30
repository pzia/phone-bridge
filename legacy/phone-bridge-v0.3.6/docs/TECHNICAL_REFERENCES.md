# Références techniques

## BlueZ

- D-Bus `org.bluez.Device1.ConnectProfile(uuid)` / `DisconnectProfile(uuid)`.
- HFP Audio Gateway distant : UUID `0000111f-0000-1000-8000-00805f9b34fb`.
- HFP Hands-Free distant : UUID `0000111e-0000-1000-8000-00805f9b34fb`.
- `btmon` pour observer les connexions synchrones SCO/eSCO.

Documentation :
- https://bluez.readthedocs.io/en/latest/device-api/

## PipeWire

- `pw-dump` produit l'état natif du graphe en JSON.
- `pw-link` relie et déconnecte des ports par `node-name:port-name`.
- la link factory accepte des identifiants/noms de nœuds et des ports ; les liens peuvent être persistants après la fin de `pw-link`.
- les propriétés BlueZ incluent les rôles HFP HF/AG et les factories SCO.

Documentation :
- https://pipewire.pages.freedesktop.org/pipewire/page_man_pw-dump_1.html
- https://pipewire.pages.freedesktop.org/pipewire/page_man_pw-link_1.html
- https://pipewire.pages.freedesktop.org/pipewire/page_module_link_factory.html
- https://pipewire.pages.freedesktop.org/wireplumber/daemon/configuration/bluetooth.html

## Choix 0.3

Le téléphone HFP AG est découvert par propriétés natives (`api.bluez5.address`, `factory.name`, `media.class`) au lieu d'être supposé présent dans l'API Pulse. L'endpoint utilisateur garde les noms source/sink habituels pour une configuration simple.

Le projet ne modifie pas `bluez5.roles` automatiquement et n'installe aucun drop-in WirePlumber permanent.

## Diagnostic codec 0.3.6

WirePlumber expose `bluez5.enable-msbc` comme propriété du monitor BlueZ. La branche 0.4 utilise les fragments Lua `bluetooth.lua.d`, tandis que 0.5+ utilise `wireplumber.conf.d`. `phone-bridge --cvsd-only` choisit la syntaxe selon la version détectée, écrit uniquement sous `$XDG_CONFIG_HOME`, redémarre le service utilisateur, puis restaure le fichier précédent.

Références :
- https://pipewire.pages.freedesktop.org/wireplumber/daemon/configuration/bluetooth.html
- https://pipewire.pages.freedesktop.org/wireplumber/daemon/configuration/migration.html
- https://pipewire.pages.freedesktop.org/pipewire/page_man_pipewire-props_7.html
