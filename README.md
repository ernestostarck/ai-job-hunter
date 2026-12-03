# AI Job Hunter

A local-first, self-hosted assistant for job seekers. It reads your CVs, builds a verified professional profile, discovers job offers from authorized sources, explains how well each offer fits you, and prepares application packages for your review. It then tracks every submission with evidence, follows up on employer replies in Gmail, and sends you a daily report.

Everything runs on your own machine with Docker. Your CVs and profile are processed locally and are not sent to external services.

> **Project status.** This is a personal, single-user project that has reached its planned MVP scope. It is not a hosted or commercial product. Despite the name, the current version uses **deterministic, rule-based logic** for evaluation, cover letters and answers. A large-language-model integration is designed but [not implemented yet](#roadmap).

## Why

Job searching involves a lot of repetitive work: checking the same boards, reading long postings to find hard requirements, adapting a CV, and remembering which applications are still waiting for an answer. Fully automated "auto-apply" tools tend to send low-quality applications and can make claims the candidate cannot back up.

AI Job Hunter automates the operational work and keeps the candidate in control:

- every claim in a CV or cover letter must come from verified profile data;
- every evaluation is explained, including the requirements you do not meet;
- nothing is submitted to a real employer without an explicit human action.

## Features

**Profile and CVs**
- Upload one CV (PDF or DOCX) per career area. Contact details, experience, skills, projects, education, certifications and languages are extracted locally, with OCR for scanned PDFs.
- Each fact keeps its evidence and source, and you can reject any of them.
- Generates tailored DOCX CVs that only contain verified facts.

**Job discovery**
- [Get on Board](https://www.getonbrd.com/) public feed and category listings.
- Public job boards of followed companies on Greenhouse, Lever and Ashby, manageable from the dashboard.
- Manual registration of offers from portals without an authorized API. The system never visits those links.
- Deduplication, expiry detection and provenance for every offer.

**Fit evaluation**
- Local, rule-based scoring across weighted dimensions (technical skills, experience, education and others), plus hard requirements such as years of experience, required English level, mandatory degrees and location eligibility.
- Each offer gets a decision (*Suitable*, *Review* or *Not a fit*), a score, the reasons behind it and quotes of blocking requirements.
- Offers are evaluated separately for three career areas: software development, data analysis and AI engineering.

**Application preparation**
- Packages with a tailored CV, a template-based cover letter and answers to common questions.
- Factual validation flags technologies, years, certifications or organizations that are not in your profile.
- Questions the profile cannot answer are marked as pending. A package with errors or pending items cannot be approved, and approving never sends anything.

**Submission tracking**
- **Assisted submission** for real employers: documents are frozen, you fill in the employer's own form, and you record proof (confirmation email text, screenshot or PDF). Without proof, an application does not count as sent.
- **Pilot ATS:** a sandboxed, internal-only applicant tracking system used to exercise automatic submission end to end, with idempotency keys, controlled retries and verified receipts.
- Application history, status changes and follow-up reminders.

**Gmail follow-up (optional)**
- Read-only Gmail access through OAuth 2.0 with PKCE. Messages are classified locally (received, interview, technical test, information request, rejection, offer, follow-up).
- An email changes an application's status only when the company and role (or a submission code) are identified with certainty. Statuses never move backwards, and uncertain matches go to a review queue.

**Autonomy policy**
- Versioned policy with three modes: *Manual*, *Supervised* (prepares and validates, then waits for you) and *Autonomous*.
- Autonomous mode requires explicit confirmation and only acts on channels that allow automatic submission. Today that is only the pilot ATS.
- Rate limits (daily cap, hourly limit, minimum spacing, days and hours), an emergency stop, and an append-only log of every policy decision.

**Dashboard and reporting**
- React dashboard with Overview, Job offers, Review queue, Submissions, Applications and Profile sections, in light or dark theme, in Spanish or English.
- Metrics such as the application funnel, response and interview rates, weekly activity, per-source and per-area breakdowns, and skill gaps per area.
- Daily email report through SMTP or Gmail's send-only permission, with receipt verification.

**Operations**
- Encrypted, verifiable backups with test restores, isolated recovery drills, controlled deployments from an explicit commit, and secret rotation.

## How it works

```mermaid
flowchart LR
    A[Authorized sources] --> B[Discovery and normalization]
    B --> C[Rule-based evaluation]
    P[Verified profile from CVs] --> C
    C --> D[Application package]
    D --> E{Your review}
    E -->|approve and authorize| F[Submission]
    F -->|real employers| G[Assisted: you submit and record proof]
    F -->|pilot ATS only| H[Automatic, with receipt]
    G --> I[Tracking and Gmail follow-up]
    H --> I
    I --> J[Dashboard and daily report]
```

1. **Discover.** A scheduled job, every 12 hours by default, reads the enabled sources and normalizes and deduplicates offers.
2. **Evaluate.** Each offer is scored against the verified facts of the matching career area.
3. **Prepare.** You choose an offer and the system builds a package. You edit, approve or discard it.
4. **Submit.** For real employers you submit through their own form; the system freezes the documents, shows exactly what to enter and requires proof. Automatic submission exists only for the pilot ATS.
5. **Follow up.** Employer emails update application statuses, and a daily report summarizes activity and pending actions.

Submissions are never sent automatically to real job portals. None of the supported platforms offers a candidate-side application API, and the project does not scrape portals, reuse session cookies or bypass CAPTCHAs.

## Architecture

| Service | Technology | Exposure | Role |
|---|---|---|---|
| `db` | PostgreSQL 17 (pgvector image) | internal network only | Persistent data. The `vector` extension is enabled but not used yet |
| `migrate` | Same image as the API | none; exits when done | Runs Alembic migrations and provisions a least-privilege database role |
| `api` | Python 3.12, FastAPI, SQLAlchemy, Alembic, APScheduler, Tesseract OCR | `127.0.0.1:8000` | REST API, CV processing and scheduled jobs |
| `web` | React 19, TypeScript, Vite, served by nginx | `127.0.0.1:3000` | Dashboard; nginx proxies `/api` to the API |
| `pilot-ats` | FastAPI + SQLite (same image) | internal network only | Sandbox ATS for end-to-end submission tests |

Scheduled jobs in the API cover offer discovery, submission recovery and retries, Gmail sync, autonomy policy runs, the daily report and data retention. `SCHEDULER_ENABLED=false` disables all of them.

### Repository layout

| Path | Contents |
|---|---|
| [`backend/app/`](backend/app/) | API routes, models and services (CV extraction, discovery, evaluation, packages, submissions, email, autonomy, metrics, privacy) |
| [`backend/migrations/`](backend/migrations/) | Alembic migrations |
| [`backend/tests/`](backend/tests/) | Backend test suite |
| [`frontend/src/`](frontend/src/) | React dashboard (one file per section in `panels/`) |
| [`scripts/`](scripts/) | PowerShell scripts for setup, deployment, backups, recovery and tests |
| [`docs/`](docs/) | Operations and integration documentation (in Spanish) |
| [`AI-JOB-HUNTER.md`](AI-JOB-HUNTER.md) | Original design, requirements specification and roadmap (in Spanish) |

## Getting started

### Requirements

- **Windows** with **Docker Desktop** (Linux engine). The operational scripts are PowerShell and rely on Windows file permissions.
- **Git**, used by the deployment script.
- **Node.js 22** and npm, only for frontend development mode.

### First-time setup

From the repository root, in PowerShell:

```powershell
git clone https://github.com/ernestostarck/ai-job-hunter.git
cd ai-job-hunter
Set-ExecutionPolicy -Scope Process Bypass

./scripts/Initialize-Local.ps1            # creates .env and generates local secrets
./scripts/Compose-Local.ps1 up -d db      # creates the database (first install only)
./scripts/Deploy-Local.ps1 -Ref main -Commit (git rev-parse main)
```

- `Initialize-Local.ps1` copies [`.env.example`](.env.example) to `.env`. It generates the database passwords, the dashboard token and the Gmail token-encryption key in `secrets/`, without displaying them, and restricts that folder to your Windows account and SYSTEM. It never overwrites existing secrets.
- `Deploy-Local.ps1` always deploys an explicit commit. It builds images from `git archive`, takes a verified backup first, applies migrations, starts the services and checks that the API and dashboard report that commit. It requires a clean Git working tree. See [`docs/operaciones/despliegue.md`](docs/operaciones/despliegue.md).

Then open `http://localhost:3000` and sign in with the token stored in `secrets/api_token.txt`. In **Profile › Profile & CV**, upload one CV per career area.

The first backup creates `secrets/backup_passphrase.txt`. **Keep a copy outside the machine**, because without it backups cannot be decrypted.

### Starting and stopping

The system does **not** start automatically with Windows, and the containers are not restarted automatically after a crash or an abrupt shutdown. To use it, open Docker Desktop and run:

```powershell
./scripts/Start-Local.ps1           # starts the deployed version (never builds or migrates)
./scripts/Compose-Local.ps1 ps      # check service status
./scripts/Compose-Local.ps1 down    # stop the services and keep the data
```

Do not run `docker compose down -v`: it deletes the volumes that hold the database and the CVs. While the system is stopped it does not search for offers, read Gmail or send anything; when started again it resumes from where it left off.

### Frontend development mode

With the backend running:

```powershell
cd frontend
npm ci
npm run dev        # http://127.0.0.1:5173, proxies /api to 127.0.0.1:8000
```

`npm run typecheck` and `npm run build` validate the frontend.

## Configuration

General settings live in `.env`. Credentials are never stored there: they are Docker secrets in `secrets/`, mounted under `/run/secrets`.

| Variable | Default | Purpose |
|---|---|---|
| `DISCOVERY_SOURCES` | `["getonbrd","companies","pilot"]` | Enabled offer sources |
| `DISCOVERY_ENABLED` | `true` | Enables scheduled discovery |
| `DISCOVERY_INTERVAL_HOURS` | `12` | Discovery frequency (1–168) |
| `DAILY_APPLICATION_LIMIT` | `10` | Global daily application cap |
| `FOLLOWUP_DAYS` | `10` | Days without reply before suggesting a follow-up |
| `REPORT_TO` / `REPORT_TIME` | empty / `20:00` | Daily report recipient and time |
| `TZ` | `America/Santiago` | Time zone for schedules and reports |
| `SCHEDULER_ENABLED` | `true` | Disables every scheduled job when `false` |
| `API_DOCS_ENABLED` | `true` | Interactive API docs at `http://127.0.0.1:8000/docs` |

Optional integrations:

- **Gmail (read-only follow-up and send-only report).** Create an OAuth client of type *Web application* in Google Cloud with the redirect URI `http://127.0.0.1:8000/api/gmail/oauth/callback`. Save its JSON as `secrets/gmail_client.json` and connect from **Profile › Email**. While the Google app is in *Testing* mode, authorization expires after 7 days.
- **SMTP** for the daily report: set `SMTP_USER`/`SMTP_FROM` in `.env` and put an app password in `secrets/smtp_password.txt`.

## Security and privacy

- **Local by design.** The API and dashboard listen only on `127.0.0.1`, and PostgreSQL publishes no port. CV extraction and OCR run locally.
- **Secrets.** Secrets are Docker secrets in a folder restricted to your account, never environment variables. Gmail refresh tokens are encrypted at rest (AES-256-GCM).
- **Least privilege.** The API connects with a restricted database role. Audit and history tables are append-only, enforced by both permissions and triggers.
- **Authentication.** Every `/api` route requires the bearer token or a server-side browser session (HttpOnly, `SameSite=Strict`, with idle and absolute expiry). Login attempts are rate-limited, and state-changing requests are checked by origin.
- **Hardened web layer.** A strict Content Security Policy and security headers, host validation and request size limits.
- **Untrusted input.** Job postings and emails are treated as untrusted data and processed with local rules; they cannot instruct the system. XML with DTDs is rejected, and only `https` links from authorized sources are accepted.
- **Hardened containers.** Application containers run as non-root users with dropped Linux capabilities and `no-new-privileges`, on read-only file systems.
- **Human in the loop.** Consents in application forms are never ticked automatically, and an emergency stop blocks every submission, retry and automatic action.
- **Your data.** Built-in data inventory, retention rules and export are available in **Profile › Security**.

No software is invulnerable. Keep Windows, Docker Desktop and dependencies up to date. `scripts/Audit-Dependencies.ps1` scans Python, npm and container images for known vulnerabilities with Trivy.

## Backups and recovery

- `Backup-Local.ps1 -Verify` creates an encrypted backup of the database, files and pilot ATS. It uses AES-256 with HMAC-SHA256 and keys derived with PBKDF2, includes a SHA-256 manifest, and test-restores it into a disposable PostgreSQL container.
- `Restore-Local.ps1 -Latest -VerifyOnly` and `-Drill` verify a backup or rehearse a full recovery in an isolated environment, without touching your data.
- `Register-Tasks.ps1` optionally registers Windows scheduled tasks for a daily verified backup and a weekly drill. Docker Desktop must be running at those times.

Details: [`docs/operaciones/respaldos.md`](docs/operaciones/respaldos.md) and [`docs/operaciones/recuperacion.md`](docs/operaciones/recuperacion.md).

## Testing

| Command | Scope |
|---|---|
| `./scripts/Test-Local.ps1` | Backend unit and integration tests, run inside the API container |
| `./scripts/Test-Acceptance.ps1` | End-to-end flow with controlled data in an isolated Docker project (CV upload, evaluation, preparation, pilot submission, follow-up, report) |
| `./scripts/Test-Deploy.ps1` | Deployment mechanism in a disposable environment |
| `./scripts/Test-Restore.ps1` | Full isolated restore of a backup |
| `./scripts/Test-PrivateTemp.ps1` | Private temporary-folder isolation used by backups and deployments (no Docker) |
| `npm run typecheck` / `npm run build` | Frontend checks (in `frontend/`) |

## Known limitations

- **Windows only.** Setup and operations depend on PowerShell scripts and Windows ACLs.
- **No LLM yet.** Evaluation, cover letters and answers are rule-based and template-based.
- **No automatic submission to real employers.** Real applications are assisted, and automatic submission only targets the sandbox pilot ATS.
- **Chile-oriented defaults.** Sources, time zone and the "accessible from Chile" location rule reflect the original use case.
- **Three fixed career areas:** software development, data analysis and AI engineering.
- **Spanish-first.** The dashboard has an English translation, but English CVs and cover letters require English profile data, which the extraction does not yet complete. Some server-generated messages and most documentation are in Spanish.
- **Manual operation.** The system only works while your computer is on, Docker Desktop is running and the services have been started.
- **Gmail in *Testing* mode** requires reconnecting every 7 days unless the Google app is published.
- **Get on Board terms of use** for this kind of automated reading are still pending confirmation (see [`docs/integrations/source-access.md`](docs/integrations/source-access.md)).

## Roadmap

- **Optional LLM assistance (designed, not implemented).** A second opinion on each evaluation with its justification, drafting of letters and answers restricted to verified facts with a no-invention check, and a per-area skill-gap plan. It would be disabled by default and have a daily spending limit and per-call logging. Enabling it would mean sending offer text and profile data to the model provider. Final decisions and the autonomy policy would remain rule-based.
- English versions of the profile and generated CVs.
- English translations of server-generated messages.

## Documentation

Operational documentation is written in Spanish:

- [Controlled deployment](docs/operaciones/despliegue.md)
- [Recovery and incident response](docs/operaciones/recuperacion.md)
- [Backups and restore](docs/operaciones/respaldos.md)
- [Gmail synchronization](docs/operaciones/gmail.md)
- [Measured limits](docs/operaciones/limites.md)
- [Feature enablement status](docs/operaciones/habilitacion.md)
- [Source access and terms](docs/integrations/source-access.md)

## License

Released under the [MIT License](LICENSE). You may use, copy, modify and distribute the software, including for commercial purposes, as long as the copyright and license notice are included. The software is provided "as is", without warranty of any kind.
