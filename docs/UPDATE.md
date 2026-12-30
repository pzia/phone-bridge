# Mise à jour utilisateur

## Principe

La commande `update` fait deux étapes, dans cet ordre :

```text
git pull --ff-only
scripts/install.py (installation locale sans root)
```

Elle ne télécharge pas de GitHub Release, ne crée pas de service et n'utilise pas `sudo`. Le dépôt est choisi dans cet ordre : option `--repo`, variable `PHONE_BRIDGE_REPO`, fichier `repository.path` de l'installation, puis racine Git des sources.

```bash
phone-bridge stop
phone-bridge update
```

Pour une fixture ou un dépôt local :

```bash
phone-bridge update --repo /chemin/vers/le clone
```

Si le pull échoue, la commande s'arrête et ne lance pas l'installateur. Si l'installateur échoue après un pull réussi, l'erreur est affichée ; la configuration utilisateur n'est pas utilisée comme zone de travail.

## Fichiers préservés

L'installateur écrit uniquement :

- `${XDG_DATA_HOME:-~/.local/share}/phone-bridge/repository.path` ;
- le lien `${XDG_DATA_HOME:-~/.local/share}/phone-bridge/current` ;
- `${HOME}/.local/bin/phone-bridge` (ou `PHONE_BRIDGE_BIN_DIR`).

Il ne touche pas :

- `${XDG_CONFIG_HOME:-~/.config}/phone-bridge/profiles.toml` ;
- `${XDG_RUNTIME_DIR:-${XDG_STATE_HOME:-~/.local/state}}/phone-bridge/state.json`.

Ces chemins peuvent être isolés avec `PHONE_BRIDGE_INSTALL_ROOT`, `PHONE_BRIDGE_BIN_DIR` et `PHONE_BRIDGE_STATE_DIR`. Le test `test_update_pulls_local_fixture_and_preserves_user_files` vérifie octet par octet la conservation de la configuration et de l'état après un vrai pull local.

## Installation initiale

```bash
./scripts/install.sh
export PATH="$HOME/.local/bin:$PATH"
```

L'installateur ne crée pas de profils par défaut et ne modifie pas le shell. Le dépôt local doit rester accessible pour les prochaines mises à jour. Les paquets Ubuntu nécessaires au backend réel sont installés séparément avec les droits d'administration.

## Limites

Il est recommandé d'arrêter le bridge avant une mise à jour. Le MVP ne gère pas de release GitHub, de rollback de version ou de migration de configuration ; toute migration nécessaire doit être explicitée dans une version ultérieure avec une sauvegarde utilisateur.
