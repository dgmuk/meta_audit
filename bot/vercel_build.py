"""Apply database migrations at deployment, never log connection strings."""
import os
import subprocess
import sys

def main():
    if not os.getenv('DATABASE_URL','').startswith(('postgres://','postgresql://','postgresql+psycopg://')):
        raise SystemExit('Set DATABASE_URL to an external PostgreSQL database. Do not use SQLite.')
    result=subprocess.run([sys.executable,'-m','alembic','-c','bot/alembic.ini','upgrade','head'],capture_output=True)
    if result.returncode:
        raise SystemExit('Database migration failed. Check DATABASE_URL and TLS; credentials were not logged.')
    print('Database migrations applied. Outbound send mode remains controlled by environment.')
    from .safety import initialize
    initialize()

if __name__=='__main__': main()
