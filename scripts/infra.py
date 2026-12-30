#!/usr/bin/env python3
"""Zmiany w apps/ i tests/ oraz ich sprawdzanie. Używają tego workflow, działa też lokalnie."""
import argparse
import datetime
import json
import pathlib
import re
import shutil
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
LOG = ROOT / "RELEASES.md"
LOG_HEAD = "# Wydania\n\nDopisuje to workflow `set-version`. Pokazuje, co zlecono; wynik wdrożenia jest w logach doco-cd.\n\n| Kiedy (UTC) | Apka | Z | Na | Kto | Skąd |\n| --- | --- | --- | --- | --- | --- |\n"
NAME = r"[a-z0-9][a-z0-9-]{0,39}"
VERSION = r"v\d+\.\d+\.\d+(-[0-9A-Za-z.-]+)?|sha-[0-9a-f]{40}"
TEST_PORTS = range(9000, 9100)


def need(pattern, value, what):
    if not re.fullmatch(pattern, value):
        sys.exit(f"Niepoprawna wartość ({what}): {value!r}")
    return value


def read_env(folder):
    lines = (folder / ".env").read_text().splitlines()
    return dict(line.split("=", 1) for line in lines if "=" in line and not line.startswith("#"))


def write_env(folder, **changes):
    env = {**read_env(folder), **changes}
    (folder / ".env").write_text("".join(f"{k}={v}\n" for k, v in env.items()))


def stacks():
    return sorted(p.parent for d in ("apps", "tests") for p in (ROOT / d).glob("*/compose.yaml"))


def compose(folder):
    cmd = ["docker", "compose", "--project-name", folder.name, "--env-file", ".env", "--env-file", "secrets.env"]
    out = subprocess.run([*cmd, "config", "--format", "json"], cwd=folder, capture_output=True, text=True)
    if out.returncode:
        raise ValueError(out.stderr.strip())
    return json.loads(out.stdout)


# Tylko to, co nie daje kontenerowi dostępu do samego serwera. Nowy klucz dopisuj świadomie.
ALLOWED = set(
    "image command entrypoint restart user cap_drop security_opt environment ports expose volumes tmpfs networks "
    "depends_on healthcheck read_only init working_dir hostname stop_grace_period stop_signal mem_limit cpus "
    "pids_limit shm_size deploy logging".split()
)


def host_access(service):
    found = [f"{k} nie jest na liście dozwolonych" for k, v in service.items() if k not in ALLOWED and v]
    found += [f"montowanie {v.get('source')}" for v in service.get("volumes", []) if v.get("type") not in ("volume", "tmpfs")]
    if service.get("security_opt") != ["no-new-privileges:true"]:
        found.append('dodaj security_opt: ["no-new-privileges:true"] i nic więcej')
    return found


def check():
    errors, ports, names = [], {}, {}
    for folder in stacks():
        where = folder.relative_to(ROOT)
        if not re.fullmatch(NAME, folder.name):
            errors.append(f"{where}: nazwa folderu to małe litery, cyfry i myślniki")
        if folder.name in names:
            errors.append(f"{where}: ta sama nazwa stacka co {names[folder.name]}")
        names[folder.name] = where
        for extra in folder.glob(".doco-cd*"):
            errors.append(f"{where}: {extra.name} zmieniałby ustawienia doco-cd z głównego folderu")
        secrets = folder / "secrets.env"
        # doco-cd wymaga tego pliku w każdym stacku, więc apka bez sekretów ma go pustego.
        if not secrets.exists():
            errors.append(f"{where}: brakuje secrets.env (może być pusty)")
            continue
        if "=" in secrets.read_text() and "sops_mac=" not in secrets.read_text():
            errors.append(f"{where}: secrets.env nie jest zaszyfrowany")
            continue
        try:
            config = compose(folder)
            services = config["services"]
        except (ValueError, OSError) as e:
            errors.append(f"{where}: {e}")
            continue
        if config.get("configs") or config.get("secrets"):
            errors.append(f"{where}: użyj secrets.env zamiast configs i secrets")
        # Wolumen z driver_opts potrafi zamontować dowolny katalog serwera.
        if any(v and (v.get("driver_opts") or v.get("external")) for v in config.get("volumes", {}).values()):
            errors.append(f"{where}: wolumeny bez driver_opts i external")
        for service in services.values():
            for what in host_access(service):
                errors.append(f"{where}: niedozwolony dostęp do serwera: {what}")
            image = service.get("image", "")
            tag = image.rsplit("/", 1)[-1].partition(":")[2]
            if tag in ("", "latest", "prod") or (tag == "stage" and not folder.name.endswith("-stage")):
                errors.append(f"{where}: podaj dokładną wersję obrazu {image}")
            for port in service.get("ports", []):
                key = (port.get("published"), port.get("protocol"))
                if key[0] and key in ports:
                    errors.append(f"{where}: port {key[0]} zajmuje już {ports[key]}")
                ports[key] = where
    if errors:
        sys.exit("\n".join(errors))
    print(f"OK: {len(names)} stacków")


def set_version(a):
    folder = ROOT / "apps" / need(NAME, a.app, "app")
    need(VERSION, a.version, "version")
    if not (folder / "compose.yaml").exists():
        sys.exit(f"Nie ma apps/{a.app}. Najpierw dodaj apkę według README.")
    old = read_env(folder).get("VERSION", "-")
    write_env(folder, VERSION=a.version)
    source = need(r"(https://github\.com/[\w./-]+)?", a.source, "source")
    now = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M")
    row = [now, a.app, old, a.version, need(r"[\w\[\]-]+", a.by, "by"), f"[przebieg]({source})" if source else "ręcznie"]
    LOG.write_text((LOG.read_text() if LOG.exists() else LOG_HEAD) + f"| {' | '.join(row)} |\n")
    check()


def used_ports():
    return {read_env(f).get("PORT") for f in stacks()}


def test_start(a):
    need(NAME, a.app, "app")
    need(r"[\w][\w.-]{0,127}", a.version, "version")
    folder = ROOT / "tests" / f"test-{need(NAME, a.name, 'name')}"
    if folder.exists():
        write_env(folder, VERSION=a.version)
    else:
        # Test dziedziczy układ usług po stage (z jego sekretami), potem po prod (bez sekretów).
        base = next((p for p in (ROOT / "apps" / f"{a.app}-stage", ROOT / "apps" / a.app) if p.exists()), None)
        port = next(p for p in TEST_PORTS if str(p) not in used_ports())
        folder.mkdir(parents=True)
        source = base or ROOT / "templates/web-app"
        for f in ("compose.yaml", ".env"):
            shutil.copy(source / f, folder / f)
        if base and base.name.endswith("-stage"):
            shutil.copy(base / "secrets.env", folder / "secrets.env")
        else:
            (folder / "secrets.env").touch()
        write_env(folder, APP=a.app, VERSION=a.version, PORT=port)
    check()
    print(f"Test {folder.name}: port {read_env(folder)['PORT']}")


def test_remove(a):
    folder = ROOT / "tests" / f"test-{need(NAME, a.name, 'name')}"
    if not folder.exists():
        sys.exit(f"Nie ma testu {a.name}")
    shutil.rmtree(folder)
    check()


p = argparse.ArgumentParser(description=__doc__)
sub = p.add_subparsers(dest="cmd", required=True)
sub.add_parser("check").set_defaults(run=lambda a: check())
s = sub.add_parser("set-version")
s.add_argument("app"), s.add_argument("version"), s.add_argument("--by", default="local"), s.add_argument("--source", default="")
s.set_defaults(run=set_version)
s = sub.add_parser("test-start")
s.add_argument("name"), s.add_argument("app"), s.add_argument("version")
s.set_defaults(run=test_start)
s = sub.add_parser("test-remove")
s.add_argument("name")
s.set_defaults(run=test_remove)
args = p.parse_args()
args.run(args)
