"""OAdev fork extensions.

Code that only exists in this fork lives under this package so upstream
merges touch as few core files as possible. Core hooks are limited to:

- ``app/main.py``: router import + ``include_router`` (projects)
- ``app/models.py``: one import line so the tables join ``Base.metadata``
- the Alembic chain and the init SQL (schema consistency test)
"""
