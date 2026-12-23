CLAUDE_RUN = (
    "--user {ids} --userns keep-id --tmpfs /home/orbit"
    " -e HOME=/home/orbit -e CLAUDE_CONFIG_DIR=/home/orbit/.claude"
    " -v deploy_claude-login:/home/orbit/.claude"
    " --entrypoint /opt/orbit-tools/bin/claude localhost/orbit-tools:latest"
)
"""setup.sh's ``claude_run`` under rootless podman for the ``deploy`` project, with ``{ids}``
standing for the user's ``uid:gid``."""
