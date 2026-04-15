import os
import re
import json
import shutil
import subprocess
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from flask import Flask, request, Response, jsonify
import ipaddress

app = Flask(__name__)

# ============================================
# CONFIGURATION
# ============================================

PORT = int(os.environ.get("PORT", 3000))
WHITELIST_ENABLED = os.environ.get("WHITELIST_ENABLED", "true").lower() != "false"
IP_WHITELIST = (
    [ip.strip() for ip in os.environ["IP_WHITELIST"].split(",")]
    if "IP_WHITELIST" in os.environ
    else ["127.0.0.1", "::1", "localhost"]
)

BASE_DIR = Path(__file__).parent
WINDOWS_DIR = BASE_DIR / "windows"
TEMP_DIR = BASE_DIR / "temp"

TEMP_DIR.mkdir(parents=True, exist_ok=True)


# ============================================
# IP WHITELIST MIDDLEWARE
# ============================================

def is_ip_in_cidr(ip_str, cidr):
    try:
        return ipaddress.ip_address(ip_str) in ipaddress.ip_network(cidr, strict=False)
    except ValueError:
        return False


def get_client_ip():
    forwarded_for = request.headers.get("X-Forwarded-For")
    if forwarded_for:
        return forwarded_for.split(",")[0].strip()
    real_ip = request.headers.get("X-Real-IP")
    if real_ip:
        return real_ip
    return request.remote_addr or ""


@app.before_request
def check_whitelist():
    if not WHITELIST_ENABLED:
        return

    client_ip = get_client_ip()
    normalized_ip = "127.0.0.1" if client_ip in ("::ffff:127.0.0.1",) else client_ip

    allowed = False
    for ip in IP_WHITELIST:
        if "/" in ip:
            if is_ip_in_cidr(normalized_ip, ip):
                allowed = True
                break
        elif normalized_ip in (ip, f"::ffff:{ip}"):
            allowed = True
            break

    if not allowed:
        print(f"[BLOCKED] IP {normalized_ip} not in whitelist")
        return jsonify({
            "error": "Access denied",
            "message": "Your IP is not whitelisted",
            "ip": normalized_ip
        }), 403


# ============================================
# FILE DISCOVERY
# ============================================

def find_windows_installer(arch="x64"):
    if not WINDOWS_DIR.exists():
        return {"path": None, "filename": None, "version": None, "arch": None, "available": {"x64": False, "arm64": False}}

    files = [f for f in WINDOWS_DIR.iterdir() if f.suffix == ".exe"]
    has_x64 = any("x64" in f.name for f in files)
    has_arm64 = any("arm64" in f.name for f in files)
    available = {"x64": has_x64, "arm64": has_arm64}

    arch_pattern = "arm64" if arch == "arm64" else "x64"
    pattern = re.compile(r"areepp.*windows.*\.exe$", re.IGNORECASE)

    match = next((f for f in files if arch_pattern in f.name and pattern.search(f.name)), None)
    if match:
        m = re.search(r"(\d+\.\d+\.\d+)", match.name)
        return {"path": match, "filename": match.name, "version": m.group(1) if m else None, "arch": arch_pattern, "available": available}

    fallback = next((f for f in files if pattern.search(f.name)), None)
    if fallback:
        m = re.search(r"(\d+\.\d+\.\d+)", fallback.name)
        detected_arch = "arm64" if "arm64" in fallback.name else "x64"
        return {"path": fallback, "filename": fallback.name, "version": m.group(1) if m else None, "arch": detected_arch, "available": available}

    if files:
        return {"path": files[0], "filename": files[0].name, "version": None, "arch": None, "available": available}

    return {"path": None, "filename": None, "version": None, "arch": None, "available": available}


# ============================================
# HELPER FUNCTIONS
# ============================================

def run_command(cmd):
    print(f"[CMD] {cmd}")
    result = subprocess.run(cmd, shell=True, capture_output=True, text=True)
    if result.returncode != 0:
        raise RuntimeError(result.stderr or f"Command failed: {cmd}")
    return result.stdout


def cleanup(session_id):
    session_dir = TEMP_DIR / session_id
    if session_dir.exists():
        try:
            shutil.rmtree(session_dir)
            print(f"[CLEANUP] Removed {session_dir}")
        except Exception as e:
            print(f"[CLEANUP ERROR] {e}")


def send_file_response(file_path, filename, content_type="application/octet-stream"):
    file_size = file_path.stat().st_size

    def generate():
        with open(file_path, "rb") as f:
            while chunk := f.read(65536):
                yield chunk

    response = Response(generate(), status=200, mimetype=content_type)
    response.headers["Content-Disposition"] = f'attachment; filename="{filename}"'
    response.headers["Content-Length"] = file_size
    return response


# ============================================
# ENDPOINTS
# ============================================

@app.route("/download")
def download_windows():
    session_id = str(uuid.uuid4())
    session_dir = TEMP_DIR / session_id
    start_time = __import__("time").time()

    print(f"\n========== Windows Download Request: {session_id} ==========")

    try:
        arch = "arm64" if request.args.get("arch") == "arm64" else "x64"
        windows_info = find_windows_installer(arch)

        if not windows_info["path"]:
            return jsonify({
                "error": "Service not configured",
                "message": f"No Windows installer found for {arch} in windows/ folder",
                "available": windows_info["available"],
            }), 503

        params = {
            "utm_source": request.args.get("utm_source", ""),
            "utm_medium": request.args.get("utm_medium", ""),
            "utm_campaign": request.args.get("utm_campaign", ""),
        }

        output_filename = (
            f"areepp-{windows_info['version']}-windows-{arch}-installer.exe"
            if windows_info["version"]
            else f"areepp-windows-{arch}-installer.exe"
        )

        print(f"[ARCH] {arch} (available: x64={windows_info['available']['x64']}, arm64={windows_info['available']['arm64']})")
        print(f"[PARAMS] utm_source={params['utm_source']}, utm_medium={params['utm_medium']}")
        print(f"[SOURCE] {windows_info['filename']}" + (f" (v{windows_info['version']})" if windows_info.get('version') else ""))

        session_dir.mkdir(parents=True, exist_ok=True)

        # Step 1: referrer_config.json
        config_json = {
            "utm_source": params["utm_source"],
            "utm_medium": params["utm_medium"],
            "utm_campaign": params["utm_campaign"],
            "generated_at": datetime.now(timezone.utc).isoformat(),
        }
        config_path = session_dir / "referrer_config.json"
        config_path.write_text(json.dumps(config_json, indent=2))
        print("[STEP 1] Created referrer_config.json")

        # Step 2: setup.cmd
        install_script = f"""@echo off
cd /d "%~dp0"
echo Saving referral data...
reg delete "HKCU\\Software\\Areepp" /f >nul 2>&1
reg add "HKCU\\Software\\Areepp" /v utm_source /t REG_SZ /d "{params['utm_source']}" /f >nul 2>&1
reg add "HKCU\\Software\\Areepp" /v utm_medium /t REG_SZ /d "{params['utm_medium']}" /f >nul 2>&1
reg add "HKCU\\Software\\Areepp" /v utm_campaign /t REG_SZ /d "{params['utm_campaign']}" /f >nul 2>&1
echo Installing Areepp ...
start /wait "" "{windows_info['filename']}"
echo Done.
"""
        script_path = session_dir / "setup.cmd"
        script_path.write_text(install_script)
        print("[STEP 2] Created setup.cmd")

        # Step 3: Copy installer
        installer_dest = session_dir / windows_info["filename"]
        shutil.copy2(windows_info["path"], installer_dest)
        print("[STEP 3] Copied installer")

        # Step 4: Create 7z archive
        archive_path = session_dir / "archive.7z"
        run_command(
            f'cd "{session_dir}" && 7z a -t7z -mx=5 "{archive_path}" '
            f'"{windows_info["filename"]}" referrer_config.json setup.cmd'
        )
        print("[STEP 4] Created 7z archive")

        # Step 5: Create SFX
        sfx_config = """;!@Install@!UTF-8!
Title="Areepp Installer"
RunProgram="setup.cmd"
;!@InstallEnd@!"""
        sfx_config_path = session_dir / "config.txt"
        sfx_config_path.write_text(sfx_config)

        sfx_module = BASE_DIR / "tools" / "7zSD.sfx"
        output_path = session_dir / output_filename
        run_command(f'cat "{sfx_module}" "{sfx_config_path}" "{archive_path}" > "{output_path}"')
        print("[STEP 5] Created self-extracting EXE")

        response = send_file_response(output_path, output_filename)
        duration = __import__("time").time() - start_time
        print(f"\n[DONE] Windows SFX installer sent in {duration:.2f}s")

        threading.Thread(target=cleanup, args=(session_id,), daemon=True).start()

        return response

    except Exception as e:
        print(f"\n[FATAL ERROR] {e}")
        cleanup(session_id)
        return jsonify({"error": "Failed to generate Windows bundle", "message": str(e), "sessionId": session_id}), 500


# ============================================
# STARTUP
# ============================================

if __name__ == "__main__":
    print("=========================================")
    print("  APK Signing Service v1.4.0 (Python)")
    print("=========================================")
    print(f"  Port: {PORT}")
    print("=========================================")
    print("\n  Ready for requests...\n")

    app.run(host="0.0.0.0", port=PORT)