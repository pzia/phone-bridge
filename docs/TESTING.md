# Tests et validation

## Suite automatisée

Depuis la racine du dépôt :

```bash
python3 -m unittest discover -s tests -v
```

La suite ne nécessite aucune dépendance Python tierce et aucun accès Internet. Elle couvre :

- lecture TOML des profils imbriqués et plats legacy, validation des erreurs ;
- isolation des configurations par `XDG_CONFIG_HOME` ;
- identification des rôles PipeWire et appariement des ports ;
- `start`, `status`, `toggle`, `stop`, `profiles`, `probe` et `doctor` avec `--backend mock` ;
- absence d'outils système dans le `PATH` pendant la démo mock ;
- erreurs CLI et refus du backend réel lorsque les outils sont absents ;
- préservation de la configuration et de l'état pendant `update` avec un remote Git local de fixture.

## Démonstration manuelle mock

```bash
./phone-bridge --backend mock profiles
./phone-bridge --backend mock probe demo
./phone-bridge --backend mock start demo
./phone-bridge --backend mock status
./phone-bridge --backend mock toggle demo
./phone-bridge --backend mock stop
./phone-bridge --backend mock doctor
```

Aucune de ces commandes n'exécute Bluetooth ou PipeWire. Pour vérifier cette propriété, les tests d'intégration utilisent un `PATH` vide.

## Validation CLI de base

```bash
./phone-bridge --help
./phone-bridge --version
PYTHONPATH=src python3 -m phone_bridge --help
```

## Validation réelle sur Ubuntu

Non exécutée dans la suite automatisée. Sur un poste de test, avec téléphone et endpoint de démonstration :

```bash
phone-bridge doctor
phone-bridge probe PROFIL
phone-bridge start PROFIL
phone-bridge status
phone-bridge stop
```

`doctor` vérifie la présence des outils et l'accès aux services, pas la qualité radio. `probe` ne modifie rien. Un échec de `start` avant modification est attendu si l'appel HFP ou les ressources ne sont pas disponibles.

## Limites matérielles à valider séparément

- Deux SCO/eSCO simultanés pour téléphone Bluetooth + casque Bluetooth.
- Un SCO téléphone avec endpoint USB/filaire PipeWire.
- Comportement du hotplug et des noms PipeWire après reconnexion.
- Restoration des defaults et des liens après une interruption.
- Compatibilité des versions Ubuntu, BlueZ, PipeWire, WirePlumber et `pactl -f json`.

Aucun résultat matériel de double SCO n'est revendiqué par les tests mock.
