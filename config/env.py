"""Helpers for reading settings from environment variables."""


def env_list(env, name, default):
    """Comma-separated variable as a list: "a, b,,c" -> ["a", "b", "c"].

    Missing variable -> default. Set but empty -> [] (nothing allowed).
    """
    return [item.strip() for item in env.get(name, default).split(",") if item.strip()]
