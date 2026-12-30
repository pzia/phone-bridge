# Architecture Phone Bridge MVP

## Périmètre

Phone Bridge est un CLI local Python 3.11+ utilisant uniquement la bibliothèque standard. Il ne fournit ni API REST, ni serveur HTTP, ni daemon, ni transcription, ni enregistrement audio. Le backend mock est réservé aux tests et à la démonstration.

## Composants

```text
phone-bridge (launcher)
  -> phone_bridge.cli
     -> BridgeService
        -> MockBackend       (aucun subprocess système)
        -> SystemBackend     (BlueZ + PipeWire via outils Ubuntu)
           -> pipewire.py    (lecture du graphe pw-dump)
           -> state.py       (état JSON atomique XDG)
     -> updater.py           (git pull --ff-only + install.py)
```

`config.py` valide les profils TOML et conserve la lecture des profils plats legacy. `paths.py` résout les chemins à chaque appel afin que les tests puissent isoler `XDG_CONFIG_HOME`, `XDG_DATA_HOME`, `XDG_STATE_HOME`, `XDG_RUNTIME_DIR` et les variantes `PHONE_BRIDGE_*`.

## Plans BlueZ et PipeWire

BlueZ décrit les périphériques, leur appairage, leurs UUID HFP et les objets D-Bus. `ConnectProfile` et `DisconnectProfile` sont appelés sur le service distant ; une connexion ACL ne prouve pas un transport SCO.

PipeWire expose deux familles d'objets :

- téléphone HFP AG : `api.bluez5.sco.source` avec `Stream/Output/Audio` pour le downlink, et `api.bluez5.sco.sink` avec `Stream/Input/Audio` pour l'uplink ;
- endpoint utilisateur : `Audio/Source` et `Audio/Sink`, ou les nœuds nommés d'un périphérique USB/filaire.

Le downlink va du téléphone vers la sortie utilisateur ; l'uplink va de l'entrée utilisateur vers le téléphone. Les rôles sont lus dans `factory.name` et `media.class`, pas déduits du préfixe du nom. Les identifiants numériques de `pw-dump` sont éphémères ; les liens sont enregistrés par noms de nœuds et ports.

## Transaction start

1. Vérifier les outils requis sans les exécuter.
2. Faire un inspection non destructive : périphériques appairés, UUID HFP, objets BlueZ, endpoints Pulse et streams PipeWire.
3. Refuser avant modification si une précondition est absente. Cette choix conserve la garantie qu'un matériel ou un outil indisponible ne laisse pas de changement système.
4. Mémoriser les defaults Pulse et l'état des connexions.
5. Préparer les profils HFP et les defaults si demandés.
6. Attendre les ressources après connexion, réutiliser les liens existants et créer avec `pw-link -L` uniquement les liens manquants.
7. Vérifier la santé des quatre nœuds et publier l'état JSON atomique.

En cas d'échec, Phone Bridge tente de retirer ses liens créés, de restaurer les defaults et de déconnecter uniquement les profils qu'il a lui-même connectés. Les erreurs de compensation sont rapportées. Un lien préexistant n'est jamais supprimé.

## Status et stop

`status` relit le graphe et BlueZ au lieu de croire le booléen enregistré. `stop` ne retire que les liens marqués `created=true`, restaure les defaults si le profil le demande et conserve l'état si le nettoyage est incomplet. `toggle` utilise le statut courant pour choisir start ou stop.

## Backend mock

Le mock simule les périphériques, les streams, les liens et le diagnostic dans des réponses JSON. Son état est persisté dans le chemin XDG runtime pour permettre des invocations CLI séparées. Il n'appelle aucun outil système et ne modifie ni BlueZ, ni PipeWire, ni PulseAudio.

## Mise à jour et sécurité

L'installateur utilisateur crée un lanceur et un lien `current` vers le dépôt local, puis enregistre ce dépôt dans `repository.path`. `update` exécute exactement `git pull --ff-only` puis l'installateur. La configuration et l'état runtime sont hors de ces écritures. Aucun service réseau public n'est créé.

## Hypothèses et limites connues

- Un appel HFP actif et des ressources PipeWire visibles sont requis par le `start` réel conservateur du MVP.
- Bluetooth/Bluetooth nécessite deux SCO/eSCO ; leur simultanéité n'est pas affirmée sans test matériel.
- Bluetooth/PipeWire USB ou filaire nécessite un seul SCO téléphone et des noms d'endpoints exacts.
- Le hotplug, les courses avec WirePlumber, la restauration après crash et le double SCO sont des limites à valider ou à traiter dans une version ultérieure.
- Les sources legacy sont de la documentation de provenance, pas une dépendance du nouveau package.
