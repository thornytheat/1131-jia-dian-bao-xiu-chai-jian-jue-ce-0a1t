"""保修受理和安全挂起。"""


def __getattr__(name):
    import importlib

    service = importlib.import_module(f"{__name__}.service")
    try:
        return getattr(service, name)
    except AttributeError:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}") from None
