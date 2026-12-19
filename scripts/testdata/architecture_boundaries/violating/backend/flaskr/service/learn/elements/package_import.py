"""Exercise host and Ask modules imported as children of their packages."""

from flaskr.service.learn import live_ask_config
from flaskr.service.learn.ask import context
from flaskr.service.learn.host import run


def load_host_modules() -> tuple[object, object, object]:
    return context, run, live_ask_config
