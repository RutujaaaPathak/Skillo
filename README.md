<div align="center">

# Skillo

**An online exam platform with live proctoring, marking and reports**

![React](https://img.shields.io/badge/React-19-031636?logo=react)
![FastAPI](https://img.shields.io/badge/FastAPI-Python_3.12-031636?logo=fastapi)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-17-031636?logo=postgresql)
![Docker](https://img.shields.io/badge/Docker-Compose-031636?logo=docker)

[![Watch the Skillo launch video](docs/skillo-launch.jpg)](docs/skillo-launch.mp4)

<em>▶ Click the image for the 20-second launch video</em>

[Features](#features) · [Quick start](#quick-start) · [Development](#development) · [Architecture](#architecture) · [Roadmap](#roadmap) · [Team](#team)

</div>

---

## About

Online exams are easy to run and hard to trust. Skillo helps colleges do both: teachers build a paper from their syllabus, watch the exam live, mark the answers and publish the results in one place. Students get a security check before the exam, a clear exam screen and practice questions afterwards.

Skillo runs on your own server. By default, the face and phone detection works inside the student's browser, and live video goes to the teacher, not to an outside company.

## Screenshots

| Give an exam to a whole class | Track the syllabus and its questions |
|:---:|:---:|
| ![A teacher assigning an exam to a class](docs/screenshots/teacher-class.png) | ![The syllabus page, with taught topics and question coverage](docs/screenshots/teacher-syllabus.png) |

| A student's class and its exams |
|:---:|
| ![A student's class page with one finished and one open exam](docs/screenshots/student-class.png) |

## Features

### For teachers

- **Question bank:** multiple-choice, short and long answers, with Excel import, version history and optional AI generation.
- **Syllabus:** import topics, tick them as taught, and see which ones still need questions.
- **Exam blueprints:** choose how many questions you want per topic and difficulty, and Skillo picks them from the bank.
- **Classes:** students join with a 6-character code, and you give an exam to the whole class at once.
- **Live exam room:** follow everyone's progress, open a student's camera and microphone, answer questions, add time or end the exam.
- **Marking and results:** mark written answers with suggested marks, then choose when students see results and how much they can review.
- **Reports:** see how the class and each topic are doing, and download it as an Excel file.

### For students

- **Security check and device test** before the exam, so problems show up early.
- **Answers saved as they work.** If the connection drops, they stay on the device and are sent when it returns.
- **Questions to the teacher** during the exam.
- **Results and practice:** review finished exams and practise with questions the teacher shares.

### For administrators

- **People:** approve teachers, invite a whole list at once and manage accounts.
- **Institutions, departments and exam rules** for everyone.
- **Announcements** and an **activity log**.

### Proctoring

| Skillo notices | How |
|---|---|
| No face, several faces, or looking away | Face detection on the webcam (BlazeFace) |
| A phone or a second laptop | Object detection on the webcam (COCO-SSD) |
| Leaving the tab, window or full screen | Browser events |
| Copy, paste and developer tools | Browser events |

Each event is graded by how serious it is and adds to a risk score. The teacher decides what it means and can dismiss false alarms. These are signals for a person to check, not proof of cheating.

### Account security

Email confirmation, two-step sign-in with an authenticator app, account lockout after repeated wrong passwords, and limits on sign-in attempts. Google and Apple sign-in are optional.

## Quick start

You need [Docker](https://docs.docker.com/get-docker/).

1. Get the code:

   ```bash
   git clone https://github.com/RutujaaaPathak/Skillo.git
   cd Skillo
   ```

2. Copy `.env.example` to `.env`. Run this twice, and use the results for `SECRET_KEY` and `POSTGRES_PASSWORD`:

   ```bash
   docker run --rm python:3.12-slim python -c "import secrets; print(secrets.token_hex(32))"
   ```

3. Start Skillo, then make the first administrator:

   ```bash
   docker compose up -d --build
   docker compose exec backend python create_admin.py
   ```

4. Open http://localhost and sign in on the Admin tab.

[DEPLOY.md](DEPLOY.md) covers putting it online with https, using it on a local network, backups and updates.

> [!NOTE]
> Browsers only allow the camera and microphone on an `https://` address, or on `localhost`. Students on other computers therefore need the https setup in DEPLOY.md.

## Development

You need Python 3.12 and Node.js 22.12 or newer. Without Docker, Skillo uses a local SQLite file, so there is no database to install.

**Backend**, at http://localhost:8000:

```bash
cd Backend
python -m venv venv
source venv/bin/activate        # Windows: venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env
uvicorn app.main:app --reload
```

**Frontend**, at http://localhost:5173, in a second terminal:

```bash
cd Frontend
npm install
cp .env.example .env
npm run dev
```

To make an administrator, run `python create_admin.py` in `Backend` once the backend has started.

### Settings

Docker reads `.env` in the main folder. Without Docker, the backend reads `Backend/.env`. The example files explain every setting. These matter most:

| Setting | What it does |
|---|---|
| `SECRET_KEY` | Signs the sign-in tokens. Use a long random value. |
| `SITE_URL` | The address people open (Docker only). |
| `DATABASE_URL` | SQLite or PostgreSQL (without Docker only). |
| `SMTP_...` | Sends confirmation and password emails. Without it, an administrator confirms each person. |
| `GROQ_API_KEY` or `OPENAI_API_KEY` | Turns on AI question generation. Optional. |
| `TURN_SECRET` | Live video between different networks, such as from home. See [coturn/README.md](coturn/README.md). |

To move from SQLite to PostgreSQL, follow the steps at the top of [`copy_to_postgres.py`](Backend/copy_to_postgres.py).

### Tests

```bash
cd Backend
pip install pytest
python -m pytest
```

The tests use a temporary SQLite database and never touch your data. To run them on PostgreSQL, set `TEST_DATABASE_URL` to an empty database whose name ends in `_test`. **They delete everything in it.**

For the frontend, `npm run build` checks that it builds.

## Architecture

```mermaid
flowchart LR
    S["Student's browser<br/>exam, face and phone detection"]
    T["Teacher's or admin's browser"]
    W["Caddy<br/>web pages, https"]
    B["FastAPI backend<br/>exams, marking, live room"]
    D[("PostgreSQL<br/>or SQLite")]
    R["coturn relay<br/>(optional)"]

    S --> W
    T --> W
    W --> B
    B --> D
    S <-. "live video (WebRTC)" .-> T
    S <-. "when a direct link is blocked" .-> R
    R <-.-> T
```

| Part | Built with |
|---|---|
| Frontend | React 19, Vite, Tailwind CSS 4, TensorFlow.js |
| Backend | Python 3.12, FastAPI, SQLAlchemy 2, Pydantic 2 |
| Database | PostgreSQL 17, or SQLite for development |
| Live video | WebRTC, with coturn as an optional relay |
| Deployment | Docker Compose, Caddy |

```text
Skillo/
├── Backend/
│   ├── app/
│   │   ├── core/          settings, sign-in, security
│   │   ├── models/        database tables
│   │   ├── routes/        API addresses
│   │   ├── schemas/       what requests and replies contain
│   │   └── services/      the rules: exams, grading, classes, proctoring
│   └── tests/
├── Frontend/
│   └── src/
│       ├── components/    shared parts of the pages
│       ├── hooks/         camera, detection and live video
│       ├── pages/         student, teacher, admin and sign-in pages
│       └── services/      calls to the backend
├── coturn/                video relay setup
├── demo/                  start a practice copy on Windows
├── docs/                  launch video and screenshots
├── compose.yaml           runs everything with Docker
└── DEPLOY.md              deployment guide
```

## Roadmap

These are planned and **not finished yet**:

- [ ] Full exams without internet. Today a short break is fine, but signing in, starting an exam and loading the detection models need a connection.
- [ ] Adaptive difficulty that follows how the student is doing
- [ ] A different but equal paper for every student
- [ ] Students explaining their answers aloud, to check understanding
- [ ] Detection of AI-written answers
- [ ] More languages

## Team

Built for the international hackathon FARAWAY 2026.

| Name | Role |
|---|---|
| **Harsh Gahankar** (lead) | Frontend and UI/UX |
| **Aanchal Jain** | Frontend |
| **Shrey Ruparel** | AI/ML |
| **Rutuja Pathak** | Backend |
| **Omkar Wayal** | Backend and deployment |

## Contributing

Found a problem or have an idea? [Open an issue](https://github.com/RutujaaaPathak/Skillo/issues). For a change, make a branch, run the tests, and open a pull request to `main`.

## License

Skillo does not have a license yet. Until one is added, please ask the team before reusing the code.

---

<div align="center"><em>Verifying knowledge, not just answers.</em></div>
