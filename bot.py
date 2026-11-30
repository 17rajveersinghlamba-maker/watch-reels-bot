def check_dependencies():
    """
    Validate external programs and required configuration.
    Correct version flags are used for each executable.
    """

    checks = {
        "ffmpeg": ["-version"],
        "ffprobe": ["-version"],
        "yt-dlp": ["--version"],
    }

    for executable, version_args in checks.items():
        try:
            result = subprocess.run(
                [executable, *version_args],
                capture_output=True,
                text=True,
                timeout=30,
            )

            if result.returncode != 0:
                details = (
                    result.stderr.strip()
                    or result.stdout.strip()
                    or "Unknown error"
                )

                raise RuntimeError(details)

            output = (
                result.stdout.strip()
                or result.stderr.strip()
                or "Version detected"
            )

            first_line = output.splitlines()[0]

            log.info("Dependency OK: %s | %s", executable, first_line)

        except FileNotFoundError:
            raise RuntimeError(
                f"DEPENDENCY MISSING: {executable} is not installed "
                "or is not available in PATH."
            )

        except subprocess.TimeoutExpired:
            raise RuntimeError(
                f"DEPENDENCY TIMEOUT: {executable} failed its version check."
            )

        except Exception as exc:
            raise RuntimeError(
                f"DEPENDENCY ERROR: {executable}: {exc}"
            ) from exc

    # Validate Gemini configuration
    if not GEMINI_KEY:
        raise RuntimeError(
            "CONFIGURATION ERROR: GEMINI_KEY secret is missing."
        )

    # Validate creator channels
    if not CHANNEL_IDS:
        raise RuntimeError(
            "CONFIGURATION ERROR: CREATOR_CHANNEL_IDS is empty. "
            "Add your YouTube channel IDs in GitHub repository Variables."
        )

    log.info("Gemini configuration OK.")
    log.info("Creator channels configured: %d", len(CHANNEL_IDS))
    log.info("All dependency checks passed.")
