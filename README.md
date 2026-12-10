# Smart Integration Microservice

Smart Integration Microservice for schema matching, mapping, delineation and correlation, built with FastAPI.

## Project structure

Directory structure:

- [`src`](src) - production source code
- [`src/modules`](src/modules) - domain oriented modules with API routes and implementation
- [`src/common`](src/common) - common code and utils
- [`test/unit`](test/unit) - unit tests
- [`test/integration`](test/integration) - integration tests

Important files:

- [`server.py`](server.py) - hypercorn server entry point
- [`src/app.py`](src/app.py) - FastAPI entry point
- [`src/config.py`](src/config.py) - project configuration
- [`pyproject.toml`](pyproject.toml) - dependencies, tools, tasks
- [`Dockerfile`](Dockerfile) - docker file

## API Documentation

App exposes API documentation on the URLs below:

- **OpenAPI UI:** [http://localhost:8090/docs](http://localhost:8090/docs)
- **ReDoc:** [http://localhost:8090/redoc](http://localhost:8090/redoc)

## Configuration

App is configured using environment variables, see the default configuration in [src/config.py](src/config.py) and samples in [.env-example](.env-example).

For local development you can take advantage of dotenv plugins that read `.env` file from the project root.

Make sure you have `LLM__OPENAI_API_KEY` secret configured as there is no default for it and it is required to run the applictaion.

```bash
# copy and use example dev configuration
cp .env-example .env

# copy and use configuration for unit/integration tests
cp .env.test-example .env.test
```

## Logging

Set `LOGGING__LEVEL` to `debug`, `info` (default), `warning`, `error`, or `critical`.
Application request logs use `INFO` for successful responses, `WARNING` for 4xx
responses, and `ERROR` for 5xx responses and unhandled failures. They include the
HTTP method, path, status, and elapsed time until the response headers are available.
Successful `/health` requests are logged only at `DEBUG`.

Use `LOGGING__LEVEL=debug` to see request starts and LLM chain starts/completions,
including chain duration. Every log record of a request carries its `request_id`,
including the Hypercorn access log. See [Request tracing](#request-tracing).

Logs must not contain sensitive data:

- Request summaries omit query parameters, headers, and request/response bodies.
- Module error logs include only the exception type, never exception messages,
  tracebacks, prompts, or LLM outputs (inspect those in Langfuse instead).
- `LOGGING__LEVEL=debug` applies only to application loggers; third-party libraries
  (e.g. `openai`, `httpx`, `langfuse`), which may log payloads or headers at `DEBUG`,
  are capped at `INFO`, even when enabled via `OPENAI_LOG`, `LANGCHAIN_LOG`, or `LANGFUSE_DEBUG`.
- As a last line of defense, all log records pass through a redaction filter that
  masks credentials (e.g. `Authorization`, bearer tokens, API keys) and e-mail addresses.

Hypercorn access logs are controlled separately with `LOGGING__ACCESS_LOG`
(default `true`) and include only method, path (without query), protocol, status,
size, and duration — no client IP, `Referer`, or `User-Agent`. Set it to `false`
if the application request summaries are sufficient.
Use `LOGGING__COLORS=true` for colored terminal output.

### Request tracing

Every request runs in one [OpenTelemetry](https://opentelemetry.io/) trace, and the trace id is the request id.
The request id is written to every log record of the request as `request_id`.
It is also returned in the `X-Request-ID` header of every response.

The request id is taken from the first of these incoming headers that holds a valid value:

| Header | Accepted value |
|---|---|
| `traceparent` | A [W3C Trace Context](https://www.w3.org/TR/trace-context/) header |
| `X-Request-ID` | 32 hex digits or a UUID |
| `X-Gravitee-Request-Id` | 32 hex digits or a UUID. Gravitee adds it to every request. |

Otherwise, a new id of 32 hex digits is generated. Values in other formats are ignored.
A UUID is returned and logged in lower case and without dashes.

No OpenTelemetry exporter is configured, so spans stay in the process.

## Running with Docker

### Requirements

- [Docker](https://docs.docker.com/get-docker/)
- [Docker Compose](https://docs.docker.com/compose/install/)

### Run using docker compose

```bash
# build image
docker compose build

# start container
docker compose up
```

## Local Development

### Prerequisites
- [Python 3.12+](https://www.python.org/downloads/)
- [UV dependency manager](https://github.com/astral-sh/uv)

NOTE: tasks are run with a [poethepoet](https://github.com/nat-n/poethepoet) tool and configured in [pyproject.toml](pyproject.toml)

### Run the app

```bash
uv run poe start
# access the service at http://localhost:8090
# e.g. `curl http://0.0.0.0:8090/health`
```

### Installing dependencies

`dev` dependency group is used to distinguish from production ones.

```bash
# install production dependency
uv add mydep

# install dev dependency
uv add --dev mydep
```

## Quality assurance

All code should adhere to the quality checks below.
It is highly recommended to instal pre-commit hook and also integrate these tools below in the IDE.

### Linting and formatting

Quality checks using [ruff](https://github.com/astral-sh/ruff) and [mypy](https://github.com/python/mypy).

```bash
uv run poe typecheck
uv run poe lint
uv run poe stylecheck

# optionally run all quality checks (including unit tests)
uv run poe qa

# attempt to fix formatting and lint errors
uv run poe fix
```

### Tests

Running tests using [pytest](https://github.com/pytest-dev/pytest/).

```bash
# run all tests
uv run poe test

# run in watch mode
uv run poe test-watch

# run unit tests only
uv run poe test test/unit

# run integration tests only
uv run poe test test/integration
```

### Pre-commit hooks

This project uses [`pre-commit`](https://pre-commit.com/) to ensure consistent code style and other quality checks.

```bash
# install the hooks from .pre-commit-config.yaml
# this needs to be done just once when setting up project
uv run pre-commit install
```

Once installed, the hooks will automatically run every time you commit changes.
If any issues are found or files are modified, the commit will be aborted until fixed.

### Langfuse configuration

For development and testing purposes is every api request and llm call traced with [Langfuse](https://langfuse.com/).
By default is langfuse tracing disabled, you can enable it by configuration:

```
# configure langfuse host
LANGFUSE__HOST=https://my-langfuse-host.xyz
# configure correct langfuse project keys
LANGFUSE__SECRET_KEY=project-secret-key
LANGFUSE__PUBLIC_KEY=project-public-key
# when using for development define your own environment
LANGFUSE__ENVIRONMENT=dev-myname
# enable langfuse
LANGFUSE__TRACING_ENABLED=true
```

## Technical notes

- API endpoints and parameters have to follow camel case convention
- LLM model can be configured via any OpenAI-compatible chat API
