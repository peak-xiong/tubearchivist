const fs = require('fs');
const os = require('os');
const path = require('path');

const ROOT = __dirname;
const BACKEND = path.join(ROOT, 'backend');
const RUNTIME = path.join(ROOT, '.runtime');
const VENV_BIN = path.join(ROOT, '.venv', 'bin');
const HOME_LOCAL_BIN = path.join(os.homedir(), '.local', 'bin');

function parseDotenv(filePath) {
  if (!fs.existsSync(filePath)) {
    return {};
  }

  const result = {};
  const content = fs.readFileSync(filePath, 'utf8');

  for (const rawLine of content.split(/\r?\n/)) {
    const line = rawLine.trim();
    if (!line || line.startsWith('#')) {
      continue;
    }

    const idx = line.indexOf('=');
    if (idx === -1) {
      continue;
    }

    const key = line.slice(0, idx).trim();
    let value = line.slice(idx + 1).trim();

    if (
      (value.startsWith('"') && value.endsWith('"')) ||
      (value.startsWith("'") && value.endsWith("'"))
    ) {
      value = value.slice(1, -1);
    }

    result[key] = value;
  }

  return result;
}

const dotenvEnv = parseDotenv(path.join(ROOT, '.env'));

function envValue(key, fallback) {
  return process.env[key] || dotenvEnv[key] || fallback;
}

const env = {
  ...process.env,
  ...dotenvEnv,
  DJANGO_SETTINGS_MODULE: envValue('DJANGO_SETTINGS_MODULE', 'config.settings'),
  PYTHONPATH: envValue('PYTHONPATH', BACKEND),
  ES_URL: envValue('ES_URL', 'http://127.0.0.1:9200'),
  REDIS_CON: envValue('REDIS_CON', 'redis://127.0.0.1:6379'),
  TA_HOST: envValue('TA_HOST', 'http://localhost:8001'),
  TA_PORT: envValue('TA_PORT', '8001'),
  TA_BACKEND_PORT: envValue('TA_BACKEND_PORT', '8080'),
  TA_MEDIA_DIR: envValue('TA_MEDIA_DIR', '/mnt/tubearchivist-s3'),
  TA_CACHE_DIR: envValue('TA_CACHE_DIR', path.join(ROOT, 'data', 'cache')),
  TA_APP_DIR: envValue('TA_APP_DIR', BACKEND),
  CELERY_BIN: envValue('CELERY_BIN', path.join(VENV_BIN, 'celery')),
  TA_NGINX_CONFIG_FILE: envValue(
    'TA_NGINX_CONFIG_FILE',
    path.join(RUNTIME, 'nginx', 'nginx.conf')
  ),
  TA_NGINX_PREFIX: envValue('TA_NGINX_PREFIX', path.join(RUNTIME, 'nginx')),
  PATH: `${VENV_BIN}:${HOME_LOCAL_BIN}:${process.env.PATH || ''}`,
};

const logDir = path.join(RUNTIME, 'logs');

module.exports = {
  apps: [
    {
      name: 'ta-nginx',
      script: '/bin/bash',
      args: '-lc "exec ./scripts/start_nginx.sh"',
      cwd: ROOT,
      interpreter: 'none',
      env,
      watch: false,
      autorestart: true,
      max_restarts: 10,
      restart_delay: 3000,
      out_file: path.join(logDir, 'nginx.log'),
      error_file: path.join(logDir, 'nginx-err.log'),
      log_date_format: 'YYYY-MM-DD HH:mm:ss',
    },
    {
      name: 'ta-backend',
      script: '/bin/bash',
      args: `-lc "exec ${path.join(VENV_BIN, 'python3')} ../docker_assets/backend_start.py"`,
      cwd: BACKEND,
      interpreter: 'none',
      env,
      watch: false,
      autorestart: true,
      max_restarts: 10,
      restart_delay: 3000,
      out_file: path.join(logDir, 'backend.log'),
      error_file: path.join(logDir, 'backend-err.log'),
      log_date_format: 'YYYY-MM-DD HH:mm:ss',
    },
    {
      name: 'ta-celery',
      script: '/bin/bash',
      args: `-lc "exec ${path.join(VENV_BIN, 'celery')} -A task.celery worker --loglevel=INFO --concurrency 4 --max-tasks-per-child 5 --max-memory-per-child 150000"`,
      cwd: BACKEND,
      interpreter: 'none',
      env,
      watch: false,
      autorestart: true,
      max_restarts: 10,
      restart_delay: 3000,
      out_file: path.join(logDir, 'celery.log'),
      error_file: path.join(logDir, 'celery-err.log'),
      log_date_format: 'YYYY-MM-DD HH:mm:ss',
    },
    {
      name: 'ta-beat',
      script: '/bin/bash',
      args: '-lc "exec ../docker_assets/beat_auto_spawn.sh"',
      cwd: BACKEND,
      interpreter: 'none',
      env,
      watch: false,
      autorestart: true,
      max_restarts: 20,
      restart_delay: 5000,
      out_file: path.join(logDir, 'beat.log'),
      error_file: path.join(logDir, 'beat-err.log'),
      log_date_format: 'YYYY-MM-DD HH:mm:ss',
    },
  ],
};
