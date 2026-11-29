"""Serve the built console and its known SPA deep links from the API origin."""

from starlette.staticfiles import StaticFiles


class ConsoleStaticFiles(StaticFiles):
    async def get_response(self, path, scope):
        if path.strip("/") in {"", ".", "profiles", "pipeline", "archives", "services"}:
            path = "index.html"
        return await super().get_response(path, scope)
