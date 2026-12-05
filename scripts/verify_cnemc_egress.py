"""Exercise dedicated CNEMC egress using a private DNS/TLS origin, never a business job."""

import json
import os
import secrets
import subprocess
import tempfile
import time
from contextlib import ExitStack
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PROBE_PATH = ROOT / "scripts/cnemc_egress_fixture.py"
PROBE = ["python", "/tmp/egress_probe.py"]


def run(*args, env=None, timeout=240):
    return subprocess.run(
        args, cwd=ROOT, env=env, text=True, stdout=subprocess.PIPE, check=True, timeout=timeout
    ).stdout.strip()


def verify(tmp, cleanup):
    project = "egressf" + secrets.token_hex(6)
    env = {k: v for k, v in os.environ.items() if not k.startswith("COMPOSE_")}
    env.update(
        CNEMC_MODE="off",
        WEB_PORT="0",
        DJANGO_SECRET_KEY=secrets.token_hex(32),
        POSTGRES_DB=project,
        POSTGRES_USER=project,
        POSTGRES_PASSWORD=secrets.token_hex(24),
        POSTGRES_ADMIN_PASSWORD=secrets.token_hex(24),
    )
    custody = tmp / "custody"
    custody.mkdir()
    env.update(AQ_INSTANCE_ID=project, AQ_HOST_ROOT=str(tmp), REDIS_PASSWORD=secrets.token_hex(24))
    image = project + "-app:local"
    cmd = [
        "docker",
        "compose",
        "--env-file",
        "/dev/null",
        "-p",
        project,
        "-f",
        "compose.yaml",
    ]

    def base(*args):
        return run(*cmd, "--profile", "standard", *args, env=env)

    def compose(*args):
        return run(
            *cmd,
            "--profile",
            "online",
            "-f",
            str(overlay),
            *args,
            env=env | {"AQ_ONLINE_MODE": "periodic"},
        )

    def inspect(container, template):
        return run("docker", "inspect", "--format", template, container)

    def running_services():
        return set(
            run(
                "docker",
                "ps",
                "--filter",
                f"label=com.docker.compose.project={project}",
                "--format",
                '{{.Label "com.docker.compose.service"}}',
                env=env,
            ).splitlines()
        )

    def attachments(container):
        return json.loads(inspect(container, "{{json .NetworkSettings.Networks}}"))

    def logs(tag):
        return run("docker", "logs", fixture).splitlines().count(tag)

    # Replace the normal uplink with a private internal bridge, even for the positive case.
    # The gateway can reach the fixture there, but has no route to a real origin.
    uplink = project + "_fixture"
    outside_net = run("docker", "network", "create", "--internal", uplink)
    cleanup.callback(run, "docker", "network", "rm", outside_net)
    # Pinned base-image resolution can outlast the runtime probes' deadline.
    run(*cmd, "build", "web", env=env, timeout=720)
    cleanup.callback(run, "docker", "image", "rm", image)
    run(
        "openssl",
        "req",
        "-x509",
        "-newkey",
        "ec",
        "-pkeyopt",
        "ec_paramgen_curve:P-256",
        "-noenc",
        "-days",
        "1",
        "-subj",
        "/CN=private-egress-fixture",
        "-addext",
        "subjectAltName=DNS:air.cnemc.cn",
        "-keyout",
        tmp / "key.pem",
        "-out",
        tmp / "cert.pem",
    )
    fixture = run(
        "docker",
        "run",
        "-d",
        "--pull=never",
        "--network",
        outside_net,
        "--cap-drop=ALL",
        "--sysctl",
        "net.ipv4.ip_unprivileged_port_start=0",
        "--user",
        f"{os.getuid()}:{os.getgid()}",
        "-v",
        f"{tmp}:/fixture:ro",
        "-v",
        f"{PROBE_PATH}:/tmp/egress_probe.py:ro",
        image,
        *PROBE,
        "serve",
    )
    cleanup.callback(run, "docker", "rm", "-f", fixture)
    outside = attachments(fixture)[uplink]["IPAddress"]
    deadline = time.monotonic() + 15
    while not logs("FIXTURE READY"):
        if time.monotonic() >= deadline:
            raise RuntimeError("private DNS/TLS origin did not start")
        time.sleep(0.2)

    overlay = tmp / "fixture.yaml"
    overlay.write_text(
        f"services:\n  worker: &probe_mount\n    volumes: [{PROBE_PATH}:/tmp/egress_probe.py:ro]\n"
        f"  worker-cnemc: *probe_mount\n  cnemc-gateway:\n    dns: [{outside}]\n"
        f"networks:\n  cnemc-uplink: !override {{external: true, name: {uplink}}}\n"
    )
    rendered = json.loads(compose("config", "--format", "json"))
    real_services = rendered["services"]
    uplink_config = rendered["networks"]["cnemc-uplink"]
    assert uplink_config["name"] == uplink and uplink_config["external"] is True
    assert real_services["cnemc-gateway"]["dns"] == [outside]
    assert all(
        real_services[name]["environment"]["CNEMC_MODE"] == "periodic"
        for name in ("worker-cnemc", "web", "beat")
    )
    assert "worker" not in real_services

    cleanup.callback(base, "down", "-v", "--timeout", "5")
    cleanup.callback(compose, "down", "-v", "--timeout", "5")
    base("up", "--wait", "--wait-timeout", "90", "-d", "db", "redis")
    # The disposable custody directory is root-owned. Remove just this test's
    # lock using the owning container before Compose removes its volumes.
    cleanup.callback(
        run,
        "docker",
        "run",
        "--rm",
        "--network",
        "none",
        "--user",
        "0",
        "-v",
        f"{custody}:/guard",
        "--entrypoint",
        "sh",
        image,
        "-ec",
        'rm /guard/beat.lock && chown "$1" /guard',
        "sh",
        str(os.getuid()),
    )
    base("run", "--rm", "--no-deps", "setup")
    base("up", "--wait", "-d", "web")
    offline_db = base("ps", "-q", "db")
    offline_redis = base("ps", "-q", "redis")
    offline_backend = attachments(offline_db)[project + "_backend"]["NetworkID"]
    assert running_services() == {"db", "redis", "web"}
    compose("up", "--wait", "--wait-timeout", "90", "-d", "web", "worker-cnemc")
    worker = compose("ps", "-q", "worker-cnemc")
    gateway = compose("ps", "-q", "cnemc-gateway")
    assert compose("exec", "-T", "worker-cnemc", "printenv", "CNEMC_MODE") == "periodic"
    backend, inside = (project + "_" + n for n in ("backend", "cnemc-egress"))
    assert set(attachments(worker)) == {backend, inside}
    assert set(attachments(gateway)) == {inside, uplink}
    gate_ip = attachments(gateway)[inside]["IPAddress"]
    uplink_ip = attachments(gateway)[uplink]["IPAddress"]
    assert json.loads(inspect(gateway, "{{json .HostConfig.Dns}}")) == [outside]
    assert run("docker", "exec", gateway, "cat", "/proc/sys/net/ipv4/ip_forward") == "0"
    assert running_services() == {"db", "redis", "web", "worker-cnemc", "cnemc-gateway"}
    assert not compose("ps", "-a", "-q", "beat")
    assert not base("ps", "-a", "-q", "worker")
    assert compose("ps", "-q", "db") == offline_db and compose("ps", "-q", "redis") == offline_redis
    assert attachments(offline_db)[backend]["NetworkID"] == offline_backend
    for srv in ("db", "redis"):
        container = compose("ps", "-q", srv)
        assert set(attachments(container)) == {backend}
        assert not run("docker", "port", container)
        routes = run("docker", "exec", container, "cat", "/proc/net/route").splitlines()[1:]
        assert routes and not any(r.split()[1] == "00000000" for r in routes)
    for net in (inside, backend, uplink):
        data = json.loads(run("docker", "network", "inspect", net))[0]
        assert data["Internal"] and not data["EnableIPv6"]
        if net != uplink:
            assert data["Options"]["com.docker.network.bridge.gateway_mode_ipv4"] == "isolated"
    routes = run("docker", "exec", gateway, "cat", "/proc/net/route").splitlines()[1:]
    assert routes and not any(r.split()[1] == "00000000" for r in routes)
    assert not run("docker", "port", gateway)
    deadline = time.monotonic() + 40
    while True:
        try:
            pong = compose(
                "exec", "-T", "worker-cnemc", "celery", "-A", "config", "inspect", "ping"
            )
        except subprocess.CalledProcessError as exc:
            if exc.returncode != 69 or time.monotonic() >= deadline:
                raise
        else:
            assert "pong" in pong
            break
    print(f"PASS {project}: single dedicated Worker in periodic mode, internal DB/Redis, no Beat")

    run(
        *cmd,
        "--profile",
        "standard",
        "-f",
        str(overlay),
        "run",
        "--rm",
        "-T",
        "--no-deps",
        "worker",
        *PROBE,
        "default",
        gate_ip,
        outside,
        env=env,
    )
    # Positive controls on both target ports from the uplink; the gateway has no uplink listener.
    run(
        "docker",
        "run",
        "--rm",
        "--pull=never",
        "--network",
        uplink,
        "-v",
        f"{tmp}/cert.pem:/tmp/egress-cert.pem:ro",
        "-v",
        f"{PROBE_PATH}:/tmp/egress_probe.py:ro",
        image,
        *PROBE,
        "uplink",
        outside,
        uplink_ip,
    )
    tcp = logs("FIXTURE TCP 18007")
    assert tcp == 1 and logs("FIXTURE TCP 18008") == 1, run("docker", "logs", fixture)
    run("docker", "cp", tmp / "cert.pem", f"{worker}:/tmp/egress-cert.pem")
    compose("exec", "-T", "worker-cnemc", *PROBE, "dedicated", gate_ip, outside)
    assert logs("FIXTURE DNS target") == 0 and logs("FIXTURE TCP 18007") == tcp
    print(
        "PASS default/direct IP/wrong port/wrong or absent SNI/plain HTTP denied; no upstream TCP"
    )
    try:
        result = compose("exec", "-T", "worker-cnemc", *PROBE, "https", gate_ip)
    except subprocess.CalledProcessError:
        print(run("docker", "logs", fixture), flush=True)
        raise
    assert logs("FIXTURE DNS A") > 0 and logs("FIXTURE TCP 18007") == tcp + 2
    assert logs("FIXTURE TCP 18008") == 1
    print(
        f"PASS {result}; gateway {uplink_ip} -> private fixture {outside}:18007; default CA rejected test cert"
    )
    compose("stop", "cnemc-gateway")
    # Use the actual client hostname after shutdown (never fall back to a routable endpoint).
    closed = """import socket
try:
    socket.create_connection(('air.cnemc.cn', 18007), 2).close()
except OSError:
    pass
else:
    raise AssertionError('gateway shutdown still permits connections')
"""
    compose("exec", "-T", "worker-cnemc", "python", "-c", closed)
    assert logs("FIXTURE TCP 18007") == tcp + 2
    print("PASS stopped gateway closes Worker path")
    (tmp / "nxdomain").touch()
    compose("up", "-d", "--wait", "--no-deps", "cnemc-gateway")  # Empty DNS cache.
    compose("exec", "-T", "worker-cnemc", *PROBE, "nxdomain", gate_ip)
    assert logs("FIXTURE NXDOMAIN") > 0 and logs("FIXTURE TCP 18007") == tcp + 2
    compose("stop", "worker-cnemc", "cnemc-gateway")
    base("up", "-d", "--no-deps", "--force-recreate", "web")
    assert running_services() == {"db", "redis", "web"}
    assert base("ps", "-q", "db") == offline_db and base("ps", "-q", "redis") == offline_redis
    assert attachments(offline_db)[backend]["NetworkID"] == offline_backend
    assert base("exec", "-T", "web", "printenv", "CNEMC_MODE") == "off"
    base("exec", "-T", "web", "python", "backend/manage.py", "check", "--database", "default")
    print("PASS upstream NXDOMAIN closes path; offline Web reuses original DB/Redis and network")
    return project


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="cnemc-egress-") as folder, ExitStack() as cleanup:
        project = verify(Path(folder), cleanup)
    for kind in ("container", "network", "volume"):
        assert not run(
            "docker",
            kind,
            "ls",
            *(["-a"] if kind == "container" else []),
            "-q",
            "--filter",
            "label=com.docker.compose.project=" + project,
        )
    print("PASS disposable project removed; real-source requests 0")
