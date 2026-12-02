#!/usr/bin/env bash
# Mano-P local deployment setup — idempotent, non-destructive.
# Safe to re-run: existing installs are detected and left alone.
set -euo pipefail

PROJECT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
MODEL_REPO="Mininglamp-2718/Mano-CUA-4B-Thinking-1.1-MLX-8bit"
MODEL_DIR="$PROJECT/Model/$MODEL_REPO"
VENV_DIR="$PROJECT/venv"
TESSDATA_DIR="$PROJECT/tessdata"

say()  { printf '\033[1;36m==>\033[0m %s\n' "$*"; }
warn() { printf '\033[1;33m[warn]\033[0m %s\n' "$*"; }
die()  { printf '\033[1;31m[fail]\033[0m %s\n' "$*" >&2; exit 1; }

# 1. CLI ---------------------------------------------------------------------
if command -v mano-cua >/dev/null 2>&1; then
  say "mano-cua already installed: $(command -v mano-cua)"
else
  say "Installing mano-cua via Homebrew..."
  brew tap Mininglamp-AI/tap
  brew trust --formula Mininglamp-AI/tap/mano-cua || warn "brew trust may be needed"
  brew install mano-cua
fi

# 2. OCR engine + Chinese language pack ---------------------------------------
if command -v tesseract >/dev/null 2>&1; then
  say "tesseract already installed"
else
  say "Installing tesseract..."
  brew install tesseract
fi

mkdir -p "$TESSDATA_DIR"
for lang in chi_sim eng; do
  if [ -f "$TESSDATA_DIR/$lang.traineddata" ]; then
    say "tessdata $lang present"
  else
    say "Downloading tessdata $lang..."
    curl -sSL -o "$TESSDATA_DIR/$lang.traineddata" \
      "https://github.com/tesseract-ocr/tessdata_fast/raw/main/$lang.traineddata"
  fi
done

# 3. Inference SDK (mlx-vlm + torch + cider) ---------------------------------
if [ -x "$VENV_DIR/bin/python3" ]; then
  say "venv present at $VENV_DIR"
else
  say "Installing inference SDK into $VENV_DIR ..."
  mano-cua install-sdk
  if [ -d "$HOME/.mano/venv" ] && [ ! -d "$VENV_DIR" ]; then
    warn "install-sdk created ~/.mano/venv; moving it into the project directory"
    mv "$HOME/.mano/venv" "$VENV_DIR"
    # venv scripts carry absolute paths — repoint them.
    grep -rl "$HOME/.mano/venv" "$VENV_DIR/bin" 2>/dev/null | while read -r f; do
      sed -i '' "s|$HOME/.mano/venv|$VENV_DIR|g" "$f"
    done
  fi
fi
mano-cua config --set python-path "$VENV_DIR/bin/python3"

# 4. Model weights -----------------------------------------------------------
if [ -d "$MODEL_DIR" ]; then
  say "model already present: $MODEL_DIR"
else
  say "Downloading model $MODEL_REPO (this pulls ~4.8 GB)..."
  mkdir -p "$MODEL_DIR"
  HF_ENDPOINT="${HF_ENDPOINT:-https://hf-mirror.com}" \
    "$VENV_DIR/bin/hf" download "$MODEL_REPO" --local-dir "$MODEL_DIR"
fi
mano-cua config --set default-model-path "$MODEL_DIR"

# 5. Frontends ---------------------------------------------------------------
HERMES_PLUGIN="$HOME/Documents/Coding/hermes/plugins/mano-p"
if [ -d "$HERMES_PLUGIN" ]; then
  say "Hermes plugin present — ensuring it is enabled"
  hermes plugins enable mano-p || warn "could not enable hermes plugin automatically"
else
  warn "Hermes plugin not found at $HERMES_PLUGIN (install separately)"
fi
if [ -f "$HOME/.claude/skills/mano-cua/SKILL.md" ]; then
  say "Claude Code skill present"
else
  warn "Claude Code skill missing at ~/.claude/skills/mano-cua/SKILL.md"
fi

# 6. Verify ------------------------------------------------------------------
say "Running doctor..."
python3 "$PROJECT/doctor.py" || warn "doctor reported problems (see above)"

cat <<'EOF'

Next steps
----------
1. Grant permissions to the terminal app that runs Hermes / Claude Code:
     System Settings -> Privacy & Security -> Screen Recording  -> <your terminal>
     System Settings -> Privacy & Security -> Accessibility     -> <your terminal>
   Screen Recording changes only take effect after restarting that app.
2. Smoke test:
     mano-cua run "click the File menu, click New Note, then type hello" \
       --local --app "Notes" --minimize --max-steps 20
3. Drive it from an agent:
     Claude Code : "用 mano 在备忘录里新建一条笔记..."
     Hermes      : hermes -t mano_p -z "用 mano 工具在备忘录新建一条笔记..."
EOF
