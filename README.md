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
  modèles (≈ 1,9 Go) sont téléchargés une fois depuis les publications de
  [sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx).
- **Sur un simple processeur** : environ 15 min de traitement pour 1 h de réunion sur un
  MacBook Pro M1 Max (8 cœurs), dont la moitié pour séparer les participants.
- **Français imposé** par défaut (modèle Cohere Transcribe, ponctuation comprise) : pas de
  passage intempestif à l'anglais. Aussi `en`, `es`, `de`, ou `auto` (Parakeet v3, plus
  rapide). `model = "canary"` pour un modèle bien plus léger (≈ 150 Mo) mais moins précis.
- **Participants séparés** (Participant 1, 2…, dans l'ordre où ils prennent la parole) sur
  le son de l'ordinateur ; ce que dit ton micro est noté « Moi ». Les empreintes vocales
  restent en mémoire, jamais enregistrées.
- **Jargon corrigé** (facultatif) par un LLM qui tourne sur ta machine (llama.cpp,
  Ollama…), à l'aide d'un glossaire : « clique sens » devient « Qlik Sense ».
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
meeting-rec setup      # télécharge les modèles (≈ 1,9 Go, une seule fois)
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
meeting-rec list                                    # derniers enregistrements et leurs notes
meeting-rec retranscribe enregistrement.wav         # refait la transcription (nouveaux réglages)
meeting-rec review note.md                          # relit une note avec le LLM local
meeting-rec status                                  # repos, enregistrement, transcription
```

Fichier stéréo : micro à gauche, participants à droite (comme Audio Hijack, tapeback ou
`meeting-rec` lui-même). Fichier mono : tout le monde est séparé en Participant 1, 2…
Formats WAV, FLAC, OGG, MP3 ; les autres (m4a, mp4…) si ffmpeg est installé.

`retranscribe` remplace la note de l'enregistrement au même endroit (les liens Obsidian
restent valides) et garde la version précédente dans `<note>.ancien.md`. Comme `start`,
il publie son avancement dans `state.json` ; `--notify` prévient à la fin.

Options de `start`, `process`, `retranscribe`, `setup` : `--language fr|en|es|de|auto`,
`--model cohere|canary`, `--speakers 3` (nombre de participants s'il est connu),
`--no-diarize`, `--review` / `--no-review`.

## Réglages

`meeting-rec config` crée et affiche les fichiers de réglages :

- `config.toml` : dossier de sortie (`vault`), langue, séparation, noms affichés… Chaque
  réglage peut aussi être une variable d'environnement `MEETING_REC_<CLE>`
  (ex. `MEETING_REC_LANGUAGE=en`).
- `corrections.txt` : corrections appliquées aux transcriptions, une par ligne,
  `mal reconnu => correct` (utile pour les noms de clients, de produits, le jargon).
- `glossaire.txt` : termes écrits correctement (produits, clients, sigles, mots anglais du
  métier), un par ligne, pour la relecture.

Trop ou trop peu de participants ? `diarize_threshold` (0,5 par défaut) : plus haut, plus
de voix distinctes ; plus bas, davantage de voix réunies. Ou `--speakers N` si le nombre
est connu.

### Relecture par un LLM local

Avec `review = 1` (ou `--review`), la note est relue par un LLM local qui corrige
seulement les mots mal reconnus, à l'aide de `glossaire.txt`. Il faut un serveur
compatible OpenAI, par défaut `review_url = "http://127.0.0.1:8080/v1"` (llama.cpp
`llama-server` ; Ollama : `http://127.0.0.1:11434/v1`). Un tour trop réécrit est ignoré,
et la transcription d'origine reste à côté dans `<note>.brut.md`, liée depuis la note. Si
le serveur ne répond pas, la note est écrite sans relecture : `meeting-rec review
<note.md>` la relira plus tard.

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
`last_note`, `error`, `warnings`, `models_missing`, `version`. `meeting-rec stop`
fonctionne depuis n'importe quel processus.

`meeting-rec list --json` donne les derniers enregistrements, du plus récent au plus
ancien : `audio` (chemin absolu), `name`, `started_at`, `duration` (secondes, ou `null`),
`note` (chemin, ou `null`). `meeting-rec retranscribe <audio>` les retraite.

## Limites

- Les noms propres sont approximatifs (d'où `glossaire.txt` et `corrections.txt`).
- Les courtes interventions (« oui », « d'accord ») au milieu de la parole d'un autre
  lui sont attribuées : les découper ferait inventer du texte au modèle.
- Un mot court peut être inventé sur un bruit (« Merci. »).
- Plusieurs personnes dans la même pièce que toi sont toutes notées « Moi ».

## Licence

MIT. Modèles : voir leurs licences respectives (Cohere Transcribe : Apache-2.0 ; NVIDIA
Canary et Parakeet : CC-BY-4.0 ; pyannote segmentation : MIT ; TitaNet : CC-BY-4.0 ;
WeSpeaker ResNet34 : CC-BY-4.0 ; Silero VAD : MIT).
