"""Commit on success, roll back on any error."""

from collections.abc import Iterator
from contextlib import contextmanager

from pymysql.connections import Connection


@contextmanager
def transaction(connection: Connection) -> Iterator[Connection]:
    connection.begin()
    try:
        yield connection
    except BaseException:
        connection.rollback()
        raise
    else:
        connection.commit()
