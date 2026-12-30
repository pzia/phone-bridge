# Plan projet

## P0 — PoC Bluetooth — terminé

Références : BKL-101..104, BKL-201..204.

## P1 — Endpoint audio générique — terminé en 0.2

Références : BKL-301..305.

## P2 — Correction du modèle PipeWire HFP AG — terminé en 0.3

Références : BKL-206, BKL-406..408, BKL-605.

Constat de validation : un téléphone HFP AG peut fournir des streams `api.bluez5.sco.source/sink` natifs sans apparaître dans `pactl sources/sinks`. La 0.3 déplace donc le routage du téléphone vers le graphe PipeWire natif et automatise le test HCI double-SCO.

## P3 — Validation matérielle — en cours

Références : BKL-205, BKL-207, BKL-505, BKL-506.

1. lancer `dual-sco-test` sur le contrôleur intégré pendant un appel ;
2. classer PASS seulement si deux handles synchrones sont simultanément actifs ;
3. comparer avec le mode USB à un seul SCO ;
4. si nécessaire tester un deuxième contrôleur ;
5. constituer une petite matrice contrôleur + kernel + PipeWire/WirePlumber.

## P4 — Reconnexion automatique

Références : BKL-409, BKL-501..504.

Construire une machine d'état capable de récupérer après perte temporaire du téléphone, casque ou endpoint USB et de résoudre les liens concurrents sans daemon système.

## P5 — UX

Références : BKL-601..604, BKL-606.

Profils guidés, aliases stables, notifications et rapports de diagnostic plus compacts.

## P6 — Intégrations facultatives

Références : BKL-701..703.

Événements locaux facultatifs seulement ; aucun couplage à Ambient ou à un transcripteur.
