# Changelog

## 0.2.0 — 2026-12-18

Transcription nettement meilleure sur une vraie réunion d'une heure, avec une demi-douzaine
de personnes.

- **Participants** : la séparation trouvait 103 « Participant » pour une demi-douzaine de
  personnes. Les voix qui se ressemblent sont maintenant réunies (empreinte WeSpeaker
  ResNet34), les voix de moins de 10 s rejoignent la plus proche, et les participants sont
  numérotés dans l'ordre où ils prennent la parole. Réglage `diarize_threshold`.
- **Moins de texte inventé** : un passage n'est plus découpé à chaque changement de voix
  supposé ; une intervention de moins de 2 s reste avec la voix qui l'entoure. Les
  morceaux d'une fraction de seconde faisaient inventer des phrases au modèle.
- **Modèle Cohere Transcribe** par défaut pour une langue imposée : français plus juste,
  ponctuation, sigles et mots anglais mieux reconnus (« LLM », « on-prem », « MCP »).
  ≈ 1,7 Go à télécharger. `model = "canary"` garde l'ancien modèle, plus léger.
- Les fins de phrase ne sont plus coupées : 0,5 s de silence est ajoutée autour de chaque
  passage.
- **Relecture par un LLM local** (facultative, `review = 1` ou `--review`) : corrige le
  jargon à l'aide de `glossaire.txt` ; la transcription brute reste dans
  `<note>.brut.md`. Nouvelle commande `meeting-rec review <note.md>`.
- 8 cœurs par défaut (au lieu de 4) quand la machine les a.

## 0.1.0 — 2026-12-02

Première version : enregistrement micro + son de l'ordinateur, transcription locale,
participants séparés, note Markdown.
