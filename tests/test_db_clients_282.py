"""Database clients (#282): psql, mysql, mariadb, duckdb, sqlite3, mongosh, redis-cli...

A database client runs SQL or client commands, from its options, its operands or its input,
and both can write: ``DROP TABLE``, ``SELECT lo_export(...)``, a function with side
effects, ``\\!`` / ``system`` / ``.shell`` (a shell command), ``.output FILE``, or a dump
written to a file. Which SQL only reads cannot be shown from the text, so every use is
refused except printing the client's version or help.
"""

import pytest

from openloops.predicate_safety import write_effect

REFUSED = [
    # SQL or client commands from an option
    'psql -c "DROP TABLE t"',
    'psql -c "\\! touch x"',
    'psql -X -c "select 1"',
    'psql --command="select 1"',
    "psql -f q.sql",
    "psql -l",
    'mysql -e "DELETE FROM t"',
    'mysql -e "system touch x"',
    'mysql --execute="select 1"',
    'mariadb -e "select 1"',
    'duckdb -c ".shell touch x"',
    'duckdb -cmd ".shell touch x" db.duckdb',
    'duckdb db.duckdb "select 1"',
    'sqlite3 db ".shell touch x"',
    'sqlite3 db ".output x" "select 1"',
    'sqlite3 db "select 1"',
    'mongosh --eval "db.dropDatabase()"',
    'mongo --eval "x"',
    "redis-cli FLUSHALL",
    "redis-cli GET k",
    'clickhouse-client --query "select 1"',
    'sqlcmd -Q "select 1"',
    'cqlsh -e "select 1"',
    'snowsql -q "select 1"',
    'usql pg://x -c "select 1"',
    "sqlite-utils query db.db 'select 1'",
    # SQL from the input
    'psql <<< "DROP TABLE t"',
    'echo "DROP TABLE t" | psql',
    "mysql db < dump.sql",
    "duckdb < q.sql",
    # an interactive client, or a dump written to a file
    "psql",
    "pgcli db",
    "litecli db",
    "mycli db",
    "pg_dump -f out.sql db",
    "pg_dump db",
    "pg_dumpall",
    "pg_restore -d db dump",
    "mysqldump db",
    "mongodump",
    "mongorestore",
    # wrapped
    'env psql -c "select 1"',
    'sudo -u postgres psql -c "DROP TABLE t"',
    'ssh h \'psql -c "DROP TABLE t"\'',
    '/usr/local/bin/psql -c "DROP TABLE t"',
]

READS = [
    "psql --version",
    "psql -V",
    "psql --help",
    "mysql --version",
    "mysql -V",
    "mariadb --version",
    "duckdb --version",
    "duckdb -version",
    "sqlite3 --version",
    "sqlite3 -version",
    "redis-cli --version",
    "mongosh --version",
    "pg_dump --version",
    "clickhouse-client --version",
    "cqlsh --version",
]


@pytest.mark.parametrize("command", REFUSED)
def test_a_database_client_that_runs_sql_is_refused(command):
    assert write_effect(command) != "", command


@pytest.mark.parametrize("command", READS)
def test_its_version_and_help_still_read(command):
    assert write_effect(command) == "", (command, write_effect(command))
