"""Vercel ASGI entrypoint. No filesystem DB or persistent background process."""
import os
os.environ['SERVERLESS_MODE']='true'
os.environ.setdefault('SEND_MODE','disabled')
if not os.getenv('BASE_URL'):
    host=os.getenv('VERCEL_PROJECT_PRODUCTION_URL','')
    if host: os.environ['BASE_URL']='https://'+host
if not os.getenv('DATABASE_URL','').startswith(('postgres://','postgresql://','postgresql+psycopg://')):
    raise RuntimeError('Set external PostgreSQL DATABASE_URL before deployment.')
from .app import app
