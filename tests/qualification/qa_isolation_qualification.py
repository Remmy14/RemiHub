"""Exercise the QA boundary using only the disposable Auth Emulator and database."""
import argparse
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
import time
import urllib.request
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))


def main():
    from backend.config import load_config, resolve_database_config_path
    from backend.core.qa_isolation import validate_qa_runtime
    config = load_config(resolve_database_config_path(ROOT / "config/config.ini"))["Database"]
    validate_qa_runtime(config)
    if (os.environ.get("FIREBASE_EXPECTED_PROJECT_ID") != "demo-remihub-qa-poc"
            or os.environ.get("REMIHUB_ALLOW_AUTH_EMULATOR") != "1"
            or config.get("database") != "remihub_qa_poc"):
        raise RuntimeError("Qualification requires the disposable POC environment")
    parser = argparse.ArgumentParser()
    parser.add_argument("--browser-path", type=Path, required=True)
    parser.add_argument("--evidence-dir", type=Path, required=True)
    parser.add_argument("--port", type=int, default=18082)
    parser.add_argument("--agent-qualifier", type=Path)
    parser.add_argument("--agent-python", type=Path)
    parser.add_argument("--reviewer-python", type=Path)
    args = parser.parse_args()
    if not 18000 <= args.port <= 18999:
        raise RuntimeError("Use an isolated qualification port")
    evidence = args.evidence_dir.resolve()
    evidence.mkdir(parents=True, exist_ok=True)
    from firebase_admin import auth
    from backend.core.firebase_auth import _get_firebase_app
    from backend.database.database import get_db_conn, put_db_conn
    firebase = _get_firebase_app()
    email = "qualification-" + uuid4().hex + "@example.invalid"
    password = secrets.token_urlsafe(32)
    user = auth.create_user(email=email, password=password, email_verified=True, app=firebase)
    conn = get_db_conn()
    try:
        with conn.cursor() as cur:
            cur.execute("""INSERT INTO public.remihub_users
                (firebase_uid,email,display_name,role,is_active) VALUES (%s,%s,%s,'member',true) RETURNING id""",
                (user.uid, email, "QA qualification"))
            user_id = cur.fetchone()[0]
            cur.execute("INSERT INTO public.remihub_user_modules(user_id,module_key) VALUES (%s,'fitness'),(%s,'weightlifting')", (user_id, user_id))
        conn.commit()
    finally:
        put_db_conn(conn)
    env = dict(os.environ)
    env["PLAYWRIGHT_BROWSERS_PATH"] = str(args.browser_path.resolve(strict=True))
    portal = f"http://127.0.0.1:{args.port}"
    process = subprocess.Popen([sys.executable, "-m", "uvicorn", "backend.main:app", "--host", "127.0.0.1",
                                "--port", str(args.port)], cwd=ROOT, env=env,
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(120):
            if process.poll() is not None:
                raise RuntimeError("Isolated QA backend exited during startup")
            try:
                with urllib.request.urlopen(portal + "/openapi.json", timeout=1) as response:
                    if response.status == 200:
                        break
            except OSError:
                time.sleep(0.5)
        else:
            raise RuntimeError("Isolated QA backend did not become ready")
        try:
            urllib.request.urlopen(portal + "/finance/verification/runs", timeout=2)
        except urllib.error.HTTPError as exc:
            if exc.code != 403 or json.load(exc).get("detail") != "This operation is unavailable in isolated QA":
                raise RuntimeError("QA route boundary did not reject finance verification") from exc
        else:
            raise RuntimeError("QA route boundary allowed finance verification")
        results = []
        for label, width, height in (("desktop", 1440, 1100), ("mobile", 390, 844)):
            browser_env = dict(env, QA_REVIEW_DISPOSABLE="1", QA_REVIEW_URL=portal, QA_REVIEW_EMAIL=email,
                QA_REVIEW_PASSWORD=password,
                QA_REVIEW_ALLOWED_ORIGINS=portal + ",http://127.0.0.1:9099",
                QA_REVIEW_SCREENSHOT=str(evidence / (label + ".png")),
                QA_REVIEW_VIEWPORT_WIDTH=str(width), QA_REVIEW_VIEWPORT_HEIGHT=str(height),
                QA_REVIEW_RECORD_LABEL="Isolated QA " + label)
            run = subprocess.run([sys.executable, str(ROOT / "frontend-web/scripts/qa_emulator_browser_proof.py")],
                                 cwd=ROOT, env=browser_env, capture_output=True, text=True)
            if run.returncode:
                try:
                    failure = json.loads(run.stderr.splitlines()[-1])
                    detail = str(failure.get("stage", "unknown")) + ":" + str(failure.get("failure_type", "unknown"))
                    detail += " " + json.dumps(failure.get("http_failures", []), sort_keys=True)
                except (ValueError, IndexError, AttributeError):
                    detail = "unknown"
                raise RuntimeError("Isolated browser qualification failed: " + label + " " + detail)
            results.append(json.loads(run.stdout))
        if any((args.agent_qualifier, args.agent_python, args.reviewer_python)):
            if not all((args.agent_qualifier, args.agent_python, args.reviewer_python)):
                raise RuntimeError("All trusted browser qualifier paths are required")
            root = ROOT / ".qa-poc" / "agent-browser-evidence"
            root.mkdir(parents=True, exist_ok=True)
            runner_env = {
                "PATH": "/usr/bin:/bin", "HOME": "/nonexistent",
                "REMIHUB_AGENT_QA_REVIEW_DISPOSABLE": "1",
                "REMIHUB_AGENT_QA_REVIEWER_PYTHON": str(args.reviewer_python.absolute()),
                "REMIHUB_AGENT_QA_REVIEWER_BROWSERS": str(args.browser_path.resolve()),
                "QA_REVIEW_URL": portal, "QA_REVIEW_EMAIL": email, "QA_REVIEW_PASSWORD": password,
                "QA_REVIEW_ALLOWED_ORIGINS": portal + ",http://127.0.0.1:9099",
            }
            run = subprocess.run([str(args.agent_python.absolute()), str(args.agent_qualifier.resolve()),
                                  "--app-worktree", str(ROOT), "--artifact-root", str(root)],
                                 env=runner_env, capture_output=True, text=True, timeout=650)
            if run.returncode:
                raise RuntimeError("Trusted Agent browser qualification failed")
            agent_report = json.loads(run.stdout)
            (evidence / "agent-runner-report.json").write_text(json.dumps(agent_report, sort_keys=True, indent=2) + "\n")
        (evidence / "report.json").write_text(json.dumps({"qualification": "isolated QA boundary",
            "finance_route_rejected": True, "results": results}, sort_keys=True, indent=2) + "\n")
    finally:
        process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
        auth.update_user(user.uid, disabled=True, app=firebase)
        conn = get_db_conn()
        try:
            with conn.cursor() as cur:
                cur.execute("UPDATE public.remihub_users SET is_active=false WHERE id=%s", (user_id,))
            conn.commit()
        finally:
            put_db_conn(conn)


if __name__ == "__main__":
    main()
