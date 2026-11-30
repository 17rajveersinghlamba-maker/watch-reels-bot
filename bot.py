name: Post Watch Reel Now

on:
  workflow_dispatch:
    inputs:
      episode_pick:
        description: "Force a script 1-6 (leave blank = next in order)"
        required: false
        default: ""
        type: string
      voice_file:
        description: "Optional path to your own voice recording in the repo"
        required: false
        default: ""
        type: string
      dry_run:
        description: "Render only, don't post"
        required: false
        default: false
        type: boolean

permissions:
  contents: write

jobs:
  build:
    runs-on: ubuntu-latest
    timeout-minutes: 30
    steps:
      - name: Checkout repository
        uses: actions/checkout@v4

      - name: Set up Python 3.11
        uses: actions/setup-python@v5
        with:
          python-version: "3.11"

      - name: Install FFmpeg, fonts, and Python packages
        run: |
          sudo apt-get update
          sudo apt-get install -y ffmpeg fonts-dejavu-core
          sudo apt-get install -y fonts-montserrat || true
          pip install edge-tts requests pillow numpy

      - name: Run bot
        env:
          IG_USER_ID: ${{ secrets.IG_USER_ID }}
          IG_TOKEN: ${{ secrets.IG_TOKEN }}
          EPISODE_PICK: ${{ inputs.episode_pick }}
          VOICE_FILE: ${{ inputs.voice_file }}
          DRY_RUN: ${{ inputs.dry_run && '1' || '' }}
        run: python -u bot.py

      - name: Upload render (for checking)
        if: always()
        uses: actions/upload-artifact@v4
        with:
          name: reel
          path: reel.mp4
          if-no-files-found: ignore

      - name: Save episode counter
        if: success() && inputs.dry_run != true
        run: |
          git config user.name "github-actions"
          git config user.email "actions@users.noreply.github.com"
          git add episode_state.json
          git commit -m "Episode counter" || echo "nothing to commit"
          git push
