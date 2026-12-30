# Mise à jour

## 0.1 / 0.2 / 0.3.0 → 0.3.1

Arrêter d'abord tout bridge :

```bash
phone-bridge stop
```

Puis :

```bash
phone-bridge self-update ~/Téléchargements/phone-bridge-v0.3.1.zip \
  --sha256 '<SHA256>'
```

Les profils restent dans `${XDG_CONFIG_HOME:-~/.config}/phone-bridge/profiles.toml` et ne sont pas remplacés.

La mise à jour vérifie le ZIP, refuse les traversées de chemin/liens symboliques, compile le code, exécute les tests, installe la release dans `${XDG_DATA_HOME:-~/.local/share}/phone-bridge/releases/0.3.1` puis bascule atomiquement le lien `current`.

## Retour arrière

Un downgrade explicite reste possible avec `--allow-downgrade` vers un ZIP de release antérieure.
