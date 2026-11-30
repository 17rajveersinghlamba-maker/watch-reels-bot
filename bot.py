def publish_reel_direct(video_path, caption):
    print("[4/4] Uploading Reel to Instagram...", flush=True)

    graph_base = f"https://graph.facebook.com/{GRAPH_VERSION}"

    # Create the Reel upload container
    create_resp = requests.post(
        f"{graph_base}/{IG_USER_ID}/media",
        data={
            "media_type": "REELS",
            "upload_type": "resumable",
            "caption": caption,
            "share_to_feed": "true",
            "access_token": IG_TOKEN,
        },
        timeout=60,
    )

    try:
        create_data = create_resp.json()
    except Exception:
        raise RuntimeError(
            f"Meta returned invalid response: {create_resp.text[:500]}"
        )

    if create_resp.status_code >= 400 or not create_data.get("id"):
        raise RuntimeError(f"Container creation failed: {create_data}")

    creation_id = create_data["id"]
    upload_uri = create_data.get("uri")

    if not upload_uri:
        upload_uri = (
            f"https://rupload.facebook.com/"
            f"ig-api-upload/{GRAPH_VERSION}/{creation_id}"
        )

    file_size = os.path.getsize(video_path)

    # Upload video bytes directly to Meta
    with open(video_path, "rb") as video:
        upload_response = requests.post(
            upload_uri,
            headers={
                "Authorization": f"OAuth {IG_TOKEN}",
                "offset": "0",
                "file_size": str(file_size),
                "Content-Type": "application/octet-stream",
            },
            data=video,
            timeout=300,
        )

    if upload_response.status_code >= 400:
        raise RuntimeError(
            f"Upload failed ({upload_response.status_code}): "
            f"{upload_response.text[:500]}"
        )

    print("Upload complete. Waiting for Instagram processing...", flush=True)

    # Poll processing status
    deadline = time.time() + 300

    while time.time() < deadline:
        status_response = requests.get(
            f"{graph_base}/{creation_id}",
            params={
                "fields": "status_code,status",
                "access_token": IG_TOKEN,
            },
            timeout=30,
        )

        try:
            status_data = status_response.json()
        except Exception:
            raise RuntimeError(
                f"Status response invalid: {status_response.text[:300]}"
            )

        if status_response.status_code >= 400 or "error" in status_data:
            raise RuntimeError(f"Processing status error: {status_data}")

        status = status_data.get("status_code")
        print(f"Instagram processing: {status}", flush=True)

        if status == "FINISHED":
            break

        if status in ("ERROR", "EXPIRED"):
            raise RuntimeError(f"Instagram processing failed: {status_data}")

        time.sleep(8)
    else:
        raise TimeoutError("Instagram processing timed out after 5 minutes.")

    # Publish the completed Reel
    publish_response = requests.post(
        f"{graph_base}/{IG_USER_ID}/media_publish",
        data={
            "creation_id": creation_id,
            "access_token": IG_TOKEN,
        },
        timeout=60,
    )

    try:
        publish_data = publish_response.json()
    except Exception:
        raise RuntimeError(
            f"Publish response invalid: {publish_response.text[:500]}"
        )

    if publish_response.status_code >= 400 or not publish_data.get("id"):
        raise RuntimeError(f"Publishing failed: {publish_data}")

    print(
        f"SUCCESS! Reel published. ID: {publish_data['id']}",
        flush=True,
    )
