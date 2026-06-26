Mengwei formal release layout

Folder map:

1. software-brain-server
   Upload this folder to the future server.
   This is the software brain: license API, version policy, admin console backend, and remote client authorization.
   It contains matrix-backend.exe, Start-Software-Brain.cmd, .env.example, docs, data/logs/runtime/backups folders.
   Edit .env before running. Do not expose admin without HTTPS, reverse proxy, strong secrets, and backups.

2. admin-console
   Admin management boundary and runbook.
   The real admin console runs inside software-brain-server; this folder keeps management docs separate from the client package.

3. desktop-client-builder
   Keep this folder on the build machine.
   Use build-formal-client-package.ps1 after the software brain has a real URL.
   It generates the formal Windows client package, which is the software page customers will run.

4. ops-runbook
   Operational docs, launch checklist, safety protocol, diagnostics notes.

5. ops-archives
   Put generated formal client zip files and software brain backup snapshots here.

Required server checks after upload:
   http://127.0.0.1:8000/api/v1/health
   http://127.0.0.1:8000/api/v1/public/version-policy
   http://127.0.0.1:8000/admin

Risk boundary:
   This layout is upload-ready, not production-proven.
   Production still requires HTTPS, domain, reverse proxy, strong admin secrets, backups, and monitoring.
