# JobInsight Vue frontend

```powershell
npm install
npm run dev
npm run build
```

The development proxy checks JobInsight on port 8000, then 8765 at startup.
It pins the selected backend for this session. To use a different local port,
set `$env:JOBINSIGHT_API_PORT='8765'` before `npm run dev`. The backend
must serve `/api/health`. A configured `VITE_API_BASE_URL` bypasses the proxy
and must include the API prefix. Leave it unset for the single-server launcher.

