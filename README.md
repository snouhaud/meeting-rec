# meeting-rec

Enregistre une réunion (ton micro + le son de l'ordinateur), la transcrit **en local**,
sépare les participants, et produit une note Markdown prête pour Obsidian ou pour un
compte rendu.

```
[00:00:00] **Participant 1:** Bonjour à tous, on fait le point sur le projet.
[00:00:07] **Moi:** Oui, j'ai avancé sur la reprise des données.
[00:00:15] **Participant 2:** Parfait, il reste la validation côté client.
```

- **Rien ne sort de ta machine** : pas de service en ligne, pas de compte. Seuls les
  modèles (≈ 200 Mo) sont téléchargés une fois depuis les publications de
  [sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx).
- **Rapide sur un simple processeur** : environ 10 min de traitement pour 1 h de réunion
  sur un MacBook Air M1 (estimation d'après des tests de 1 à 2 min).
- **Français imposé** par défaut (modèle NVIDIA Canary 180M flash) : pas de passage
  intempestif à l'anglais. Aussi `en`, `es`, `de`, ou `auto` (Parakeet v3, plus rapide).
- **Participants séparés** (Participant 1, 2…) sur le son de l'ordinateur ; ce que dit
  ton micro est noté « Moi ». Les empreintes vocales restent en mémoire, jamais enregistrées.
- **Écho retiré** : ce que ton micro capte des haut-parleurs n'est pas répété sous « Moi ».
- Fonctionne avec n'importe quel outil de visio (Teams, Meet, Zoom…), dans le navigateur
  ou en application.

## Installation

Il faut [uv](https://docs.astral.sh/uv/getting-started/installation/) (gestionnaire Python).

| Système | Commande |
|---|---|
| Linux, macOS | `curl -LsSf https://astral.sh/uv/install.sh \| sh` |
| Windows (PowerShell) | `powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 \| iex"` |

Puis, sur tous les systèmes :

```bash
uv tool install git+https://github.com/snouhaud/meeting-rec
meeting-rec setup      # télécharge les modèles (≈ 200 Mo, une seule fois)
meeting-rec doctor     # vérifie micro, son de l'ordinateur et modèles
```

Mise à jour : `uv tool upgrade meeting-rec`. Désinstallation : `uv tool uninstall meeting-rec`.

### Selon le système

- **Linux** (PipeWire ou PulseAudio) : il faut `parecord` (paquet `libpulse` ou
  `pulseaudio-utils`). Le son enregistré est celui de la **sortie par défaut** : dans
  l'outil de visio, choisir le haut-parleur « Par défaut ». `meeting-rec` prévient au
  démarrage si une application joue ailleurs.
  Sous [Omarchy](https://omarchy.org), le plugin
  [omarchy-meeting-rec](https://github.com/snouhaud/omarchy-meeting-rec) ajoute un bouton
  dans la barre.
- **Windows** : rien d'autre à installer. Le son de l'ordinateur est capté sur la sortie
  par défaut (WASAPI loopback).
- **macOS** *(expérimental)* : le micro fonctionne directement (autoriser le terminal dans
  Réglages > Confidentialité > Micro). Pour le son des participants, il faut l'outil
  [audiotee](https://github.com/makeusabrew/audiotee) (macOS 14.2 ou plus, outils Xcode) :
  `meeting-rec setup --audiotee`, puis autoriser l'enregistrement audio du système à la
  première utilisation. Sans lui, seul le micro est enregistré. Autre solution : enregistrer
  avec Audio Hijack (micro à gauche, application à droite) puis `meeting-rec process`.

## Utilisation

```bash
meeting-rec start "Point projet X"   # enregistre…
# … Ctrl+C dans ce terminal, ou depuis un autre :
meeting-rec stop

meeting-rec process reunion.wav "Point projet X"   # transcrit un fichier existant
meeting-rec status                                  # repos, enregistrement, transcription
```

Fichier stéréo : micro à gauche, participants à droite (comme Audio Hijack, tapeback ou
`meeting-rec` lui-même). Fichier mono : tout le monde est séparé en Participant 1, 2…
Formats WAV, FLAC, OGG, MP3 ; les autres (m4a, mp4…) si ffmpeg est installé.

Options de `start`, `process`, `setup` : `--language fr|en|es|de|auto`,
`--speakers 3` (nombre de participants s'il est connu : meilleure séparation),
`--no-diarize`.

## Réglages

`meeting-rec config` crée et affiche les fichiers de réglages :

- `config.toml` : dossier de sortie (`vault`), langue, séparation, noms affichés… Chaque
  réglage peut aussi être une variable d'environnement `MEETING_REC_<CLE>`
  (ex. `MEETING_REC_LANGUAGE=en`).
- `corrections.txt` : corrections appliquées aux transcriptions, une par ligne,
  `mal reconnu => correct` (utile pour les noms de clients, de produits, le jargon).

Par défaut, les notes vont dans `~/Documents/meeting-rec/meetings/` et l'audio dans
`~/Documents/meeting-rec/attachments/audio/`. Pour écrire dans un coffre Obsidian :
`vault = "~/Documents/Obsidian/MonCoffre"` dans `config.toml`.

## Bonnes pratiques

- **Prévenir les participants** avant d'enregistrer.
- **Supprimer les enregistrements** une fois le compte rendu rédigé
  (`keep_audio = 0` pour ne pas les conserver du tout).
- Un **casque** donne une transcription plus propre (pas d'écho des haut-parleurs).

## Pour les interfaces (plugin, barre des menus…)

`meeting-rec status --json` et le fichier `state.json` (dossier d'état, voir
`meeting-rec config`) décrivent l'activité : `state` (`idle`, `recording`,
`transcribing`, `error`), `name`, `started_at`, `stage`, `progress` (0 à 100),
`last_note`, `error`, `warnings`, `models_missing`. `meeting-rec stop` fonctionne depuis
n'importe quel processus.

## Limites

- Les noms propres sont approximatifs (d'où `corrections.txt`).
- Un mot court peut être inventé sur un bruit (« Merci. »).
- Plusieurs personnes dans la même pièce que toi sont toutes notées « Moi ».

## Licence

MIT. Modèles : voir leurs licences respectives (NVIDIA Canary et Parakeet : CC-BY-4.0 ;
pyannote segmentation : MIT ; TitaNet : CC-BY-4.0 ; Silero VAD : MIT).
