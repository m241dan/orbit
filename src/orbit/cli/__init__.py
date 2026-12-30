import typer

from orbit.cli import (
    batch,
    certs,
    config,
    egress,
    habitat,
    init,
    maintenance,
    overview,
    runner,
    serve,
    status,
    web,
)

app = typer.Typer(help="Orbit command-line tool.", no_args_is_help=True)
db = typer.Typer(help="Look after orbit's database of saved sessions.", no_args_is_help=True)
app.add_typer(db, name="db")
token = typer.Typer(help="Look after the token frontends show orbit serve.", no_args_is_help=True)
app.add_typer(token, name="token")
certs_app = typer.Typer(
    help="Make the certificates orbit serve uses for TLS and mutual TLS.", no_args_is_help=True
)
app.add_typer(certs_app, name="certs")
config_app = typer.Typer(
    help="Show the configuration orbit resolves for a workspace.", no_args_is_help=True
)
app.add_typer(config_app, name="config")
batch_app = typer.Typer(
    help="Run one staged goal across many repositories, as a batch file says.", no_args_is_help=True
)
app.add_typer(batch_app, name="batch")
habitat_app = typer.Typer(
    help=(
        "Show, build and confirm the habitats of the workspaces orbit serve serves, and show their"
        " memory use."
    ),
    no_args_is_help=True,
)
app.add_typer(habitat_app, name="habitat")
app.command("web")(web.start_web)
app.command("runner")(runner.start_runner)
app.command("egress")(egress.start_egress)
app.command()(serve.serve)
app.command()(status.status)
app.command()(init.init)
app.command("overview")(overview.update)
app.command()(maintenance.version)
config_app.command()(config.show)
db.command()(maintenance.backup)
db.command()(maintenance.forget)
token.command()(maintenance.rotate)
token.command()(maintenance.ensure)
certs_app.command()(certs.init)
certs_app.command()(certs.server)
certs_app.command()(certs.client)
certs_app.command("list")(certs.list_certificates)
batch_app.command()(batch.init)
batch_app.command()(batch.check)
batch_app.command()(batch.start)
batch_app.command()(batch.status)
batch_app.command()(batch.stop)
batch_app.command()(batch.resume)
batch_app.command()(batch.delete)
habitat_app.command("status")(habitat.show_status)
habitat_app.command()(habitat.build)
habitat_app.command()(habitat.confirm)
habitat_app.command("memory")(habitat.show_memory)
