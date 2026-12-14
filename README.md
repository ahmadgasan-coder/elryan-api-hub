# Elryan API Hub

An internal Postman-style workspace. The team shares collections and requests, and Editors can create or import private environments. Run a request against any public HTTPS host or copy it as cURL. Only Admins can manage users or use configured Production destinations when enabled.

**Find endpoint by ticket ID:** Sign in, enter a ticket ID such as `EL-3181` or its URL in **Details → Ticket reference**, and save each related request. Press **Ctrl+K** (Mac: **⌘K**) and type `EL-3181` to list matching requests across all collections and folders. Search for `3181` to find that number across projects. You can open each result without losing the list. Press **Esc** in the search box to clear it. Guests can search only IDs in public request or collection names.

**Guest access:** Visitors can select **Enter as a guest** without an account. All collections, folders, and saved requests are visible by default. Guests can run saved `GET` and `HEAD` requests without a body against a shared public Staging URL, without server-managed credentials. Request bodies, notes, ticket references, and collection variables are available only to signed-in team members. Admins can share Staging environments from **My environments**. Editors can use them alongside their private environments.

## Tech stack

| Technology | Where it’s used | Why Elryan API Hub uses it |
| --- | --- | --- |
| **React** | Frontend | Builds the interactive screens: collections, the request editor, environment settings, and the response viewer. |
| **TypeScript** | Frontend | Catches data type mistakes during development and compiles to JavaScript for the browser. |
| **Vite** | Frontend tooling | Runs the frontend development server and bundles the app into files the browser can load. |
| **Node.js 24** | Frontend tooling | Runs Vite and the JavaScript build tools. The deployed app doesn’t need Node.js to serve the finished frontend. |
| **Python 3.13** | Backend | Runs the server-side code for Postman imports, environment variable resolution, and sending API requests. |
| **Django 5.2 LTS** | Backend framework | Provides login, sessions, and database access. The app uses it to enforce permissions, such as keeping Production access Admin-only. LTS means long-term support. |
| **Gunicorn** | Backend server | Runs Django in the deployed app and handles incoming web requests. |
| **PostgreSQL 18** | Database | Stores accounts, shared collections, requests, and private environments so data survives restarts. |
| **Docker Compose** | Deployment | Starts the app and database together, connects them, and keeps the database on a persistent volume. |

## Run locally

Open a Bash terminal in `elryan-endpoints/` and define this shortcut:

```bash
demo() { docker compose -p elryan-endpoints-demo -f compose.yaml -f compose.demo.yaml "$@"; }
```

| Task | Command |
| --- | --- |
| Start or start again | `demo up -d --wait` |
| Stop (keeps your data and account) | `demo stop` |
| Check status | `demo ps` |

After switching branches or updating the code, rebuild and apply migrations before starting the new app:

```bash
demo build app
demo run --rm app python manage.py migrate --noinput
demo up -d --wait app
```

Sign in at [localhost:8095](http://localhost:8095) with your existing Admin account. To try the mock API, create a personal environment with `baseUrl` = `http://mock-api:8050`, then select it on **Demo storefront → Catalog → List products**.

**First run only:** Install Docker with Compose v2 and OpenSSL. Create `.env` if it doesn’t already exist:

```bash
umask 077
if [ ! -e .env ]; then
  sed -e "s/^SECRET_KEY=$/SECRET_KEY=$(openssl rand -hex 32)/" \
      -e "s/^POSTGRES_PASSWORD=$/POSTGRES_PASSWORD=$(openssl rand -hex 24)/" \
      -e "s/^APP_DB_PASSWORD=$/APP_DB_PASSWORD=$(openssl rand -hex 24)/" \
      .env.example > .env
fi
```

Then define `demo` as above and run:

```bash
demo build app db
demo up -d --wait db
demo run --rm app python manage.py migrate --noinput
demo run --rm app python manage.py create_admin local-admin
demo run --rm app python manage.py seed_demo
demo up -d --wait
```

## Host it for the team

1. **Upload the project** from `elryan-endpoints/` to an internal server with Docker Compose. Replace `user@server` with your SSH login:

   ```bash
   rsync -a --include='.env.example' --exclude='.env*' --exclude='.git' \
     --exclude='node_modules' --exclude='.venv' --exclude='secrets' \
     --exclude='*.sqlite3' --exclude='*.dump' --exclude='test-results' \
     ./ user@server:~/elryan-endpoints/
   ```

2. **Configure the server.** SSH in, open `~/elryan-endpoints/`, and generate a fresh `.env` using the command above. Replace the example with your internal app hostname:

   ```dotenv
   DJANGO_DEVELOPMENT=0
   APP_HOSTS=endpoints.example.internal
   CSRF_TRUSTED_ORIGINS=https://endpoints.example.internal
   ELRYAN_APPROVED_TARGETS=[]
   ELRYAN_PRODUCTION_ENABLED=0
   ```

   Public HTTPS hosts need no entry. List all Production origins, including aliases, in `ELRYAN_APPROVED_TARGETS` with `"environment":"production"` so Admin-only access applies to them. For a private API, list its origin and the service’s allowed CIDRs as `networks`. Server-managed credentials are only sent to configured origins. To use them, point `ELRYAN_CREDENTIALS_FILE` to a read-only container mount readable by UID `10001`. The file is JSON shaped like `{"staging":{"https://staging-api.example.internal":{"Authorization":"Bearer <token>"}}}`.

3. **Start the server using `compose.yaml`**, without the demo file:

   ```bash
   docker compose build --pull app db
   docker compose up -d --wait db
   docker compose run --rm app python manage.py migrate --noinput
   docker compose run --rm app python manage.py create_admin workspace-admin
   docker compose up -d --wait app
   ```

4. **Share the HTTPS URL.** Configure DNS and an HTTPS reverse proxy that forwards to `127.0.0.1:8095`. Preserve `Host`, set `X-Forwarded-Proto` from the proxy’s actual scheme, and allow 25 MiB uploads for Postman imports. Check `/healthz/`, then use **Team access → Create user** to give each teammate their own setup link and Editor account. Visitors who can reach the URL can enter as Guests.

Use `docker compose stop` and `docker compose up -d --wait` to stop or start the server later. Back up the PostgreSQL volume before upgrades.
