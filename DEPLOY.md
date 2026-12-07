# Run Skillo with Docker

This starts everything Skillo needs: the web pages, the backend and a PostgreSQL database. All of it is free and open source. Run every command from the folder that holds `compose.yaml`.

## Start it

1. Install [Docker](https://docs.docker.com/get-docker/) (Docker Desktop on Windows and Mac, Docker Engine on a Linux server).

2. Copy `.env.example` to `.env`. Run this twice and put the results in `SECRET_KEY` and `POSTGRES_PASSWORD`:

   ```
   docker run --rm python:3.12-slim python -c "import secrets; print(secrets.token_hex(32))"
   ```

3. Start Skillo. The first time takes several minutes.

   ```
   docker compose up -d --build
   ```

4. Make the first administrator. It asks for an email, a name and a password.

   ```
   docker compose exec backend python create_admin.py
   ```

5. Open http://localhost and sign in on the Admin tab.

To stop it, run `docker compose down`. Your data stays. **Never add `-v` to that command: it deletes the database and the uploaded files.**

## Use it on your own network

For a trial with a second device, or a computer lab without its own domain name:

1. Find this computer's address: `ipconfig` on Windows, `hostname -I` on Linux. It looks like `192.168.1.5`.
2. In `.env`, set `SITE_URL=https://192.168.1.5` with your address.
3. Run `docker compose up -d`, then open that address on both devices.

Each browser warns once that the certificate is not known, because no outside company checked it. Choose Advanced, then continue. The address can change when the computer reconnects, so ask for a fixed one in a lab. Skillo still needs internet to load the face and phone detection.

## Put it online

Browsers only allow the camera and microphone on a secure (https) address, so students on other computers need one.

1. Use a Linux server with a public IP address, and a name such as `exams.example.org` that points to it. For a class of 60, 2 processors and 4 GB of memory are enough: in a test on 2 processors, 60 simulated students signed in, wrote and submitted together, and so did 200, more slowly.
2. Open ports 80 and 443 in its firewall. Leave the others closed, except those the relay needs (below).
3. In `.env`, set `SITE_URL=https://exams.example.org`.
4. Run `docker compose up -d --build`. The certificate is fetched and renewed for you.

Also set these in `.env`:

- **Email** (`SMTP_...`). New people get a code by email before they can sign in. Without email settings, an administrator has to confirm each person on the People page.
- **`RATE_LIMIT_LOGIN`**, if a whole class shares one internet connection. The default lets 10 sign-ins a minute through.

Use a Linux server for real exams. Docker Desktop (Windows and Mac) can hide where visitors come from: everyone then shares one sign-in limit, and the activity log shows the same address for all of them.

If students take exams from home, also start the relay, or the teacher cannot see some of their cameras. It is two lines in `.env` and a few open ports: see `coturn/README.md`.

## Bring your existing data

Do this right after the first start, before making an administrator. The new database must be empty.

```
docker compose run --rm -v ./Backend/skillo.db:/tmp/skillo.db:ro backend python copy_to_postgres.py /tmp/skillo.db
docker compose cp Backend/uploads/. backend:/data/uploads
docker compose exec -u root backend chown -R skillo /data/uploads
```

## Back up

Make a backup of the database, inside its container first and then copied out:

```
docker compose exec db pg_dump -U skillo -Fc -f /tmp/skillo.dump skillo
docker compose cp db:/tmp/skillo.dump skillo.dump
```

The uploaded files:

```
docker compose cp backend:/data/uploads uploads-backup
```

These files hold personal data. Keep them somewhere safe, and not in Git.

To put a database backup back (this replaces what is there now):

```
docker compose stop backend
docker compose cp skillo.dump db:/tmp/skillo.dump
docker compose exec db pg_restore -U skillo -d skillo --clean --if-exists /tmp/skillo.dump
docker compose start backend
```

## Update

Make a backup, get the new code, then run:

```
docker compose up -d --build
```

The database is brought up to date when the backend starts.

## If something is wrong

`docker compose ps` shows what is running, and `docker compose logs backend` shows what the backend says. `POSTGRES_PASSWORD` only counts the first time: changing it later in `.env` does not change the database's own password.
