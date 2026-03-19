# TubeArchivist PM2 Deployment

This repository now contains both source code and host deployment files.

## Layout

```text
tubearchivist-src/
├── .env.example
├── docker-compose.pm2.yml   # Redis and Elasticsearch only
├── ecosystem.config.js      # PM2 process definitions
├── manage.sh                # Unified deployment entrypoint
├── setup_host.sh            # One-time host bootstrap
├── deploy-cookie.sh         # Copy cookie file into host cache dir
└── deploy/nginx.host.conf.template
```

## Startup Flow

1. Copy `.env.example` to `.env` and fill in your real values.
2. Run `./setup_host.sh` once on the server.
3. Run `./manage.sh start`.

`manage.sh start` now does the following:

- starts `archivist-es` and `archivist-redis` with Docker Compose
- runs Django migrations and static collection on the host
- generates a host nginx config under `.runtime/nginx/nginx.conf`
- starts nginx, uvicorn, celery worker and beat through PM2

## Common Commands

```bash
./manage.sh start
./manage.sh stop
./manage.sh restart
./manage.sh status
./manage.sh logs ta-backend
./manage.sh logs deps
./manage.sh deps pull
```

## Notes

- Root `.env` is intentionally gitignored.
- PM2 manages the application layer; Docker only keeps Redis and Elasticsearch.
- Existing upstream Docker files remain in the repo for image builds, but host deployment no longer depends on running the TubeArchivist app in a container.
