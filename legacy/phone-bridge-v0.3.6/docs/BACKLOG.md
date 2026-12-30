# Backlog

## BKL-100 — Fondations — DONE

- **BKL-101** Installation utilisateur et wrapper stable — DONE
- **BKL-102** Profils persistants — DONE
- **BKL-103** Update ZIP atomique — DONE
- **BKL-104** Launcher `.desktop` — DONE

## BKL-200 — Bluetooth/HFP — DONE/PARTIAL

- **BKL-201** Inventaire BlueZ — DONE
- **BKL-202** Connexion profil HFP téléphone — DONE
- **BKL-203** Connexion profil HFP casque — DONE
- **BKL-204** Contrôleurs `hciN` distincts par profil — DONE
- **BKL-205** Diagnostic double SCO — DONE en 0.3.6 (test séquentiel, phase téléphone isolée, séquence codec + journal + A/B CVSD-only), matrice matérielle encore PARTIAL
- **BKL-206** Sélection explicite du profil téléphone `audio-gateway` — DONE 0.3
- **BKL-207** Base de résultats contrôleur/firmware validés — TODO

## BKL-300 — Endpoint audio générique — DONE

- **BKL-301** `audio.type=bluetooth|pipewire` — DONE
- **BKL-302** Inventaire `audio-endpoints` — DONE
- **BKL-303** Téléphone + input/output PipeWire — DONE
- **BKL-304** Mode USB/filaire à un seul SCO — DONE
- **BKL-305** Compatibilité profils 0.1 — DONE

## BKL-400 — Routage PipeWire — DONE/PARTIAL

- **BKL-401** Downlink téléphone → audio.output — DONE
- **BKL-402** Uplink audio.input → téléphone — DONE
- **BKL-403** Defaults temporaires — DONE
- **BKL-404** Restauration — DONE
- **BKL-405** Rollback transactionnel — DONE
- **BKL-406** Détection native des streams téléphone HFP AG — DONE 0.3
- **BKL-407** Routage natif `pw-link` — DONE 0.3
- **BKL-408** Réutilisation des liens WirePlumber déjà corrects — DONE 0.3
- **BKL-409** Détection/résolution de liens concurrents vers un mauvais endpoint — TODO

## BKL-500 — Robustesse — NEXT

- **BKL-501** Détection perte/reconnexion pendant bridge actif — TODO
- **BKL-502** Machine d'état de reconnexion bornée — TODO
- **BKL-503** Changement de nom PipeWire après replug USB — TODO
- **BKL-504** Sélection endpoint par propriétés stables plutôt que nom exact — TODO
- **BKL-505** Mesure de latence réelle du graphe natif — TODO
- **BKL-506** Validation des états `error` avec journal WirePlumber associé — PARTIAL 0.3.6 (fenêtre journal incluse dans `dual-sco-test`)

## BKL-600 — Diagnostic/UX — NEXT

- **BKL-601** `profile-auto` guidé — TODO
- **BKL-602** Sélection par alias/description — TODO
- **BKL-603** Notification desktop start/stop/error — TODO
- **BKL-604** Launcher sans terminal — TODO
- **BKL-605** Rapport `dual-sco-test` auto-interprété — DONE 0.3.6, phases séparées + localisation HFP/PipeWire + séquence codec + journal + verdicts `SECOND_SCO_*` + `INVALID_CAPTURE`
- **BKL-606** Option de joindre automatiquement un snapshot `pw-dump` filtré au rapport — TODO
- **BKL-607** UX multipoint : rappeler/basculer la liaison directe téléphone ↔ casque quand cela peut être automatisé sans ambiguïté — TODO (état distant non observable directement par BlueZ local)

## BKL-700 — Intégrations facultatives — LATER

- **BKL-701** Événements D-Bus locaux — TODO
- **BKL-702** Hooks start/stop configurables — TODO
- **BKL-703** Aucun couplage direct à un transcripteur — contrainte permanente
