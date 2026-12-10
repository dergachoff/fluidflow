#!/usr/bin/env python3
"""End-to-end verification for Fluidflow Phase 2 PHP + JS Web UI & API."""

from __future__ import annotations

import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

from tests.test_parity import generate_synthetic_clip

NODE_BIN = shutil.which("node") or "node"
OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def http_json(url: str, method: str = "GET", body: dict | bytes | None = None, headers: dict | None = None) -> tuple[int, dict]:
    data = None
    hdrs = dict(headers or {})
    if isinstance(body, dict):
        data = json.dumps(body).encode("utf-8")
        hdrs.setdefault("Content-Type", "application/json")
    elif isinstance(body, bytes):
        data = body
    req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
    with OPENER.open(req, timeout=15) as resp:
        return resp.status, json.loads(resp.read().decode("utf-8"))


def poll_job(base_url: str, job_id: str, target_statuses: tuple[str, ...], timeout_s: float = 45.0) -> dict:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        _, payload = http_json(f"{base_url}/api.php?action=job&id={job_id}")
        job = payload["job"]
        if job["status"] in target_statuses:
            return job
        if job["status"] == "error":
            raise AssertionError(f"Job {job_id} failed: {job.get('error')}")
        time.sleep(0.25)
    raise TimeoutError(f"Job {job_id} did not reach {target_statuses} within {timeout_s}s")


def main() -> int:
    print("1. Linting PHP files and checking app.js syntax...")
    for php_file in sorted((REPO_ROOT / "web").rglob("*.php")):
        subprocess.run(["php", "-l", str(php_file)], check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    subprocess.run([NODE_BIN, "--check", str(REPO_ROOT / "web" / "app.js")], check=True)
    print("   PHP lint & JS syntax OK")

    port = free_port()
    base_url = f"http://127.0.0.1:{port}"
    env = dict(os.environ)
    env["PHP_CLI_SERVER_WORKERS"] = "4"

    srv = subprocess.Popen(
        ["php", "-S", f"127.0.0.1:{port}", "-t", str(REPO_ROOT / "web")],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        env=env,
        start_new_session=True,
    )

    try:
        # Wait for server ready
        for _ in range(40):
            try:
                with OPENER.open(f"{base_url}/", timeout=2) as r:
                    html = r.read().decode("utf-8")
                    assert r.status == 200 and "<title>Fluidflow" in html
                    break
            except Exception:
                time.sleep(0.1)
        else:
            try:
                os.killpg(srv.pid, signal.SIGTERM)
            except Exception:
                pass
            _, err_b = srv.communicate(timeout=3)
            err = err_b.decode("utf-8", errors="replace") if err_b else ""
            raise RuntimeError(f"PHP dev server failed to start: {err}")

        print("2. Checking capabilities endpoint...")
        _, caps_res = http_json(f"{base_url}/api.php?action=capabilities")
        assert caps_res["ok"] is True
        assert caps_res["capabilities"]["ffmpegPath"] == "/usr/bin/ffmpeg"
        assert caps_res["ui"]["allowLocalBrowse"] is True

        with tempfile.TemporaryDirectory(prefix="fluidflow-web-", dir=str(REPO_ROOT)) as tmp_dir:
            clip_path = Path(tmp_dir) / "happywan_web.mp4"
            generate_synthetic_clip(clip_path)
            raw_bytes = clip_path.read_bytes()

            print("3. Testing chunked drag-and-drop upload...")
            _, init_res = http_json(
                f"{base_url}/api.php?action=upload_init",
                method="POST",
                body={"fileName": "happywan_web.mp4", "fileSize": len(raw_bytes)},
            )
            upload_id = init_res["uploadId"]
            chunk_sz = 32768
            offset = 0
            while offset < len(raw_bytes):
                chunk = raw_bytes[offset : offset + chunk_sz]
                _, ch_res = http_json(
                    f"{base_url}/api.php?action=upload_chunk&uploadId={upload_id}&offset={offset}",
                    method="POST",
                    body=chunk,
                )
                assert ch_res["received"] == len(chunk)
                offset += len(chunk)

            _, comp_res = http_json(
                f"{base_url}/api.php?action=upload_complete",
                method="POST",
                body={"uploadId": upload_id},
            )
            job_id = comp_res["job"]["id"]
            job = poll_job(base_url, job_id, ("ready",))
            assert job["analysis"]["totalHitches"] == 5
            assert job["analysis"]["targets"] == [3, 7, 11, 15, 19, 23]
            print(f"   Upload + analyze OK ({job_id})")

            print("4. Testing synchronous recompute overrides...")
            _, rec1 = http_json(
                f"{base_url}/api.php?action=recompute",
                method="POST",
                body={
                    "jobId": job_id,
                    "detectionOptions": job["detectionOptions"],
                    "overrides": {"disabledShotIds": [0], "disabledFrameIndices": []},
                },
            )
            assert rec1["job"]["analysis"]["targets"] == []

            _, rec2 = http_json(
                f"{base_url}/api.php?action=recompute",
                method="POST",
                body={
                    "jobId": job_id,
                    "detectionOptions": job["detectionOptions"],
                    "overrides": {"disabledShotIds": [], "disabledFrameIndices": []},
                },
            )
            assert rec2["job"]["analysis"]["targets"] == [3, 7, 11, 15, 19, 23]
            print("   Recompute OK")

            print("5. Testing background render + verification...")
            http_json(
                f"{base_url}/api.php?action=render",
                method="POST",
                body={
                    "jobId": job_id,
                    "exportOptions": {
                        "engine": "auto",
                        "codec": "auto",
                        "quality": "auto",
                        "preserve10Bit": True,
                        "audioMode": "passthrough",
                        "suffix": "_flow",
                    },
                },
            )
            done_job = poll_job(base_url, job_id, ("done",))
            verif = done_job["verification"]
            assert verif["hitchesBefore"] == 5 and verif["hitchesAfter"] == 0
            assert verif["jitterAfter"] < verif["jitterBefore"]
            out_path = Path(verif["outputPath"])
            assert out_path.is_file()
            print(f"   Render OK: hitches 5 -> 0, jitter {verif['jitterBefore']:.3f} -> {verif['jitterAfter']:.3f}")

            print("6. Testing media.php HTTP 206 Range streaming & download...")
            for variant in ("source", "output"):
                req = urllib.request.Request(
                    f"{base_url}/media.php?jobId={job_id}&variant={variant}",
                    headers={"Range": "bytes=0-1023"},
                )
                with OPENER.open(req, timeout=10) as resp:
                    assert resp.status == 206, f"Expected 206, got {resp.status}"
                    assert resp.headers.get("Accept-Ranges") == "bytes"
                    assert resp.headers.get("Content-Range", "").startswith("bytes 0-1023/")
                    data = resp.read()
                    assert len(data) == 1024

            dl_req = urllib.request.Request(f"{base_url}/media.php?jobId={job_id}&variant=output&download=1")
            with OPENER.open(dl_req, timeout=10) as resp:
                assert resp.status == 200
                assert "attachment;" in (resp.headers.get("Content-Disposition") or "")
            print("   Range streaming & download OK")

            print("7. Testing local browse + add_local + cleanup...")
            _, browse_res = http_json(f"{base_url}/api.php?action=browse&dir={tmp_dir}")
            assert any(f["name"] == "happywan_web.mp4" for f in browse_res["files"])

            _, add_res = http_json(
                f"{base_url}/api.php?action=add_local",
                method="POST",
                body={"paths": [str(clip_path)]},
            )
            local_job_id = add_res["jobs"][0]["id"]
            local_job = poll_job(base_url, local_job_id, ("ready",))
            assert local_job["analysis"]["totalHitches"] == 5

            uploaded_src = Path(job["path"])
            http_json(f"{base_url}/api.php?action=remove", method="POST", body={"jobId": job_id})
            http_json(f"{base_url}/api.php?action=remove", method="POST", body={"jobId": local_job_id})
            assert not uploaded_src.exists(), "Uploaded source should be deleted on remove"
            assert not out_path.exists(), "Managed upload output should be deleted on remove"
            assert clip_path.is_file(), "Local source outside data/ must NOT be deleted"
            print("   Browse, add_local & remove cleanup OK")

    finally:
        try:
            os.killpg(srv.pid, signal.SIGTERM)
        except Exception:
            srv.terminate()
        try:
            srv.wait(timeout=5)
        except Exception:
            try:
                os.killpg(srv.pid, signal.SIGKILL)
            except Exception:
                srv.kill()

    print("\nALL PHASE 2 WEB API & STREAMING TESTS PASSED!")
    return 0


if __name__ == "__main__":
    sys.exit(main())
