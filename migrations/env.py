"""Alembic environment for Ascend (Flask-Migrate, multi-database).

Ascend has no default database, only binds: "autoapply" (jobs.db) and
"leadpursuit" (emailsender.db). Each revision has an upgrade_<bind>() and
downgrade_<bind>() per bind, and each database keeps its own alembic_version
table, so the two files are migrated together but stay separate.

Run it through Flask-Migrate from the repo root:
    flask --app app db upgrade        (or ./ascend migrate, which backs up first)
    flask --app app db migrate -m "what changed"
"""
import logging
from logging.config import fileConfig

from alembic import context
from flask import current_app

USE_TWOPHASE = False

config = context.config
# Keep loggers that already exist (the app's own) working after a migration runs.
fileConfig(config.config_file_name, disable_existing_loggers=False)
logger = logging.getLogger("alembic.env")

target_db = current_app.extensions["migrate"].db
bind_names = list(current_app.config.get("SQLALCHEMY_BINDS") or {})


def get_engine(bind_key):
    return target_db.engines[bind_key]


def get_engine_url(bind_key):
    return get_engine(bind_key).url.render_as_string(hide_password=False).replace("%", "%%")


for bind in bind_names:
    context.config.set_section_option(bind, "sqlalchemy.url", get_engine_url(bind))


def get_metadata(bind):
    return target_db.metadatas[bind]


def run_migrations_offline():
    """--sql mode: write each bind's SQL to <bind>.sql instead of running it."""
    for name in bind_names:
        url = context.config.get_section_option(name, "sqlalchemy.url")
        logger.info("Migrating database %s", name)
        with open(f"{name}.sql", "w") as buffer:
            context.configure(url=url, output_buffer=buffer, target_metadata=get_metadata(name), literal_binds=True)
            with context.begin_transaction():
                context.run_migrations(engine_name=name)


def run_migrations_online():
    # Don't write an empty revision when autogenerate finds no change. Alembic
    # calls this once per database, so decide only after the last one: an
    # unchanged first database must not discard changes in the second.
    def process_revision_directives(context, revision, directives):
        if getattr(config.cmd_opts, "autogenerate", False) and directives:
            script = directives[0]
            if len(script.upgrade_ops_list) >= len(bind_names) and all(
                    ops.is_empty() for ops in script.upgrade_ops_list):
                directives[:] = []
                logger.info("No changes in schema detected.")

    conf_args = current_app.extensions["migrate"].configure_args
    if conf_args.get("process_revision_directives") is None:
        conf_args["process_revision_directives"] = process_revision_directives

    # Open a transaction on every database, run the migrations, then commit
    # them all (or roll them all back on an error).
    engines = {name: {"engine": get_engine(name)} for name in bind_names}
    for rec in engines.values():
        rec["connection"] = conn = rec["engine"].connect()
        rec["transaction"] = conn.begin_twophase() if USE_TWOPHASE else conn.begin()

    try:
        for name, rec in engines.items():
            logger.info("Migrating database %s", name)
            context.configure(
                connection=rec["connection"],
                upgrade_token=f"{name}_upgrades",
                downgrade_token=f"{name}_downgrades",
                target_metadata=get_metadata(name),
                **conf_args,
            )
            context.run_migrations(engine_name=name)
        if USE_TWOPHASE:
            for rec in engines.values():
                rec["transaction"].prepare()
        for rec in engines.values():
            rec["transaction"].commit()
    except:  # noqa: E722
        for rec in engines.values():
            rec["transaction"].rollback()
        raise
    finally:
        for rec in engines.values():
            rec["connection"].close()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
